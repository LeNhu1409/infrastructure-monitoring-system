#!/usr/bin/env python3
"""Compute Nginx/API availability SLI and error budgets from Prometheus."""

import argparse
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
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
    parser.add_argument("--days", type=float, default=30)
    parser.add_argument("--nginx-slo", type=float, default=99.9)
    parser.add_argument("--api-slo", type=float, default=99.9)
    parser.add_argument("--out", default="results/slo.json")
    args = parser.parse_args()

    report = {"measured_at": datetime.now(timezone.utc).isoformat(),
              "prometheus": args.prom, "window_days": args.days, "services": {}}
    for service, slo in (("nginx", args.nginx_slo), ("api", args.api_slo)):
        window = f"{args.days:g}d"
        success_expr = f'avg_over_time(probe_success{{job="blackbox-http",service="{service}"}}[{window}])'
        latency_expr = f'avg_over_time(probe_duration_seconds{{job="blackbox-http",service="{service}"}}[{window}])'
        try:
            success = query(args.prom, success_expr)
            latency = query(args.prom, latency_expr)
            availability = float(success[0]["value"][1]) * 100 if success else None
            average_latency = float(latency[0]["value"][1]) if latency else None
            if availability is None:
                budget_remaining = None
                status = "insufficient data"
            else:
                allowed_error = 100 - slo
                observed_error = 100 - availability
                budget_remaining = max(0.0, allowed_error - observed_error)
                status = "Healthy" if observed_error <= allowed_error else "Critical"
            report["services"][service] = {
                "sli_availability_percent": availability,
                "slo_percent": slo,
                "error_budget_percent": max(0.0, 100 - slo),
                "remaining_error_budget_percent": budget_remaining,
                "average_latency_seconds": average_latency,
                "status": status,
                "evidence": {
                    "success_expression": success_expr,
                    "latency_expression": latency_expr,
                },
            }
        except Exception as exc:
            report["services"][service] = {
                "status": "not tested",
                "error": str(exc),
                "slo_percent": slo,
            }

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
