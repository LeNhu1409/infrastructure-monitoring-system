# Prometheus data readiness

`tools/prometheus_readiness.py` reads active targets and checks CPU/RAM/disk/network
metric coverage on each Node Exporter. The default lookback is 24 hours, minimum
coverage is 95%, and the range-query step is one hour. It does not modify Prometheus
TSDB data.

```bash
python tools/prometheus_readiness.py --prom http://localhost:9090 \
  --lookback-hours 24 --minimum-samples 2 --minimum-coverage 0.95
```

The result must show every required scrape target `UP` and both the minimum sample
count and timestamp-span coverage for CPU, memory, disk, and network on each node.
Two nearby samples are not sufficient for a 24-hour lookback. Zero-valued samples
are valid observations; a missing series is reported separately from a zero value.
Docker Compose keeps `prometheus-data` as a named volume and therefore preserves
existing TSDB data across normal restarts.
Do not use `docker compose down -v` unless an operator intentionally wants to erase
the data.

The JSON report is written to `--out`. Its top-level `status` is `completed` only
when Prometheus responds, active targets are UP, and every required metric has
enough finite samples and at least the requested timestamp-span coverage on every
active Node Exporter. Each metric includes per-instance sample count, sample
coverage, observed time span, and time-span coverage. Target/query failures produce
`failed`; missing metrics or inadequate historical coverage produce
`insufficient_data`.
Exit codes are `0` for completed, `1` for failed, and `3` for insufficient data.

Status: **offline unit-tested; live data not tested** because no Prometheus
endpoint is reachable. VMs are not assumed to be running.
