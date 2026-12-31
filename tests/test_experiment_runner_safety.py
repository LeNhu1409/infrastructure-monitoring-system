import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_all_experiments.sh"
HELPER = ROOT / "scripts" / "experiment_safety.sh"


def bash_path(path):
    value = Path(path).resolve().as_posix()
    if os.name == "nt" and len(value) >= 3 and value[1:3] == ":/":
        return f"/{value[0].lower()}{value[2:]}"
    return value


class ExperimentRunnerSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bash = shutil.which("bash")

    def test_overall_timeout_is_configurable_and_bounded(self):
        runner = RUNNER.read_text(encoding="utf-8")
        self.assertIn("OVERALL_EXECUTION_TIMEOUT_SECONDS", runner)
        self.assertIn("3600", runner)

    def test_helper_times_out_a_running_command(self):
        if not self.bash:
            self.skipTest("Bash is required for experiment runner tests")
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "runner.log"
            child_pid_path = Path(directory) / "child.pid"
            child_code = (
                "import subprocess, sys; "
                "process = subprocess.Popen([sys.executable, '-c', "
                "'import time; time.sleep(20)']); "
                "open(sys.argv[1], 'w').write(str(process.pid)); process.wait()"
            )
            command = (
                'ROOT="$1"; source "$2"; '
                'run_with_timeout 3 "$3" "" "timeout test" '
                '"$4" -c "$5" "$6"; echo status=$?'
            )
            result = subprocess.run(
                [self.bash, "-c", command, "test", bash_path(ROOT),
                 bash_path(HELPER), bash_path(log), bash_path(sys.executable),
                 child_code, bash_path(child_pid_path)], cwd=ROOT, text=True,
                capture_output=True, timeout=10,
            )
            self.assertIn("status=124", result.stdout)
            self.assertIn("TIMEOUT after", log.read_text(encoding="utf-8"))
            child_pid = int(child_pid_path.read_text(encoding="utf-8"))
            with self.assertRaises(OSError):
                os.kill(child_pid, 0)

    def test_interruption_traps_and_child_termination_exist(self):
        runner = RUNNER.read_text(encoding="utf-8")
        for trap in ("SIGINT", "SIGTERM", "SIGHUP"):
            self.assertIn(trap, runner)
        supervisor = (ROOT / "tools" / "process_supervisor.py").read_text(encoding="utf-8")
        self.assertIn("stop_process_tree(process, job_handle=job_handle)", supervisor)
        self.assertIn("_capture_signal", supervisor)

    def test_interruption_stops_supervised_child_tree(self):
        if not self.bash:
            self.skipTest("Bash is required for experiment runner tests")
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "runner.log"
            child_pid_path = Path(directory) / "child.pid"
            command = [
                sys.executable, str(ROOT / "tools" / "process_supervisor.py"),
                "--timeout", "20", "--log", str(log), "--",
                sys.executable, "-c",
                "import os, pathlib, sys, time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)",
                str(child_pid_path),
            ]
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
                ),
            )
            deadline = time.time() + 5
            try:
                while not child_pid_path.exists() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(child_pid_path.exists(), "supervised child did not start")
                interrupt_signal = (
                    signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM
                )
                process.send_signal(interrupt_signal)
                expected_status = (
                    128 + signal.SIGBREAK if os.name == "nt" else 143
                )
                self.assertEqual(process.wait(timeout=10), expected_status)
                child_pid = int(child_pid_path.read_text(encoding="utf-8"))
                deadline = time.time() + 3
                while time.time() < deadline:
                    try:
                        os.kill(child_pid, 0)
                    except OSError:
                        break
                    time.sleep(0.05)
                else:
                    self.fail(f"supervised child process {child_pid} survived interruption")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
            self.assertIn("INTERRUPTED by signal", log.read_text(encoding="utf-8"))

    def test_runner_preserves_nonzero_module_exit_status(self):
        if not self.bash:
            self.skipTest("Bash is required for experiment runner tests")
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "runner.log"
            command = (
                'ROOT="$1"; source "$2"; '
                'run_with_timeout 5 "$3" "" "failure test" '
                'bash -c "exit 7"; echo status=$?'
            )
            result = subprocess.run(
                [self.bash, "-c", command, "test", bash_path(ROOT),
                 bash_path(HELPER), bash_path(log)], cwd=ROOT, text=True,
                capture_output=True, timeout=10,
            )
            self.assertIn("status=7", result.stdout)

    @unittest.skipUnless(os.name == "nt", "MSYS path conversion is Windows-specific")
    def test_supervisor_handles_msys_paths_and_preserves_child_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "supervisor.log"
            status_file = root / "supervisor.status"

            def msys_path(path):
                value = Path(path).resolve().as_posix()
                drive, remainder = value[0].lower(), value[2:]
                return f"/{drive}{remainder}"

            command = [
                sys.executable,
                str(ROOT / "tools" / "process_supervisor.py"),
                "--timeout", "5",
                "--log", msys_path(log),
                "--status-file", msys_path(status_file),
                "--", msys_path(sys.executable), "-c", "import sys; sys.exit(7)",
            ]
            result = subprocess.run(
                command, cwd=ROOT, text=True, capture_output=True, timeout=10,
            )
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertEqual(status_file.read_text(encoding="ascii").strip(), "7")

    def test_required_runner_failure_is_not_reported_as_completed(self):
        if not self.bash:
            self.skipTest("Bash is required for experiment runner tests")
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            output_dir = temporary / "results"
            environment = os.environ.copy()
            environment["DOCKER_CLI"] = sys.executable
            environment["EXPERIMENT_RESULTS_DIR"] = bash_path(output_dir)
            environment["OVERALL_EXECUTION_TIMEOUT_SECONDS"] = "30"
            result = subprocess.run(
                [self.bash, bash_path(RUNNER)], cwd=ROOT, env=environment,
                text=True, capture_output=True, timeout=20,
            )
            log_paths = list(output_dir.glob("*-experiment_runner.log"))
            manifest_paths = list(output_dir.glob("*-experiment_manifest.json"))
            run_log = log_paths[0].read_text(encoding="utf-8") if log_paths else ""
            manifest_text = (
                manifest_paths[0].read_text(encoding="utf-8")
                if manifest_paths else ""
            )
            self.assertNotEqual(
                result.returncode, 0,
                result.stdout + result.stderr + run_log + manifest_text,
            )
            manifest = json.loads(manifest_paths[0].read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "failed")
            self.assertEqual(manifest["modules"][0]["name"], "pre-execution service detection")
            self.assertEqual(manifest["modules"][0]["status"], "failed")
            self.assertNotEqual(manifest["status"], "completed")

    def test_safe_cleanup_does_not_stop_remove_or_down(self):
        runner = RUNNER.read_text(encoding="utf-8")
        helper = HELPER.read_text(encoding="utf-8")
        lifecycle = (ROOT / "tools" / "compose_service_lifecycle.py").read_text(
            encoding="utf-8"
        )
        combined = runner + "\n" + helper + "\n" + lifecycle
        for forbidden in ("docker compose down", "docker compose rm",
                          "docker volume rm", "--volumes"):
            self.assertNotIn(forbidden, combined)
        self.assertIn("pre-execution service detection", runner)
        self.assertIn("post-execution service detection", runner)
        self.assertIn("compose up -d --no-recreate", runner)
        self.assertIn("container IDs are stopped during cleanup", runner)
        self.assertIn('["stop", "--time", "3", *current_ids]', combined)

    def test_loopback_target_and_reachability_gate_exist(self):
        runner = RUNNER.read_text(encoding="utf-8")
        self.assertIn('BENCHMARK_TARGET="http://127.0.0.1:8081/"', runner)
        self.assertIn("curl -fsS --max-time 2", runner)
        self.assertIn("TARGET_REACHABLE", runner)

    def test_runner_passes_fresh_upstream_reports_to_integrated_health(self):
        runner = RUNNER.read_text(encoding="utf-8")
        for report_name in (
            "READINESS_REPORT", "CAPACITY_REPORT", "SLO_REPORT", "HEALTH_REPORT"
        ):
            self.assertIn(f'${{RUN_ID}}-', runner)
            self.assertIn(f'"${report_name}"', runner)
        self.assertIn('--readiness-report "$READINESS_REPORT"', runner)
        self.assertIn('--capacity-report "$CAPACITY_REPORT"', runner)
        self.assertIn('--slo-report "$SLO_REPORT"', runner)
        self.assertIn('run_module required "capacity forecasting"', runner)
        self.assertIn('run_module required "SLO report"', runner)
        self.assertIn("result status conflicts with exit code", runner)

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

    def test_manifest_distinguishes_optional_skips_and_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            subprocess.run([
                "python", str(ROOT / "tools" / "experiment_manifest.py"),
                "init", "--file", str(manifest), "--overall-timeout", "60",
                "--benchmark-target", "http://127.0.0.1:8081/",
            ], cwd=ROOT, check=True)
            for name, status, reason in (
                ("capacity", "skipped", "no CSV"),
                ("SLO report", "failed", "Prometheus unavailable"),
            ):
                subprocess.run([
                    "python", str(ROOT / "tools" / "experiment_manifest.py"),
                    "record-module", "--file", str(manifest), "--name", name,
                    "--status", status, "--reason", reason,
                ], cwd=ROOT, check=True)
            data = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(data["skipped_modules"][0]["name"], "capacity")
            self.assertEqual(data["optional_failures"][0]["name"], "SLO report")
            self.assertEqual(data["failures"][0]["required"], False)


if __name__ == "__main__":
    unittest.main()
