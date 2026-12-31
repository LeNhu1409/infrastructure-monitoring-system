#!/usr/bin/env python3
"""Capacity trends, linear forecast, held-out MAE/RMSE, and threshold estimates."""

import argparse
import csv
import json
import math
import statistics
from pathlib import Path


def linear_regression(values):
    n = len(values)
    if n < 2:
        raise ValueError("insufficient data")
    xs = list(range(n))
    xmean = statistics.fmean(xs)
    ymean = statistics.fmean(values)
    denominator = sum((x - xmean) ** 2 for x in xs)
    if denominator == 0:
        raise ValueError("insufficient data")
    slope = sum((x - xmean) * (y - ymean) for x, y in zip(xs, values)) / denominator
    intercept = ymean - slope * xmean
    return intercept, slope


def mae_rmse(actual, predicted):
    if not actual:
        return None, None
    errors = [a - p for a, p in zip(actual, predicted)]
    mae = statistics.fmean(abs(error) for error in errors)
    rmse = math.sqrt(statistics.fmean(error * error for error in errors))
    return mae, rmse


def read_csv(path, metric_column):
    values = []
    timestamps = []
    with open(path, newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            try:
                values.append(float(row[metric_column]))
                timestamps.append(row.get("timestamp", row.get("time", "")))
            except (KeyError, TypeError, ValueError):
                continue
    return timestamps, values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv")
    parser.add_argument("--metric-column", default="value")
    parser.add_argument("--threshold", type=float, required=True)
    parser.add_argument("--capacity", type=float, required=True)
    parser.add_argument("--forecast-intervals", type=int, default=24)
    parser.add_argument("--sample-interval-minutes", type=float, default=60)
    parser.add_argument("--out", default="results/capacity_forecast.json")
    args = parser.parse_args()

    if not args.csv:
        raise SystemExit("--csv is required until live Prometheus range data is supplied")

    timestamps, values = read_csv(args.csv, args.metric_column)
    result = {
        "status": "insufficient data" if len(values) < 10 else "tested",
        "sample_count": len(values),
        "metric_column": args.metric_column,
        "threshold": args.threshold,
        "capacity": args.capacity,
    }

    if len(values) < 10:
        result["forecast"] = None
        result["held_out_mae"] = None
        result["held_out_rmse"] = None
        result["time_to_threshold"] = None
        result["saturation_points"] = []
        result["headroom"] = args.capacity - statistics.fmean(values) if values else None
        result["trend"] = "insufficient data"
    else:
        split = max(8, int(len(values) * 0.8))
        train = values[:split]
        held_out = values[split:]
        intercept, slope = linear_regression(train)
        held_predictions = [intercept + slope * index for index in range(split, len(values))]
        mae, rmse = mae_rmse(held_out, held_predictions)
        forecast = [
            intercept + slope * index
            for index in range(len(values), len(values) + args.forecast_intervals)
        ]
        threshold_index = next(
            (index for index, value in enumerate(forecast) if value >= args.threshold),
            None,
        )
        minutes_to_threshold = (
            threshold_index * args.sample_interval_minutes
            if threshold_index is not None else None
        )
        result.update({
            "linear_slope_per_sample": slope,
            "trend": "increasing" if slope > 0 else "decreasing" if slope < 0 else "flat",
            "forecast": forecast,
            "held_out_mae": mae,
            "held_out_rmse": rmse,
            "time_to_threshold_minutes": minutes_to_threshold,
            "headroom": args.capacity - values[-1],
            "saturation_points": [
                {"index": index, "timestamp": timestamps[index], "value": value}
                for index, value in enumerate(values)
                if value >= args.threshold
            ],
        })

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
