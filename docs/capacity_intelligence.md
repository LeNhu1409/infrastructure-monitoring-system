# Capacity planning

`tools/capacity_intelligence.py` queries real Prometheus range data for CPU,
RAM, disk, and network metrics, or accepts timestamped CSV as an alternative.
It does not generate synthetic measurements.

```bash
python tools/capacity_intelligence.py \
  --csv results/cpu.csv --metric-column value \
  --threshold 80 --capacity 100 --forecast-intervals 24 \
  --sample-interval-seconds 60 --out results/capacity_forecast.json
```

CSV requires a `timestamp` or `time` column containing Unix seconds or
timezone-aware ISO-8601 timestamps. Prometheus mode defaults to
`http://localhost:9090`, queries a configurable lookback window and step, and
uses the Node Exporter metrics already configured by this project:

```bash
python tools/capacity_intelligence.py --prom http://localhost:9090 \
  --lookback-hours 168 --step-seconds 60 \
  --out results/capacity_forecast.json
```

Each series reports measured headroom, trend, forecast timestamps, observed
saturation samples, time to threshold from the latest observation, and held-out
MAE/RMSE. Evaluation is chronological: the first 80% of samples train a linear
regression against elapsed seconds, and the final 20% are held out for error
measurement. At least 10 valid samples are required (at least 8 train and 2
test). Missing, duplicate, out-of-order, irregular, invalid, or non-finite
samples are reported and prevent an unsupported forecast. A threshold without
a positive fitted trend has no finite predicted crossing time.
The top-level JSON status is `completed` only when all requested series have a
forecast, `insufficient_data` when any series lacks the required history, and
`failed` for invalid input or query errors. Insufficient or invalid series keep
`forecast: null`; no synthetic forecast is substituted. Exit codes are 0, 3,
and 1 respectively.

The experiment runner uses `CAPACITY_CSV` when configured; otherwise it queries
Prometheus directly and writes a run-specific forecast report for integrated
Health Assessment. It does not generate workload to fill missing history.

Status: **implemented and unit-tested; live Prometheus/history not tested**.
No live measurements are claimed.
