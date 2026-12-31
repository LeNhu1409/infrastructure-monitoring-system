# SLI/SLO, error budget, and health assessment

`tools/slo_report.py` calculates Nginx and API availability from Blackbox probe
samples, configurable SLO targets, and remaining error budget. It reports
`insufficient_data` unless each target has at least 95% of the expected samples
for the requested window (default: 30 days; default scrape interval: 15 seconds).
A measured
availability of 0% remains valid evidence when the sample count is sufficient;
an absent series is not treated as 0%. Query errors return `failed`. Exit codes
are 0 for completed, 3 for insufficient data, and 1 for failed.

The Compose Prometheus service retains 32 days so a 30-day SLO window can be
evaluated. Increasing retention does not backfill old samples: the report remains
`insufficient_data` until the TSDB actually contains enough observations for the
full window. Existing TSDB data is kept in the named volume.

```bash
python tools/slo_report.py --prom http://localhost:9090 --days 30 --nginx-slo 99.9 --api-slo 99.9
```

`tools/health_assessment.py` returns `Healthy`, `Warning`, or `Critical` for
Nginx, API, CPU, and memory checks with PromQL evidence, a reason, and a concrete
action. The top-level execution status is `completed`, `insufficient_data`, or
`failed`; the overall assessment is `Unknown` if any required evidence is
missing or invalid, so missing metrics cannot produce a `Healthy` conclusion.
Query errors return exit code 1 and insufficient evidence returns 3. It does not
calculate an arbitrary numeric score.

```bash
python tools/health_assessment.py --prom http://localhost:9090 --out results/health.json
```

For an integrated assessment, provide all three completed JSON reports. Partial
or absent upstream reports produce `Unknown` / `insufficient_data`; malformed,
failed, or query-error reports produce `Unknown` / `failed`. A completed SLO
report with a Critical service assessment also prevents a Healthy conclusion.

```bash
python tools/health_assessment.py --prom http://localhost:9090 \
  --readiness-report results/prometheus_readiness.json \
  --capacity-report results/capacity_forecast.json \
  --slo-report results/slo.json --out results/health.json
```

Running without these options remains supported and is explicitly labeled
`health_metrics_only`; it is not an integrated assessment.

Status: **offline unit-tested; live data not tested** because Prometheus and
Vagrant targets are not running in this environment.
