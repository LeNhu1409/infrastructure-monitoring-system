#!/usr/bin/env python3
"""Record Prometheus alert detection latency after an external failure injection."""

import argparse
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone


def alert_is_firing(prom, alertname):
    query = urllib.parse.urlencode({
        "query": f'ALERTS{{alertname="{alertname}",alertstate="firing"}}'
    })
    with urllib.request.urlopen(prom.rstrip("/") + "/api/v1/query?" + query, timeout=10) as response:
        data = json.load(response)
    return bool(data["data"]["result"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--alertname", required=True)
    parser.add_argument("--failure-injected-at", required=True)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--out", default="scenarios/results/detection_latency.json")
    args = parser.parse_args()

    start = datetime.fromisoformat(args.failure_injected_at.replace("Z", "+00:00"))
    deadline = time.monotonic() + args.timeout
    detected_at = None
    while time.monotonic() < deadline:
        if alert_is_firing(args.prom, args.alertname):
            detected_at = datetime.now(timezone.utc)
            break
        time.sleep(2)

    report = {
        "failure_injected_at": args.failure_injected_at,
        "alertname": args.alertname,
        "detected_at": detected_at.isoformat() if detected_at else None,
        "detection_latency_seconds": (
            (detected_at - start).total_seconds() if detected_at else None
        ),
        "status": "detected" if detected_at else "not_detected",
    }
    with open(args.out, "w", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
