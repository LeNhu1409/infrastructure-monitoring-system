#!/usr/bin/env python3
"""Structured experiment start/end, service, profile, and failure manifest."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


MODULE_STATUSES = (
    "completed",
    "failed",
    "skipped",
    "insufficient_data",
    "stopped_by_safety",
)

RESULT_STATUS_ALIASES = {
    "completed": "completed",
    "compared": "completed",
    "failed": "failed",
    "not_ready": "failed",
    "invalid data": "failed",
    "invalid_data": "failed",
    "implemented with AWS access error": "failed",
    "insufficient_data": "insufficient_data",
    "insufficient data": "insufficient_data",
    "stopped_by_safety": "stopped_by_safety",
}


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


def classify_result_file(path):
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("module result must be a JSON object")
    raw_status = data.get("status")
    if not isinstance(raw_status, str) or raw_status not in RESULT_STATUS_ALIASES:
        raise ValueError(f"unrecognized module result status: {raw_status!r}")
    status = RESULT_STATUS_ALIASES[raw_status]
    if status == "completed" and any(
        data.get(key) for key in ("failures", "failure_reasons")
    ):
        return "failed"
    return status


def record_module(data, name, status, required, reason=None):
    if status not in MODULE_STATUSES:
        raise ValueError(f"unsupported module status: {status}")
    if required and status == "skipped":
        raise ValueError("a required module cannot be skipped")
    outcome = {
        "name": name,
        "status": status,
        "required": required,
        "timestamp": utc_now(),
        "reason": reason,
    }
    data.setdefault("modules", []).append(outcome)
    if status in ("failed", "insufficient_data", "stopped_by_safety"):
        data.setdefault("failures", []).append({
            "timestamp": outcome["timestamp"],
            "module": name,
            "required": required,
            "status": status,
            "reason": reason or f"{name} reported {status}",
        })
        if not required:
            data.setdefault("optional_failures", []).append(outcome)
    elif status == "skipped":
        data.setdefault("skipped_modules", []).append(outcome)
    return outcome


def finish_manifest(data, requested_status, reason=None):
    required_incomplete = [
        item for item in data.get("modules", [])
        if item.get("required") and item.get("status") != "completed"
    ]
    optional_outcomes = [
        item for item in data.get("modules", [])
        if not item.get("required")
    ]
    if required_incomplete and requested_status != "interrupted":
        names = ", ".join(item.get("name", "unknown") for item in required_incomplete)
        requested_status = "failed"
        reason = reason or f"required modules did not complete: {names}"
    elif any(item.get("status") == "stopped_by_safety" for item in optional_outcomes):
        requested_status = "stopped_by_safety"
        reason = reason or "an optional module stopped due to a safety limit"
    elif requested_status == "completed" and any(
        item.get("status") in ("failed", "insufficient_data")
        for item in optional_outcomes
    ):
        requested_status = "completed_with_optional_failures"
        reason = reason or "one or more optional modules did not complete"

    data["experiment_end"] = utc_now()
    data["status"] = requested_status
    if reason:
        data["final_reason"] = reason
    return data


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
    module.add_argument("--status", choices=MODULE_STATUSES, required=True)
    module.add_argument("--reason")
    module.add_argument("--required", action="store_true")

    result_status = sub.add_parser("result-status")
    result_status.add_argument("--file", required=True)

    finish = sub.add_parser("finish")
    finish.add_argument("--file", required=True)
    finish.add_argument(
        "--status",
        choices=("completed", "completed_with_optional_failures", "failed",
                 "interrupted", "stopped_by_safety"),
        required=True,
    )
    finish.add_argument("--reason")

    args = parser.parse_args()

    if args.command == "result-status":
        try:
            print(classify_result_file(args.file))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"cannot classify module result: {exc}", file=sys.stderr)
            return 1
    elif args.command == "init":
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
        try:
            record_module(data, args.name, args.status, args.required, args.reason)
        except ValueError as exc:
            parser.error(str(exc))
        write_json(args.file, data)
    elif args.command == "finish":
        data = read_json(args.file)
        write_json(args.file, finish_manifest(data, args.status, args.reason))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
