#!/usr/bin/env python3
"""Authenticate Alertmanager webhooks and relay them to Telegram."""

import hmac
import json
import os
import re
import socket
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer


EVENT_LOG = os.getenv("TELEGRAM_EVENT_LOG", "scenarios/results/telegram_events.jsonl")
MAX_REQUEST_BYTES = 1_048_576
MAX_ALERTS = 100
MAX_MESSAGE_CHARACTERS = 4096
REQUEST_READ_TIMEOUT_SECONDS = 5
TELEGRAM_API_TIMEOUT_SECONDS = 10


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def append_event(event):
    directory = os.path.dirname(EVENT_LOG)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(EVENT_LOG, "a", encoding="utf-8") as output:
        output.write(json.dumps(event, sort_keys=True) + "\n")


def _authorized(headers):
    expected = os.getenv("TELEGRAM_RELAY_SHARED_SECRET", "")
    if not expected or not expected.strip():
        return None
    scheme, separator, supplied = headers.get("Authorization", "").partition(" ")
    if not separator or scheme.lower() != "bearer" or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def _validate_payload(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("alerts"), list):
        return None
    alerts = payload["alerts"]
    if len(alerts) > MAX_ALERTS:
        return None
    message_lines = []
    for alert in alerts:
        if not isinstance(alert, dict):
            return None
        labels = alert.get("labels", {})
        annotations = alert.get("annotations", {})
        if not isinstance(labels, dict) or not isinstance(annotations, dict):
            return None
        status = alert.get("status", "unknown")
        name = labels.get("alertname", "Alert")
        severity = labels.get("severity", "")
        summary = annotations.get("summary", "")
        if not all(isinstance(item, str) for item in (status, name, severity, summary)):
            return None
        message_lines.append(f"[{status}] {name} {severity}: {summary}")

    message = "\n".join(message_lines) or "Alertmanager notification"
    if len(message) > MAX_MESSAGE_CHARACTERS:
        message = message[:MAX_MESSAGE_CHARACTERS - 14] + "\n[truncated]"
    return message


def _send_telegram(token, chat_id, message):
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": message}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=TELEGRAM_API_TIMEOUT_SECONDS
        ) as response:
            status = response.status
            try:
                result = json.loads(response.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return status, False, "invalid_api_response"
            if not isinstance(result, dict):
                return status, False, "invalid_api_response"
            confirmed = status == 200 and result.get("ok") is True
            return status, confirmed, "api_confirmed" if confirmed else "api_rejected"
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, False, "http_error"
    except (TimeoutError, socket.timeout):
        return None, False, "timeout"
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            return None, False, "timeout"
        return None, False, "connection_error"
    except OSError:
        return None, False, "connection_error"


def _record_delivery(handler, event):
    try:
        append_event(event)
    except OSError:
        handler.send_error(500, "Could not record relay event")
        return False
    return True


class TelegramRelayHandler(BaseHTTPRequestHandler):
    def _discard_bounded_request_body(self):
        raw_length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]+", raw_length):
            return
        if len(raw_length) > len(str(MAX_REQUEST_BYTES)):
            return
        length = int(raw_length)
        if length > MAX_REQUEST_BYTES:
            return
        self.connection.settimeout(REQUEST_READ_TIMEOUT_SECONDS)
        try:
            self.rfile.read(length)
        except (TimeoutError, socket.timeout):
            self.close_connection = True

    def do_POST(self):
        received_at = utc_now()
        auth_result = _authorized(self.headers)
        if auth_result is None:
            self._discard_bounded_request_body()
            self.send_error(503, "Relay authentication is not configured")
            return
        if not auth_result:
            self._discard_bounded_request_body()
            self.send_error(401, "Unauthorized")
            return

        content_type = self.headers.get_content_type()
        if content_type != "application/json":
            self.send_error(415, "Content-Type must be application/json")
            return

        raw_length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]+", raw_length):
            self.send_error(411, "A valid Content-Length is required")
            return
        if len(raw_length) > len(str(MAX_REQUEST_BYTES)):
            self.send_error(413, "Request payload is too large")
            return
        length = int(raw_length)
        if length > MAX_REQUEST_BYTES:
            self.send_error(413, "Request payload is too large")
            return

        self.connection.settimeout(REQUEST_READ_TIMEOUT_SECONDS)
        try:
            body = self.rfile.read(length)
        except (TimeoutError, socket.timeout):
            self.send_error(408, "Request body timed out")
            return
        if len(body) != length:
            self.send_error(400, "Incomplete request body")
            return

        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400, "Invalid JSON payload")
            return
        message = _validate_payload(payload)
        if message is None:
            self.send_error(400, "Invalid Alertmanager payload")
            return

        token_file = os.getenv("TELEGRAM_BOT_TOKEN_FILE", "")
        chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
        if not token_file or not chat_id:
            event = {
                "event": "telegram_relay",
                "relay_received_at": received_at,
                "relay_accepted": True,
                "telegram_api_confirmed": False,
                "recipient_visibility": "unconfirmed",
                "error_code": "telegram_configuration_missing",
            }
            if _record_delivery(self, event):
                self.send_error(503, "Telegram delivery is not configured")
            return

        try:
            if os.path.getsize(token_file) > 4096:
                raise ValueError("token file is too large")
            with open(token_file, "r", encoding="utf-8") as source:
                token = source.read().strip()
        except (OSError, UnicodeDecodeError, ValueError):
            event = {
                "event": "telegram_relay",
                "relay_received_at": received_at,
                "relay_accepted": True,
                "telegram_api_confirmed": False,
                "recipient_visibility": "unconfirmed",
                "error_code": "telegram_token_unavailable",
            }
            if _record_delivery(self, event):
                self.send_error(503, "Telegram token is unavailable")
            return
        if not token:
            event = {
                "event": "telegram_relay",
                "relay_received_at": received_at,
                "relay_accepted": True,
                "telegram_api_confirmed": False,
                "recipient_visibility": "unconfirmed",
                "error_code": "telegram_token_unavailable",
            }
            if _record_delivery(self, event):
                self.send_error(503, "Telegram token is unavailable")
            return

        api_status, api_confirmed, api_result = _send_telegram(token, chat_id, message)
        response_at = datetime.now(timezone.utc)
        event = {
            "event": "telegram_relay",
            "relay_received_at": received_at,
            "telegram_api_response_at": response_at.isoformat(),
            "notification_latency_ms": round(
                (response_at - datetime.fromisoformat(received_at)).total_seconds() * 1000
            ),
            "relay_accepted": True,
            "telegram_http_status": api_status,
            "telegram_api_result": api_result,
            "telegram_api_confirmed": api_confirmed,
            "recipient_visibility": "unconfirmed",
        }
        if not _record_delivery(self, event):
            return
        if api_confirmed:
            self.send_response(200)
            self.end_headers()
        else:
            self.send_error(502, "Telegram API did not confirm the message")

    def log_message(self, _format, *_args):
        return


if __name__ == "__main__":
    bind_address = os.getenv("TELEGRAM_RELAY_BIND_ADDRESS", "0.0.0.0")
    port = int(os.getenv("TELEGRAM_RELAY_PORT", "8085"))
    HTTPServer((bind_address, port), TelegramRelayHandler).serve_forever()
