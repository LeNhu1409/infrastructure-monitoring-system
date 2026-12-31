import unittest
from pathlib import Path
import importlib.util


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
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("duration > 120", text)
        self.assertIn("max_concurrency > 50", text)
        self.assertIn(">=95", text)


if __name__ == "__main__":
    unittest.main()
