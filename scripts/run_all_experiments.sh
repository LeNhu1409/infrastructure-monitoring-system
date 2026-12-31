#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "Infrastructure Performance and Capacity Intelligence - experiment runner"
echo "UTC start: $(date -u +%FT%TZ)"
echo "This runner uses only loopback for HTTP benchmarks."

docker compose up -d

python tools/prometheus_readiness.py --prom http://localhost:9090 --lookback-hours 24 \
  | tee results/prometheus_readiness.json

python tools/benchmark_engine.py --url http://127.0.0.1:8081/ --profile step --duration 30 --max-concurrency 20
python tools/benchmark_engine.py --url http://127.0.0.1:8081/ --profile stress --duration 30 --max-concurrency 20
python tools/benchmark_engine.py --url http://127.0.0.1:8081/ --profile spike --duration 30 --max-concurrency 20
python tools/compare_benchmarks.py --directory results/benchmarks --out results/benchmark_comparison.json

if [[ -n "${CAPACITY_CSV:-}" ]]; then
  python tools/capacity_intelligence.py --csv "$CAPACITY_CSV" --metric-column value \
    --threshold "${CAPACITY_THRESHOLD:-80}" --capacity "${CAPACITY_VALUE:-100}" \
    --forecast-intervals 24 --out results/capacity_forecast.json
else
  echo "Capacity forecast skipped: set CAPACITY_CSV to a real exported CSV."
fi

python tools/slo_report.py --prom http://localhost:9090 --days 30 --out results/slo.json
python tools/health_assessment.py --prom http://localhost:9090 --out results/health.json

if [[ -n "${AWS_REGION:-}" && -n "${EC2_INSTANCE_ID:-}" ]]; then
  python tools/cloudwatch_ec2.py --region "$AWS_REGION" --instance-id "$EC2_INSTANCE_ID" \
    --hours 24 --period 300 --out results/cloudwatch_ec2.json
else
  echo "CloudWatch skipped: AWS_REGION and EC2_INSTANCE_ID are not set."
fi

echo "Run results in results/ and scenarios/results/."
