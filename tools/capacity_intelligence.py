#!/usr/bin/env python3
"""Forecast capacity from validated Prometheus range data or timestamped CSV."""

import argparse
import csv
import json
import math
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


MIN_SAMPLES = 10
TRAIN_FRACTION = 0.8
METRICS = {
    "cpu": {
        "expression": '100 - avg by (host) (rate(node_cpu_seconds_total{job="node",mode="idle"}[5m])) * 100',
        "threshold": 80.0,
        "capacity": 100.0,
        "unit": "percent",
    },
    "ram": {
        "expression": '(1 - node_memory_MemAvailable_bytes{job="node"} / node_memory_MemTotal_bytes{job="node"}) * 100',
        "threshold": 80.0,
        "capacity": 100.0,
        "unit": "percent",
    },
    "disk": {
        "expression": '(1 - node_filesystem_avail_bytes{job="node",mountpoint="/"} / node_filesystem_size_bytes{job="node",mountpoint="/"}) * 100',
        "threshold": 80.0,
        "capacity": 100.0,
        "unit": "percent",
    },
    "network": {
        "expression": 'sum by (host) (rate(node_network_receive_bytes_total{job="node",device!~"lo|veth.*|docker.*|br-.*"}[5m]) + rate(node_network_transmit_bytes_total{job="node",device!~"lo|veth.*|docker.*|br-.*"}[5m]))',
        "threshold": None,
        "capacity": None,
        "unit": "bytes_per_second",
    },
}


def parse_timestamp(value):
    if isinstance(value, (int, float)):
        numeric = float(value)
        if not math.isfinite(numeric):
            raise ValueError("timestamp is not finite")
        try:
            datetime.fromtimestamp(numeric, timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("timestamp is outside the supported range") from exc
        return numeric
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp is missing")
    text = value.strip()
    try:
        numeric = float(text)
        if math.isfinite(numeric):
            try:
                datetime.fromtimestamp(numeric, timezone.utc)
            except (OverflowError, OSError, ValueError) as exc:
                raise ValueError("timestamp is outside the supported range") from exc
            return numeric
        raise ValueError("timestamp is not finite")
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid timestamp: {value}") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.timestamp()


def validate_samples(raw_samples, expected_interval_seconds=None):
    points = []
    issues = {
        "invalid_timestamp_count": 0,
        "invalid_value_count": 0,
        "non_finite_value_count": 0,
        "duplicate_or_out_of_order_count": 0,
        "missing_sample_count": 0,
        "irregular_interval_count": 0,
        "messages": [],
    }

    for timestamp_raw, value_raw in raw_samples:
        try:
            timestamp = parse_timestamp(timestamp_raw)
        except ValueError as exc:
            issues["invalid_timestamp_count"] += 1
            issues["messages"].append(str(exc))
            continue
        try:
            value = float(value_raw)
        except (TypeError, ValueError):
            issues["invalid_value_count"] += 1
            issues["messages"].append(f"invalid value: {value_raw}")
            continue
        if not math.isfinite(value):
            issues["non_finite_value_count"] += 1
            issues["messages"].append(f"non-finite value: {value_raw}")
            continue
        if points and timestamp <= points[-1]["timestamp"]:
            issues["duplicate_or_out_of_order_count"] += 1
            issues["messages"].append("timestamps must be strictly increasing")
            continue
        points.append({"timestamp": timestamp, "value": value})

    if expected_interval_seconds is None and len(points) >= 2:
        intervals = [
            points[index]["timestamp"] - points[index - 1]["timestamp"]
            for index in range(1, len(points))
        ]
        expected_interval_seconds = statistics.median(intervals)

    if expected_interval_seconds is not None and expected_interval_seconds <= 0:
        issues["messages"].append("expected sample interval must be positive")
        issues["irregular_interval_count"] += 1
    elif expected_interval_seconds is not None:
        tolerance = max(1.0, expected_interval_seconds * 0.02)
        for index in range(1, len(points)):
            interval = points[index]["timestamp"] - points[index - 1]["timestamp"]
            if interval > expected_interval_seconds + tolerance:
                missing = max(1, int(round(interval / expected_interval_seconds)) - 1)
                issues["missing_sample_count"] += missing
            if abs(interval - expected_interval_seconds) > tolerance:
                issues["irregular_interval_count"] += 1

    quality_ok = not any((
        issues["invalid_timestamp_count"],
        issues["invalid_value_count"],
        issues["non_finite_value_count"],
        issues["duplicate_or_out_of_order_count"],
        issues["missing_sample_count"],
        issues["irregular_interval_count"],
    ))
    return points, expected_interval_seconds, issues, quality_ok


def linear_regression(values, timestamps=None):
    if len(values) < 2:
        raise ValueError("insufficient data")
    xs = list(range(len(values))) if timestamps is None else list(timestamps)
    if len(xs) != len(values):
        raise ValueError("timestamps and values length mismatch")
    origin = xs[0]
    xs = [float(value) - float(origin) for value in xs]
    if not all(math.isfinite(value) for value in xs + [float(value) for value in values]):
        raise ValueError("regression inputs must be finite")
    xmean = statistics.fmean(xs)
    ymean = statistics.fmean(values)
    denominator = sum((x - xmean) ** 2 for x in xs)
    if denominator <= 0:
        raise ValueError("insufficient timestamp variation")
    slope = sum((x - xmean) * (y - ymean) for x, y in zip(xs, values)) / denominator
    intercept = ymean - slope * xmean
    return intercept, slope


def mae_rmse(actual, predicted):
    if not actual or len(actual) != len(predicted):
        return None, None
    errors = [float(a) - float(p) for a, p in zip(actual, predicted)]
    if not all(math.isfinite(error) for error in errors):
        return None, None
    mae = statistics.fmean(abs(error) for error in errors)
    rmse = math.sqrt(statistics.fmean(error * error for error in errors))
    return mae, rmse


def query_prometheus_range(prom_url, expression, start, end, step_seconds,
                           urlopen=urllib.request.urlopen):
    query = urllib.parse.urlencode({
        "query": expression,
        "start": start,
        "end": end,
        "step": step_seconds,
    })
    url = f"{prom_url.rstrip('/')}/api/v1/query_range?{query}"
    try:
        with urlopen(url, timeout=30) as response:
            payload = json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Prometheus range query failed: {exc}") from exc
    if payload.get("status") != "success":
        raise RuntimeError(f"Prometheus returned query error: {payload.get('error', payload)}")
    if payload.get("data", {}).get("resultType") != "matrix":
        raise RuntimeError("Prometheus range query did not return a matrix")
    return payload["data"]["result"], url


def read_csv_series(path, metric_column, timestamp_column=None):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames or []
        time_col = timestamp_column or next(
            (field for field in ("timestamp", "time") if field in fields), None
        )
        if time_col is None:
            raise ValueError("CSV must contain timestamp or time column")
        if metric_column not in fields:
            raise ValueError(f"CSV has no metric column {metric_column!r}")
        for row in reader:
            rows.append((row.get(time_col), row.get(metric_column)))
    return rows, time_col


def _iso_timestamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def evaluate_series(metric_name, raw_samples, expected_interval_seconds,
                    threshold=None, capacity=None, forecast_intervals=24):
    points, interval, issues, quality_ok = validate_samples(
        raw_samples, expected_interval_seconds
    )
    result = {
        "metric": metric_name,
        "status": "insufficient data",
        "sample_count": len(points),
        "expected_sample_interval_seconds": interval,
        "quality": issues,
        "threshold": threshold,
        "capacity": capacity,
        "unit": METRICS.get(metric_name, {}).get("unit", "value"),
        "forecast": None,
        "held_out_mae": None,
        "held_out_rmse": None,
        "time_to_threshold_seconds": None,
        "predicted_threshold_at": None,
        "headroom": None,
        "saturation_points": [],
        "train_test_split": {
            "method": "chronological; first 80% train, last 20% test",
            "minimum_total_samples": MIN_SAMPLES,
            "minimum_train_samples": 8,
            "minimum_test_samples": 2,
        },
    }

    if capacity is not None and points:
        result["headroom"] = capacity - points[-1]["value"]
    if threshold is not None:
        result["saturation_points"] = [
            {"timestamp": _iso_timestamp(point["timestamp"]), "value": point["value"]}
            for point in points if point["value"] >= threshold
        ]
    if not quality_ok:
        result["status"] = "invalid data"
        return result
    if len(points) < MIN_SAMPLES:
        result["status"] = "insufficient data"
        result["reason"] = f"requires at least {MIN_SAMPLES} valid, regular samples"
        return result
    if interval is None or interval <= 0:
        result["status"] = "invalid data"
        result["reason"] = "could not determine a valid sample interval"
        return result

    train_count = int(len(points) * TRAIN_FRACTION)
    train_count = max(8, train_count)
    test_count = len(points) - train_count
    if train_count < 8 or test_count < 2:
        result["status"] = "insufficient data"
        result["reason"] = "chronological 80/20 split needs at least 8 train and 2 test samples"
        return result

    timestamps = [point["timestamp"] for point in points]
    values = [point["value"] for point in points]
    train_timestamps = timestamps[:train_count]
    train_values = values[:train_count]
    intercept, slope_per_second = linear_regression(train_values, train_timestamps)
    origin = train_timestamps[0]
    test_predicted = [
        intercept + slope_per_second * (timestamp - origin)
        for timestamp in timestamps[train_count:]
    ]
    mae, rmse = mae_rmse(values[train_count:], test_predicted)
    forecast = []
    for index in range(1, forecast_intervals + 1):
        timestamp = timestamps[-1] + interval * index
        forecast.append({
            "timestamp": _iso_timestamp(timestamp),
            "value": intercept + slope_per_second * (timestamp - origin),
        })

    threshold_seconds = None
    threshold_at = None
    if threshold is not None:
        current_value = values[-1]
        if current_value >= threshold:
            threshold_seconds = 0.0
            threshold_at = timestamps[-1]
        elif slope_per_second > 0:
            threshold_seconds = (threshold - current_value) / slope_per_second
            threshold_at = timestamps[-1] + threshold_seconds

    result.update({
        "status": "forecasted",
        "trend": "increasing" if slope_per_second > 0 else "decreasing" if slope_per_second < 0 else "flat",
        "linear_slope_per_second": slope_per_second,
        "forecast": forecast,
        "held_out_mae": mae,
        "held_out_rmse": rmse,
        "time_to_threshold_seconds": threshold_seconds,
        "predicted_threshold_at": _iso_timestamp(threshold_at) if threshold_at is not None else None,
        "train_test_split": {
            **result["train_test_split"],
            "train_samples": train_count,
            "test_samples": test_count,
            "train_start": _iso_timestamp(timestamps[0]),
            "train_end": _iso_timestamp(timestamps[train_count - 1]),
            "test_start": _iso_timestamp(timestamps[train_count]),
            "test_end": _iso_timestamp(timestamps[-1]),
        },
    })
    return result


def prometheus_metric_specs():
    return METRICS


def _series_label(metric_labels):
    if not metric_labels:
        return "unlabeled"
    return ",".join(f"{key}={value}" for key, value in sorted(metric_labels.items()))


def classify_capacity_report(report):
    if report.get("failures"):
        return "failed"

    series_statuses = []
    for metric_report in report.get("metrics", {}).values():
        if metric_report.get("status") == "failed":
            return "failed"
        for series in metric_report.get("series", []):
            series_statuses.append(series.get("status"))

    if not series_statuses:
        return "insufficient_data"
    if any(status == "invalid data" for status in series_statuses):
        return "failed"
    if any(status == "insufficient data" for status in series_statuses):
        return "insufficient_data"
    if all(status == "forecasted" for status in series_statuses):
        return "completed"
    return "failed"


def build_report(args):
    measured_at = datetime.now(timezone.utc).isoformat()
    report = {
        "measured_at": measured_at,
        "source": "csv" if args.csv else "prometheus",
        "prometheus_url": None if args.csv else args.prom,
        "window_hours": args.lookback_hours if not args.csv else None,
        "metrics": {},
        "failures": [],
    }

    if args.csv:
        raw, time_column = read_csv_series(args.csv, args.metric_column, args.timestamp_column)
        interval = args.sample_interval_seconds
        threshold = args.threshold if args.threshold is not None else 80.0
        capacity = args.capacity if args.capacity is not None else 100.0
        report["metrics"][args.metric_name] = {
            "csv_time_column": time_column,
            "series": [{
                "labels": {"metric": args.metric_name},
                **evaluate_series(
                    args.metric_name, raw, interval, threshold, capacity,
                    args.forecast_intervals,
                ),
            }],
        }
        report["status"] = classify_capacity_report(report)
        return report

    end = time.time()
    start = end - args.lookback_hours * 3600
    for metric_name, spec in METRICS.items():
        threshold = getattr(args, f"{metric_name}_threshold")
        capacity = getattr(args, f"{metric_name}_capacity")
        if metric_name == args.metric_name or args.metric_name == "all":
            if args.threshold is not None:
                threshold = args.threshold
            if args.capacity is not None:
                capacity = args.capacity
        try:
            series, query_url = query_prometheus_range(
                args.prom, spec["expression"], start, end, args.step_seconds
            )
            metric_report = {"query": spec["expression"], "series": []}
            for item in series:
                metric_report["series"].append({
                    "labels": item.get("metric", {}),
                    "label": _series_label(item.get("metric", {})),
                    **evaluate_series(
                        metric_name, item.get("values", []), args.step_seconds,
                        threshold, capacity, args.forecast_intervals,
                    ),
                })
            if not series:
                metric_report["series"].append(evaluate_series(
                    metric_name, [], args.step_seconds, threshold, capacity,
                    args.forecast_intervals,
                ))
            metric_report["query_url"] = query_url
            report["metrics"][metric_name] = metric_report
        except (RuntimeError, ValueError, KeyError, TypeError, OSError) as exc:
            report["metrics"][metric_name] = {"status": "failed", "error": str(exc)}
            report["failures"].append({"metric": metric_name, "error": str(exc)})
    report["status"] = classify_capacity_report(report)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--csv")
    parser.add_argument("--metric-name", choices=["all", "cpu", "ram", "disk", "network"], default="all")
    parser.add_argument("--metric-column", default="value")
    parser.add_argument("--timestamp-column")
    parser.add_argument("--sample-interval-seconds", type=float)
    parser.add_argument("--lookback-hours", type=float, default=24)
    parser.add_argument("--step-seconds", type=int, default=60)
    parser.add_argument("--forecast-intervals", type=int, default=24)
    parser.add_argument("--threshold", type=float)
    parser.add_argument("--capacity", type=float)
    for metric_name, spec in METRICS.items():
        parser.add_argument(f"--{metric_name}-threshold", type=float, default=spec["threshold"])
        parser.add_argument(f"--{metric_name}-capacity", type=float, default=spec["capacity"])
    parser.add_argument("--out", default="results/capacity_forecast.json")
    args = parser.parse_args()

    if args.csv and args.metric_name == "all":
        args.metric_name = "cpu"
    if args.csv and args.sample_interval_seconds is None:
        pass
    elif args.sample_interval_seconds is not None and args.sample_interval_seconds <= 0:
        parser.error("--sample-interval-seconds must be positive")
    if not args.csv and (args.lookback_hours <= 0 or args.step_seconds <= 0):
        parser.error("--lookback-hours and --step-seconds must be positive")
    if args.forecast_intervals <= 0:
        parser.error("--forecast-intervals must be positive")

    try:
        report = build_report(args)
    except (OSError, ValueError, csv.Error) as exc:
        report = {
            "measured_at": datetime.now(timezone.utc).isoformat(),
            "source": "csv" if args.csv else "prometheus",
            "prometheus_url": None if args.csv else args.prom,
            "window_hours": args.lookback_hours if not args.csv else None,
            "metrics": {},
            "failures": [{"error": str(exc)}],
            "status": "failed",
        }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return {
        "completed": 0,
        "failed": 1,
        "insufficient_data": 3,
    }.get(report["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
