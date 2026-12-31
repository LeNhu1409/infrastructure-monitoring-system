#!/usr/bin/env bash

SCENARIO_CLEANUP_FUNCTION=""
SCENARIO_CLEANUP_RAN=0

scenario_cleanup_once() {
  if (( SCENARIO_CLEANUP_RAN )); then
    return 0
  fi
  SCENARIO_CLEANUP_RAN=1
  if [[ -n "$SCENARIO_CLEANUP_FUNCTION" ]]; then
    "$SCENARIO_CLEANUP_FUNCTION"
  fi
}

scenario_exit_trap() {
  local exit_status="$1"
  trap - EXIT
  if ! scenario_cleanup_once; then
    echo "Scenario cleanup could not verify ownership; resources were left for manual inspection." >&2
    if (( exit_status == 0 )); then
      exit_status=1
    fi
  fi
  exit "$exit_status"
}

scenario_signal_trap() {
  local exit_status="$1"
  local signal_name="$2"
  trap - INT TERM
  echo "Scenario interrupted by $signal_name; running ownership-checked cleanup." >&2
  exit "$exit_status"
}

scenario_install_cleanup_traps() {
  SCENARIO_CLEANUP_FUNCTION="$1"
  trap 'scenario_exit_trap "$?"' EXIT
  trap 'scenario_signal_trap 130 INT' INT
  trap 'scenario_signal_trap 143 TERM' TERM
}
