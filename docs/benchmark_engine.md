# Local benchmark engine

`tools/benchmark_engine.py` measures HTTP throughput and latency. It supports
`step`, `stress`, and `spike` profiles and writes JSON and CSV records with a run
ID, configuration, throughput, average/P50/P95/P99 latency, error rate,
resource usage when `psutil` is available, and elapsed recovery time.

```bash
python tools/benchmark_engine.py --url http://127.0.0.1:8081/ --profile step --duration 30 --max-concurrency 20
```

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
