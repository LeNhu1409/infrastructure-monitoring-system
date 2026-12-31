#!/usr/bin/env python3
"""Bounded local HTTP, CPU, and memory benchmarks with resource telemetry."""

import argparse
import csv
import json
import math
import signal
import statistics
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


CPU_STOP_PERCENT = 95.0
MEMORY_STOP_PERCENT = 95.0
MAX_MEMORY_MIB = 256
MAX_DURATION_SECONDS = 120
MAX_CONCURRENCY = 50
EXIT_CODES = {
    "completed": 0,
    "failed": 1,
    "interrupted": 130,
    "stopped_by_safety": 4,
}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    index = (len(values) - 1) * fraction
    low = int(index)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (index - low)


def local_only(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme in ("http", "https") and host in ("localhost", "127.0.0.1", "::1")


def resource_snapshot():
    try:
        import psutil
    except ImportError as exc:
        raise RuntimeError(
            "Resource sampling requires psutil; install requirements-benchmark.txt"
        ) from exc

    memory = psutil.virtual_memory()
    process = psutil.Process()
    return {
        "cpu_percent": float(psutil.cpu_percent(interval=None)),
        "memory_percent": float(memory.percent),
        "available_memory_bytes": int(memory.available),
        "process_rss_bytes": int(process.memory_info().rss),
    }


class ResourceSampler:
    def __init__(self, interval_seconds, cpu_limit=CPU_STOP_PERCENT,
                 memory_limit=MEMORY_STOP_PERCENT):
        self.interval_seconds = interval_seconds
        self.cpu_limit = cpu_limit
        self.memory_limit = memory_limit
        self.samples = []
        self.auto_stop_event = threading.Event()
        self.auto_stop_reason = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._phase = "initializing"
        self._active_stop_event = None
        self._thread = None

    def set_phase(self, phase, active_stop_event=None):
        with self._lock:
            self._phase = phase
            self._active_stop_event = active_stop_event

    def sample_once(self):
        metrics = resource_snapshot()
        with self._lock:
            phase = self._phase
            active_stop_event = self._active_stop_event
            sample = {"timestamp": utc_now(), "phase": phase, **metrics}
            self.samples.append(sample)

        if active_stop_event is not None:
            reasons = []
            if metrics["cpu_percent"] >= self.cpu_limit:
                reasons.append(f"CPU reached {metrics['cpu_percent']:.1f}%")
            if metrics["memory_percent"] >= self.memory_limit:
                reasons.append(f"memory reached {metrics['memory_percent']:.1f}%")
            if reasons:
                self.auto_stop_reason = "; ".join(reasons)
                self.auto_stop_event.set()
                active_stop_event.set()
        return sample

    def _run(self):
        while not self._stop_event.wait(self.interval_seconds):
            self.sample_once()

    def start(self):
        self.sample_once()
        self._thread = threading.Thread(target=self._run, name="resource-sampler", daemon=True)
        self._thread.start()

    def stop(self):
        self.set_phase("finished")
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=max(2.0, self.interval_seconds * 3))
            if self._thread.is_alive():
                raise RuntimeError("Resource sampler did not stop")
        self.sample_once()


def _phase_worker(workload, url, stop_event, timeout, memory_bytes, result, index):
    try:
        if workload == "http":
            completed = errors = 0
            latencies = []
            while not stop_event.is_set():
                started = time.monotonic()
                try:
                    with urllib.request.urlopen(url, timeout=timeout) as response:
                        response.read(1024)
                        if response.status >= 400:
                            errors += 1
                except (urllib.error.URLError, TimeoutError, OSError):
                    errors += 1
                finally:
                    latencies.append((time.monotonic() - started) * 1000)
                    completed += 1
            result[index] = {
                "completed": completed,
                "error_count": errors,
                "latencies_ms": latencies,
                "operations": completed,
                "allocated_bytes": 0,
            }
        elif workload == "cpu":
            operations = 0
            value = index + 1
            while not stop_event.is_set():
                for _ in range(1000):
                    value = (value * 1103515245 + 12345) & 0x7FFFFFFF
                operations += 1000
            result[index] = {
                "completed": operations,
                "error_count": 0,
                "latencies_ms": [],
                "operations": operations,
                "allocated_bytes": 0,
            }
        elif workload == "memory":
            allocated = bytearray(memory_bytes)
            for offset in range(0, len(allocated), 4096):
                allocated[offset] = 1
            result[index] = {
                "completed": 0,
                "error_count": 0,
                "latencies_ms": [],
                "operations": 0,
                "allocated_bytes": len(allocated),
            }
            stop_event.wait()
            del allocated
        else:
            raise ValueError(f"Unknown workload {workload}")
    except BaseException as exc:
        result[index] = {"error": str(exc)}
        stop_event.set()


def run_phase(workload, url, concurrency, duration_seconds, request_timeout,
              memory_bytes, sampler, global_stop_event, phase_name):
    phase_stop_event = threading.Event()
    sampler.set_phase(phase_name, phase_stop_event)
    start_time = time.monotonic()
    start_at = utc_now()

    if workload == "memory":
        total_bytes = memory_bytes
        chunk_size = int(math.ceil(total_bytes / concurrency))
        allocated_per_worker = chunk_size
        available = resource_snapshot()["available_memory_bytes"]
        if total_bytes * 2 > available:
            sampler.set_phase(phase_name)
            raise RuntimeError(
                f"Memory workload needs {total_bytes * 2} bytes free headroom; "
                f"only {available} bytes available"
            )
    else:
        allocated_per_worker = 0

    worker_results = {}
    threads = [
        threading.Thread(
            target=_phase_worker,
            args=(workload, url, phase_stop_event, request_timeout,
                  allocated_per_worker, worker_results, worker_index),
            name=f"{workload}-worker-{worker_index}",
        )
        for worker_index in range(concurrency)
    ]
    for worker in threads:
        worker.start()

    try:
        while time.monotonic() - start_time < duration_seconds:
            if global_stop_event.wait(0.05):
                break
            if sampler.auto_stop_event.is_set():
                break
            if any("error" in data for data in worker_results.values()):
                break
        phase_stop_event.set()
    except BaseException:
        phase_stop_event.set()
        for worker in threads:
            worker.join()
        sampler.set_phase(phase_name)
        raise

    for worker in threads:
        worker.join(timeout=request_timeout + 2 if workload == "http" else 2)
    sampler.set_phase(phase_name)
    if any(worker.is_alive() for worker in threads):
        raise RuntimeError(f"Unterminated {workload} worker in {phase_name}")

    end_at = utc_now()
    elapsed = max(time.monotonic() - start_time, 0.001)
    worker_values = list(worker_results.values())
    errors = [value["error"] for value in worker_values if "error" in value]
    latencies = [
        latency
        for value in worker_values
        for latency in value.get("latencies_ms", [])
    ]
    completed = sum(value.get("completed", 0) for value in worker_values)
    allocated = sum(value.get("allocated_bytes", 0) for value in worker_values)
    result = {
        "phase": phase_name,
        "workload": workload,
        "concurrency": concurrency,
        "phase_started_at": start_at,
        "phase_ended_at": end_at,
        "duration_seconds": elapsed,
        "completed": completed,
        "operations_per_second": completed / elapsed,
        "allocated_bytes": allocated,
        "error_count": sum(value.get("error_count", 0) for value in worker_values),
        "error_rate": (
            sum(value.get("error_count", 0) for value in worker_values) / completed
            if completed else (1.0 if errors else 0.0)
        ),
        "avg_latency_ms": statistics.fmean(latencies) if latencies else None,
        "p50_latency_ms": percentile(latencies, 0.50),
        "p95_latency_ms": percentile(latencies, 0.95),
        "p99_latency_ms": percentile(latencies, 0.99),
        "throughput_rps": completed / elapsed if workload == "http" else None,
        "failure_reasons": errors,
        "stopped_by_safety_limit": sampler.auto_stop_event.is_set(),
        "stopped_by_user": global_stop_event.is_set(),
    }
    return result


def _values(samples, field):
    return [
        sample[field]
        for sample in samples
        if isinstance(sample.get(field), (int, float))
        and math.isfinite(sample[field])
    ]


def summarize_resources(samples):
    cpu = _values(samples, "cpu_percent")
    memory = _values(samples, "memory_percent")
    return {
        "sample_count": len(samples),
        "cpu_percent": {
            "average": statistics.fmean(cpu) if cpu else None,
            "peak": max(cpu) if cpu else None,
        },
        "memory_percent": {
            "average": statistics.fmean(memory) if memory else None,
            "peak": max(memory) if memory else None,
        },
        "time_series": samples,
    }


def baseline_range(samples, cpu_tolerance=5.0, memory_tolerance=2.0):
    cpu = _values(samples, "cpu_percent")
    memory = _values(samples, "memory_percent")
    if not cpu or not memory:
        raise RuntimeError("Insufficient resource samples to define a baseline")
    cpu_average = statistics.fmean(cpu)
    memory_average = statistics.fmean(memory)
    return {
        "sample_count": len(samples),
        "cpu_percent": {
            "average": cpu_average,
            "minimum": max(0.0, cpu_average - cpu_tolerance),
            "maximum": min(100.0, cpu_average + cpu_tolerance),
            "tolerance_percentage_points": cpu_tolerance,
        },
        "memory_percent": {
            "average": memory_average,
            "minimum": max(0.0, memory_average - memory_tolerance),
            "maximum": min(100.0, memory_average + memory_tolerance),
            "tolerance_percentage_points": memory_tolerance,
        },
    }


def has_recovered(sample, allowed_range):
    cpu = sample.get("cpu_percent")
    memory = sample.get("memory_percent")
    return (
        isinstance(cpu, (int, float))
        and isinstance(memory, (int, float))
        and allowed_range["cpu_percent"]["minimum"] <= cpu <= allowed_range["cpu_percent"]["maximum"]
        and allowed_range["memory_percent"]["minimum"] <= memory <= allowed_range["memory_percent"]["maximum"]
    )


def status_from_outcome(stop_requested, safety_stop, failure_reasons, recovery):
    if safety_stop:
        return "stopped_by_safety"
    if stop_requested:
        return "interrupted"
    if failure_reasons or not recovery or recovery.get("status") != "recovered":
        return "failed"
    return "completed"


def _wait_for_baseline(sampler, seconds, global_stop_event):
    sampler.set_phase("baseline")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not global_stop_event.is_set():
        global_stop_event.wait(min(0.1, max(0, deadline - time.monotonic())))
    baseline_samples = [sample for sample in sampler.samples if sample["phase"] == "baseline"]
    if len(baseline_samples) < 2:
        raise RuntimeError("Insufficient samples to establish resource baseline")
    return baseline_range(baseline_samples)


def _wait_for_recovery(sampler, baseline, workload_end_at, timeout_seconds,
                       consecutive_required, global_stop_event):
    sampler.set_phase("recovery")
    end_monotonic = time.monotonic() + timeout_seconds
    consecutive = 0
    processed_count = 0
    recovered_at = None
    while time.monotonic() < end_monotonic and not global_stop_event.is_set():
        recovery_samples = [
            sample for sample in sampler.samples
            if sample["phase"] == "recovery"
            and sample["timestamp"] > workload_end_at
        ]
        if len(recovery_samples) > processed_count:
            for sample in recovery_samples[processed_count:]:
                processed_count += 1
                if has_recovered(sample, baseline):
                    consecutive += 1
                    if consecutive >= consecutive_required:
                        recovered_at = sample["timestamp"]
                        break
                else:
                    consecutive = 0
            if recovered_at:
                break
        global_stop_event.wait(min(0.05, max(0, end_monotonic - time.monotonic())))

    if recovered_at:
        end = datetime.fromisoformat(recovered_at)
        start = datetime.fromisoformat(workload_end_at)
        latency_seconds = max(0.0, (end - start).total_seconds())
        status = "recovered"
    else:
        latency_seconds = None
        status = "interrupted" if global_stop_event.is_set() else "recovery_timeout"
    return {
        "workload_end_at": workload_end_at,
        "recovered_at": recovered_at,
        "latency_seconds": latency_seconds,
        "status": status,
        "baseline_range": baseline,
        "consecutive_samples_required": consecutive_required,
        "timeout_seconds": timeout_seconds,
    }


def profile_concurrencies(profile, max_concurrency):
    if profile == "step":
        return [1, 5, 10, min(25, max_concurrency)]
    if profile == "stress":
        return [max_concurrency]
    return [1, max_concurrency, 1]


def run_experiment(workload="http", profile="step", url="http://127.0.0.1:8081/",
                   duration_seconds=30, request_timeout=5, max_concurrency=20,
                   memory_mib=64, baseline_seconds=5, recovery_timeout=120,
                   sample_interval=0.5, recovery_consecutive_samples=3,
                   stop_event=None, lab_confirmed=False):
    if workload == "http" and not local_only(url):
        raise ValueError("HTTP benchmarking only permits loopback targets")
    if workload not in ("http", "cpu", "memory"):
        raise ValueError(f"Unsupported workload: {workload}")
    if workload != "http" and not lab_confirmed:
        raise ValueError("CPU/memory workloads require explicit local lab confirmation")
    if not 1 <= duration_seconds <= MAX_DURATION_SECONDS:
        raise ValueError("duration_seconds must be between 1 and 120")
    if not 1 <= max_concurrency <= MAX_CONCURRENCY:
        raise ValueError("max_concurrency must be between 1 and 50")
    if not 1 <= memory_mib <= MAX_MEMORY_MIB:
        raise ValueError(f"memory_mib must be between 1 and {MAX_MEMORY_MIB}")
    if baseline_seconds <= 0 or recovery_timeout <= 0 or sample_interval <= 0:
        raise ValueError("baseline, recovery, and sampling intervals must be positive")
    if recovery_consecutive_samples < 1:
        raise ValueError("recovery_consecutive_samples must be positive")

    stop_event = stop_event or threading.Event()
    sampler = ResourceSampler(sample_interval)
    sampler.start()
    phases = []
    started_at = utc_now()
    recovery = None
    failure_reasons = []
    try:
        baseline = _wait_for_baseline(sampler, baseline_seconds, stop_event)
        concurrency_values = profile_concurrencies(profile, max_concurrency)
        for phase_index, concurrency in enumerate(concurrency_values, start=1):
            if stop_event.is_set():
                break
            phase_name = f"{profile}_{phase_index}"
            phase = run_phase(
                workload, url, concurrency, duration_seconds, request_timeout,
                memory_mib * 1024 * 1024 if workload == "memory" else 0,
                sampler, stop_event, phase_name,
            )
            phases.append(phase)
            failure_reasons.extend(phase["failure_reasons"])
            if stop_event.is_set() or sampler.auto_stop_event.is_set() or phase["failure_reasons"]:
                break
        workload_end_at = phases[-1]["phase_ended_at"] if phases else utc_now()
        recovery = _wait_for_recovery(
            sampler, baseline, workload_end_at, recovery_timeout,
            recovery_consecutive_samples, stop_event,
        )
        if recovery["status"] == "recovery_timeout":
            failure_reasons.append("system did not recover to baseline before timeout")
    except BaseException as exc:
        failure_reasons.append(str(exc))
        raise
    finally:
        sampler.stop()

    ended_at = utc_now()
    return {
        "run_id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"),
        "workload": workload,
        "profile": profile,
        "url": url if workload == "http" else None,
        "target_scope": "loopback local lab" if workload == "http" else "local lab host; explicit confirmation required",
        "duration_seconds_per_phase": duration_seconds,
        "request_timeout_seconds": request_timeout,
        "max_concurrency": max_concurrency,
        "memory_mib": memory_mib if workload == "memory" else None,
        "baseline_started_at": started_at,
        "experiment_started_at": started_at,
        "workload_end_at": recovery["workload_end_at"] if recovery else None,
        "experiment_ended_at": ended_at,
        "finished_at": ended_at,
        "phases": phases,
        "runs": phases,
        "baseline": baseline,
        "recovery": recovery,
        "recovery_time_seconds": recovery["latency_seconds"] if recovery else None,
        "resource_usage": summarize_resources(sampler.samples),
        "resource_samples": sampler.samples,
        "auto_stop": {
            "cpu_percent_threshold": CPU_STOP_PERCENT,
            "memory_percent_threshold": MEMORY_STOP_PERCENT,
            "triggered": sampler.auto_stop_event.is_set(),
            "reason": sampler.auto_stop_reason,
        },
        "manual_stop_requested": stop_event.is_set(),
        "failure_reasons": failure_reasons,
        "status": status_from_outcome(
            stop_event.is_set(),
            sampler.auto_stop_event.is_set(),
            failure_reasons,
            recovery,
        ),
    }


def write_results(report, outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stem = f"{report['run_id']}-{report['workload']}-{report['profile']}"
    json_path = outdir / f"{stem}.json"
    csv_path = outdir / f"{stem}.csv"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    fieldnames = [
        "run_id", "workload", "profile", "phase", "phase_started_at", "phase_ended_at",
        "duration_seconds", "concurrency", "completed", "operations_per_second",
        "throughput_rps", "avg_latency_ms", "p50_latency_ms", "p95_latency_ms",
        "p99_latency_ms", "error_rate", "allocated_bytes",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for phase in report["phases"]:
            writer.writerow({
                "run_id": report["run_id"],
                "workload": report["workload"],
                "profile": report["profile"],
                **{key: phase.get(key) for key in fieldnames if key in phase},
            })
    return json_path, csv_path


def write_status(report, status_path):
    if not status_path:
        return
    path = Path(status_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "run_id": report["run_id"],
        "status": report["status"],
        "failure_reasons": report.get("failure_reasons", []),
    }, indent=2), encoding="utf-8")


def exit_code_for_status(status):
    return EXIT_CODES.get(status, EXIT_CODES["failed"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workload", choices=["http", "cpu", "memory"], default="http")
    parser.add_argument("--profile", choices=["step", "stress", "spike"], default="step")
    parser.add_argument("--url", default="http://127.0.0.1:8081/")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--timeout", type=int, default=5)
    parser.add_argument("--max-concurrency", type=int, default=20)
    parser.add_argument("--memory-mib", type=int, default=64)
    parser.add_argument("--baseline-seconds", type=float, default=5)
    parser.add_argument("--recovery-timeout", type=float, default=120)
    parser.add_argument("--sample-interval", type=float, default=0.5)
    parser.add_argument("--recovery-consecutive-samples", type=int, default=3)
    parser.add_argument("--lab-confirmed", action="store_true")
    parser.add_argument("--outdir", default="results/benchmarks")
    parser.add_argument("--status-out")
    args = parser.parse_args()

    if args.workload != "http" and not args.lab_confirmed:
        parser.error("CPU/memory workloads require --lab-confirmed and run only on the local lab host")
    if args.timeout <= 0 or args.timeout > 30:
        parser.error("--timeout must be between 1 and 30 seconds")

    stop_event = threading.Event()
    previous_handlers = {}

    def handle_signal(_signum, _frame):
        stop_event.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[signum] = signal.signal(signum, handle_signal)
    try:
        report = run_experiment(
            workload=args.workload,
            profile=args.profile,
            url=args.url,
            duration_seconds=args.duration,
            request_timeout=args.timeout,
            max_concurrency=args.max_concurrency,
            memory_mib=args.memory_mib,
            baseline_seconds=args.baseline_seconds,
            recovery_timeout=args.recovery_timeout,
            sample_interval=args.sample_interval,
            recovery_consecutive_samples=args.recovery_consecutive_samples,
            stop_event=stop_event,
            lab_confirmed=args.lab_confirmed,
        )
    except Exception as exc:
        report = {
            "run_id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"),
            "workload": args.workload,
            "profile": args.profile,
            "url": args.url if args.workload == "http" else None,
            "duration_seconds_per_phase": args.duration,
            "max_concurrency": args.max_concurrency,
            "experiment_started_at": None,
            "experiment_ended_at": utc_now(),
            "phases": [],
            "runs": [],
            "failure_reasons": [str(exc)],
            "status": "interrupted" if stop_event.is_set() else "failed",
        }
    finally:
        for signum, previous_handler in previous_handlers.items():
            signal.signal(signum, previous_handler)
    json_path, csv_path = write_results(report, args.outdir)
    write_status(report, args.status_out)
    print(json.dumps({"json": str(json_path), "csv": str(csv_path), "report": report}, indent=2))
    return exit_code_for_status(report["status"])


if __name__ == "__main__":
    raise SystemExit(main())
