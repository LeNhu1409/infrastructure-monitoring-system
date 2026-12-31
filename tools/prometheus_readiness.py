#!/usr/bin/env python3
"""Audit Prometheus target health and metric history without changing TSDB data."""

import argparse
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


REQUIRED_METRICS = {
    "cpu": "node_cpu_seconds_total",
    "memory": "node_memory_MemAvailable_bytes",
    "disk": "node_filesystem_avail_bytes",
    "network": "node_network_receive_bytes_total",
}
QUERY_STEP_SECONDS = 3600


def get_json(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read {url}: {exc}") from exc


def check_http(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Cannot reach {url}: {exc}") from exc


def _metric_summary(series, minimum_samples, required_instances, lookback_hours,
                    minimum_coverage, step_seconds):
    timestamps_by_instance = {
        instance: set() for instance in required_instances
    }
    zero_value_sample_count = 0
    invalid_value_count = 0
    for item in series:
        instance = item.get("metric", {}).get("instance", "unlabeled")
        timestamps_by_instance.setdefault(instance, set())
        for sample in item.get("values", []):
            try:
                timestamp = float(sample[0])
                value = float(sample[1])
            except (TypeError, ValueError, IndexError):
                invalid_value_count += 1
                continue
            if not math.isfinite(timestamp) or not math.isfinite(value):
                invalid_value_count += 1
                continue
            timestamps_by_instance[instance].add(timestamp)
            if value == 0:
                zero_value_sample_count += 1

    lookback_seconds = lookback_hours * 3600
    expected_samples = math.ceil(lookback_seconds / step_seconds)
    required_coverage_samples = math.ceil(expected_samples * minimum_coverage)
    required_samples = max(minimum_samples, required_coverage_samples)
    coverage_per_instance = {}
    for instance in required_instances:
        timestamps = timestamps_by_instance.get(instance, set())
        sample_count = len(timestamps)
        observed_span = (
            max(timestamps) - min(timestamps) if sample_count >= 2 else 0.0
        )
        sample_coverage = min(1.0, sample_count / expected_samples)
        time_span_coverage = min(1.0, observed_span / lookback_seconds)
        if sample_count == 0:
            instance_status = "missing"
        elif (
            sample_count < required_samples
            or sample_coverage < minimum_coverage
            or time_span_coverage < minimum_coverage
        ):
            instance_status = "insufficient_data"
        else:
            instance_status = "present"
        coverage_per_instance[instance] = {
            "status": instance_status,
            "sample_count": sample_count,
            "expected_samples": expected_samples,
            "minimum_samples_required": required_samples,
            "sample_coverage": sample_coverage,
            "observed_span_seconds": observed_span,
            "time_span_coverage": time_span_coverage,
            "required_coverage": minimum_coverage,
        }

    instance_sample_counts = {
        instance: len(timestamps_by_instance.get(instance, set()))
        for instance in required_instances
    }
    if not required_instances:
        instance_sample_counts = {
            instance: len(timestamps)
            for instance, timestamps in timestamps_by_instance.items()
        }
        coverage_per_instance = {
            instance: {
                "status": "missing" if not timestamps else "insufficient_data",
                "sample_count": len(timestamps),
                "expected_samples": expected_samples,
                "minimum_samples_required": required_samples,
                "sample_coverage": min(1.0, len(timestamps) / expected_samples),
                "observed_span_seconds": (
                    max(timestamps) - min(timestamps) if len(timestamps) >= 2 else 0.0
                ),
                "time_span_coverage": min(
                    1.0,
                    (max(timestamps) - min(timestamps)) / lookback_seconds
                    if len(timestamps) >= 2 else 0.0,
                ),
                "required_coverage": minimum_coverage,
            }
            for instance, timestamps in timestamps_by_instance.items()
        }
    sample_count = sum(instance_sample_counts.values())
    missing_instances = [
        instance for instance, count in instance_sample_counts.items() if count == 0
    ]
    insufficient_instances = [
        instance for instance, count in instance_sample_counts.items()
        if count > 0 and coverage_per_instance[instance]["status"] == "insufficient_data"
    ]
    if sample_count == 0 or missing_instances:
        status = "missing"
    elif insufficient_instances:
        status = "insufficient_data"
    else:
        status = "present"
    return {
        "status": status,
        "series_count": len(series),
        "sample_count": sample_count,
        "samples_per_instance": instance_sample_counts,
        "coverage_per_instance": coverage_per_instance,
        "missing_instances": missing_instances,
        "insufficient_instances": insufficient_instances,
        "zero_value_sample_count": zero_value_sample_count,
        "invalid_value_count": invalid_value_count,
        "minimum_samples": minimum_samples,
        "expected_samples_per_instance": expected_samples,
        "required_samples_per_instance": required_samples,
        "required_coverage": minimum_coverage,
    }


def collect_readiness(prom, lookback_hours=24, minimum_samples=2,
                      fetch_json=None, check_http_fn=None, now=None,
                      minimum_coverage=0.95):
    fetch_json = fetch_json or get_json
    check_http_fn = check_http_fn or check_http
    measured_at = datetime.now(timezone.utc).isoformat()
    report = {
        "measurement_start": measured_at,
        "prometheus_url": prom,
        "lookback_hours": lookback_hours,
        "minimum_samples": minimum_samples,
        "minimum_coverage": minimum_coverage,
        "query_step_seconds": QUERY_STEP_SECONDS,
        "prometheus_reachable": False,
        "targets": [],
        "targets_down": [],
        "metrics": {},
        "missing_metrics": [],
        "insufficient_historical_data": [],
        "failures": [],
        "status": "failed",
    }

    try:
        check_http_fn(prom.rstrip("/") + "/-/healthy")
        report["prometheus_reachable"] = True
    except RuntimeError as exc:
        report["failures"].append({"component": "prometheus", "error": str(exc)})
        return report

    try:
        targets = fetch_json(prom.rstrip("/") + "/api/v1/targets?state=active")
        if targets.get("status") != "success":
            raise RuntimeError("Prometheus target API returned a non-success status")
        active_targets = targets["data"]["activeTargets"]
        report["targets"] = [
            {
                "job": item.get("labels", {}).get("job"),
                "instance": item.get("labels", {}).get("instance"),
                "health": item.get("health", "unknown"),
                "last_error": item.get("lastError", ""),
            }
            for item in active_targets
        ]
        report["targets_down"] = [
            item for item in report["targets"] if item["health"] != "up"
        ]
        node_instances = [
            item["instance"] for item in report["targets"]
            if item["job"] == "node" and item["instance"]
        ]
        if not node_instances:
            report["failures"].append({
                "component": "targets",
                "error": "Prometheus has no active node exporter targets",
            })
        if not active_targets:
            report["failures"].append({
                "component": "targets",
                "error": "Prometheus has no active scrape targets",
            })
    except (RuntimeError, KeyError, TypeError) as exc:
        node_instances = []
        report["failures"].append({"component": "targets", "error": str(exc)})

    end = time.time() if now is None else now
    start = end - lookback_hours * 3600
    for name, metric in REQUIRED_METRICS.items():
        url = prom.rstrip("/") + "/api/v1/query_range?" + urllib.parse.urlencode({
            "query": metric,
            "start": start,
            "end": end,
            "step": str(QUERY_STEP_SECONDS),
        })
        try:
            data = fetch_json(url)
            if data.get("status") != "success":
                raise RuntimeError(data.get("error", "Prometheus range query failed"))
            if data.get("data", {}).get("resultType") != "matrix":
                raise RuntimeError("Prometheus range query did not return a matrix")
            summary = _metric_summary(
                data["data"]["result"], minimum_samples, node_instances,
                lookback_hours, minimum_coverage, QUERY_STEP_SECONDS,
            )
            report["metrics"][name] = summary
            if summary["status"] == "missing":
                report["missing_metrics"].append(name)
            elif summary["status"] == "insufficient_data":
                report["insufficient_historical_data"].append(name)
        except (RuntimeError, KeyError, TypeError, OSError) as exc:
            report["metrics"][name] = {"status": "failed", "error": str(exc)}
            report["failures"].append({"component": f"metric:{name}", "error": str(exc)})

    if report["failures"] or report["targets_down"]:
        report["status"] = "failed"
    elif report["missing_metrics"] or report["insufficient_historical_data"]:
        report["status"] = "insufficient_data"
    else:
        report["status"] = "completed"
    return report


def exit_code_for_status(status):
    return {"completed": 0, "insufficient_data": 3, "failed": 1}.get(status, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--out", default="results/prometheus_readiness.json")
    parser.add_argument("--lookback-hours", type=float, default=24)
    parser.add_argument("--minimum-samples", type=int, default=2)
    parser.add_argument("--minimum-coverage", type=float, default=0.95)
    args = parser.parse_args()
    if args.lookback_hours <= 0 or args.minimum_samples < 1:
        parser.error("--lookback-hours and --minimum-samples must be positive")
    if not 0 < args.minimum_coverage <= 1:
        parser.error("--minimum-coverage must be in (0, 1]")

    report = collect_readiness(
        args.prom, args.lookback_hours, args.minimum_samples,
        minimum_coverage=args.minimum_coverage,
    )
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return exit_code_for_status(report["status"])


if __name__ == "__main__":
    raise SystemExit(main())
