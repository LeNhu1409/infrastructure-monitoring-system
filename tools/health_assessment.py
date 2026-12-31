#!/usr/bin/env/python3
"""Assess health from metric evidence without an arbitrary score."""

import argparse
import json
import urllib.parse
import urllib.request
from pathlib import Path


def query(prom, expression):
    url = prom.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    with urllib.request.urlopen(url, timeout=20) as response:
        data = json.load(response)
    if data.get("status") != "success":
        raise RuntimeError(data)
    return data["data"]["result"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--out", default="results/health.json")
    args = parser.parse_args()

    checks = []
    expressions = {
        "probe_nginx": 'probe_success{job="blackbox-http",service="nginx"}',
        "probe_api": 'probe_success{job="blackbox-http",service="api"}',
        "cpu": '100 - avg by (host) (rate(node_cpu_seconds_total{job="node",mode="idle"}[5m])) * 100',
        "memory": '(1 - node_memory_MemAvailable_bytes{job="node"} / node_memory_MemTotal_bytes{job="node"}) * 100',
    }
    for name, expression in expressions.items():
        try:
            result = query(args.prom, expression)
            if not result:
                checks.append({"name": name, "status": "Warning", "reason": "No metric sample",
                               "actions": ["Verify Prometheus target and scrape history"],
                               "evidence": expression})
            else:
                value = float(result[0]["value"][1])
                if name.startswith("probe"):
                    status = "Healthy" if value == 1 else "Critical"
                    reason = "Probe success=1" if value == 1 else "Probe success=0"
                    actions = ["No action"] if value == 1 else ["Check service process, network and recent logs"]
                elif name == "cpu":
                    status = "Critical" if value > 90 else "Warning" if value > 70 else "Healthy"
                    reason = f"CPU observed at {value:.2f}%"
                    actions = ["Investigate runaway process and scale capacity"] if status != "Healthy" else ["No action"]
                else:
                    status = "Critical" if value > 90 else "Warning" if value > 80 else "Healthy"
                    reason = f"Memory observed at {value:.2f}%"
                    actions = ["Identify memory pressure and scale capacity"] if status != "Healthy" else ["No action"]
                checks.append({"name": name, "status": status, "reason": reason,
                               "actions": actions, "evidence": expression, "value": value})
        except Exception as exc:
            checks.append({"name": name, "status": "Warning", "reason": f"Metric query failed: {exc}",
                           "actions": ["Check Prometheus reachability and metric configuration"],
                           "evidence": expression})

    report = {"measured_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
              "checks": checks}
    print(json.dumps(report, indent=2))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
