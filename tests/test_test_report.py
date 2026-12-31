import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestReportTests(unittest.TestCase):
    def test_report_contains_no_claimed_live_results(self):
        report = (ROOT / "docs" / "baocaokiemthu.md").read_text(encoding="utf-8")
        self.assertIn("không có kết quả chạy trực tiếp", report)
        self.assertIn("Chưa đo", report)
        self.assertNotIn("đạt với tổng cộng", report.lower())

    def test_report_has_latency_fields(self):
        report = (ROOT / "docs" / "baocaokiemthu.md").read_text(encoding="utf-8")
        self.assertIn("Detection latency", report)
        self.assertIn("notification latency", report.lower())


if __name__ == "__main__":
    unittest.main()
