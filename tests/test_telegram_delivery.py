import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TelegramDeliveryTests(unittest.TestCase):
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
