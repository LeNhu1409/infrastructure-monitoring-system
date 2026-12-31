import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DashboardTests(unittest.TestCase):
    def test_all_dashboard_json_is_valid(self):
        dashboards = list((ROOT / "dashboards").glob("*.json"))
        names = {path.name for path in dashboards}
        self.assertLessEqual({"host-service-overview.json", "cloudwatch-intelligence.json"}, names)
        for dashboard in dashboards:
            with dashboard.open(encoding="utf-8") as source:
                data = json.load(source)
            self.assertIn("title", data)
            self.assertIn("panels", data)


if __name__ == "__main__":
    unittest.main()
