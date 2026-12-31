#!/usr/bin/env python3
"""Structured experiment start/end, service, profile, and failure manifest."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    file = Path(path)
    if not file.exists():
        return {}
    return json.loads(file.read_text(encoding="utf-8"))


def write_json(path, data):
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(data, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init")
    init.add_argument("--file", required=True)
    init.add_argument("--overall-timeout", type=int, required=True)
    init.add_argument("--benchmark-target", required=True)

    services = sub.add_parser("record-services")
    services.add_argument("--file", required=True)
    services.add_argument("--before-file")
    services.add_argument("--after-file")
    services.add_argument("--detection-error")

    profile = sub.add_parser("record-profile")
    profile.add_argument("--file", required=True)
    profile.add_argument("--name", required=True)
    profile.add_argument("--duration", type=int, required=True)
    profile.add_argument("--concurrency", required=True)
    profile.add_argument("--target", required=True)

    failure = sub.add_parser("add-failure")
    failure.add_argument("--file", required=True)
    failure.add_argument("--reason", required=True)

    module = sub.add_parser("record-module")
    module.add_argument("--file", required=True)
    module.add_argument("--name", required=True)
    module.add_argument("--status", choices=("completed", "failed", "skipped"), required=True)
    module.add_argument("--reason")
    module.add_argument("--required", action="store_true")

    finish = sub.add_parser("finish")
    finish.add_argument("--file", required=True)
    finish.add_argument("--status", required=True)
    finish.add_argument("--reason")

    args = parser.parse_args()

    if args.command == "init":
        data = {
            "experiment_start": utc_now(),
            "experiment_end": None,
            "status": "running",
            "overall_execution_timeout_seconds": args.overall_timeout,
            "benchmark_target": args.benchmark_target,
            "benchmark_target_scope": "loopback only",
            "pre_execution_services": [],
            "post_execution_services": [],
            "newly_started_services": [],
            "service_detection_error": None,
            "profiles": [],
            "modules": [],
            "failures": [],
            "skipped_modules": [],
            "optional_failures": [],
            "manual_stop_instructions": (
                "Press Ctrl+C or send SIGTERM to stop benchmark process. "
                "Newly started services are never stopped automatically; stop "
                "only their recorded service names with: "
                "docker compose stop <newly_started_service_names>"
            ),
        }
        write_json(args.file, data)
    elif args.command == "record-services":
        data = read_json(args.file)
        before = []
        after = []
        if args.before_file:
            before = [
                line.strip() for line in Path(args.before_file).read_text(
                    encoding="utf-8"
                ).splitlines() if line.strip()
            ]
        if args.after_file:
            after = [
                line.strip() for line in Path(args.after_file).read_text(
                    encoding="utf-8"
                ).splitlines() if line.strip()
            ]
        data["pre_execution_services"] = sorted(set(before))
        data["post_execution_services"] = sorted(set(after))
        data["newly_started_services"] = sorted(set(after) - set(before))
        data["service_detection_error"] = args.detection_error
        write_json(args.file, data)
    elif args.command == "record-profile":
        data = read_json(args.file)
        data["profiles"].append({
            "name": args.name,
            "target": args.target,
            "duration_seconds": args.duration,
            "concurrency": args.concurrency,
            "cpu_percent_stop_threshold": 95,
            "memory_percent_stop_threshold": 95,
            "max_concurrency_limit": 50,
        })
        write_json(args.file, data)
    elif args.command == "add-failure":
        data = read_json(args.file)
        data["failures"].append({
            "timestamp": utc_now(),
            "reason": args.reason,
        })
        write_json(args.file, data)
    elif args.command == "record-module":
        data = read_json(args.file)
        outcome = {
            "name": args.name,
            "status": args.status,
            "required": args.required,
            "timestamp": utc_now(),
            "reason": args.reason,
        }
        data.setdefault("modules", []).append(outcome)
        if args.status == "failed":
            data.setdefault("failures", []).append({
                "timestamp": outcome["timestamp"],
                "module": args.name,
                "required": args.required,
                "reason": args.reason or f"{args.name} failed",
            })
            if not args.required:
                data.setdefault("optional_failures", []).append(outcome)
        elif args.status == "skipped":
            data.setdefault("skipped_modules", []).append(outcome)
        write_json(args.file, data)
    elif args.command == "finish":
        data = read_json(args.file)
        data["experiment_end"] = utc_now()
        data["status"] = args.status
        if args.reason:
            data["final_reason"] = args.reason
        write_json(args.file, data)


if __name__ == "__main__":
    main()
