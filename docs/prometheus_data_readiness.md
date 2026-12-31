# Prometheus data readiness

`tools/prometheus_readiness.py` reads active targets, CPU/RAM/disk/network metric
presence, and 24-hour sample availability. It does not modify Prometheus TSDB data.

```bash
python tools/prometheus_readiness.py --prom http://localhost:9090 --lookback-hours 24
```

The result must show every required scrape target `UP` and at least two valid
samples for CPU, memory, disk, and network. Docker Compose keeps `prometheus-data`
as a named volume and therefore preserves existing TSDB data across normal restarts.
Do not use `docker compose down -v` unless an operator intentionally wants to erase
the data.

The JSON report is written to `--out`. Its top-level `status` is `completed` only
when Prometheus responds, active targets are UP, and every required metric has
the requested minimum number of finite samples on every active node-exporter
instance. A zero-valued sample counts as present; an absent series is `missing`.
Target/query failures produce `failed`, and missing or too-short metric history
produces `insufficient_data`.
Exit codes are `0` for completed, `1` for failed, and `3` for insufficient data.

Status: **not tested** on this host because Docker Desktop is not running and no
Prometheus endpoint is reachable. VMs are not assumed to be running. The readiness
script is implemented and statically tested.
