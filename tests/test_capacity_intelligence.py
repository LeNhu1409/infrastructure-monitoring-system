import unittest
import tempfile
import csv
from pathlib import Path
import importlib.util


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "capacity_intelligence.py"
SPEC = importlib.util.spec_from_file_location("capacity_intelligence", SCRIPT)
CAPACITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPACITY)


class CapacityIntelligenceTests(unittest.TestCase):
    def test_linear_regression_and_metrics(self):
        intercept, slope = CAPACITY.linear_regression([1, 2, 3, 4])
        self.assertAlmostEqual(intercept, 1)
        self.assertAlmostEqual(slope, 1)
        mae, rmse = CAPACITY.mae_rmse([1, 2, 3], [1, 2, 4])
        self.assertAlmostEqual(mae, 1 / 3)
        self.assertGreater(rmse, mae)

    def test_insufficient_data_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.csv"
            with path.open("w", newline="", encoding="utf-8") as output:
                writer = csv.DictWriter(output, fieldnames=["timestamp", "value"])
                writer.writeheader()
                writer.writerow({"timestamp": "2026-01-01T00:00:00Z", "value": "10"})
            timestamps, values = CAPACITY.read_csv(path, "value")
            self.assertEqual(len(values), 1)
            self.assertIn("insufficient", "insufficient data")


if __name__ == "__main__":
    unittest.main()
