#!/usr/bin/env bash
set -euo pipefail

# Kịch bản bổ sung: HTTP Service Down (localhost:8000 + Blackbox Exporter :9115)
PORT="${PORT:-8000}"
TARGET_URL="http://localhost:${PORT}"
BLACKBOX_URL="${BLACKBOX_URL:-http://localhost:9115}"
PROM_URL="${PROM_URL:-http://localhost:9090}"
ALERT_NAME="${ALERT_NAME:-HttpEndpointDown}"
TIMEOUT_SEC="${TIMEOUT_SEC:-120}"

SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

is_alert_firing() {
  curl -sf "${PROM_URL}/api/v1/alerts" | python3 -c "
import json, sys
data = json.load(sys.stdin)
alerts = data.get('data', {}).get('alerts', [])
firing = any(
    a.get('labels', {}).get('alertname') == '${ALERT_NAME}'
    and a.get('state') == 'firing'
    for a in alerts
)
sys.exit(0 if firing else 1)
"
}

get_probe_success() {
  curl -sf "${BLACKBOX_URL}/probe?target=${TARGET_URL}&module=http_2xx" \
    | awk '/^probe_success / {print $2}'
}

echo "[1] Kiểm tra Blackbox Exporter và Prometheus..."
curl -sf "${BLACKBOX_URL}/metrics" >/dev/null || { echo "Lỗi: Blackbox Exporter chưa chạy ở ${BLACKBOX_URL}"; exit 1; }
curl -sf "${PROM_URL}/-/healthy" >/dev/null || { echo "Lỗi: Prometheus chưa chạy ở ${PROM_URL}"; exit 1; }

echo "[2] Khởi động HTTP server tại ${TARGET_URL}..."
python3 -m http.server "$PORT" >/tmp/http_test_server.log 2>&1 &
SERVER_PID=$!
sleep 2
echo "    probe_success = $(get_probe_success || echo 'error')"

echo "[3] Tắt HTTP server để tạo lỗi..."
T_INJECT=$(date +%s)
kill "$SERVER_PID" 2>/dev/null || true
wait "$SERVER_PID" 2>/dev/null || true
SERVER_PID=""
echo "    T_inject = $(date -d "@${T_INJECT}" '+%H:%M:%S') | probe_success = $(get_probe_success || echo 'error')"

echo "[4] Chờ alert ${ALERT_NAME} chuyển sang FIRING..."
T_DETECT=""
for ((i=0; i<TIMEOUT_SEC; i+=5)); do
  if is_alert_firing; then
    T_DETECT=$(date +%s)
    break
  fi
  sleep 5
done

if [[ -z "$T_DETECT" ]]; then
  echo "    NOT_DETECTED sau ${TIMEOUT_SEC}s"
  exit 1
fi
echo "    T_detect = $(date -d "@${T_DETECT}" '+%H:%M:%S') | Detection time = $((T_DETECT - T_INJECT))s"

echo "[5] Bật lại HTTP server để khôi phục..."
T_RECOVER=$(date +%s)
python3 -m http.server "$PORT" >/tmp/http_test_server.log 2>&1 &
SERVER_PID=$!
sleep 2
echo "    T_recover_start = $(date -d "@${T_RECOVER}" '+%H:%M:%S') | probe_success = $(get_probe_success || echo 'error')"

echo "[6] Chờ alert ${ALERT_NAME} rời trạng thái FIRING..."
T_RESOLVED=""
for ((i=0; i<TIMEOUT_SEC; i+=5)); do
  if ! is_alert_firing; then
    T_RESOLVED=$(date +%s)
    break
  fi
  sleep 5
done

if [[ -z "$T_RESOLVED" ]]; then
  echo "    Chưa resolve sau ${TIMEOUT_SEC}s"
  exit 1
fi
echo "    T_resolved = $(date -d "@${T_RESOLVED}" '+%H:%M:%S') | Resolve time = $((T_RESOLVED - T_RECOVER))s"
echo "Hoàn tất kịch bản HTTP Service Down."
