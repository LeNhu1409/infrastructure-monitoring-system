import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "scenarios" / "lib.sh"
RULES = ROOT / "config" / "alert.rules.yml"


class ScenarioLoggingTests(unittest.TestCase):
    def test_rule_version_matches_alert_rules_sha256(self):
        expected = hashlib.sha256(RULES.read_bytes()).hexdigest()[:12]

        result = subprocess.run(
            [
                "bash",
                "-c",
                'source "$1"; printf "%s" "$RULE_VERSION"',
                "bash",
                str(LIB),
            ],
            capture_output=True,
            text=True,
            check=True,
        )

        self.assertEqual(result.stdout, expected)

    def test_log_event_adds_rule_version_to_every_event(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = os.environ.copy()
            env["TEST_RESULTS_DIR"] = temporary

            script = r'''
                source "$1"
                RESULTS_DIR="$TEST_RESULTS_DIR"
                log_event "INJECT scenario=cpu_high"
                log_event "DETECTED alert=HighCpuUsage"
            '''

            subprocess.run(
                ["bash", "-c", script, "bash", str(LIB)],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )

            events = (
                Path(temporary) / "events.log"
            ).read_text(encoding="utf-8").splitlines()

            self.assertEqual(len(events), 2)
            for event in events:
                self.assertIn("rule_version=", event)

            versions = {
                item.split("=", 1)[1]
                for event in events
                for item in event.split()
                if item.startswith("rule_version=")
            }
            self.assertEqual(len(versions), 1)


if __name__ == "__main__":
    unittest.main()
