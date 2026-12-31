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
The report status is `completed`, `failed`, `interrupted`, or
`stopped_by_safety`. Only `completed` exits with code 0; `stopped_by_safety`
exits with code 4, interruption with 130, and failure with 1. Use
`--status-out <path>` when a caller needs a compact status file; the full JSON
record remains authoritative.

Compare at least two real records:

```bash
python tools/compare_benchmarks.py --directory results/benchmarks --out results/benchmark_comparison.json
```

The comparison orders runs by timestamp and reports absolute and percentage
changes for throughput, latency percentiles, error rate, CPU, memory, and
recovery time. Missing values remain explicitly unpaired; phase latency
percentiles are operation-weighted summary estimates, not pooled request
distributions.

Safety is enforced:

- loopback targets only
- maximum concurrency 50
- maximum run duration 120 seconds
- request timeout configurable
- automatic stop when observed CPU or memory reaches 95%
- no disk exhaustion or AWS EC2 load testing

Status: **implemented and unit-tested; live benchmark not run**. Docker Desktop
is not available in this environment, so no live target or measured result is
claimed.

When using `scripts/run_all_experiments.sh`, set an overall limit such as:

```bash
OVERALL_EXECUTION_TIMEOUT_SECONDS=600 bash scripts/run_all_experiments.sh
```

Manual stop:

- Press `Ctrl+C` or send `SIGTERM` to the runner process to terminate the active
  command. The process supervisor terminates the active command's process tree
  on timeout or interruption.
- The runner snapshots Compose container IDs before startup, refuses to start
  pre-existing stopped containers, and uses `docker compose up -d --no-recreate`.
  Cleanup sends `docker stop` only to running container IDs absent from the
  pre-run snapshot. It never removes containers or volumes and never stops
  pre-existing container IDs.
- Each run writes a separate manifest and runner log:
  `results/<run-id>-experiment_manifest.json` and
  `results/<run-id>-experiment_runner.log`. If cleanup fails, inspect the log
  and verify the full container ID and Compose labels before any manual stop;
  do not stop by service name, which could target a pre-existing container.
  Stopped containers are retained (not removed); a later runner invocation
  refuses any pre-existing stopped Compose container until it is reviewed.
- Required-module failures stop the runner and leave the manifest failed.
  Optional modules without inputs are recorded as skipped; failed optional
  modules are recorded separately and result in
  `completed_with_optional_failures`, not an unqualified success.
