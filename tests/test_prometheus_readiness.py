import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import importlib.util


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "prometheus_readiness.py"
SPEC = importlib.util.spec_from_file_location("prometheus_readiness", SCRIPT)
READINESS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(READINESS)


class PrometheusReadinessTests(unittest.TestCase):
    def test_required_scrape_config_has_resources(self):
        text = (ROOT / "config" / "prometheus.yml").read_text(encoding="utf-8")
        for job in ("prometheus", "node", "cadvisor", "blackbox-http", "alertmanager"):
            self.assertIn(f'job_name: {job}', text)

        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        for service in ("prometheus", "alertmanager", "grafana", "node-exporter",
                        "cadvisor", "blackbox-exporter"):
            self.assertIn(f"  {service}:", compose)

    def test_compose_preserves_prometheus_volume(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("- prometheus-data:/prometheus", compose)
        self.assertIn("--storage.tsdb.retention.time=32d", compose)
        self.assertNotIn("--storage.tsdb.retention.time=15d", compose)

    def test_readiness_script_does_not_delete_tsdb(self):
        script = (ROOT / "tools" / "prometheus_readiness.py").read_text(encoding="utf-8")
        for forbidden in ("docker compose down -v", "delete", "removeall"):
            self.assertNotIn(forbidden, script)

    def _collect_with_metrics(self, down=False, missing_metric=None, query_error=None,
                              missing_instance=False, sample_timestamps=None,
                              lookback_hours=24, minimum_coverage=0.95):
        now = lookback_hours * 3600
        if sample_timestamps is None:
            sample_timestamps = [
                now - index * READINESS.QUERY_STEP_SECONDS
                for index in range(int(lookback_hours) + 1)
            ]
            sample_timestamps.reverse()

        def fetch_json(url):
            if "/api/v1/targets" in url:
                health = "down" if down else "up"
                active_targets = [{
                    "labels": {"job": "node", "instance": "vm-web:9100"},
                    "health": health,
                    "lastError": "scrape failed" if down else "",
                }]
                if missing_instance:
                    active_targets.append({
                        "labels": {"job": "node", "instance": "vm-api:9100"},
                        "health": "up",
                        "lastError": "",
                    })
                return {
                    "status": "success",
                    "data": {"activeTargets": active_targets},
                }
            metric = parse_qs(urlparse(url).query)["query"][0]
            if metric == query_error:
                return {"status": "error", "error": "query failed"}
            if metric == missing_metric:
                series = []
            else:
                series = [{
                    "metric": {"host": "vm-web", "instance": "vm-web:9100"},
                    "values": [[timestamp, "0"] for timestamp in sample_timestamps],
                }]
            return {"status": "success", "data": {"resultType": "matrix", "result": series}}

        return READINESS.collect_readiness(
            "http://prom", fetch_json=fetch_json,
            check_http_fn=lambda _url: None, now=now,
            lookback_hours=lookback_hours, minimum_coverage=minimum_coverage,
        )

    def test_zero_metric_values_are_present_and_can_be_ready(self):
        report = self._collect_with_metrics()
        self.assertEqual(report["status"], "completed")
        for metric in report["metrics"].values():
            self.assertEqual(metric["status"], "present")
            self.assertEqual(metric["zero_value_sample_count"], 25)
            self.assertEqual(
                metric["coverage_per_instance"]["vm-web:9100"]["time_span_coverage"],
                1.0,
            )

    def test_exact_minimum_coverage_with_full_timestamp_span_is_ready(self):
        report = self._collect_with_metrics(
            sample_timestamps=[hour * 3600 for hour in range(20)],
            lookback_hours=20,
        )
        self.assertEqual(report["status"], "completed")
        coverage = report["metrics"]["cpu"]["coverage_per_instance"]["vm-web:9100"]
        self.assertEqual(coverage["required_coverage"], 0.95)
        self.assertAlmostEqual(coverage["time_span_coverage"], 0.95)

    def test_samples_meet_count_but_fail_timestamp_span_coverage(self):
        report = self._collect_with_metrics(
            sample_timestamps=[hour * 3600 for hour in range(23)],
        )
        cpu = report["metrics"]["cpu"]
        coverage = cpu["coverage_per_instance"]["vm-web:9100"]
        self.assertEqual(coverage["sample_count"], 23)
        self.assertEqual(coverage["minimum_samples_required"], 23)
        self.assertLess(coverage["time_span_coverage"], 0.95)
        self.assertEqual(cpu["status"], "insufficient_data")
        self.assertEqual(report["status"], "insufficient_data")
        self.assertEqual(READINESS.exit_code_for_status(report["status"]), 3)

    def test_two_close_samples_are_insufficient_for_historical_coverage(self):
        report = self._collect_with_metrics(
            sample_timestamps=[86340, 86400],
        )
        cpu = report["metrics"]["cpu"]
        self.assertEqual(cpu["sample_count"], 2)
        self.assertEqual(cpu["status"], "insufficient_data")
        self.assertEqual(
            cpu["coverage_per_instance"]["vm-web:9100"]["time_span_coverage"],
            60 / 86400,
        )

    def test_target_down_is_recorded_and_prevents_success(self):
        report = self._collect_with_metrics(down=True)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["targets_down"][0]["health"], "down")
        self.assertEqual(READINESS.exit_code_for_status(report["status"]), 1)

    def test_missing_metric_is_insufficient_data_and_has_distinct_exit_code(self):
        report = self._collect_with_metrics(missing_metric="node_filesystem_avail_bytes")
        self.assertEqual(report["metrics"]["disk"]["status"], "missing")
        self.assertEqual(report["status"], "insufficient_data")
        self.assertEqual(READINESS.exit_code_for_status(report["status"]), 3)

    def test_metric_missing_from_one_node_target_is_not_ready(self):
        report = self._collect_with_metrics(missing_instance=True)
        cpu = report["metrics"]["cpu"]
        self.assertEqual(cpu["status"], "missing")
        self.assertEqual(cpu["missing_instances"], ["vm-api:9100"])
        self.assertEqual(report["status"], "insufficient_data")

    def test_prometheus_query_error_fails_readiness(self):
        report = self._collect_with_metrics(query_error="node_cpu_seconds_total")
        self.assertEqual(report["metrics"]["cpu"]["status"], "failed")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(READINESS.exit_code_for_status(report["status"]), 1)


if __name__ == "__main__":
    unittest.main()
