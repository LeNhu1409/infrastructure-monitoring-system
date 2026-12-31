import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from http.server import HTTPServer
import urllib.error


ROOT = Path(__file__).resolve().parents[1]
from tools import telegram_relay


class TelegramDeliveryTests(unittest.TestCase):
    def test_compose_profile_guards_missing_chat_id_and_token(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        relay_service = compose.split("  telegram-relay:", 1)[1].split(
            "\n  demo-web:", 1
        )[0]
        self.assertIn('profiles: ["telegram"]', relay_service)
        self.assertIn("TELEGRAM_CHAT_ID: ${TELEGRAM_CHAT_ID:-}", relay_service)
        self.assertIn('if [ -z "$$TELEGRAM_CHAT_ID" ]', relay_service)
        self.assertIn('if [ -z "$$TELEGRAM_RELAY_SHARED_SECRET" ]', relay_service)
        self.assertIn('if [ ! -s "$$TELEGRAM_BOT_TOKEN_FILE" ]', relay_service)
        self.assertIn('expose:\n      - "8085"', relay_service)
        self.assertNotIn("ports:", relay_service)
        self.assertLess(
            relay_service.index('if [ -z "$$TELEGRAM_CHAT_ID" ]'),
            relay_service.index("exec python /app/tools/telegram_relay.py"),
        )
        self.assertLess(
            relay_service.index('if [ -z "$$TELEGRAM_RELAY_SHARED_SECRET" ]'),
            relay_service.index("exec python /app/tools/telegram_relay.py"),
        )

    @unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI unavailable")
    def test_compose_config_without_telegram_credentials(self):
        env = os.environ.copy()
        env.pop("TELEGRAM_CHAT_ID", None)
        env.pop("TELEGRAM_BOT_TOKEN", None)
        env.pop("COMPOSE_PROFILES", None)
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / "compose.env"
            env_file.write_text("GRAFANA_ADMIN_PASSWORD=temporary-test-only\n", encoding="utf-8")
            result = subprocess.run(
                [
                    shutil.which("docker"),
                    "compose",
                    "--env-file",
                    str(env_file),
                    "config",
                    "--quiet",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(
        shutil.which("docker") and shutil.which("sh"),
        "Docker Compose or POSIX shell unavailable",
    )
    def test_telegram_profile_command_rejects_missing_credentials(self):
        env = os.environ.copy()
        env.pop("TELEGRAM_CHAT_ID", None)
        env.pop("TELEGRAM_BOT_TOKEN", None)
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / "compose.env"
            env_file.write_text("GRAFANA_ADMIN_PASSWORD=temporary-test-only\n", encoding="utf-8")
            result = subprocess.run(
                [
                    shutil.which("docker"),
                    "compose",
                    "--profile",
                    "telegram",
                    "--env-file",
                    str(env_file),
                    "config",
                    "--format",
                    "json",
                ],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            command = json.loads(result.stdout)["services"]["telegram-relay"]["command"]
            shell_script = command[2] if isinstance(command, list) else command
            shell_script = shell_script.replace("$$", "$")
            token_file = str(Path(directory) / "missing-token")
            shell_env = env.copy()
            shell_env["TELEGRAM_CHAT_ID"] = ""
            shell_env["TELEGRAM_BOT_TOKEN_FILE"] = token_file
            missing_chat_id = subprocess.run(
                [shutil.which("sh"), "-ec", shell_script],
                env=shell_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(missing_chat_id.returncode, 2)
            self.assertIn("TELEGRAM_CHAT_ID is required", missing_chat_id.stderr)

            shell_env["TELEGRAM_CHAT_ID"] = "test-chat-id"
            missing_token = subprocess.run(
                [shutil.which("sh"), "-ec", shell_script],
                env=shell_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(missing_token.returncode, 2)
            self.assertIn("token file is missing or empty", missing_token.stderr)

    def test_secret_not_in_git_files(self):
        relay = (ROOT / "tools" / "telegram_relay.py").read_text(encoding="utf-8")
        example = (ROOT / "config" / "alertmanager.telegram.example.yml").read_text(encoding="utf-8")
        self.assertIn("TELEGRAM_BOT_TOKEN_FILE", relay)
        self.assertIn("bot_token_file:", example)
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8-sig", errors="replace")
        self.assertIn("secrets/", gitignore)

    def test_relay_config_uses_bearer_secret_file_and_internal_service_url(self):
        config = (ROOT / "config" / "alertmanager.relay.example.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("url: http://telegram-relay:8085/", config)
        self.assertIn("credentials_file: /etc/alertmanager/secrets/telegram_relay_shared_secret", config)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.token_file = Path(self.temporary.name) / "telegram-token"
        self.token_file.write_text("test-only-bot-token", encoding="utf-8")
        self.event_file = Path(self.temporary.name) / "events.jsonl"
        self.env = patch.dict(os.environ, {
            "TELEGRAM_RELAY_SHARED_SECRET": "test-only-shared-secret",
            "TELEGRAM_BOT_TOKEN_FILE": str(self.token_file),
            "TELEGRAM_CHAT_ID": "test-chat",
            "TELEGRAM_EVENT_LOG": str(self.event_file),
        }, clear=False)
        self.env.start()
        self.event_log_patch = patch.object(telegram_relay, "EVENT_LOG", str(self.event_file))
        self.event_log_patch.start()
        self.server = HTTPServer(("127.0.0.1", 0), telegram_relay.TelegramRelayHandler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=3)
        self.event_log_patch.stop()
        self.env.stop()
        self.temporary.cleanup()

    def post(
        self, payload, token="test-only-shared-secret", raw_body=None,
        declared_length=None,
    ):
        import http.client

        body = raw_body if raw_body is not None else json.dumps(payload).encode("utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        content_length = len(body) if declared_length is None else declared_length
        headers = {"Content-Type": "application/json", "Content-Length": str(content_length)}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection.request("POST", "/", body=body, headers=headers)
        response = connection.getresponse()
        response.read()
        status = response.status
        connection.close()
        return status

    def events(self):
        if not self.event_file.exists():
            return []
        return [
            json.loads(line)
            for line in self.event_file.read_text(encoding="utf-8").splitlines()
        ]

    def test_valid_request_requires_api_confirmation_not_recipient_visibility(self):
        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"ok": true}'

        with patch.object(telegram_relay.urllib.request, "urlopen", return_value=Response()) as call:
            self.assertEqual(self.post({"alerts": []}), 200)
        self.assertEqual(call.call_args.kwargs["timeout"], telegram_relay.TELEGRAM_API_TIMEOUT_SECONDS)
        event = self.events()[0]
        self.assertTrue(event["relay_accepted"])
        self.assertTrue(event["telegram_api_confirmed"])
        self.assertEqual(event["recipient_visibility"], "unconfirmed")

    def test_missing_and_wrong_request_token_are_rejected(self):
        self.assertEqual(self.post({"alerts": []}, token=None), 401)
        self.assertEqual(self.post({"alerts": []}, token="incorrect"), 401)
        self.assertEqual(self.events(), [])

    def test_unconfigured_shared_secret_rejects_request(self):
        with patch.dict(os.environ, {"TELEGRAM_RELAY_SHARED_SECRET": ""}):
            self.assertEqual(self.post({"alerts": []}), 503)
        self.assertEqual(self.events(), [])

    def test_invalid_and_oversized_payloads_are_rejected(self):
        self.assertEqual(self.post({"not_alerts": []}), 400)
        self.assertEqual(
            self.post(
                {}, raw_body=b"",
                declared_length=telegram_relay.MAX_REQUEST_BYTES + 1,
            ),
            413,
        )
        self.assertEqual(
            self.post({}, raw_body=b"", declared_length=int("9" * 100)),
            413,
        )
        self.assertEqual(self.events(), [])

    def test_telegram_timeout_is_recorded_without_secret(self):
        with patch.object(
            telegram_relay.urllib.request,
            "urlopen",
            side_effect=TimeoutError("test-only-bot-token"),
        ):
            self.assertEqual(self.post({"alerts": []}), 502)
        event_text = self.event_file.read_text(encoding="utf-8")
        self.assertIn('"telegram_api_result": "timeout"', event_text)
        self.assertIn('"telegram_api_confirmed": false', event_text)
        self.assertNotIn("test-only-bot-token", event_text)
        self.assertNotIn("test-only-shared-secret", event_text)

    def test_wrapped_telegram_timeout_is_recorded_as_timeout(self):
        with patch.object(
            telegram_relay.urllib.request,
            "urlopen",
            side_effect=urllib.error.URLError(
                TimeoutError("test-only-bot-token")
            ),
        ):
            self.assertEqual(self.post({"alerts": []}), 502)
        event = self.events()[0]
        self.assertEqual(event["telegram_api_result"], "timeout")
        self.assertFalse(event["telegram_api_confirmed"])

    def test_http_error_is_recorded_without_sensitive_url(self):
        error = urllib.error.HTTPError(
            "https://api.telegram.org/bottest-only-bot-token/sendMessage",
            500,
            "failure",
            None,
            None,
        )
        with patch.object(telegram_relay.urllib.request, "urlopen", side_effect=error):
            self.assertEqual(self.post({"alerts": []}), 502)
        event_text = self.event_file.read_text(encoding="utf-8")
        self.assertIn('"telegram_api_result": "http_error"', event_text)
        self.assertIn('"telegram_http_status": 500', event_text)
        self.assertNotIn("test-only-bot-token", event_text)

    def test_http_200_with_ok_false_is_not_confirmed(self):
        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"ok": false}'

        with patch.object(telegram_relay.urllib.request, "urlopen", return_value=Response()):
            self.assertEqual(self.post({"alerts": []}), 502)
        event = self.events()[0]
        self.assertFalse(event["telegram_api_confirmed"])
        self.assertEqual(event["telegram_api_result"], "api_rejected")

    def test_missing_telegram_token_configuration_is_not_reported_as_delivered(self):
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN_FILE": ""}):
            self.assertEqual(self.post({"alerts": []}), 503)
        event = self.events()[0]
        self.assertTrue(event["relay_accepted"])
        self.assertFalse(event["telegram_api_confirmed"])
        self.assertEqual(event["recipient_visibility"], "unconfirmed")

    def test_alert_payload_validation_rejects_malformed_alert(self):
        self.assertEqual(self.post({"alerts": ["not-an-alert"]}), 400)
        self.assertEqual(self.events(), [])

    def test_delivery_state_has_no_ambiguous_delivered_flag(self):
        relay = (ROOT / "tools" / "telegram_relay.py").read_text(encoding="utf-8")
        self.assertNotIn('"delivered":', relay)
        self.assertIn('"telegram_api_confirmed": api_confirmed', relay)

    def test_separate_latency_measurement_exists(self):
        script = (ROOT / "tools" / "measure_alert_latency.py").read_text(encoding="utf-8")
        self.assertIn("detection_latency_seconds", script)
        self.assertIn("failure_injected_at", script)


if __name__ == "__main__":
    unittest.main()
