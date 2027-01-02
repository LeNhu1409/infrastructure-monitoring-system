import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestReportTests(unittest.TestCase):
    def test_report_distinguishes_implemented_scope_from_unverified_live_results(self):
        report = (ROOT / "docs" / "baocaokiemthu.md").read_text(encoding="utf-8")
        report_lower = report.lower()

        self.assertIn("trạng thái hiện tại", report_lower)
        self.assertIn("không có kết quả chạy trực tiếp", report_lower)
        self.assertIn("chưa đo", report_lower)
        self.assertIn("not tested", report_lower)
        self.assertIn("docker desktop không chạy được daemon", report_lower)
        self.assertNotIn("đạt với tổng cộng", report_lower)

    def test_report_has_latency_fields(self):
        report = (ROOT / "docs" / "baocaokiemthu.md").read_text(encoding="utf-8")
        self.assertIn("Detection latency", report)
        report_lower = report.lower()
        self.assertIn("notification_latency_ms", report_lower)
        self.assertIn("telegram_api_confirmed", report_lower)
        self.assertIn("người nhận", report_lower)
        self.assertIn("không bao gồm", report_lower)
        self.assertIn("group_wait", report_lower)


if __name__ == "__main__":
    unittest.main()
