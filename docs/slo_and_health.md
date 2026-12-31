# SLI/SLO, error budget, and health assessment

`tools/slo_report.py` calculates Nginx and API availability from Blackbox probe
samples, configurable SLO targets, and remaining error budget. It reports
`insufficient data` when no valid probe sample exists.

```bash
python tools/slo_report.py --prom http://localhost:9090 --days 30 --nginx-slo 99.9 --api-slo 99.9
```

`tools/health_assessment.py` returns `Healthy`, `Warning`, or `Critical` for
Nginx, API, CPU, and memory checks with PromQL evidence, a reason, and a concrete
action. It does not calculate an arbitrary numeric score.

```bash
python tools/health_assessment.py --prom http://localhost:9090 --out results/health.json
```

Status: **implemented but not tested** because Prometheus and Vagrant targets are
not running in this environment.
