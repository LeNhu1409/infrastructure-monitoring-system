#!/usr/bin/env python3
"""Read EC2 CloudWatch metrics using read-only AWS APIs."""

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


METRICS = [
    "CPUUtilization",
    "NetworkIn",
    "NetworkOut",
    "CPUCreditBalance",
    "CPUCreditUsage",
    "StatusCheckFailed",
]


def classify_metrics(metrics):
    if any(isinstance(value, dict) and value.get("error") for value in metrics.values()):
        return "failed"
    if not metrics or any(not isinstance(value, list) or not value for value in metrics.values()):
        return "insufficient_data"
    return "completed"


def exit_code_for_status(status):
    return {"completed": 0, "failed": 1, "insufficient_data": 3}.get(status, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default=os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION")))
    parser.add_argument("--instance-id", default=os.getenv("EC2_INSTANCE_ID"))
    parser.add_argument("--hours", type=float, default=1)
    parser.add_argument("--period", type=int, default=300)
    parser.add_argument("--out", default="results/cloudwatch_ec2.json")
    args = parser.parse_args()

    if not args.region or not args.instance_id:
        raise SystemExit("AWS region and EC2 instance ID are required; set --region/--instance-id or AWS_REGION/EC2_INSTANCE_ID")
    if args.hours <= 0 or args.period < 60:
        raise SystemExit("Invalid time range or period")

    try:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        raise SystemExit("boto3 is not installed; install it only in the operator environment")

    cloudwatch = boto3.client("cloudwatch", region_name=args.region)
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=args.hours)
    result = {
        "measured_at": end.isoformat(),
        "region": args.region,
        "instance_id": args.instance_id,
        "period_seconds": args.period,
        "metrics": {},
    }

    for metric in METRICS:
        try:
            response = cloudwatch.get_metric_statistics(
                Namespace="AWS/EC2",
                MetricName=metric,
                Dimensions=[{"Name": "InstanceId", "Value": args.instance_id}],
                StartTime=start,
                EndTime=end,
                Period=args.period,
                Statistics=["Average", "Maximum", "Minimum", "Sum"],
            )
            datapoints = sorted(response.get("Datapoints", []), key=lambda item: item["Timestamp"])
            result["metrics"][metric] = [
                {
                    "timestamp": item["Timestamp"].isoformat(),
                    **{key: value for key, value in item.items() if key not in ("Timestamp", "Unit")}
                }
                for item in datapoints
            ]
        except (BotoCoreError, ClientError) as exc:
            result["metrics"][metric] = {"error": str(exc)}

    result["status"] = classify_metrics(result["metrics"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps(result, indent=2, default=str))
    return exit_code_for_status(result["status"])


if __name__ == "__main__":
    raise SystemExit(main())
