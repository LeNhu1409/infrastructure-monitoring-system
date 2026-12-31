import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TelegramDeliveryTests(unittest.TestCase):
    def test_compose_profile_guards_missing_chat_id_and_token(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        relay_service = compose.split("  telegram-relay:", 1)[1].split(
            "\n  demo-web:", 1
        )[0]
        self.assertIn('profiles: ["telegram"]', relay_service)
        self.assertIn("TELEGRAM_CHAT_ID: ${TELEGRAM_CHAT_ID:-}", relay_service)
        self.assertIn('if [ -z "$$TELEGRAM_CHAT_ID" ]', relay_service)
        self.assertIn('if [ ! -s "$$TELEGRAM_BOT_TOKEN_FILE" ]', relay_service)
        self.assertLess(
            relay_service.index('if [ -z "$$TELEGRAM_CHAT_ID" ]'),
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

    def test_delivery_requires_telegram_ok(self):
        relay = (ROOT / "tools" / "telegram_relay.py").read_text(encoding="utf-8")
        self.assertIn('delivered = telegram_status == 200 and result.get("ok") is True', relay)

    def test_separate_latency_measurement_exists(self):
        script = (ROOT / "tools" / "measure_alert_latency.py").read_text(encoding="utf-8")
        self.assertIn("detection_latency_seconds", script)
        self.assertIn("failure_injected_at", script)


if __name__ == "__main__":
    unittest.main()
