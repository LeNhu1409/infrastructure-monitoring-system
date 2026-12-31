import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "capacity_intelligence.py"
SPEC = importlib.util.spec_from_file_location("capacity_intelligence", SCRIPT)
CAPACITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPACITY)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return io.BytesIO(json.dumps(self.payload).encode("utf-8"))

    def __exit__(self, *_args):
        return False


class CapacityIntelligenceTests(unittest.TestCase):
    def test_linear_regression_and_metrics(self):
        intercept, slope = CAPACITY.linear_regression([1, 2, 3, 4])
        self.assertAlmostEqual(intercept, 1)
        self.assertAlmostEqual(slope, 1)
        mae, rmse = CAPACITY.mae_rmse([1, 2, 3], [1, 2, 4])
        self.assertAlmostEqual(mae, 1 / 3)
        self.assertGreater(rmse, mae)

    def test_prometheus_range_query_parses_matrix_and_parameters(self):
        payload = {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [{"metric": {"host": "vm-app"}, "values": [[100, "2.5"]]}],
            },
        }
        seen = {}

        def fake_urlopen(url, timeout):
            seen["url"] = url
            seen["timeout"] = timeout
            return FakeResponse(payload)

        result, request_url = CAPACITY.query_prometheus_range(
            "http://localhost:9090/", "up", 100, 200, 15, fake_urlopen
        )
        query = parse_qs(urlparse(request_url).query)
        self.assertEqual(result[0]["values"], [[100, "2.5"]])
        self.assertEqual(query, {"query": ["up"], "start": ["100"], "end": ["200"], "step": ["15"]})
        self.assertEqual(seen["timeout"], 30)

    def test_prometheus_query_rejects_error_and_non_matrix(self):
        for payload in (
            {"status": "error", "error": "bad query"},
            {"status": "success", "data": {"resultType": "vector", "result": []}},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(RuntimeError):
                    CAPACITY.query_prometheus_range(
                        "http://prom", "up", 100, 200, 15,
                        lambda _url, timeout: FakeResponse(payload),
                    )

    def test_csv_series_reads_timestamp_column_as_alternative_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cpu.csv"
            path.write_text(
                "timestamp,value\n"
                "2026-01-01T00:00:00Z,10\n"
                "2026-01-01T00:01:00Z,12\n",
                encoding="utf-8",
            )
            samples, timestamp_column = CAPACITY.read_csv_series(path, "value")
        self.assertEqual(timestamp_column, "timestamp")
        points, interval, issues, quality_ok = CAPACITY.validate_samples(samples, 60)
        self.assertTrue(quality_ok)
        self.assertEqual(len(points), 2)
        self.assertEqual(interval, 60)
        self.assertEqual(issues["invalid_value_count"], 0)

    def test_validation_reports_nan_invalid_and_irregular_samples(self):
        samples = [
            (0, "1"),
            (60, "NaN"),
            (120, "bad"),
            (180, "2"),
            (300, "3"),
        ]
        points, interval, issues, quality_ok = CAPACITY.validate_samples(samples, 60)
        self.assertFalse(quality_ok)
        self.assertEqual(len(points), 3)
        self.assertEqual(interval, 60)
        self.assertEqual(issues["non_finite_value_count"], 1)
        self.assertEqual(issues["invalid_value_count"], 1)
        self.assertEqual(issues["missing_sample_count"], 3)
        self.assertEqual(issues["irregular_interval_count"], 2)

    def test_validation_rejects_unrepresentable_timestamp(self):
        points, _interval, issues, quality_ok = CAPACITY.validate_samples(
            [(1e100, "1")], 60
        )
        self.assertFalse(quality_ok)
        self.assertEqual(points, [])
        self.assertEqual(issues["invalid_timestamp_count"], 1)

    def test_forecast_uses_real_timestamps_and_threshold_time(self):
        start = 1_700_000_000
        samples = [(start + index * 60, str(10 + 2 * index)) for index in range(10)]
        result = CAPACITY.evaluate_series("cpu", samples, 60, threshold=40, capacity=100)
        self.assertEqual(result["status"], "forecasted")
        self.assertAlmostEqual(result["linear_slope_per_second"], 2 / 60)
        self.assertAlmostEqual(result["time_to_threshold_seconds"], 360)
        self.assertEqual(result["train_test_split"]["train_samples"], 8)
        self.assertEqual(result["train_test_split"]["test_samples"], 2)
        self.assertAlmostEqual(result["held_out_mae"], 0)
        self.assertEqual(
            result["forecast"][0]["timestamp"],
            CAPACITY._iso_timestamp(start + 10 * 60),
        )

    def test_forecast_rejects_irregular_samples_and_insufficient_history(self):
        irregular = [
            (index * 60 + (60 if index >= 5 else 0), str(index))
            for index in range(10)
        ]
        result = CAPACITY.evaluate_series("cpu", irregular, 60, threshold=80)
        self.assertEqual(result["status"], "invalid data")
        self.assertIsNone(result["forecast"])

        short = CAPACITY.evaluate_series("cpu", [(0, "1"), (60, "2")], 60)
        self.assertEqual(short["status"], "insufficient data")
        self.assertIsNone(short["held_out_rmse"])

    def test_threshold_already_reached_has_zero_time_to_threshold(self):
        samples = [(index * 60, str(80 + index)) for index in range(10)]
        result = CAPACITY.evaluate_series("cpu", samples, 60, threshold=80)
        self.assertEqual(result["status"], "forecasted")
        self.assertEqual(result["time_to_threshold_seconds"], 0)

    def test_capacity_report_marks_short_history_without_forecast(self):
        args = SimpleNamespace(
            csv="input.csv",
            metric_column="value",
            timestamp_column=None,
            sample_interval_seconds=60,
            threshold=None,
            capacity=None,
            metric_name="cpu",
            forecast_intervals=24,
            prom="http://prom",
            lookback_hours=24,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "short.csv"
            path.write_text(
                "timestamp,value\n2026-01-01T00:00:00Z,10\n"
                "2026-01-01T00:01:00Z,11\n",
                encoding="utf-8",
            )
            args.csv = str(path)
            report = CAPACITY.build_report(args)
        series = report["metrics"]["cpu"]["series"][0]
        self.assertEqual(report["status"], "insufficient_data")
        self.assertEqual(series["status"], "insufficient data")
        self.assertIsNone(series["forecast"])
        self.assertEqual(CAPACITY.classify_capacity_report(report), "insufficient_data")

    def test_invalid_series_and_prometheus_query_error_fail_report(self):
        args = SimpleNamespace(
            csv=None,
            metric_name="cpu",
            prom="http://prom",
            lookback_hours=1,
            forecast_intervals=24,
            step_seconds=60,
            threshold=None,
            capacity=None,
            cpu_threshold=80,
            cpu_capacity=100,
            ram_threshold=80,
            ram_capacity=100,
            disk_threshold=80,
            disk_capacity=100,
            network_threshold=None,
            network_capacity=None,
        )
        invalid = CAPACITY.evaluate_series(
            "cpu", [(0, "1"), (60, "NaN")] + [(120 + index * 60, str(index)) for index in range(9)],
            60,
        )
        self.assertEqual(invalid["status"], "invalid data")
        self.assertEqual(
            CAPACITY.classify_capacity_report({
                "failures": [],
                "metrics": {"cpu": {"series": [invalid]}},
            }),
            "failed",
        )

        with patch.object(CAPACITY, "query_prometheus_range",
                          side_effect=RuntimeError("Prometheus unavailable")):
            report = CAPACITY.build_report(args)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failures"][0]["metric"], "cpu")


if __name__ == "__main__":
    unittest.main()
