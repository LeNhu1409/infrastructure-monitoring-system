#!/usr/bin/env python3
"""Snapshot Compose container identities and stop only newly created containers."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


class ComposeLifecycleError(RuntimeError):
    pass


def _call(docker_cli, arguments, runner):
    command = [docker_cli, *arguments]
    try:
        result = runner(
            command, check=False, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ComposeLifecycleError(
            f"Docker command could not complete: {command[0]}"
        ) from exc
    if result.returncode:
        detail = (result.stderr or "").strip()
        raise ComposeLifecycleError(
            f"Docker command failed with status {result.returncode}"
            + (f": {detail}" if detail else "")
        )
    return result.stdout


def _container_details(item):
    if not isinstance(item, dict):
        raise ComposeLifecycleError("Docker inspect returned an invalid container")
    config = item.get("Config") or {}
    state = item.get("State") or {}
    if not isinstance(config, dict) or not isinstance(state, dict):
        raise ComposeLifecycleError("Docker inspect returned invalid container metadata")
    labels = config.get("Labels") or {}
    if not isinstance(labels, dict):
        raise ComposeLifecycleError("Docker inspect returned invalid container labels")
    return {
        "id": item.get("Id"),
        "service": labels.get("com.docker.compose.service"),
        "project": labels.get("com.docker.compose.project"),
        "status": state.get("Status"),
    }


def snapshot_containers(docker_cli="docker", runner=subprocess.run):
    ids_output = _call(
        docker_cli, ["compose", "ps", "--all", "--quiet"], runner
    )
    container_ids = [line.strip() for line in ids_output.splitlines() if line.strip()]
    if not container_ids:
        return {"containers": []}

    raw = _call(docker_cli, ["inspect", *container_ids], runner)
    try:
        inspected = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ComposeLifecycleError("Docker inspect returned invalid JSON") from exc
    if not isinstance(inspected, list):
        raise ComposeLifecycleError("Docker inspect returned an unexpected result")

    containers = []
    for item in inspected:
        details = _container_details(item)
        container_id = details["id"]
        service = details["service"]
        project = details["project"]
        status = details["status"]
        if not all(isinstance(value, str) and value for value in (
            container_id, service, project, status
        )):
            raise ComposeLifecycleError(
                "Compose container is missing identity or state labels"
            )
        containers.append({
            "id": container_id,
            "service": service,
            "project": project,
            "status": status,
        })
    if set(container_ids) != {item["id"] for item in containers}:
        raise ComposeLifecycleError("Docker inspect did not match the Compose snapshot")
    return {"containers": sorted(containers, key=lambda item: item["id"])}


def require_existing_containers_running(snapshot):
    stopped = [
        f"{item['service']} ({item['status']})"
        for item in snapshot["containers"]
        if item["status"] != "running"
    ]
    if stopped:
        raise ComposeLifecycleError(
            "pre-existing non-running Compose container(s); refusing to start or "
            "change them: " + ", ".join(sorted(stopped))
        )


def write_snapshot(snapshot, output, services_output=None):
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    if services_output:
        services = sorted({
            item["service"] for item in snapshot["containers"]
            if item["status"] == "running"
        })
        service_path = Path(services_output)
        service_path.parent.mkdir(parents=True, exist_ok=True)
        service_path.write_text("".join(f"{service}\n" for service in services),
                                encoding="utf-8")


def read_snapshot(path):
    try:
        snapshot = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ComposeLifecycleError("pre-run container snapshot is unavailable") from exc
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("containers"), list):
        raise ComposeLifecycleError("pre-run container snapshot is invalid")
    for item in snapshot["containers"]:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key]
            for key in ("id", "service", "project", "status")
        ):
            raise ComposeLifecycleError("pre-run container identity is invalid")
    return snapshot


def _inspect_running_containers(docker_cli, container_ids, runner):
    if not container_ids:
        return []
    raw = _call(docker_cli, ["inspect", *container_ids], runner)
    try:
        inspected = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ComposeLifecycleError("Docker inspect returned invalid JSON") from exc
    if not isinstance(inspected, list):
        raise ComposeLifecycleError("Docker inspect returned an unexpected result")
    result = []
    inspected_ids = set()
    for item in inspected:
        details = _container_details(item)
        container_id = details["id"]
        service = details["service"]
        project = details["project"]
        status = details["status"]
        if not all(isinstance(value, str) and value for value in (
            container_id, service, project, status
        )):
            raise ComposeLifecycleError(
                "new container is missing identity or state labels"
            )
        inspected_ids.add(container_id)
        if status == "running":
            result.append({
                "id": container_id,
                "service": service,
                "project": project,
            })
    if inspected_ids != set(container_ids):
        raise ComposeLifecycleError(
            "Docker inspect did not match the new-container snapshot"
        )
    return result


def stop_new_containers(before_file, docker_cli="docker", runner=subprocess.run):
    before = read_snapshot(before_file)
    before_ids = {item["id"] for item in before["containers"]}
    after = snapshot_containers(docker_cli, runner)
    new_running = [
        item for item in after["containers"]
        if item["id"] not in before_ids and item["status"] == "running"
    ]
    if not new_running:
        return []

    current = _inspect_running_containers(
        docker_cli, [item["id"] for item in new_running], runner
    )
    expected = {
        item["id"]: (item["service"], item["project"])
        for item in new_running
    }
    for item in current:
        if expected.get(item["id"]) != (item["service"], item["project"]):
            raise ComposeLifecycleError(
                "new container identity changed; refusing to stop it"
            )
    current_ids = [item["id"] for item in current]
    if not current_ids:
        return []

    try:
        _call(
            docker_cli,
            ["stop", "--time", "3", *current_ids],
            runner,
        )
    except ComposeLifecycleError:
        remaining = snapshot_containers(docker_cli, runner)
        still_running = {
            item["id"] for item in remaining["containers"]
            if item["status"] == "running"
        }
        if still_running.intersection(current_ids):
            raise
    return current_ids


def main(argv=None):
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="action", required=True)
    snapshot_parser = subparsers.add_parser("snapshot")
    snapshot_parser.add_argument("--output", required=True)
    snapshot_parser.add_argument("--services-output")
    snapshot_parser.add_argument("--require-running", action="store_true")
    cleanup_parser = subparsers.add_parser("cleanup")
    cleanup_parser.add_argument("--before-file", required=True)
    args = parser.parse_args(argv)
    docker_cli = os.environ.get("DOCKER_CLI", "docker")
    try:
        if args.action == "snapshot":
            snapshot = snapshot_containers(docker_cli)
            if args.require_running:
                require_existing_containers_running(snapshot)
            write_snapshot(snapshot, args.output, args.services_output)
        else:
            stopped = stop_new_containers(args.before_file, docker_cli)
            if stopped:
                print(f"Stopped runner-created container IDs: {', '.join(stopped)}")
            else:
                print("No runner-created containers remain running.")
    except ComposeLifecycleError as exc:
        print(f"Compose lifecycle safety error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
