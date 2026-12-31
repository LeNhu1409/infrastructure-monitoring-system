# Local benchmark engine

`tools/benchmark_engine.py` measures HTTP throughput and latency and has real CPU
and bounded memory workload modes. Install `requirements-benchmark.txt` first.
CPU and memory modes require `--lab-confirmed`; memory allocation is limited to
256 MiB and checked against available memory. All workloads are time-limited and
automatically stop at 95% system CPU or memory.

```bash
python tools/benchmark_engine.py --url http://127.0.0.1:8081/ --profile step --duration 30 --max-concurrency 20
```

Run local-lab CPU or memory workloads explicitly:

```bash
python tools/benchmark_engine.py --workload cpu --lab-confirmed --profile step --duration 30 --max-concurrency 4
python tools/benchmark_engine.py --workload memory --lab-confirmed --profile spike --duration 20 --memory-mib 64 --max-concurrency 4
```

The JSON record includes timestamps for each profile phase, CPU/memory sample
time series, average and peak readings, a baseline range, and recovery duration.
Recovery begins at the recorded end of the last load phase and is achieved only
after three consecutive samples return to baseline CPU (+/-5 percentage points)
and memory (+/-2 percentage points). A recovery timeout is reported explicitly.

Compare at least two real records:

```bash
python tools/compare_benchmarks.py --directory results/benchmarks --out results/benchmark_comparison.json
```

Safety is enforced:

- loopback targets only
- maximum concurrency 50
- maximum run duration 120 seconds
- request timeout configurable
- automatic stop when observed CPU or memory reaches 95%
- no disk exhaustion or AWS EC2 load testing

Status: **implemented but not tested** in this environment. Docker Desktop is not
running, so no live benchmark target or measured result is available.

When using `scripts/run_all_experiments.sh`, set an overall limit such as:

```bash
OVERALL_EXECUTION_TIMEOUT_SECONDS=600 bash scripts/run_all_experiments.sh
```

Manual stop:

- Press `Ctrl+C` or send `SIGTERM` to the runner process to terminate the active
  command.
- The runner never executes `docker compose down`, volume removal, container
  removal, or service stop.
- To stop any service that started because of the runner, inspect
  `results/experiment_manifest.json` and stop only the listed
  `newly_started_services` with `docker compose stop <service-name>`.
