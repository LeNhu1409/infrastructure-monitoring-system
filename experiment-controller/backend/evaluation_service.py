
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
# Rule cu dung trong cac lan chay dia ngay 11/11; van la kich ban disk.
ALERT_TO_SCENARIO["DiskSpaceLow"] = "disk"

# Thoi gian tre cho phep sau khi het duration truoc khi coi lan chay do la bi bo do.
ABANDON_SLACK_SECONDS = 90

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


def classify(config, duration):
    """fault: phai canh bao. spike: khong duoc canh bao. borderline: khong cham."""
    if duration is None or duration >= config["min_fault_seconds"]:
        return "fault"
    if duration < config["for_seconds"]:
        return "spike"
    return "borderline"


def is_abandoned(experiment, event):
    config = SCENARIOS[experiment["scenario_id"]]
    expected = max(
        experiment["duration_seconds"] or config["default_duration"],
        config["min_fault_seconds"],
    )
    elapsed = (event["time"] - experiment["events"][0]["time"]).total_seconds()
    return elapsed > expected + ABANDON_SLACK_SECONDS


def spike_verdict(experiment):
    if experiment["kind"] != "spike" or experiment["ambiguous"]:
        return None
    if experiment["detected"]:
        return "false_alarm"
    window = experiment["observation_window_seconds"]
    needed = SCENARIOS[experiment["scenario_id"]]["min_fault_seconds"]
    if experiment["not_detected"] and window is not None and window >= needed:
        return "silent"
    # Theo doi ngan hon thoi gian rule can de fire thi chua chung minh duoc gi.
    return "unverified"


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
            # A run that never logged DONE but is long over cannot own
            # later events: drop it instead of marking both ambiguous.
            active[scenario_id] = [
                item for item in active[scenario_id]
                if not is_abandoned(item, event)
            ]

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
                "kind": classify(config, parse_seconds(fields, "duration")),
                "observed_alert": None,
                "observation_window_seconds": None,
                "spike_verdict": None,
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
            experiment["observed_alert"] = fields.get("alert")

            if event_type == "NOT_DETECTED":
                experiment["not_detected"] = True
                window = re.search(r"within (\d+)s", event["message"])
                if window:
                    experiment["observation_window_seconds"] = int(window.group(1))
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

        experiment["spike_verdict"] = spike_verdict(experiment)
        experiment["events"].sort(key=lambda item: item["time"])

        for event in experiment["events"]:
            event.pop("time", None)
            event.pop("fields", None)

    return experiments


def average(values):
    return round(sum(values) / len(values), 2) if values else None


def is_detected(item):
    return item["detected"] and not item["not_detected"]


def is_missed(item):
    return item["not_detected"] and not item["detected"]


def detection_metrics(faults):
    """Same formula for the summary and for each scenario."""
    detected = [item for item in faults if is_detected(item)]
    missed = [item for item in faults if is_missed(item)]
    evaluated = len(detected) + len(missed)

    return {
        "evaluated": evaluated,
        "detected": len(detected),
        "not_detected": len(missed),
        "unknown": len(faults) - evaluated,
        "detection_rate": (
            round(len(detected) / evaluated * 100, 2)
            if evaluated else None
        ),
        "average_detection_latency_seconds": average([
            item["detection_latency_seconds"] for item in detected
            if item["detection_latency_seconds"] is not None
        ]),
        "average_recovery_latency_seconds": average([
            item["recovery_latency_seconds"] for item in detected
            if item["resolved"]
            and item["recovery_latency_seconds"] is not None
        ]),
    }


def spike_metrics(items):
    verdicts = [item["spike_verdict"] for item in items if item["spike_verdict"]]

    return {
        "total": len(verdicts),
        "false_alarms": verdicts.count("false_alarm"),
        "verified_silent": verdicts.count("silent"),
        "unverified": verdicts.count("unverified"),
    }


def get_evaluation():
    experiments = build_experiments()
    # Ambiguous runs are never scored. A run without DONE still counts when
    # its detection outcome was logged.
    usable = [item for item in experiments if not item["ambiguous"]]
    faults = [item for item in usable if item["kind"] == "fault"]

    scenarios = []

    for scenario_id, config in SCENARIOS.items():
        records = [item for item in faults if item["scenario_id"] == scenario_id]
        scenarios.append({
            "id": scenario_id,
            "name": config["name"],
            "total": len(records),
            **detection_metrics(records),
            "spikes": spike_metrics(
                [item for item in usable if item["scenario_id"] == scenario_id]
            ),
        })

    summary = {
        "total_experiments": len(experiments),
        **{
            status: sum(1 for item in experiments if item["status"] == status)
            for status in ("completed", "incomplete", "ambiguous")
        },
        **detection_metrics(faults),
        "borderline": sum(1 for item in usable if item["kind"] == "borderline"),
        "spikes": spike_metrics(usable),
    }

    return {
        "summary": summary,
        "scenarios": scenarios,
        "experiments": list(reversed(experiments)),
    }
