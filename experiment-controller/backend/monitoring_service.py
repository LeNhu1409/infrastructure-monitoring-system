import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENT_LOG = REPO_ROOT / "scenarios" / "results" / "events.log"
PROMETHEUS_URL = os.environ.get(
    "PROMETHEUS_URL", "http://localhost:9090"
).rstrip("/")


def _prom_query(query: str) -> list:
    params = urllib.parse.urlencode({"query": query})
    request = urllib.request.Request(
        f"{PROMETHEUS_URL}/api/v1/query?{params}"
    )
    with urllib.request.urlopen(request, timeout=3) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if payload.get("status") != "success":
        raise RuntimeError("Prometheus query was not successful")

    return payload.get("data", {}).get("result", [])


def get_monitoring() -> dict:
    try:
        ready_request = urllib.request.Request(
            f"{PROMETHEUS_URL}/-/ready"
        )
        with urllib.request.urlopen(ready_request, timeout=2) as response:
            prometheus_ready = response.status == 200
    except Exception:
        prometheus_ready = False

    result = {
        "prometheus_ready": prometheus_ready,
        "targets": [],
        "firing_alerts": [],
        "alerts": [],
        "resource_metrics": {
            "cpu": [],
            "memory": []
        },
        "error": None,
    }

    if not prometheus_ready:
        result["error"] = "Prometheus is not ready"
        return result

    queries = {
        "targets": "up",
        "firing_alerts": 'ALERTS{alertstate="firing"}',
        "alerts": (
            'ALERTS{alertname=~"HighCpuUsage|HighMemoryUsage",'
            'alertstate=~"pending|firing"}'
        ),
        "cpu": (
            '100 - (avg by (host) '
            '(rate(node_cpu_seconds_total{job="node",'
            'host=~"vm-web|vm-db|vm-app",mode="idle"}[1m])) * 100)'
        ),
        "memory": (
            '(1 - '
            'node_memory_MemAvailable_bytes{job="node",'
            'host=~"vm-web|vm-db|vm-app"} / '
            'node_memory_MemTotal_bytes{job="node",'
            'host=~"vm-web|vm-db|vm-app"}) * 100'
        ),
    }

    try:
        result["targets"] = _prom_query(queries["targets"])
        result["firing_alerts"] = _prom_query(queries["firing_alerts"])
        result["alerts"] = _prom_query(queries["alerts"])
        result["resource_metrics"]["cpu"] = _prom_query(queries["cpu"])
        result["resource_metrics"]["memory"] = _prom_query(queries["memory"])
    except Exception as exc:
        result["error"] = str(exc)

    return result


def read_events(limit: int = 100) -> list:
    if not EVENT_LOG.exists():
        return []

    lines = EVENT_LOG.read_text(
        encoding="utf-8", errors="replace"
    ).splitlines()[-limit:]

    events = []
    for line in lines:
        if not line.strip():
            continue
        parts = line.split(maxsplit=1)
        timestamp = parts[0] if parts else ""
        message = parts[1] if len(parts) > 1 else line
        events.append({
            "timestamp": timestamp,
            "message": message
        })

    return list(reversed(events))


def get_latest_result() -> dict:
    events = read_events(500)
    latest = None
    current = None

    for event in reversed(events):
        message = event["message"]

        if "INJECT scenario=" in message:
            current = {
                "inject": event,
                "detected": None,
                "recovered": None,
                "resolved": None,
                "done": None
            }
            latest = current
        elif current is not None:
            if "NOT_DETECTED alert=" in message:
                current["detected"] = None
            elif "DETECTED alert=" in message:
                current["detected"] = event
            elif "RECOVER scenario=" in message:
                current["recovered"] = event
            elif "RESOLVED alert=" in message:
                current["resolved"] = event
            elif "DONE scenario=" in message:
                current["done"] = event

    if not latest:
        return {"available": False}

    def extract_seconds(event, key):
        if not event:
            return None

        marker = f"{key}="
        for token in event["message"].split():
            if token.startswith(marker):
                value = token[len(marker):].removesuffix("s")
                try:
                    return int(value)
                except ValueError:
                    return None
        return None

    return {
        "available": True,
        "scenario": latest["inject"]["message"],
        "detection_latency_seconds": extract_seconds(
            latest["detected"], "detection_time"
        ),
        "recovery_latency_seconds": extract_seconds(
            latest["resolved"], "resolve_time"
        ),
        "detected": latest["detected"] is not None,
        "resolved": latest["resolved"] is not None,
        "completed": latest["done"] is not None,
    }
