#!/usr/bin/env bash

# Execute one bounded command; the supervisor owns timeout and process-tree cleanup.
run_with_timeout() {
  local timeout_seconds="$1"
  local log_file="$2"
  local manifest_file="$3"
  local failure_context="$4"
  shift 4

  if [[ ! "$timeout_seconds" =~ ^[0-9]+$ ]] ||
     (( timeout_seconds < 1 )) || (( $# == 0 )); then
    return 2
  fi

  mkdir -p "$(dirname "$log_file")"
  local status_file="${log_file}.status.$$.$RANDOM"
  python "$ROOT/tools/process_supervisor.py" \
    --timeout "$timeout_seconds" --log "$log_file" \
    --status-file "$status_file" -- "$@" &
  CHILD_PID=$!

  local status wait_status
  if wait "$CHILD_PID"; then
    wait_status=0
  else
    wait_status=$?
  fi
  if [[ -f "$status_file" ]]; then
    IFS= read -r status <"$status_file"
    if [[ ! "$status" =~ ^[0-9]+$ ]] || (( status > 255 )); then
      status="$wait_status"
    fi
    rm -f -- "$status_file"
  else
    status="$wait_status"
  fi
  CHILD_PID=""

  if [[ "$status" -eq 124 ]]; then
    echo "TIMEOUT during ${failure_context}" >>"$log_file"
  elif [[ "$status" -ge 128 ]]; then
    echo "INTERRUPTED during ${failure_context} (status $status)" >>"$log_file"
  fi
  return "$status"
}
