# Capacity planning

`tools/capacity_intelligence.py` requires a real CSV or Prometheus export and
never presents synthetic values as production measurements.

```bash
python tools/capacity_intelligence.py \
  --csv results/cpu.csv --metric-column value \
  --threshold 80 --capacity 100 --forecast-intervals 24 \
  --sample-interval-minutes 60 --out results/capacity_forecast.json
```

The tool reports trend direction, headroom, threshold time, saturation samples,
and held-out MAE/RMSE. Fewer than 10 valid samples is reported exactly as
**insufficient data** and produces no forecast.

Status: **implemented but not tested** with live history. Existing Docker
Prometheus is not running, and no sufficient local historical dataset was
available to the implementation process.
