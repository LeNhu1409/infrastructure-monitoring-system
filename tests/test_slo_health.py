import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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


if __name__ == "__main__":
    unittest.main()
