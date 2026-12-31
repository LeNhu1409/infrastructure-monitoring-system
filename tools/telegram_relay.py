#!/usr/bin/env python3
"""Deliver Alertmanager webhooks to Telegram and confirm Telegram API responses."""

import json
import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.request


EVENT_LOG = os.getenv("TELEGRAM_EVENT_LOG", "scenarios/results/telegram_events.jsonl")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def append_event(event):
    os.makedirs(os.path.dirname(EVENT_LOG) or ".", exist_ok=True)
    with open(EVENT_LOG, "a", encoding="utf-8") as output:
        output.write(json.dumps(event, sort_keys=True) + "\n")


class TelegramRelayHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        received_at = utc_now()
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            self.send_response(400)
            self.end_headers()
            return

        token_file = os.getenv("TELEGRAM_BOT_TOKEN_FILE")
        chat_id = os.getenv("TELEGRAM_CHAT_ID")
        if not token_file or not chat_id:
            append_event({"event": "telegram_delivery", "alertmanager_received_at": received_at,
                          "delivered": False, "error": "Telegram credentials/configuration missing"})
            self.send_response(503)
            self.end_headers()
            return

        try:
            with open(token_file, "r", encoding="utf-8") as source:
                token = source.read().strip()
        except OSError as exc:
            append_event({"event": "telegram_delivery", "alertmanager_received_at": received_at,
                          "delivered": False, "error": str(exc)})
            self.send_response(503)
            self.end_headers()
            return

        lines = []
        for alert in payload.get("alerts", []):
            labels = alert.get("labels", {})
            annotations = alert.get("annotations", {})
            lines.append(f"[{alert.get('status', 'unknown')}] {labels.get('alertname', 'Alert')} "
                         f"{labels.get('severity', '')}: {annotations.get('summary', '')}")
        message = "\n".join(lines) or "Alertmanager notification"

        telegram_status = None
        telegram_body = ""
        delivered = False
        try:
            request = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data=json.dumps({"chat_id": chat_id, "text": message}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                telegram_status = response.status
                telegram_body = response.read().decode("utf-8", "replace")
                result = json.loads(telegram_body)
                delivered = telegram_status == 200 and result.get("ok") is True
        except Exception as exc:
            telegram_body = str(exc)

        response_at = datetime.now(timezone.utc)
        received_at_dt = datetime.fromisoformat(received_at)
        append_event({
            "event": "telegram_delivery",
            "alertmanager_received_at": received_at,
            "telegram_response_at": response_at.isoformat(),
            "notification_latency_ms": round((response_at - received_at_dt).total_seconds() * 1000),
            "telegram_http_status": telegram_status,
            "telegram_response": telegram_body,
            "delivered": delivered,
        })
        self.send_response(200 if delivered else 502)
        self.end_headers()

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(os.getenv("TELEGRAM_RELAY_PORT", "8085"))),
               TelegramRelayHandler).serve_forever()
