import unittest
from pathlib import Path
import importlib.util


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "cloudwatch_ec2.py"
SPEC = importlib.util.spec_from_file_location("cloudwatch_ec2", SCRIPT)
CLOUDWATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLOUDWATCH)


class CloudWatchEc2Tests(unittest.TestCase):
    def test_exact_metrics_are_requested(self):
        script = (ROOT / "tools" / "cloudwatch_ec2.py").read_text(encoding="utf-8")
        for metric in ("CPUUtilization", "NetworkIn", "NetworkOut",
                       "CPUCreditBalance", "CPUCreditUsage", "StatusCheckFailed"):
            self.assertIn(metric, script)

    def test_uses_read_only_api_and_requires_configuration(self):
        script = (ROOT / "tools" / "cloudwatch_ec2.py").read_text(encoding="utf-8")
        self.assertIn("get_metric_statistics", script)
        self.assertIn("AWS_REGION", script)
        self.assertIn("EC2_INSTANCE_ID", script)
        self.assertNotIn("run_instances", script.lower())
        self.assertNotIn("terminate_instances", script.lower())

    def test_missing_data_and_api_errors_are_not_success(self):
        complete = {metric: [{"timestamp": "t"}] for metric in CLOUDWATCH.METRICS}
        self.assertEqual(CLOUDWATCH.classify_metrics(complete), "completed")
        self.assertEqual(CLOUDWATCH.exit_code_for_status("completed"), 0)

        missing = dict(complete)
        missing["CPUCreditBalance"] = []
        self.assertEqual(CLOUDWATCH.classify_metrics(missing), "insufficient_data")
        self.assertEqual(CLOUDWATCH.exit_code_for_status("insufficient_data"), 3)

        failed = dict(complete)
        failed["CPUUtilization"] = {"error": "access denied"}
        self.assertEqual(CLOUDWATCH.classify_metrics(failed), "failed")
        self.assertEqual(CLOUDWATCH.exit_code_for_status("failed"), 1)


if __name__ == "__main__":
    unittest.main()
