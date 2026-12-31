#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

source "$ROOT/scripts/experiment_safety.sh"

OVERALL_EXECUTION_TIMEOUT_SECONDS="${OVERALL_EXECUTION_TIMEOUT_SECONDS:-600}"
BENCHMARK_TARGET="http://127.0.0.1:8081/"
DOCKER_CLI="${DOCKER_CLI:-docker}"
RESULTS_DIR="${EXPERIMENT_RESULTS_DIR:-$ROOT/results}"
CHILD_PID=""
SERVICE_TRACKING_READY=0
EXPERIMENT_FINISHED=0
FINAL_STATUS=""
OPTIONAL_FAILURES=()
SKIPPED_MODULES=()
OPTIONAL_SAFETY_STOP=0
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-$$"
MANIFEST="$RESULTS_DIR/${RUN_ID}-experiment_manifest.json"
RUN_LOG="$RESULTS_DIR/${RUN_ID}-experiment_runner.log"
READINESS_REPORT="$RESULTS_DIR/${RUN_ID}-prometheus_readiness.json"
CAPACITY_REPORT="$RESULTS_DIR/${RUN_ID}-capacity_forecast.json"
SLO_REPORT="$RESULTS_DIR/${RUN_ID}-slo.json"
HEALTH_REPORT="$RESULTS_DIR/${RUN_ID}-health.json"
BEFORE_SNAPSHOT="$RESULTS_DIR/${RUN_ID}-services-before.json"
AFTER_SNAPSHOT="$RESULTS_DIR/${RUN_ID}-services-after.json"
BEFORE_SERVICES="$RESULTS_DIR/${RUN_ID}-services-before.txt"
AFTER_SERVICES="$RESULTS_DIR/${RUN_ID}-services-after.txt"
COMPARISON_REPORT="$RESULTS_DIR/${RUN_ID}-benchmark_comparison.json"
CLOUDWATCH_REPORT="$RESULTS_DIR/${RUN_ID}-cloudwatch_ec2.json"

if [[ ! "$OVERALL_EXECUTION_TIMEOUT_SECONDS" =~ ^[0-9]+$ ]] ||
   (( OVERALL_EXECUTION_TIMEOUT_SECONDS < 1 || OVERALL_EXECUTION_TIMEOUT_SECONDS > 3600 )); then
  echo "OVERALL_EXECUTION_TIMEOUT_SECONDS must be between 1 and 3600." >&2
  exit 2
fi

mkdir -p "$RESULTS_DIR"
python "$ROOT/tools/experiment_manifest.py" init \
  --file "$MANIFEST" \
  --overall-timeout "$OVERALL_EXECUTION_TIMEOUT_SECONDS" \
  --benchmark-target "$BENCHMARK_TARGET"

record_module() {
  local module_name="$1"
  local module_status="$2"
  local required="$3"
  local reason="$4"
  local required_args=()
  if [[ "$required" == "yes" ]]; then
    required_args+=(--required)
  fi
  python "$ROOT/tools/experiment_manifest.py" record-module \
    --file "$MANIFEST" --name "$module_name" --status "$module_status" \
    --reason "$reason" "${required_args[@]}"
}

stop_active_child() {
  if [[ -n "$CHILD_PID" ]] && kill -0 "$CHILD_PID" 2>/dev/null; then
    if command -v taskkill >/dev/null 2>&1; then
      taskkill /PID "$CHILD_PID" /T /F >/dev/null 2>&1 || true
    else
      kill -TERM "$CHILD_PID" 2>/dev/null || true
    fi
    local attempts=0
    while kill -0 "$CHILD_PID" 2>/dev/null && (( attempts < 15 )); do
      sleep 0.2
      attempts=$((attempts + 1))
    done
    if kill -0 "$CHILD_PID" 2>/dev/null; then
      kill -KILL "$CHILD_PID" 2>/dev/null || true
    fi
    wait "$CHILD_PID" 2>/dev/null || true
    CHILD_PID=""
  fi
}

finish_experiment() {
  local status="$1"
  local reason="$2"
  local cleanup_status=0
  if [[ "$EXPERIMENT_FINISHED" -eq 0 ]]; then
    stop_active_child
    if (( SERVICE_TRACKING_READY )); then
      if run_with_timeout 30 "$RUN_LOG" "$MANIFEST" \
        "cleanup runner-created Compose containers" \
        python "$ROOT/tools/compose_service_lifecycle.py" cleanup \
        --before-file "$BEFORE_SNAPSHOT"; then
        SERVICE_TRACKING_READY=0
        record_module "runner-created service cleanup" "completed" "no" "" || true
      else
        cleanup_status=$?
        reason="${reason}; cleanup of runner-created containers failed (status $cleanup_status)"
        record_module "runner-created service cleanup" "failed" "yes" \
          "safe cleanup failed with status $cleanup_status" || true
        if [[ "$status" == "completed" ||
              "$status" == "completed_with_optional_failures" ]]; then
          status="failed"
        fi
      fi
    fi
    if [[ "$status" == "interrupted" ]]; then
      record_module "runner interruption" "failed" "yes" "$reason" || true
    fi
    python "$ROOT/tools/experiment_manifest.py" finish \
      --file "$MANIFEST" --status "$status" --reason "$reason" || true
    EXPERIMENT_FINISHED=1
    FINAL_STATUS="$status"
  fi
}

handle_unexpected_exit() {
  local status="$1"
  if [[ "$EXPERIMENT_FINISHED" -eq 0 ]]; then
    finish_experiment "failed" "runner exited unexpectedly (status $status)"
  fi
}

handle_signal() {
  local signal_name="$1"
  local exit_code="$2"
  trap - INT TERM HUP
  finish_experiment "interrupted" "interrupted by $signal_name"
  echo "Experiment interrupted by $signal_name. Safe cleanup of runner-created container IDs was attempted." >&2
  exit "$exit_code"
}

trap 'handle_unexpected_exit "$?"' EXIT
trap 'handle_signal SIGINT 130' INT
trap 'handle_signal SIGTERM 143' TERM
trap 'handle_signal SIGHUP 129' HUP

echo "Infrastructure Performance and Capacity Intelligence - experiment runner"
echo "UTC start: $(date -u +%FT%TZ)"
echo "Overall execution timeout: ${OVERALL_EXECUTION_TIMEOUT_SECONDS}s"
echo "This runner uses only loopback for HTTP benchmarks."

OVERALL_DEADLINE=$(( $(date +%s) + OVERALL_EXECUTION_TIMEOUT_SECONDS ))

run_module() {
  local requirement="$1"
  local module_name="$2"
  shift 2

  local result_file=""
  if [[ "${1:-}" == "--result-file" ]]; then
    result_file="$2"
    shift 2
  fi

  local remaining=$(( OVERALL_DEADLINE - $(date +%s) ))
  local process_status=0
  local status=0
  local module_status="completed"
  local reported_status=""
  local expected_process_status=""
  local reason=""
  local has_result_file=0
  if [[ -n "$result_file" ]]; then
    has_result_file=1
  fi
  if (( remaining <= 0 )); then
    process_status=124
    reason="overall execution timeout before $module_name"
  elif run_with_timeout "$remaining" "$RUN_LOG" "$MANIFEST" "$module_name" "$@"; then
    process_status=0
  else
    process_status=$?
    if [[ "$process_status" -eq 124 ]]; then
      reason="overall execution timeout during $module_name"
    else
      reason="$module_name failed (status $process_status)"
    fi
  fi

  if [[ -n "$result_file" ]]; then
    if [[ -f "$result_file" ]]; then
      if module_status="$(python "$ROOT/tools/experiment_manifest.py" result-status --file "$result_file")"; then
        reported_status="$module_status"
      else
        module_status="failed"
        reason="$module_name result status could not be validated"
      fi
    else
      module_status="failed"
      reason="$module_name did not produce its result file"
    fi
  elif [[ "$process_status" -ne 0 ]]; then
    case "$process_status" in
      3) module_status="insufficient_data" ;;
      4) module_status="stopped_by_safety" ;;
      *) module_status="failed" ;;
    esac
  fi

  if [[ "$process_status" -eq 124 ]]; then
    module_status="failed"
    reason="overall execution timeout during $module_name"
  elif [[ "$process_status" -eq 3 && "$module_status" == "completed" ]]; then
    module_status="insufficient_data"
  elif [[ "$process_status" -eq 4 && "$module_status" == "completed" ]]; then
    module_status="stopped_by_safety"
  elif [[ "$process_status" -ne 0 && "$module_status" == "completed" ]]; then
    module_status="failed"
  fi
  case "$module_status" in
    completed)
      status=0
      ;;
    insufficient_data)
      status=3
      reason="${reason:-$module_name reported insufficient_data}"
      ;;
    stopped_by_safety)
      status=4
      reason="${reason:-$module_name stopped_by_safety}"
      ;;
    failed)
      status="$process_status"
      if [[ "$status" -eq 0 ]]; then
        status=1
      fi
      reason="${reason:-$module_name reported failed}"
      ;;
    *)
      module_status="failed"
      status=1
      reason="$module_name reported an unsupported status"
      ;;
  esac

  if [[ "$has_result_file" -eq 1 ]]; then
    case "$reported_status" in
      completed)
        expected_process_status=0
        ;;
      insufficient_data)
        expected_process_status=3
        ;;
      stopped_by_safety)
        expected_process_status=4
        ;;
      failed)
        if [[ "$process_status" -eq 0 || "$process_status" -eq 3 ||
              "$process_status" -eq 4 ]]; then
          expected_process_status=-1
        else
          expected_process_status="$process_status"
        fi
        ;;
      *)
        expected_process_status=-1
        ;;
    esac
    if [[ -n "$reported_status" &&
          "$process_status" -ne "$expected_process_status" ]]; then
        module_status="failed"
        status=1
        reason="$module_name result status conflicts with exit code $process_status"
    fi
  fi

  if [[ "$module_status" == "completed" ]]; then
    record_module "$module_name" "completed" "$([[ "$requirement" == "required" ]] && echo yes || echo no)" ""
    return 0
  fi

  if [[ "$module_status" == "stopped_by_safety" ]]; then
    OPTIONAL_SAFETY_STOP=1
  fi
  if [[ "$requirement" == "required" ]]; then
    record_module "$module_name" "$module_status" "yes" "$reason"
    finish_experiment "failed" "$reason"
    exit "$status"
  fi
  record_module "$module_name" "$module_status" "no" "$reason"
  OPTIONAL_FAILURES+=("$module_name")
  echo "Optional module did not complete: $module_name ($module_status, status $status)" >&2
  return 0
}

skip_optional_module() {
  local module_name="$1"
  local reason="$2"
  record_module "$module_name" "skipped" "no" "$reason"
  SKIPPED_MODULES+=("$module_name")
  echo "Optional module skipped: $module_name ($reason)"
}

run_module required "pre-execution service detection" \
  python "$ROOT/tools/compose_service_lifecycle.py" snapshot \
  --output "$BEFORE_SNAPSHOT" --services-output "$BEFORE_SERVICES" \
  --require-running
SERVICE_TRACKING_READY=1

run_module required "docker compose up" \
  "$DOCKER_CLI" compose up -d --no-recreate
run_module required "post-execution service detection" \
  python "$ROOT/tools/compose_service_lifecycle.py" snapshot \
  --output "$AFTER_SNAPSHOT" --services-output "$AFTER_SERVICES"

python "$ROOT/tools/experiment_manifest.py" record-services \
  --file "$MANIFEST" \
  --before-file "$BEFORE_SERVICES" \
  --after-file "$AFTER_SERVICES"

TARGET_REACHABLE=0
for attempt in 1 2 3 4 5; do
  if curl -fsS --max-time 2 "$BENCHMARK_TARGET" >/dev/null 2>&1; then
    TARGET_REACHABLE=1
    break
  fi
  sleep 1
done
if [[ "$TARGET_REACHABLE" -ne 1 ]]; then
  reason="benchmark target unreachable: $BENCHMARK_TARGET"
  record_module "benchmark target verification" "failed" "yes" "$reason"
  finish_experiment "failed" "$reason"
  echo "Benchmark target is unreachable; no workloads were started." >&2
  exit 1
fi
record_module "benchmark target verification" "completed" "yes" ""

python "$ROOT/tools/experiment_manifest.py" record-profile \
  --file "$MANIFEST" --name step --duration 30 \
  --concurrency "1,5,10,20" --target "$BENCHMARK_TARGET"
python "$ROOT/tools/experiment_manifest.py" record-profile \
  --file "$MANIFEST" --name stress --duration 30 \
  --concurrency "20" --target "$BENCHMARK_TARGET"
python "$ROOT/tools/experiment_manifest.py" record-profile \
  --file "$MANIFEST" --name spike --duration 30 \
  --concurrency "1,20,1" --target "$BENCHMARK_TARGET"

run_module required "Prometheus readiness" \
  --result-file "$READINESS_REPORT" \
  python "$ROOT/tools/prometheus_readiness.py" --prom http://localhost:9090 \
  --lookback-hours 24 --minimum-coverage 0.95 --out "$READINESS_REPORT"

for profile in step stress spike; do
  benchmark_status_file="$RESULTS_DIR/benchmarks/${RUN_ID}-${profile}-status.json"
  run_module required "$profile benchmark" \
    --result-file "$benchmark_status_file" \
    python "$ROOT/tools/benchmark_engine.py" \
      --url "$BENCHMARK_TARGET" --profile "$profile" --duration 30 --max-concurrency 20 \
      --outdir "$RESULTS_DIR/benchmarks" --status-out "$benchmark_status_file"
done

run_module required "benchmark comparison" \
  --result-file "$COMPARISON_REPORT" \
  python "$ROOT/tools/compare_benchmarks.py" \
  --directory "$RESULTS_DIR/benchmarks" --out "$COMPARISON_REPORT"

if [[ -n "${CAPACITY_CSV:-}" ]]; then
  run_module required "capacity forecasting" \
    --result-file "$CAPACITY_REPORT" \
    python "$ROOT/tools/capacity_intelligence.py" --csv "$CAPACITY_CSV" --metric-column value \
      --threshold "${CAPACITY_THRESHOLD:-80}" --capacity "${CAPACITY_VALUE:-100}" \
      --forecast-intervals 24 --out "$CAPACITY_REPORT"
else
  run_module required "capacity forecasting" \
    --result-file "$CAPACITY_REPORT" \
    python "$ROOT/tools/capacity_intelligence.py" --prom http://localhost:9090 \
      --lookback-hours "${CAPACITY_LOOKBACK_HOURS:-24}" \
      --step-seconds "${CAPACITY_STEP_SECONDS:-60}" \
      --forecast-intervals 24 --out "$CAPACITY_REPORT"
fi

run_module required "SLO report" \
  --result-file "$SLO_REPORT" \
  python "$ROOT/tools/slo_report.py" --prom http://localhost:9090 --days 30 \
  --out "$SLO_REPORT"

run_module required "health assessment" \
  --result-file "$HEALTH_REPORT" \
  python "$ROOT/tools/health_assessment.py" --prom http://localhost:9090 \
  --readiness-report "$READINESS_REPORT" \
  --capacity-report "$CAPACITY_REPORT" \
  --slo-report "$SLO_REPORT" \
  --out "$HEALTH_REPORT"

if [[ -n "${AWS_REGION:-}" && -n "${EC2_INSTANCE_ID:-}" ]]; then
  run_module optional "EC2 CloudWatch read" \
    --result-file "$CLOUDWATCH_REPORT" \
    python "$ROOT/tools/cloudwatch_ec2.py" --region "$AWS_REGION" --instance-id "$EC2_INSTANCE_ID" \
      --hours 24 --period 300 --out "$CLOUDWATCH_REPORT"
else
  skip_optional_module "EC2 CloudWatch read" "AWS_REGION and EC2_INSTANCE_ID are not both set"
fi

if [[ "$OPTIONAL_SAFETY_STOP" -eq 1 ]]; then
  final_status="stopped_by_safety"
  final_reason="an optional module stopped due to a safety limit: ${OPTIONAL_FAILURES[*]}"
elif (( ${#OPTIONAL_FAILURES[@]} > 0 )); then
  final_status="completed_with_optional_failures"
  final_reason="required modules completed; optional failures: ${OPTIONAL_FAILURES[*]}"
else
  final_status="completed"
  final_reason="all required modules completed"
fi
finish_experiment "$final_status" "$final_reason"
final_status="$FINAL_STATUS"
echo "UTC end: $(date -u +%FT%TZ)"
echo "Results: $RESULTS_DIR/"
echo "To stop a benchmark manually, press Ctrl+C or send SIGTERM to this runner."
echo "Only newly created running container IDs are stopped during cleanup; containers "
echo "present before the run and Docker volumes are left untouched."
if (( ${#SKIPPED_MODULES[@]} > 0 )); then
  echo "Skipped optional modules: ${SKIPPED_MODULES[*]}"
fi
if (( ${#OPTIONAL_FAILURES[@]} > 0 )); then
  echo "Failed optional modules: ${OPTIONAL_FAILURES[*]}" >&2
fi
if [[ "$final_status" == "failed" ]]; then
  exit 1
fi
