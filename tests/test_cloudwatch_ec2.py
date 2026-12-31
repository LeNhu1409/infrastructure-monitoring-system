import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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


if __name__ == "__main__":
    unittest.main()
