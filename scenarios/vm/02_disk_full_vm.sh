#!/usr/bin/env bash
set -euo pipefail

source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib_vm.sh"
source "$_VM_LIB_DIR/disk_scenario_lifecycle.sh"

VM="vm-db"
DURATION="${1:-420}"
REMOTE_SAFETY_HELPER="/vagrant/provision/disk_scenario_safety.py"
RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-$$-${RANDOM}${RANDOM}"
OWNERSHIP_CONFIRMED=0
DETECTED=0

if ! [[ "$DURATION" =~ ^[0-9]+$ ]] || (( DURATION < 1 )); then
  echo "Duration must be a positive number of seconds." >&2
  exit 2
fi

cleanup_disk_resources() {
  if (( OWNERSHIP_CONFIRMED )); then
    vm_ssh "$VM" "sudo python3 $REMOTE_SAFETY_HELPER cleanup $RUN_ID"
    OWNERSHIP_CONFIRMED=0
  fi
}

scenario_install_cleanup_traps cleanup_disk_resources

require_prometheus
require_vm "$VM"

if ! vm_ssh "$VM" "sudo python3 $REMOTE_SAFETY_HELPER claim $RUN_ID"; then
  echo "Disk scenario refused to claim resources; existing paths were left untouched." >&2
  exit 1
fi
OWNERSHIP_CONFIRMED=1

vm_ssh "$VM" "sudo python3 $REMOTE_SAFETY_HELPER prepare $RUN_ID"

if ! vm_ssh "$VM" "curl -fsS http://localhost:9100/metrics | grep '^hkdn_sim_disk_used_percent '" >/dev/null; then
  log_event "ERROR textfile_metric_not_visible vm=$VM"
  exit 1
fi

START=$SECONDS
log_event "INJECT scenario=disk_full vm=$VM duration=${DURATION}s"

if wait_for_alert DiskSpaceLowSimulated "$DURATION" "$START"; then
  DETECTED=1
fi

REMAIN=$(( DURATION - (SECONDS - START) ))
if (( REMAIN > 0 )); then
  sleep "$REMAIN"
fi

cleanup_disk_resources
log_event "RECOVER scenario=disk_full vm=$VM"

if (( DETECTED )); then
  wait_for_resolved DiskSpaceLowSimulated 300 || true
else
  log_event "RESOLUTION_NOT_APPLICABLE alert=DiskSpaceLowSimulated reason=never_fired"
fi

log_event "DONE scenario=disk_full vm=$VM"
