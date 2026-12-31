import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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
        self.assertIn("--storage.tsdb.retention.time=15d", compose)

    def test_readiness_script_does_not_delete_tsdb(self):
        script = (ROOT / "tools" / "prometheus_readiness.py").read_text(encoding="utf-8")
        for forbidden in ("docker compose down -v", "delete", "removeall"):
            self.assertNotIn(forbidden, script)


if __name__ == "__main__":
    unittest.main()
