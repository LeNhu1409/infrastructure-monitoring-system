import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import importlib.util

ROOT = Path(__file__).resolve().parents[1]
SLO_SPEC = importlib.util.spec_from_file_location("slo_report", ROOT / "tools" / "slo_report.py")
SLO = importlib.util.module_from_spec(SLO_SPEC)
SLO_SPEC.loader.exec_module(SLO)
HEALTH_SPEC = importlib.util.spec_from_file_location(
    "health_assessment", ROOT / "tools" / "health_assessment.py"
)
HEALTH = importlib.util.module_from_spec(HEALTH_SPEC)
HEALTH_SPEC.loader.exec_module(HEALTH)


class SloHealthTests(unittest.TestCase):
    def test_slo_definitions_exist(self):
        script = (ROOT / "tools" / "slo_report.py").read_text(encoding="utf-8")
        self.assertIn("nginx", script)
        self.assertIn("api", script)
        self.assertIn("error_budget_percent", script)

    def test_health_uses_evidence_and_actions(self):
        script = (ROOT / "tools" / "health_assessment.py").read_text(encoding="utf-8")
        for text in ("Healthy", "Warning", "Critical", "reason", "actions", "evidence"):
            self.assertIn(text, script)
        self.assertNotIn("arbitrary_score", script)

    def test_slo_distinguishes_zero_availability_from_missing_or_short_data(self):
        labels = {"service": "nginx"}
        success = [{"metric": labels, "value": [1, "0"]}]
        counts = [{"metric": labels, "value": [1, "5760"]}]
        latency = [{"metric": labels, "value": [1, "0.1"]}]
        measured_zero = SLO.evaluate_service(success, counts, latency, 99.9, 5760)
        self.assertEqual(measured_zero["status"], "completed")
        self.assertEqual(measured_zero["slo_status"], "Critical")
        self.assertEqual(measured_zero["sli_availability_percent"], 0)

        missing = SLO.evaluate_service([], [], [], 99.9, 5760)
        self.assertEqual(missing["status"], "insufficient_data")
        self.assertEqual(missing["slo_status"], "Unknown")
        short = SLO.evaluate_service(
            success, [{"metric": labels, "value": [1, "12"]}], latency, 99.9, 5760
        )
        self.assertEqual(short["status"], "insufficient_data")
        self.assertIsNone(short.get("sli_availability_percent"))

    def test_slo_query_errors_and_exit_codes_are_failures(self):
        args = SimpleNamespace(
            prom="http://prom", days=1, minimum_coverage=1,
            scrape_interval_seconds=15, nginx_slo=99.9, api_slo=99.9,
        )

        def failing_query(_prom, _expression):
            raise RuntimeError("Prometheus unavailable")

        report = SLO.build_report(args, failing_query)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(SLO.exit_code_for_status(report["status"]), 1)

    def test_slo_requires_full_30_day_window_and_keeps_15_day_history_insufficient(self):
        labels = {"job": "blackbox-http", "service": "nginx"}
        expected = math.ceil(30 * 86400 / 15 * 0.95)
        half_window_count = 15 * 86400 / 15
        args = SimpleNamespace(
            prom="http://prom", days=30, minimum_coverage=0.95,
            scrape_interval_seconds=15, nginx_slo=99.9, api_slo=99.9,
        )
        seen = []

        def half_window_query(_prom, expression):
            seen.append(expression)
            service = "api" if 'service="api"' in expression else "nginx"
            metric_labels = {**labels, "service": service}
            if expression.startswith("count_over_time"):
                value = str(half_window_count)
            elif "probe_success" in expression:
                value = "1"
            else:
                value = "0.1"
            return [{"metric": metric_labels, "value": [1, value]}]

        report = SLO.build_report(args, half_window_query)
        self.assertIn("[30d]", " ".join(seen))
        self.assertEqual(report["window_days"], 30)
        self.assertEqual(expected, 164160)
        self.assertEqual(report["status"], "insufficient_data")
        for service in report["services"].values():
            self.assertEqual(service["status"], "insufficient_data")
            self.assertIsNone(service.get("sli_availability_percent"))

        def full_window_query(_prom, expression):
            service = "api" if 'service="api"' in expression else "nginx"
            metric_labels = {**labels, "service": service}
            value = str(expected) if expression.startswith("count_over_time") else (
                "1" if "probe_success" in expression else "0.1"
            )
            return [{"metric": metric_labels, "value": [1, value]}]

        full_report = SLO.build_report(args, full_window_query)
        self.assertEqual(full_report["status"], "completed")
        self.assertEqual(full_report["window_days"], 30)

    def test_prometheus_retention_is_at_least_32_days(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("--storage.tsdb.retention.time=32d", compose)
        self.assertNotIn("--storage.tsdb.retention.time=15d", compose)

    def test_health_missing_required_evidence_is_unknown_not_healthy(self):
        def fake_query(_prom, expression):
            if expression == HEALTH.EXPRESSIONS["memory"]:
                return []
            return [{"metric": {}, "value": [1, "1"]}]

        report = HEALTH.build_report("http://prom", fake_query)
        self.assertEqual(report["status"], "insufficient_data")
        self.assertEqual(report["assessment"], "Unknown")
        memory = next(check for check in report["checks"] if check["name"] == "memory")
        self.assertEqual(memory["status"], "insufficient_data")
        self.assertIn("Restore missing", " ".join(report["recommended_actions"]))
        self.assertEqual(HEALTH.exit_code_for_status(report["status"]), 3)

    def test_health_query_error_fails_and_critical_evidence_has_action(self):
        def fake_query(_prom, expression):
            if expression == HEALTH.EXPRESSIONS["probe_nginx"]:
                return [{"metric": {"service": "nginx"}, "value": [1, "0"]}]
            if expression == HEALTH.EXPRESSIONS["probe_api"]:
                return [{"metric": {"service": "api"}, "value": [1, "1"]}]
            if expression == HEALTH.EXPRESSIONS["cpu"]:
                raise RuntimeError("Prometheus unavailable")
            return [{"metric": {"host": "vm-web"}, "value": [1, "20"]}]

        report = HEALTH.build_report("http://prom", fake_query)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["assessment"], "Unknown")
        self.assertEqual(HEALTH.exit_code_for_status(report["status"]), 1)

        def healthy_queries(_prom, expression):
            value = "0" if expression == HEALTH.EXPRESSIONS["probe_nginx"] else "1"
            return [{"metric": {}, "value": [1, value]}]

        critical = HEALTH.build_report("http://prom", healthy_queries)
        self.assertEqual(critical["status"], "completed")
        self.assertEqual(critical["assessment"], "Critical")
        self.assertTrue(any("Check service process" in action
                            for action in critical["recommended_actions"]))

    def _healthy_queries(self, _prom, expression):
        value = "1"
        if expression == HEALTH.EXPRESSIONS["cpu"]:
            value = "10"
        elif expression == HEALTH.EXPRESSIONS["memory"]:
            value = "20"
        return [{"metric": {"service": "nginx"}, "value": [1, value]}]

    def _upstream_reports(self):
        return {
            "readiness": {
                "status": "completed",
                "targets": [{"job": "node", "instance": "vm-web:9100", "health": "up"}],
                "targets_down": [],
                "failures": [],
                "metrics": {
                    name: {
                        "status": "present",
                        "coverage_per_instance": {
                            "vm-web:9100": {
                                "status": "present",
                                "sample_count": 25,
                                "minimum_samples_required": 23,
                                "sample_coverage": 1.0,
                                "time_span_coverage": 1.0,
                                "required_coverage": 0.95,
                            },
                        },
                    }
                    for name in HEALTH.REQUIRED_READINESS_METRICS
                },
            },
            "capacity": {
                "status": "completed",
                "failures": [],
                "metrics": {
                    "cpu": {"series": [{
                        "status": "forecasted",
                        "forecast": [{"timestamp": "2027-01-01T00:00:00+00:00", "value": 20}],
                    }]},
                },
            },
            "slo": {
                "status": "completed",
                "failures": [],
                "services": {
                    name: {
                        "status": "completed",
                        "sli_availability_percent": 99.99,
                        "slo_percent": 99.9,
                        "slo_status": "Healthy",
                    }
                    for name in HEALTH.REQUIRED_SLO_SERVICES
                },
            },
        }

    def test_integrated_health_requires_and_uses_all_completed_reports(self):
        report = HEALTH.build_report(
            "http://prom", self._healthy_queries,
            upstream_reports=self._upstream_reports(),
        )
        self.assertEqual(report["assessment_mode"], "integrated")
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["assessment"], "Healthy")
        self.assertEqual(
            set(report["upstream_reports"]),
            {"readiness", "capacity", "slo"},
        )

    def test_integrated_health_missing_each_report_is_unknown(self):
        complete = self._upstream_reports()
        for missing in HEALTH.UPSTREAM_REPORT_NAMES:
            reports = dict(complete)
            reports.pop(missing)
            with self.subTest(missing=missing):
                result = HEALTH.build_report(
                    "http://prom", self._healthy_queries, upstream_reports=reports
                )
                self.assertEqual(result["status"], "insufficient_data")
                self.assertEqual(result["assessment"], "Unknown")
                self.assertEqual(
                    result["upstream_reports"][missing]["status"],
                    "insufficient_data",
                )

    def test_integrated_health_propagates_upstream_insufficient_skipped_and_failed(self):
        for upstream_status, expected_status, expected_exit in (
            ("insufficient_data", "insufficient_data", 3),
            ("skipped", "insufficient_data", 3),
            ("failed", "failed", 1),
        ):
            for name in HEALTH.UPSTREAM_REPORT_NAMES:
                with self.subTest(upstream=upstream_status, name=name):
                    reports = self._upstream_reports()
                    reports[name] = {"status": upstream_status}
                    result = HEALTH.build_report(
                        "http://prom", self._healthy_queries,
                        upstream_reports=reports,
                    )
                    self.assertEqual(result["status"], expected_status)
                    self.assertEqual(result["assessment"], "Unknown")
                    self.assertEqual(
                        HEALTH.exit_code_for_status(result["status"]),
                        expected_exit,
                    )

    def test_upstream_failed_evidence_overrides_inconsistent_insufficient_status(self):
        reports = self._upstream_reports()
        reports["readiness"] = {
            "status": "insufficient_data",
            "failures": [{"status": "failed", "reason": "Prometheus query failed"}],
        }
        report = HEALTH.build_report(
            "http://prom", self._healthy_queries, upstream_reports=reports
        )
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["assessment"], "Unknown")

    def test_integrated_health_malformed_json_and_query_failure_are_failed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "malformed.json"
            path.write_text('{"status":', encoding="utf-8")
            malformed, error = HEALTH.load_upstream_report(path)
        self.assertIsNone(malformed)
        self.assertTrue(error)
        report = HEALTH.build_report(
            "http://prom", self._healthy_queries,
            upstream_reports=self._upstream_reports(),
            upstream_errors={"capacity": error},
        )
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["assessment"], "Unknown")

        def failing_query(_prom, _expression):
            raise RuntimeError("Prometheus unavailable")

        report = HEALTH.build_report(
            "http://prom", failing_query,
            upstream_reports=self._upstream_reports(),
        )
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["assessment"], "Unknown")

    def test_missing_upstream_report_file_is_insufficient_data(self):
        with tempfile.TemporaryDirectory() as directory:
            missing_path = Path(directory) / "not-created.json"
            report, error = HEALTH.load_upstream_report(missing_path)
        self.assertIsNone(report)
        self.assertIsNone(error)
        reports = self._upstream_reports()
        reports["capacity"] = report
        result = HEALTH.build_report(
            "http://prom", self._healthy_queries, upstream_reports=reports
        )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["assessment"], "Unknown")

    def test_integrated_health_does_not_hide_critical_slo(self):
        reports = self._upstream_reports()
        reports["slo"]["services"]["api"]["slo_status"] = "Critical"
        reports["slo"]["services"]["api"]["sli_availability_percent"] = 90
        report = HEALTH.build_report(
            "http://prom", self._healthy_queries, upstream_reports=reports
        )
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["assessment"], "Critical")

    def test_integrated_health_rejects_inconsistent_readiness_coverage(self):
        reports = self._upstream_reports()
        reports["readiness"]["metrics"]["cpu"]["coverage_per_instance"][
            "vm-web:9100"
        ]["time_span_coverage"] = 0.5
        report = HEALTH.build_report(
            "http://prom", self._healthy_queries, upstream_reports=reports
        )
        self.assertEqual(report["status"], "insufficient_data")
        self.assertEqual(report["assessment"], "Unknown")

    def test_standalone_health_report_is_explicitly_metrics_only(self):
        report = HEALTH.build_report("http://prom", self._healthy_queries)
        self.assertEqual(report["assessment_mode"], "health_metrics_only")
        self.assertIn("only", report["assessment_scope"])
        self.assertNotIn("upstream_reports", report)


if __name__ == "__main__":
    unittest.main()
