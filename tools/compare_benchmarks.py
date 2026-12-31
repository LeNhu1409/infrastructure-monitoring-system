#!/usr/bin/env python3
"""Compare measured benchmark runs using explicit numeric deltas."""

import argparse
import glob
import json
import math
import statistics
from pathlib import Path


PHASE_METRICS = (
    "avg_latency_ms",
    "p50_latency_ms",
    "p95_latency_ms",
    "p99_latency_ms",
)


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _mean(values, weights=None):
    available = [
        (value, weights[index] if weights is not None else 1)
        for index, value in enumerate(values)
        if value is not None
        and (weights is None or weights[index] > 0)
    ]
    if not available:
        return None
    if weights is None:
        return statistics.fmean(value for value, _weight in available)
    return sum(value * weight for value, weight in available) / sum(
        weight for _value, weight in available
    )


def _resource_metric(usage, resource, field):
    block = usage.get(resource) if isinstance(usage, dict) else None
    return _number(block.get(field)) if isinstance(block, dict) else None


def extract_metrics(record):
    phases = record.get("phases", record.get("runs", []))
    if not isinstance(phases, list):
        phases = []
    completed = [
        _number(phase.get("completed")) if isinstance(phase, dict) else None
        for phase in phases
    ]
    durations = [
        _number(phase.get("duration_seconds")) if isinstance(phase, dict) else None
        for phase in phases
    ]
    errors = [
        _number(phase.get("error_count")) if isinstance(phase, dict) else None
        for phase in phases
    ]

    metrics = {}
    top_level_throughput = _number(record.get("throughput_rps"))
    total_completed = sum(value for value in completed if value is not None)
    total_duration = sum(value for value in durations if value is not None and value > 0)
    metrics["throughput_rps"] = (
        top_level_throughput if top_level_throughput is not None
        else total_completed / total_duration if total_duration > 0 and completed
        else None
    )
    for metric in PHASE_METRICS:
        direct = _number(record.get(metric))
        if direct is not None:
            metrics[metric] = direct
            continue
        phase_values = [
            _number(phase.get(metric)) if isinstance(phase, dict) else None
            for phase in phases
        ]
        # Phase percentiles are summaries, not pooled distributions; weight by
        # completed operations to make the approximation explicit in the report.
        metrics[metric] = _mean(phase_values, completed[:len(phase_values)])

    direct_error_rate = _number(record.get("error_rate"))
    error_count = sum(value for value in errors if value is not None)
    if direct_error_rate is not None:
        metrics["error_rate"] = direct_error_rate
    elif (
        total_completed > 0 and len(errors) == len(phases)
        and all(value is not None for value in errors)
        and all(value is not None for value in completed)
    ):
        metrics["error_rate"] = error_count / total_completed
    else:
        phase_rates = [
            _number(phase.get("error_rate")) if isinstance(phase, dict) else None
            for phase in phases
        ]
        metrics["error_rate"] = _mean(phase_rates, completed[:len(phase_rates)])

    usage = record.get("resource_usage", {})
    metrics["cpu_average_percent"] = _resource_metric(usage, "cpu_percent", "average")
    metrics["cpu_peak_percent"] = _resource_metric(usage, "cpu_percent", "peak")
    metrics["memory_average_percent"] = _resource_metric(usage, "memory_percent", "average")
    metrics["memory_peak_percent"] = _resource_metric(usage, "memory_percent", "peak")

    samples = record.get("resource_samples", [])
    if isinstance(samples, list):
        for field, metric in (
            ("cpu_percent", "cpu_average_percent"),
            ("memory_percent", "memory_average_percent"),
        ):
            if metrics[metric] is None:
                metrics[metric] = _mean([
                    _number(sample.get(field)) if isinstance(sample, dict) else None
                    for sample in samples
                ])
        for field, metric in (
            ("cpu_percent", "cpu_peak_percent"),
            ("memory_percent", "memory_peak_percent"),
        ):
            if metrics[metric] is None:
                values = [
                    _number(sample.get(field)) if isinstance(sample, dict) else None
                    for sample in samples
                ]
                available = [value for value in values if value is not None]
                metrics[metric] = max(available) if available else None
    return metrics


def compare_values(previous, current):
    if previous is None or current is None:
        return {
            "status": "missing metric",
            "previous": previous,
            "current": current,
            "absolute_change": None,
            "percentage_change": None,
        }
    change = current - previous
    return {
        "status": "compared",
        "previous": previous,
        "current": current,
        "absolute_change": change,
        "percentage_change": change / abs(previous) * 100 if previous != 0 else None,
        **({"percentage_change_status": "zero baseline"} if previous == 0 else {}),
    }


def compare_records(records):
    ordered = sorted(
        records,
        key=lambda record: (record.get("started_at") or "", record.get("run_id") or ""),
    )
    run_summaries = []
    for record in ordered:
        run_summaries.append({
            "run_id": record.get("run_id"),
            "workload": record.get("workload"),
            "profile": record.get("profile"),
            "started_at": record.get("started_at", record.get("experiment_started_at")),
            "finished_at": record.get("finished_at", record.get("experiment_ended_at")),
            "metrics": extract_metrics(record),
            "recovery_time_seconds": _number(record.get("recovery_time_seconds")),
        })

    comparisons = []
    for previous, current in zip(run_summaries, run_summaries[1:]):
        metric_deltas = {}
        for name in sorted(set(previous["metrics"]) | set(current["metrics"])):
            metric_deltas[name] = compare_values(
                previous["metrics"].get(name), current["metrics"].get(name)
            )
        metric_deltas["recovery_time_seconds"] = compare_values(
            previous["recovery_time_seconds"], current["recovery_time_seconds"]
        )
        comparisons.append({
            "baseline_run_id": previous["run_id"],
            "current_run_id": current["run_id"],
            "metrics": metric_deltas,
        })

    return {
        "status": "insufficient data" if len(run_summaries) < 2 else "compared",
        "run_count": len(run_summaries),
        "runs": run_summaries,
        "comparisons": comparisons,
        "aggregation_notes": {
            "throughput": "total completed operations divided by total phase duration",
            "error_rate": "total phase errors divided by total completed operations when available",
            "latency_percentiles": "completed-operation-weighted mean of phase summaries; phase samples are not pooled",
            "resource_usage": "run-level average/peak, falling back to resource time-series samples",
            "percentage_change": "absolute change divided by absolute baseline; unavailable for missing or zero baselines",
        },
    }


def load_records(directory):
    records = []
    for path in sorted(glob.glob(str(Path(directory) / "*.json"))):
        try:
            record = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(record, dict) and record.get("run_id"):
            records.append(record)
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", default="results/benchmarks")
    parser.add_argument("--out", default="results/benchmark_comparison.json")
    args = parser.parse_args()

    result = compare_records(load_records(args.directory))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
