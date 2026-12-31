#!/usr/bin/env python3
"""Safe local HTTP benchmark with step, stress, and spike profiles.

Only loopback URLs are accepted. No AWS EC2 targets are allowed.
"""

import argparse
import csv
import json
import math
import statistics
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


def percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    index = (len(values) - 1) * fraction
    low = int(index)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (index - low)


def local_only(url):
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1")


def resource_snapshot():
    snapshot = {"cpu_percent": None, "memory_percent": None}
    try:
        import psutil
        snapshot["cpu_percent"] = psutil.cpu_percent(interval=None)
        snapshot["memory_percent"] = psutil.virtual_memory().percent
    except ImportError:
        pass
    return snapshot


def run_profile(url, concurrency, duration, stop_event, timeout):
    latencies = []
    errors = 0
    completed = 0
    start = time.monotonic()

    def worker():
        nonlocal completed, errors
        while not stop_event.is_set() and time.monotonic() - start < duration:
            request_start = time.monotonic()
            try:
                with urllib.request.urlopen(url, timeout=timeout) as response:
                    response.read(1024)
                    if response.status >= 400:
                        errors += 1
            except Exception:
                errors += 1
            finally:
                latencies.append((time.monotonic() - request_start) * 1000)
                completed += 1

    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        snapshot = resource_snapshot()
        if snapshot["cpu_percent"] is not None and snapshot["cpu_percent"] >= 95:
            stop_event.set()
        if snapshot["memory_percent"] is not None and snapshot["memory_percent"] >= 95:
            stop_event.set()
        time.sleep(0.5)
    for thread in threads:
        thread.join()

    elapsed = max(time.monotonic() - start, 0.001)
    snapshot = resource_snapshot()
    return {
        "completed": completed,
        "throughput_rps": completed / elapsed,
        "avg_latency_ms": statistics.fmean(latencies) if latencies else None,
        "p50_latency_ms": percentile(latencies, 0.50),
        "p95_latency_ms": percentile(latencies, 0.95),
        "p99_latency_ms": percentile(latencies, 0.99),
        "error_count": errors,
        "error_rate": errors / completed if completed else 1.0,
        "resource_usage": snapshot,
        "elapsed_seconds": elapsed,
    }


def stop_record(message):
    return {"status": "stopped", "reason": message}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8081/")
    parser.add_argument("--profile", choices=["step", "stress", "spike"], default="step")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--timeout", type=int, default=5)
    parser.add_argument("--max-concurrency", type=int, default=50)
    parser.add_argument("--outdir", default="results/benchmarks")
    args = parser.parse_args()

    if not local_only(args.url):
        raise SystemExit("Refusing non-loopback benchmark target")
    if args.duration <= 0 or args.duration > 120:
        raise SystemExit("--duration must be 1-120 seconds")
    if args.max_concurrency <= 0 or args.max_concurrency > 50:
        raise SystemExit("--max-concurrency must be 1-50")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stop_event = threading.Event()
    config = {
        "run_id": run_id,
        "profile": args.profile,
        "url": args.url,
        "duration_seconds": args.duration,
        "timeout_seconds": args.timeout,
        "max_concurrency": args.max_concurrency,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }

    if args.profile == "step":
        concurrency_values = [1, 5, 10, min(25, args.max_concurrency)]
    elif args.profile == "stress":
        concurrency_values = [args.max_concurrency]
    else:
        concurrency_values = [1, args.max_concurrency, 1]

    runs = []
    recovery_before = time.monotonic()
    for concurrency in concurrency_values:
        stop_event.clear()
        result = run_profile(
            args.url, concurrency, args.duration, stop_event, args.timeout
        )
        result["concurrency"] = concurrency
        runs.append(result)
        if stop_event.is_set():
            break
    recovery_seconds = time.monotonic() - recovery_before

    report = {
        **config,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "runs": runs,
        "recovery_time_seconds": recovery_seconds,
        "status": "tested" if runs else "not_done",
        "auto_stop": "Enabled: CPU/memory >=95%, concurrency <=50, timeout <=120s",
    }

    json_path = outdir / f"{run_id}-{args.profile}.json"
    csv_path = outdir / f"{run_id}-{args.profile}.csv"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=[
            "run_id", "profile", "concurrency", "completed", "throughput_rps",
            "avg_latency_ms", "p50_latency_ms", "p95_latency_ms", "p99_latency_ms",
            "error_rate", "elapsed_seconds",
        ])
        writer.writeheader()
        for run in runs:
            writer.writerow({
                "run_id": run_id,
                "profile": args.profile,
                **run,
            })

    print(json.dumps({"json": str(json_path), "csv": str(csv_path), "report": report}, indent=2))


if __name__ == "__main__":
    main()
