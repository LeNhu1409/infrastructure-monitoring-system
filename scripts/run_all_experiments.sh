#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

source "$ROOT/scripts/experiment_safety.sh"

OVERALL_EXECUTION_TIMEOUT_SECONDS="${OVERALL_EXECUTION_TIMEOUT_SECONDS:-600}"
BENCHMARK_TARGET="http://127.0.0.1:8081/"
MANIFEST="$ROOT/results/experiment_manifest.json"
RUN_LOG="$ROOT/results/experiment_runner.log"
CHILD_PID=""
EXPERIMENT_FINISHED=0

if [[ ! "$OVERALL_EXECUTION_TIMEOUT_SECONDS" =~ ^[0-9]+$ ]] ||
   (( OVERALL_EXECUTION_TIMEOUT_SECONDS < 1 || OVERALL_EXECUTION_TIMEOUT_SECONDS > 3600 )); then
  echo "OVERALL_EXECUTION_TIMEOUT_SECONDS must be between 1 and 3600." >&2
  exit 2
fi

mkdir -p "$ROOT/results"
python "$ROOT/tools/experiment_manifest.py" init \
  --file "$MANIFEST" \
  --overall-timeout "$OVERALL_EXECUTION_TIMEOUT_SECONDS" \
  --benchmark-target "$BENCHMARK_TARGET"

finish_experiment() {
  local status="$1"
  local reason="$2"
  if [[ "$EXPERIMENT_FINISHED" -eq 0 ]]; then
    if [[ -n "$CHILD_PID" ]] && kill -0 "$CHILD_PID" 2>/dev/null; then
      kill -TERM "$CHILD_PID" 2>/dev/null || true
      sleep 1
      if kill -0 "$CHILD_PID" 2>/dev/null; then
        kill -KILL "$CHILD_PID" 2>/dev/null || true
      fi
      wait "$CHILD_PID" 2>/dev/null || true
      CHILD_PID=""
    fi
    python "$ROOT/tools/experiment_manifest.py" add-failure \
      --file "$MANIFEST" --reason "$reason" || true
    python "$ROOT/tools/experiment_manifest.py" finish \
      --file "$MANIFEST" --status "$status" --reason "$reason" || true
    EXPERIMENT_FINISHED=1
  fi
}

handle_signal() {
  local signal_name="$1"
  local exit_code="$2"
  finish_experiment "interrupted" "interrupted by $signal_name"
  echo "Experiment interrupted by $signal_name. No Docker cleanup was performed." >&2
  exit "$exit_code"
}

trap 'handle_signal SIGINT 130' INT
trap 'handle_signal SIGTERM 143' TERM
trap 'handle_signal SIGHUP 129' HUP

echo "Infrastructure Performance and Capacity Intelligence - experiment runner"
echo "UTC start: $(date -u +%FT%TZ)"
echo "Overall execution timeout: ${OVERALL_EXECUTION_TIMEOUT_SECONDS}s"
echo "This runner uses only loopback for HTTP benchmarks."

OVERALL_DEADLINE=$(( $(date +%s) + OVERALL_EXECUTION_TIMEOUT_SECONDS ))

BEFORE_SERVICES="$ROOT/results/services_before.txt"
AFTER_SERVICES="$ROOT/results/services_after.txt"
SERVICE_LOG="$ROOT/results/service_detection.log"

# Record Compose services that are already running before docker compose up.
if run_with_timeout 30 "$SERVICE_LOG" "$MANIFEST" "pre-execution service detection" \
  bash -c 'docker compose ps --status running --services > "$1"' _ "$BEFORE_SERVICES"; then
  DETECTION_ERROR=""
else
  status=$?
  DETECTION_ERROR="could not detect running services (status $status)"
  : >"$BEFORE_SERVICES"
fi

remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
if (( remaining <= 0 )) || ! run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "docker compose up" \
  docker compose up -d; then
  status=$?
  if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
    finish_experiment "failed" "overall execution timeout"
    exit 124
  fi
  if [[ "$status" -ne 0 ]]; then
    python "$ROOT/tools/experiment_manifest.py" add-failure \
      --file "$MANIFEST" --reason "benchmark comparison failed (status $status)" || true
  fi
  finish_experiment "failed" "docker compose up failed (status $status)"
  exit "$status"
fi

if run_with_timeout 30 "$SERVICE_LOG" "$MANIFEST" "post-execution service detection" \
  bash -c 'docker compose ps --status running --services > "$1"' _ "$AFTER_SERVICES"; then
  DETECTION_ERROR=""
else
  status=$?
  DETECTION_ERROR="could not detect newly started services (status $status)"
  : >"$AFTER_SERVICES"
fi

python "$ROOT/tools/experiment_manifest.py" record-services \
  --file "$MANIFEST" \
  --before-file "$BEFORE_SERVICES" \
  --after-file "$AFTER_SERVICES" \
  ${DETECTION_ERROR:+--detection-error "$DETECTION_ERROR"}

TARGET_REACHABLE=0
for attempt in 1 2 3 4 5; do
  if curl -fsS --max-time 2 "$BENCHMARK_TARGET" >/dev/null 2>&1; then
    TARGET_REACHABLE=1
    break
  fi
  sleep 1
done

if [[ "$TARGET_REACHABLE" -ne 1 ]]; then
  finish_experiment "failed" "benchmark target unreachable: $BENCHMARK_TARGET"
  echo "Benchmark target is unreachable; no workloads were started." >&2
  exit 1
fi

python "$ROOT/tools/experiment_manifest.py" record-profile \
  --file "$MANIFEST" --name step --duration 30 \
  --concurrency "1,5,10,20" --target "$BENCHMARK_TARGET"
python "$ROOT/tools/experiment_manifest.py" record-profile \
  --file "$MANIFEST" --name stress --duration 30 \
  --concurrency "20" --target "$BENCHMARK_TARGET"
python "$ROOT/tools/experiment_manifest.py" record-profile \
  --file "$MANIFEST" --name spike --duration 30 \
  --concurrency "1,20,1" --target "$BENCHMARK_TARGET"

remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
if (( remaining <= 0 )) || ! run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "Prometheus readiness" \
  python "$ROOT/tools/prometheus_readiness.py" --prom http://localhost:9090 --lookback-hours 24 \
  --out "$ROOT/results/prometheus_readiness.json"; then
  status=$?
  if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
    finish_experiment "failed" "overall execution timeout"
  else
    finish_experiment "failed" "Prometheus readiness check failed (status $status)"
  fi
  exit "$status"
fi

for profile in step stress spike; do
  remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
  if (( remaining <= 0 )) || ! run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "$profile benchmark" \
    python "$ROOT/tools/benchmark_engine.py" \
      --url "$BENCHMARK_TARGET" --profile "$profile" --duration 30 --max-concurrency 20 \
      --outdir "$ROOT/results/benchmarks"; then
    status=$?
    if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
      finish_experiment "failed" "overall execution timeout"
    else
      finish_experiment "failed" "$profile benchmark failed (status $status)"
    fi
    exit "$status"
  fi
done

remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
status=0
if (( remaining > 0)); then
  set +e
  run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "benchmark comparison" \
  python "$ROOT/tools/compare_benchmarks.py" \
  --directory "$ROOT/results/benchmarks" --out "$ROOT/results/benchmark_comparison.json"
  status=$?
  set -e
fi
if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
  finish_experiment "failed" "overall execution timeout"
  exit 124
fi
if [[ "$status" -ne 0 ]]; then
  python "$ROOT/tools/experiment_manifest.py" add-failure \
    --file "$MANIFEST" --reason "capacity forecasting failed (status $status)" || true
fi

if [[ -n "${CAPACITY_CSV:-}" ]]; then
  remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
  status=0
  if (( remaining > 0)); then
    set +e
    run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "capacity forecasting" \
    python "$ROOT/tools/capacity_intelligence.py" --csv "$CAPACITY_CSV" --metric-column value \
      --threshold "${CAPACITY_THRESHOLD:-80}" --capacity "${CAPACITY_VALUE:-100}" \
      --forecast-intervals 24 --out "$ROOT/results/capacity_forecast.json"
    status=$?
    set -e
  fi
  if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
    finish_experiment "failed" "overall execution timeout"
    exit 124
  fi
  if [[ "$status" -ne 0 ]]; then
    python "$ROOT/tools/experiment_manifest.py" add-failure \
      --file "$MANIFEST" --reason "SLO report failed (status $status)" || true
  fi
else
  echo "Capacity forecast skipped: set CAPACITY_CSV to a real exported CSV."
fi

remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
status=0
if (( remaining > 0)); then
  set +e
  run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "SLO report" \
  python "$ROOT/tools/slo_report.py" --prom http://localhost:9090 --days 30 \
  --out "$ROOT/results/slo.json"
  status=$?
  set -e
fi
if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
  finish_experiment "failed" "overall execution timeout"
  exit 124
fi
if [[ "$status" -ne 0 ]]; then
  python "$ROOT/tools/experiment_manifest.py" add-failure \
    --file "$MANIFEST" --reason "health assessment failed (status $status)" || true
fi

remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
status=0
if (( remaining > 0)); then
  set +e
  run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "health assessment" \
  python "$ROOT/tools/health_assessment.py" --prom http://localhost:9090 \
  --out "$ROOT/results/health.json"
  status=$?
  set -e
fi
if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
  finish_experiment "failed" "overall execution timeout"
  exit 124
fi
if [[ "$status" -ne 0 ]]; then
  python "$ROOT/tools/experiment_manifest.py" add-failure \
    --file "$MANIFEST" --reason "EC2 CloudWatch read failed (status $status)" || true
fi

if [[ -n "${AWS_REGION:-}" && -n "${EC2_INSTANCE_ID:-}" ]]; then
  remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
  status=0
  if (( remaining > 0)); then
    set +e
    run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "EC2 CloudWatch read" \
    python "$ROOT/tools/cloudwatch_ec2.py" --region "$AWS_REGION" --instance-id "$EC2_INSTANCE_ID" \
      --hours 24 --period 300 --out "$ROOT/results/cloudwatch_ec2.json"
    status=$?
    set -e
  fi
  if (( remaining <= 0 )) || [[ "$status" -eq 124 ]]; then
    finish_experiment "failed" "overall execution timeout"
    exit 124
  fi
else
  echo "CloudWatch skipped: AWS_REGION and EC2_INSTANCE_ID are not set."
fi

python "$ROOT/tools/experiment_manifest.py" finish \
  --file "$MANIFEST" --status "completed" --reason "all approved experiment commands completed or were explicitly skipped"
EXPERIMENT_FINISHED=1
echo "UTC end: $(date -u +%FT%TZ)"
echo "Results: $ROOT/results/"
echo "To stop a benchmark manually, press Ctrl+C or send SIGTERM to this runner."
echo "No services are stopped automatically. Stop only newly started services with:"
echo "docker compose stop <newly_started_service_names>"
