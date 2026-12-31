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

Status: **not tested** on this host because Docker Desktop is not running and no
Prometheus endpoint is reachable. VMs are not assumed to be running. The readiness
script is implemented and statically tested.
