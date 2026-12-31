import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_all_experiments.sh"
HELPER = ROOT / "scripts" / "experiment_safety.sh"


class ExperimentRunnerSafetyTests(unittest.TestCase):
    def test_overall_timeout_is_configurable_and_bounded(self):
        runner = RUNNER.read_text(encoding="utf-8")
        self.assertIn("OVERALL_EXECUTION_TIMEOUT_SECONDS", runner)
        self.assertIn("3600", runner)

    def test_helper_times_out_a_running_command(self):
        helper = HELPER.read_text(encoding="utf-8")
        self.assertIn("TIMEOUT after ${timeout_seconds}s", helper)
        self.assertIn("return 124", helper)
        self.assertIn("kill -TERM \"$CHILD_PID\"", helper)
        self.assertIn("kill -KILL \"$CHILD_PID\"", helper)

    def test_interruption_traps_and_child_termination_exist(self):
        runner = RUNNER.read_text(encoding="utf-8")
        helper = HELPER.read_text(encoding="utf-8")
        for trap in ("SIGINT", "SIGTERM", "SIGHUP"):
            self.assertIn(trap, runner)
        self.assertIn("kill -TERM \"$CHILD_PID\"", runner)
        self.assertIn("kill -KILL \"$CHILD_PID\"", runner)
        self.assertIn("kill -TERM \"$CHILD_PID\"", helper)
        self.assertIn("kill -KILL \"$CHILD_PID\"", helper)

    def test_safe_cleanup_does_not_stop_remove_or_down(self):
        runner = RUNNER.read_text(encoding="utf-8")
        helper = HELPER.read_text(encoding="utf-8")
        combined = runner + "\n" + helper
        for forbidden in ("docker compose down", "docker compose rm",
                          "docker volume rm", "--volumes"):
            self.assertNotIn(forbidden, combined)
        self.assertIn("pre-execution service detection", runner)
        self.assertIn("post-execution service detection", runner)
        self.assertIn("No services are stopped automatically", runner)

    def test_loopback_target_and_reachability_gate_exist(self):
        runner = RUNNER.read_text(encoding="utf-8")
        self.assertIn('BENCHMARK_TARGET="http://127.0.0.1:8081/"', runner)
        self.assertIn("curl -fsS --max-time 2", runner)
        self.assertIn("TARGET_REACHABLE", runner)

    def test_manifest_records_timestamps_profiles_failures_and_services(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            before = Path(directory) / "before.txt"
            after = Path(directory) / "after.txt"
            before.write_text("prometheus\n", encoding="utf-8")
            after.write_text("prometheus\ngrafana\n", encoding="utf-8")
            commands = [
                ["python", str(ROOT / "tools" / "experiment_manifest.py"),
                 "init", "--file", str(manifest), "--overall-timeout", "600",
                 "--benchmark-target", "http://127.0.0.1:8081/"],
                ["python", str(ROOT / "tools" / "experiment_manifest.py"),
                 "record-services", "--file", str(manifest),
                 "--before-file", str(before), "--after-file", str(after)],
                ["python", str(ROOT / "tools" / "experiment_manifest.py"),
                 "record-profile", "--file", str(manifest), "--name", "step",
                 "--duration", "30", "--concurrency", "1,5,10,20",
                 "--target", "http://127.0.0.1:8081/"],
                ["python", str(ROOT / "tools" / "experiment_manifest.py"),
                 "add-failure", "--file", str(manifest),
                 "--reason", "test failure"],
                ["python", str(ROOT / "tools" / "experiment_manifest.py"),
                 "finish", "--file", str(manifest), "--status", "failed",
                 "--reason", "test failure"],
            ]
            for command in commands:
                subprocess.run(command, cwd=str(ROOT), check=True)
            data = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertIn("experiment_start", data)
            self.assertIn("experiment_end", data)
            self.assertEqual(data["pre_execution_services"], ["prometheus"])
            self.assertEqual(data["newly_started_services"], ["grafana"])
            self.assertEqual(data["profiles"][0]["name"], "step")
            self.assertEqual(data["failures"][0]["reason"], "test failure")


if __name__ == "__main__":
    unittest.main()
