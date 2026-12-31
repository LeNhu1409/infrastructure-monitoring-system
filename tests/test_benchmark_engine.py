import json
import unittest
from pathlib import Path
import importlib.util
import threading
import sys
import tempfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "benchmark_engine.py"
SPEC = importlib.util.spec_from_file_location("benchmark_engine", SCRIPT)
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)


class BenchmarkEngineTests(unittest.TestCase):
    def test_loopback_guard(self):
        self.assertTrue(BENCHMARK.local_only("http://127.0.0.1:8081/"))
        self.assertTrue(BENCHMARK.local_only("http://localhost:8081/"))
        self.assertFalse(BENCHMARK.local_only("http://ec2-1.compute.amazonaws.com/"))

    def test_percentile(self):
        self.assertEqual(BENCHMARK.percentile([10, 20, 30], 0.50), 20)
        self.assertIsNone(BENCHMARK.percentile([], 0.95))

    def test_safety_limits_are_documented(self):
        self.assertEqual(BENCHMARK.MAX_DURATION_SECONDS, 120)
        self.assertEqual(BENCHMARK.MAX_CONCURRENCY, 50)
        self.assertEqual(BENCHMARK.CPU_STOP_PERCENT, 95.0)
        self.assertEqual(BENCHMARK.MEMORY_STOP_PERCENT, 95.0)
        with self.assertRaises(ValueError):
            BENCHMARK.run_experiment(duration_seconds=121)
        with self.assertRaises(ValueError):
            BENCHMARK.run_experiment(max_concurrency=51)

    def test_cpu_workload_runs_and_samples_resources(self):
        fixed_snapshot = {
            "cpu_percent": 20.0,
            "memory_percent": 30.0,
            "available_memory_bytes": 1_000_000_000,
            "process_rss_bytes": 10_000_000,
        }
        sampler = BENCHMARK.ResourceSampler(0.01)
        stop_event = threading.Event()
        with patch.object(BENCHMARK, "resource_snapshot", return_value=fixed_snapshot):
            sampler.start()
            try:
                phase = BENCHMARK.run_phase(
                    "cpu", None, 2, 0.15, 1, 0, sampler, stop_event, "cpu_step_1"
                )
            finally:
                sampler.stop()

        self.assertGreater(phase["completed"], 0)
        self.assertLessEqual(phase["duration_seconds"], 1)
        phase_samples = [sample for sample in sampler.samples if sample["phase"] == "cpu_step_1"]
        self.assertGreaterEqual(len(phase_samples), 2)
        summary = BENCHMARK.summarize_resources(phase_samples)
        self.assertEqual(summary["cpu_percent"]["average"], 20.0)
        self.assertEqual(summary["memory_percent"]["peak"], 30.0)
        self.assertTrue(all(sample["timestamp"] for sample in phase_samples))

    def test_memory_workload_allocates_bounded_touched_buffer_and_samples(self):
        fixed_snapshot = {
            "cpu_percent": 15.0,
            "memory_percent": 25.0,
            "available_memory_bytes": 10_000_000,
            "process_rss_bytes": 10_000_000,
        }
        sampler = BENCHMARK.ResourceSampler(0.01)
        stop_event = threading.Event()
        with patch.object(BENCHMARK, "resource_snapshot", return_value=fixed_snapshot):
            sampler.start()
            try:
                phase = BENCHMARK.run_phase(
                    "memory", None, 2, 0.15, 1, 8192, sampler, stop_event, "memory_step_1"
                )
            finally:
                sampler.stop()

        self.assertEqual(phase["allocated_bytes"], 8192)
        self.assertGreaterEqual(
            len([sample for sample in sampler.samples if sample["phase"] == "memory_step_1"]),
            2,
        )

    def test_baseline_recovery_requires_configured_consecutive_samples(self):
        allowed = {
            "cpu_percent": {"minimum": 10, "maximum": 30},
            "memory_percent": {"minimum": 20, "maximum": 40},
        }
        self.assertTrue(BENCHMARK.has_recovered(
            {"cpu_percent": 20, "memory_percent": 30}, allowed
        ))
        self.assertFalse(BENCHMARK.has_recovered(
            {"cpu_percent": 31, "memory_percent": 30}, allowed
        ))

    def test_cpu_and_memory_modes_require_explicit_lab_confirmation(self):
        with self.assertRaisesRegex(ValueError, "local lab confirmation"):
            BENCHMARK.run_experiment(workload="cpu")
        with self.assertRaisesRegex(ValueError, "local lab confirmation"):
            BENCHMARK.run_experiment(workload="memory")

    def test_resource_sampler_stops_active_load_at_safety_threshold(self):
        sampler = BENCHMARK.ResourceSampler(0.01)
        phase_stop = threading.Event()
        sampler.set_phase("cpu_stress", phase_stop)
        high_cpu = {
            "cpu_percent": 96.0,
            "memory_percent": 20.0,
            "available_memory_bytes": 1_000_000_000,
            "process_rss_bytes": 10_000_000,
        }
        with patch.object(BENCHMARK, "resource_snapshot", return_value=high_cpu):
            sampler.sample_once()
        self.assertTrue(phase_stop.is_set())
        self.assertTrue(sampler.auto_stop_event.is_set())
        self.assertIn("CPU reached", sampler.auto_stop_reason)

    def test_status_exit_codes_cover_completed_failure_and_safety_stop(self):
        self.assertEqual(BENCHMARK.exit_code_for_status("completed"), 0)
        self.assertEqual(BENCHMARK.exit_code_for_status("failed"), 1)
        self.assertEqual(BENCHMARK.exit_code_for_status("stopped_by_safety"), 4)
        self.assertEqual(
            BENCHMARK.status_from_outcome(False, True, [], {"status": "recovered"}),
            "stopped_by_safety",
        )
        self.assertEqual(
            BENCHMARK.status_from_outcome(False, False, [], {"status": "recovered"}),
            "completed",
        )
        self.assertEqual(
            BENCHMARK.status_from_outcome(False, False, ["worker failed"], {"status": "recovered"}),
            "failed",
        )

    def test_status_safety_stop_report_and_cli_exit_code_agree(self):
        report = {
            "run_id": "test-run",
            "workload": "http",
            "profile": "step",
            "phases": [],
            "failure_reasons": ["CPU reached safety threshold"],
            "status": "stopped_by_safety",
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            status_path = output / "status.json"
            with patch.object(BENCHMARK, "run_experiment", return_value=report), \
                 patch.object(sys, "argv", [
                     str(SCRIPT), "--outdir", str(output / "benchmarks"),
                     "--status-out", str(status_path),
                 ]):
                result = BENCHMARK.main()
            files = list((output / "benchmarks").glob("*.json"))
            self.assertEqual(result, 4)
            self.assertEqual(len(files), 1)
            self.assertEqual(json.loads(files[0].read_text(encoding="utf-8"))["status"],
                             "stopped_by_safety")
            self.assertEqual(json.loads(status_path.read_text(encoding="utf-8"))["status"],
                             "stopped_by_safety")

    def test_experiment_records_phase_times_and_measures_recovery_after_workload_end(self):
        fixed_snapshot = {
            "cpu_percent": 20.0,
            "memory_percent": 30.0,
            "available_memory_bytes": 1_000_000_000,
            "process_rss_bytes": 10_000_000,
        }
        with patch.object(BENCHMARK, "resource_snapshot", return_value=fixed_snapshot):
            report = BENCHMARK.run_experiment(
                workload="cpu",
                profile="stress",
                duration_seconds=1,
                max_concurrency=1,
                baseline_seconds=0.05,
                recovery_timeout=0.5,
                sample_interval=0.01,
                recovery_consecutive_samples=2,
                lab_confirmed=True,
            )

        phase = report["phases"][-1]
        recovery = report["recovery"]
        self.assertEqual(report["workload_end_at"], phase["phase_ended_at"])
        self.assertEqual(recovery["workload_end_at"], phase["phase_ended_at"])
        self.assertEqual(recovery["status"], "recovered")
        self.assertGreater(recovery["latency_seconds"], 0)
        self.assertTrue(any(sample["phase"] == "recovery"
                            for sample in report["resource_samples"]))


if __name__ == "__main__":
    unittest.main()
