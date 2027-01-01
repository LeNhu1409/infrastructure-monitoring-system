
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from scenario_service import SCENARIOS

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENT_LOG = REPO_ROOT / "scenarios" / "results" / "events.log"

ALERT_TO_SCENARIO = {
    config["alert"]: scenario_id
    for scenario_id, config in SCENARIOS.items()
}

EVENT_SCENARIO_TO_ID = {
    "cpu_high": "cpu",
    "disk_full": "disk",
    "service_down": "service",
}


def parse_fields(message):
    fields = {}
    for token in message.split():
        if "=" in token:
            key, value = token.split("=", 1)
            fields[key] = value
    return fields


def parse_seconds(fields, key):
    value = fields.get(key)
    if value is None:
        return None

    match = re.fullmatch(r"(\d+)s?", value)
    return int(match.group(1)) if match else None


def read_all_events():
    if not EVENT_LOG.exists():
        return []

    events = []

    for line_number, line in enumerate(
        EVENT_LOG.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines(),
        start=1,
    ):
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            continue

        try:
            timestamp = datetime.fromisoformat(
                parts[0].replace("Z", "+00:00")
            )
        except ValueError:
            continue

        message = parts[1]
        event_type = message.split(maxsplit=1)[0]

        events.append({
            "line": line_number,
            "timestamp": parts[0],
            "time": timestamp,
            "type": event_type,
            "message": message,
            "fields": parse_fields(message),
        })

    return events


def build_experiments():
    experiments = []
    active = defaultdict(list)

    for event in read_all_events():
        event_type = event["type"]
        fields = event["fields"]

        if event_type == "INJECT":
            event_scenario = fields.get("scenario")
            scenario_id = EVENT_SCENARIO_TO_ID.get(event_scenario)

            if scenario_id not in SCENARIOS:
                continue

            # Without an experiment ID, overlapping runs of the
            # same scenario cannot be correlated reliably.
            if active[scenario_id]:
                for previous in active[scenario_id]:
                    previous["ambiguous"] = True

            config = SCENARIOS[scenario_id]

            experiment = {
                "id": f"event-{event['line']}",
                "scenario_id": scenario_id,
                "scenario": config["name"],
                "target": fields.get("vm", config["target"]),
                "alert": config["alert"],
                "duration_seconds": parse_seconds(fields, "duration"),
                "injection_time": event["timestamp"],
                "events": [event],
                "detected": False,
                "not_detected": False,
                "recovered": False,
                "resolved": False,
                "resolution_not_applicable": False,
                "completed": False,
                "ambiguous": False,
                "detection_latency_seconds": None,
                "recovery_latency_seconds": None,
                "status": "incomplete",
            }

            experiments.append(experiment)
            active[scenario_id].append(experiment)
            continue

        if event_type in ("DETECTED", "NOT_DETECTED"):
            scenario_id = ALERT_TO_SCENARIO.get(fields.get("alert"))

            if not scenario_id:
                continue

            candidates = active[scenario_id]

            if len(candidates) != 1:
                for item in candidates:
                    item["ambiguous"] = True
                continue

            experiment = candidates[0]
            experiment["events"].append(event)

            if event_type == "NOT_DETECTED":
                experiment["not_detected"] = True
            else:
                experiment["detected"] = True
                experiment["detection_latency_seconds"] = (
                    parse_seconds(fields, "detection_time")
                )

            continue

        if event_type in (
            "RECOVER",
            "RESOLVED",
            "RESOLUTION_NOT_APPLICABLE",
            "DONE",
        ):
            if event_type == "RECOVER":
                scenario_id = EVENT_SCENARIO_TO_ID.get(
                    fields.get("scenario")
                )
            else:
                scenario_id = (
                    ALERT_TO_SCENARIO.get(fields.get("alert"))
                    or EVENT_SCENARIO_TO_ID.get(fields.get("scenario"))
                )

            candidates = active[scenario_id] if scenario_id else []

            if len(candidates) != 1:
                for item in candidates:
                    item["ambiguous"] = True

                # DONE closes the ambiguous group. Later runs
                # can be evaluated independently.
                if event_type == "DONE":
                    active[scenario_id].clear()

                continue

            experiment = candidates[0]
            experiment["events"].append(event)

            if event_type == "RECOVER":
                experiment["recovered"] = True

            elif event_type == "RESOLVED":
                experiment["resolved"] = True
                experiment["recovery_latency_seconds"] = (
                    parse_seconds(fields, "resolve_time")
                )

            elif event_type == "RESOLUTION_NOT_APPLICABLE":
                experiment["resolution_not_applicable"] = True

            elif event_type == "DONE":
                experiment["completed"] = True
                active[scenario_id].remove(experiment)

    for experiment in experiments:
        if experiment["ambiguous"]:
            experiment["status"] = "ambiguous"
        elif experiment["completed"]:
            experiment["status"] = "completed"
        else:
            experiment["status"] = "incomplete"

        experiment["events"].sort(key=lambda item: item["time"])

        for event in experiment["events"]:
            event.pop("time", None)
            event.pop("fields", None)

    return experiments


def average(values):
    return round(sum(values) / len(values), 2) if values else None


def get_evaluation():
    experiments = build_experiments()

    completed = [
        item for item in experiments
        if item["status"] == "completed"
    ]

    detected = [
        item for item in completed
        if item["detected"] and not item["not_detected"]
    ]

    not_detected = [
        item for item in completed
        if item["not_detected"] and not item["detected"]
    ]

    detection_values = [
        item["detection_latency_seconds"]
        for item in detected
        if item["detection_latency_seconds"] is not None
    ]

    recovery_values = [
        item["recovery_latency_seconds"]
        for item in completed
        if item["detected"]
        and not item["not_detected"]
        and item["resolved"]
        and item["recovery_latency_seconds"] is not None
    ]

    scenarios = []

    for scenario_id, config in SCENARIOS.items():
        records = [
            item for item in completed
            if item["scenario_id"] == scenario_id
        ]

        successful = [
            item for item in records
            if item["detected"] and not item["not_detected"]
        ]

        failed = [
            item for item in records
            if item["not_detected"] and not item["detected"]
        ]

        evaluated = len(successful) + len(failed)

        detection_times = [
            item["detection_latency_seconds"]
            for item in successful
            if item["detection_latency_seconds"] is not None
        ]

        recovery_times = [
            item["recovery_latency_seconds"]
            for item in records
            if item["detected"]
            and not item["not_detected"]
            and item["resolved"]
            and item["recovery_latency_seconds"] is not None
        ]
        scenarios.append({
            "id": scenario_id,
            "name": config["name"],
            "total": len(records),
            "evaluated": evaluated,
            "detected": len(successful),
            "not_detected": len(failed),
            "unknown": len(records) - evaluated,
            "detection_rate": (
                round(len(successful) / evaluated * 100, 2)
                if evaluated else None
            ),
            "average_detection_latency_seconds": average(
                detection_times
            ),
            "average_recovery_latency_seconds": average(
                recovery_times
            ),
        })

    summary = {
        "total_experiments": len(experiments),
        "completed": len(completed),
        "incomplete": sum(
            1 for item in experiments
            if item["status"] == "incomplete"
        ),
        "ambiguous": sum(
            1 for item in experiments
            if item["status"] == "ambiguous"
        ),
        "detected": len(detected),
        "not_detected": len(not_detected),
        "detection_rate": (
            round(len(detected) / len(completed) * 100, 2)
            if completed else None
        ),
        "average_detection_latency_seconds": average(
            detection_values
        ),
        "average_recovery_latency_seconds": average(
            recovery_values
        ),
    }

    return {
        "summary": summary,
        "scenarios": scenarios,
        "experiments": [
            {
                key: value
                for key, value in item.items()
            }
            for item in reversed(experiments)
        ],
    }
