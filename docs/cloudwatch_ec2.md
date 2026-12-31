# EC2 CloudWatch

The read-only collector requires an operator-provided region and instance ID:

```bash
AWS_REGION=ap-southeast-1 EC2_INSTANCE_ID=i-0123456789abcdef0 \
python tools/cloudwatch_ec2.py --hours 24 --period 300 --out results/cloudwatch_ec2.json
```

It calls only `CloudWatch.GetMetricStatistics` for:

- `CPUUtilization`
- `NetworkIn`
- `NetworkOut`
- `CPUCreditBalance`
- `CPUCreditUsage`
- `StatusCheckFailed`

No mock data is created. Missing AWS credentials, missing boto3, missing IAM
permission, or denied access must be reported as an access error. The JSON result
uses `completed` only when every requested metric has datapoints, `insufficient_data`
when one or more requested metrics have no datapoints, and `failed` when a metric
query returns an API error. Exit codes are 0, 3, and 1, respectively. The IAM
policy needs read-only access to `cloudwatch:GetMetricStatistics` and should not
include EC2 mutation APIs.

Status: **implemented but not tested** because no AWS credential or EC2 instance
configuration is available in this environment.
