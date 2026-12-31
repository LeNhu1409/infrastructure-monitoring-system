import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DashboardTests(unittest.TestCase):
    def test_all_dashboard_json_is_valid(self):
        dashboards = list((ROOT / "dashboards").glob("*.json"))
        self.assertGreaterEqual(len(dashboards), 4)
        for dashboard in dashboards:
            with dashboard.open(encoding="utf-8") as source:
                data = json.load(source)
            self.assertIn("title", data)
            self.assertIn("panels", data)

    def test_capacity_dashboard_separates_actual_and_forecast(self):
        data = json.loads((ROOT / "dashboards" / "capacity-intelligence.json").read_text(encoding="utf-8"))
        titles = " ".join(panel["title"] for panel in data["panels"])
        self.assertIn("Actual", titles)
        self.assertIn("Forecast", titles)


if __name__ == "__main__":
    unittest.main()
