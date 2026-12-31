#!/usr/bin/env bash

# Execute one bounded command without changing Docker state.
run_with_timeout() {
  local timeout_seconds="$1"
  local log_file="$2"
  local manifest_file="$3"
  local failure_context="$4"
  shift 4

  if [[ "$timeout_seconds" =~ ^[0-9]+$ ]] && (( timeout_seconds > 0 )) && (( $# > 0 )); then
    :
  else
    return 2
  fi

  mkdir -p "$(dirname "$log_file")"
  "$@" >>"$log_file" 2>&1 &
  CHILD_PID=$!
  local deadline=$(( $(date +%s) + timeout_seconds ))

  while kill -0 "$CHILD_PID" 2>/dev/null; do
    if (( $(date +%s) >= deadline )); then
      kill -TERM "$CHILD_PID" 2>/dev/null || true
      sleep 1
      if kill -0 "$CHILD_PID" 2>/dev/null; then
        kill -KILL "$CHILD_PID" 2>/dev/null || true
      fi
      wait "$CHILD_PID" 2>/dev/null || true
      CHILD_PID=""
      echo "TIMEOUT after ${timeout_seconds}s during ${failure_context}" >>"$log_file"
      if [[ -n "$manifest_file" && -f "$manifest_file" ]]; then
        python "$ROOT/tools/experiment_manifest.py" add-failure \
          --file "$manifest_file" --reason "timeout during $failure_context"
      fi
      return 124
    fi
    sleep 0.2
  done

  set +e
  wait "$CHILD_PID"
  local status=$?
  set -e
  CHILD_PID=""
  return "$status"
}
