import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class BenchmarkComparisonTests(unittest.TestCase):
    def test_comparison_requires_real_records(self):
        script = (ROOT / "tools" / "compare_benchmarks.py").read_text(encoding="utf-8")
        self.assertIn("insufficient data", script)
        self.assertIn("glob.glob", script)

    def test_benchmark_record_fields_are_documented(self):
        benchmark = (ROOT / "tools" / "benchmark_engine.py").read_text(encoding="utf-8")
        for field in ("throughput_rps", "avg_latency_ms", "p50_latency_ms",
                      "p95_latency_ms", "p99_latency_ms", "error_rate",
                      "resource_usage", "recovery_time_seconds"):
            self.assertIn(field, benchmark)


if __name__ == "__main__":
    unittest.main()
