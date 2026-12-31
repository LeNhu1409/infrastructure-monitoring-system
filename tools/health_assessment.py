#!/usr/bin/env python3
"""Assess health from metric evidence without an arbitrary score."""

import argparse
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


EXPRESSIONS = {
    "probe_nginx": 'probe_success{job="blackbox-http",service="nginx"}',
    "probe_api": 'probe_success{job="blackbox-http",service="api"}',
    "cpu": '100 - avg by (host) (rate(node_cpu_seconds_total{job="node",mode="idle"}[5m])) * 100',
    "memory": '(1 - node_memory_MemAvailable_bytes{job="node"} / node_memory_MemTotal_bytes{job="node"}) * 100',
}


def query(prom, expression):
    url = prom.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    with urllib.request.urlopen(url, timeout=20) as response:
        data = json.load(response)
    if data.get("status") != "success":
        raise RuntimeError(data.get("error", "Prometheus query failed"))
    return data["data"]["result"]


def assess_value(name, value):
    if not math.isfinite(value):
        raise ValueError("metric value is not finite")
    if name.startswith("probe"):
        if value not in (0, 1):
            raise ValueError("probe_success must be 0 or 1")
        status = "Healthy" if value == 1 else "Critical"
        reason = "Probe success=1" if value == 1 else "Probe success=0"
        actions = ["No action"] if value == 1 else [
            "Check service process, network and recent logs"
        ]
    elif name == "cpu":
        status = "Critical" if value > 90 else "Warning" if value > 70 else "Healthy"
        reason = f"CPU observed at {value:.2f}%"
        actions = ["Investigate runaway process and scale capacity"] if status != "Healthy" else ["No action"]
    else:
        status = "Critical" if value > 90 else "Warning" if value > 80 else "Healthy"
        reason = f"Memory observed at {value:.2f}%"
        actions = ["Identify memory pressure and scale capacity"] if status != "Healthy" else ["No action"]
    return status, reason, actions


def build_report(prom, query_fn=None):
    query_fn = query_fn or query
    checks = []
    for name, expression in EXPRESSIONS.items():
        try:
            results = query_fn(prom, expression)
            if not results:
                checks.append({
                    "name": name,
                    "status": "insufficient_data",
                    "reason": "No metric sample",
                    "actions": ["Verify Prometheus target and scrape history"],
                    "evidence": expression,
                })
                continue
            for item in results:
                try:
                    value = float(item["value"][1])
                    status, reason, actions = assess_value(name, value)
                    checks.append({
                        "name": name,
                        "labels": item.get("metric", {}),
                        "status": status,
                        "reason": reason,
                        "actions": actions,
                        "evidence": expression,
                        "value": value,
                    })
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    checks.append({
                        "name": name,
                        "labels": item.get("metric", {}),
                        "status": "failed",
                        "reason": f"Invalid metric evidence: {exc}",
                        "actions": ["Check Prometheus metric values and query configuration"],
                        "evidence": expression,
                    })
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            checks.append({
                "name": name,
                "status": "failed",
                "reason": f"Metric query failed: {exc}",
                "actions": ["Check Prometheus reachability and metric configuration"],
                "evidence": expression,
            })

    statuses = [check["status"] for check in checks]
    if "failed" in statuses:
        status = "failed"
    elif "insufficient_data" in statuses:
        status = "insufficient_data"
    else:
        status = "completed"

    severity_order = {"Healthy": 0, "Warning": 1, "Critical": 2}
    assessed = [item for item in statuses if item in severity_order]
    if status != "completed" or len(assessed) != len(checks):
        assessment = "Unknown"
    else:
        assessment = max(assessed, key=severity_order.get)
    actions = list(dict.fromkeys(
        action
        for check in checks
        for action in check["actions"]
        if action != "No action"
    ))
    if assessment == "Healthy":
        actions = ["No action"]
    elif assessment == "Unknown":
        actions = list(dict.fromkeys(actions + ["Restore missing or invalid metric evidence before assessing health"]))

    return {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "prometheus": prom,
        "status": status,
        "assessment": assessment,
        "checks": checks,
        "recommended_actions": actions,
    }


def exit_code_for_status(status):
    return {"completed": 0, "failed": 1, "insufficient_data": 3}.get(status, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--out", default="results/health.json")
    args = parser.parse_args()

    report = build_report(args.prom)
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return exit_code_for_status(report["status"])


if __name__ == "__main__":
    raise SystemExit(main())
