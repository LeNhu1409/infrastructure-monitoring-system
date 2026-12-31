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


if __name__ == "__main__":
    unittest.main()
