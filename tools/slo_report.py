#!/usr/bin/env python3
"""Compute Nginx/API availability SLI and error budgets from Prometheus."""

import argparse
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


SCRAPE_INTERVAL_SECONDS = 15
DEFAULT_MINIMUM_COVERAGE = 0.95


def query(prom, expression):
    url = prom.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    with urllib.request.urlopen(url, timeout=20) as response:
        data = json.load(response)
    if data.get("status") != "success":
        raise RuntimeError(data.get("error", "Prometheus query failed"))
    return data["data"]["result"]


def _labels(series):
    return json.dumps(series.get("metric", {}), sort_keys=True)


def _sample_value(series):
    try:
        value = float(series["value"][1])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError("Prometheus returned an invalid sample") from exc
    if not math.isfinite(value):
        raise ValueError("Prometheus returned a non-finite sample")
    return value


def evaluate_service(success_series, count_series, latency_series, slo_percent,
                     expected_samples):
    if not success_series or not count_series:
        return {
            "status": "insufficient_data",
            "slo_status": "Unknown",
            "reason": "No availability samples in the evaluation window",
            "required_samples_per_target": expected_samples,
            "observed_samples_per_target": {},
        }

    counts_by_labels = {_labels(item): _sample_value(item) for item in count_series}
    weighted_success = 0.0
    total_samples = 0.0
    observed_samples = {}
    for item in success_series:
        key = _labels(item)
        if key not in counts_by_labels:
            return {
                "status": "insufficient_data",
                "slo_status": "Unknown",
                "reason": "Availability sample count is missing for a target",
                "required_samples_per_target": expected_samples,
                "observed_samples_per_target": observed_samples,
            }
        count = counts_by_labels[key]
        observed_samples[key] = count
        if count < expected_samples:
            return {
                "status": "insufficient_data",
                "slo_status": "Unknown",
                "reason": "Evaluation window does not contain enough samples",
                "required_samples_per_target": expected_samples,
                "observed_samples_per_target": observed_samples,
            }
        availability = _sample_value(item)
        if not 0 <= availability <= 1:
            raise ValueError("probe availability must be between 0 and 1")
        weighted_success += availability * count
        total_samples += count

    availability_percent = weighted_success / total_samples * 100
    latency_by_labels = {_labels(item): _sample_value(item) for item in latency_series}
    matched_latency = [
        (latency_by_labels[key], count)
        for key, count in observed_samples.items()
        if key in latency_by_labels
    ]
    average_latency = (
        sum(value * count for value, count in matched_latency)
        / sum(count for _value, count in matched_latency)
        if matched_latency else None
    )
    allowed_error = 100 - slo_percent
    observed_error = 100 - availability_percent
    return {
        "status": "completed",
        "slo_status": "Healthy" if observed_error <= allowed_error else "Critical",
        "sli_availability_percent": availability_percent,
        "slo_percent": slo_percent,
        "error_budget_percent": allowed_error,
        "remaining_error_budget_percent": max(0.0, allowed_error - observed_error),
        "average_latency_seconds": average_latency,
        "required_samples_per_target": expected_samples,
        "observed_samples_per_target": observed_samples,
    }


def build_report(args, query_fn=None):
    query_fn = query_fn or query
    report = {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "prometheus": args.prom,
        "window_days": args.days,
        "minimum_window_coverage": args.minimum_coverage,
        "scrape_interval_seconds": args.scrape_interval_seconds,
        "services": {},
        "failures": [],
    }
    window = f"{args.days:g}d"
    expected_samples = math.ceil(
        args.days * 86400 / args.scrape_interval_seconds * args.minimum_coverage
    )
    for service, slo in (("nginx", args.nginx_slo), ("api", args.api_slo)):
        selector = f'probe_success{{job="blackbox-http",service="{service}"}}'
        success_expr = f"avg_over_time({selector}[{window}])"
        count_expr = f"count_over_time({selector}[{window}])"
        latency_expr = (
            f'avg_over_time(probe_duration_seconds'
            f'{{job="blackbox-http",service="{service}"}}[{window}])'
        )
        try:
            result = evaluate_service(
                query_fn(args.prom, success_expr),
                query_fn(args.prom, count_expr),
                query_fn(args.prom, latency_expr),
                slo,
                expected_samples,
            )
            result["evidence"] = {
                "success_expression": success_expr,
                "count_expression": count_expr,
                "latency_expression": latency_expr,
            }
            report["services"][service] = result
            if result["status"] == "insufficient_data":
                report["failures"].append({
                    "service": service,
                    "status": "insufficient_data",
                    "reason": result["reason"],
                })
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            report["services"][service] = {
                "status": "failed",
                "slo_status": "Unknown",
                "error": str(exc),
                "slo_percent": slo,
            }
            report["failures"].append({
                "service": service,
                "status": "failed",
                "reason": str(exc),
            })

    statuses = [service["status"] for service in report["services"].values()]
    if "failed" in statuses:
        report["status"] = "failed"
    elif "insufficient_data" in statuses:
        report["status"] = "insufficient_data"
    else:
        report["status"] = "completed"
    return report


def exit_code_for_status(status):
    return {"completed": 0, "failed": 1, "insufficient_data": 3}.get(status, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--days", type=float, default=30)
    parser.add_argument("--nginx-slo", type=float, default=99.9)
    parser.add_argument("--api-slo", type=float, default=99.9)
    parser.add_argument("--scrape-interval-seconds", type=float, default=SCRAPE_INTERVAL_SECONDS)
    parser.add_argument("--minimum-coverage", type=float, default=DEFAULT_MINIMUM_COVERAGE)
    parser.add_argument("--out", default="results/slo.json")
    args = parser.parse_args()
    if args.days <= 0 or args.scrape_interval_seconds <= 0:
        parser.error("--days and --scrape-interval-seconds must be positive")
    if not 0 < args.minimum_coverage <= 1:
        parser.error("--minimum-coverage must be in (0, 1]")
    if not all(0 <= value <= 100 for value in (args.nginx_slo, args.api_slo)):
        parser.error("SLO percentages must be between 0 and 100")

    report = build_report(args)
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return exit_code_for_status(report["status"])


if __name__ == "__main__":
    raise SystemExit(main())
