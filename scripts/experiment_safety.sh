#!/usr/bin/env bash

normalize_path() {
  local path="$1"
  if [[ "$path" =~ ^[A-Za-z]:[/\\] ]] && command -v cygpath >/dev/null 2>&1; then
    cygpath -u "$path"
  else
    printf '%s\n' "$path"
  fi
}

# Tests and callers may source this helper with a native Windows ROOT value.
ROOT="$(normalize_path "$ROOT")"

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

  log_file="$(normalize_path "$log_file")"
  mkdir -p "$(dirname "$log_file")"
  local status_file="${log_file}.status.$$.$RANDOM"
  local python_bin

  if command -v python3 >/dev/null 2>&1; then
    python_bin="python3"
  elif command -v python >/dev/null 2>&1; then
    python_bin="python"
  else
    echo "ERROR: Python interpreter not found." >&2
    return 127
  fi

  "$python_bin" "$ROOT/tools/process_supervisor.py" \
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
