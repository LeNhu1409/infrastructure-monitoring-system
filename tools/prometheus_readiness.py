#!/usr/bin/env python3
"""Audit Prometheus target health and metric history without changing TSDB data."""

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone


REQUIRED_METRICS = {
    "cpu": 'node_cpu_seconds_total',
    "memory": 'node_memory_MemAvailable_bytes',
    "disk": 'node_filesystem_avail_bytes',
    "network": 'node_network_receive_bytes_total',
}


def get_json(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read {url}: {exc}") from exc


def query(prom, expression):
    url = prom.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    data = get_json(url)
    if data.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed: {expression}")
    return data["data"]["result"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--out", default="results/prometheus_readiness.json")
    parser.add_argument("--lookback-hours", type=float, default=24)
    args = parser.parse_args()

    measured_at = datetime.now(timezone.utc).isoformat()
    report = {
        "measurement_start": measured_at,
        "prometheus_url": args.prom,
        "lookback_hours": args.lookback_hours,
        "prometheus_reachable": False,
        "targets": [],
        "metrics": {},
        "historical_samples": {},
        "missing_metrics": [],
        "insufficient_historical_data": [],
    }

    try:
        health = get_json(args.prom.rstrip("/") + "/-/healthy")
        report["prometheus_reachable"] = True
    except RuntimeError as exc:
        report["error"] = str(exc)
        print(json.dumps(report, indent=2))
        return 1

    try:
        targets = get_json(args.prom.rstrip("/") + "/api/v1/targets?state=active")
        report["targets"] = [
            {
                "job": item["labels"].get("job"),
                "instance": item["labels"].get("instance"),
                "health": item["health"],
                "last_error": item.get("lastError", ""),
            }
            for item in targets["data"]["activeTargets"]
        ]
    except Exception as exc:
        report["target_error"] = str(exc)

    end = time.time()
    start = end - args.lookback_hours * 3600
    for name, metric in REQUIRED_METRICS.items():
        try:
            url = args.prom.rstrip("/") + "/api/v1/query_range?" + urllib.parse.urlencode({
                "query": "count_over_time((" + metric + ")[1h:])",
                "start": start,
                "end": end,
                "step": "3600",
            })
            data = get_json(url)
            series = data["data"]["result"] if data.get("status") == "success" else []
            sample_count = sum(len(item.get("values", [])) for item in series)
            report["historical_samples"][name] = sample_count
            report["metrics"][name] = "present" if series else "missing"
            if not series:
                report["missing_metrics"].append(name)
            elif sample_count < 2:
                report["insufficient_historical_data"].append(name)
        except Exception as exc:
            report["metrics"][name] = f"query_error: {exc}"
            report["missing_metrics"].append(name)

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
