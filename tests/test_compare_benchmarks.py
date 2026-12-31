import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "compare_benchmarks.py"
SPEC = importlib.util.spec_from_file_location("compare_benchmarks", SCRIPT)
COMPARE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPARE)


def run_record(run_id, started_at, completed, duration, error_count,
               latency, cpu_average, memory_average):
    return {
        "run_id": run_id,
        "workload": "http",
        "profile": "step",
        "started_at": started_at,
        "finished_at": started_at + "-end",
        "runs": [{
            "completed": completed,
            "duration_seconds": duration,
            "error_count": error_count,
            "error_rate": error_count / completed,
            "throughput_rps": completed / duration,
            "avg_latency_ms": latency,
            "p50_latency_ms": latency - 1,
            "p95_latency_ms": latency + 1,
            "p99_latency_ms": latency + 2,
        }],
        "resource_usage": {
            "cpu_percent": {"average": cpu_average, "peak": cpu_average + 5},
            "memory_percent": {"average": memory_average, "peak": memory_average + 2},
        },
        "recovery_time_seconds": 10,
    }


class BenchmarkComparisonTests(unittest.TestCase):
    def test_comparison_calculates_absolute_and_percentage_deltas(self):
        baseline = run_record("before", "2026-01-01", 100, 10, 5, 20, 40, 50)
        current = run_record("after", "2026-01-02", 150, 10, 3, 15, 50, 60)
        comparison = COMPARE.compare_records([current, baseline])["comparisons"][0]
        self.assertEqual(comparison["baseline_run_id"], "before")
        metrics = comparison["metrics"]
        self.assertAlmostEqual(metrics["throughput_rps"]["absolute_change"], 5)
        self.assertAlmostEqual(metrics["throughput_rps"]["percentage_change"], 50)
        self.assertAlmostEqual(metrics["avg_latency_ms"]["absolute_change"], -5)
        self.assertAlmostEqual(metrics["error_rate"]["absolute_change"], -0.03)
        self.assertAlmostEqual(metrics["error_rate"]["percentage_change"], -60)
        self.assertEqual(metrics["cpu_average_percent"]["absolute_change"], 10)
        self.assertEqual(metrics["memory_peak_percent"]["absolute_change"], 10)

    def test_missing_and_zero_baseline_metrics_are_safe(self):
        self.assertEqual(
            COMPARE.compare_values(None, 1),
            {
                "status": "missing metric",
                "previous": None,
                "current": 1,
                "absolute_change": None,
                "percentage_change": None,
            },
        )
        zero = COMPARE.compare_values(0, 5)
        self.assertEqual(zero["absolute_change"], 5)
        self.assertIsNone(zero["percentage_change"])
        self.assertEqual(zero["percentage_change_status"], "zero baseline")

    def test_resource_samples_are_used_when_summary_is_missing(self):
        record = {
            "runs": [{"completed": 10, "duration_seconds": 2}],
            "resource_samples": [
                {"cpu_percent": 20, "memory_percent": 30},
                {"cpu_percent": 40, "memory_percent": 50},
            ],
        }
        metrics = COMPARE.extract_metrics(record)
        self.assertEqual(metrics["throughput_rps"], 5)
        self.assertEqual(metrics["cpu_average_percent"], 30)
        self.assertEqual(metrics["cpu_peak_percent"], 40)
        self.assertEqual(metrics["memory_average_percent"], 40)
        self.assertEqual(metrics["memory_peak_percent"], 50)

    def test_comparison_requires_two_real_records(self):
        result = COMPARE.compare_records([{"run_id": "only"}])
        self.assertEqual(result["status"], "insufficient data")
        self.assertEqual(result["comparisons"], [])

    def test_benchmark_record_fields_are_documented(self):
        benchmark = (ROOT / "tools" / "benchmark_engine.py").read_text(encoding="utf-8")
        for field in ("throughput_rps", "avg_latency_ms", "p50_latency_ms",
                      "p95_latency_ms", "p99_latency_ms", "error_rate",
                      "resource_usage", "recovery_time_seconds"):
            self.assertIn(field, benchmark)


if __name__ == "__main__":
    unittest.main()
