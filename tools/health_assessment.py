#!/usr/bin/env python3
"""Assess health from metric evidence without an arbitrary score."""

import argparse
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


EXPRESSIONS = {
    "probe_nginx": 'probe_success{job="blackbox-http",service="nginx"}',
    "probe_api": 'probe_success{job="blackbox-http",service="api"}',
    "cpu": '100 - avg by (host) (rate(node_cpu_seconds_total{job="node",mode="idle"}[5m])) * 100',
    "memory": '(1 - node_memory_MemAvailable_bytes{job="node"} / node_memory_MemTotal_bytes{job="node"}) * 100',
}
UPSTREAM_REPORT_NAMES = ("readiness", "capacity", "slo")
REQUIRED_READINESS_METRICS = ("cpu", "memory", "disk", "network")
REQUIRED_SLO_SERVICES = ("nginx", "api")


def query(prom, expression):
    url = prom.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    with urllib.request.urlopen(url, timeout=20) as response:
        data = json.load(response)
    if data.get("status") != "success":
        raise RuntimeError(data.get("error", "Prometheus query failed"))
    return data["data"]["result"]


def assess_value(name, value):
    if not math.isfinite(value):
        raise ValueError("metric value is not finite")
    if name.startswith("probe"):
        if value not in (0, 1):
            raise ValueError("probe_success must be 0 or 1")
        status = "Healthy" if value == 1 else "Critical"
        reason = "Probe success=1" if value == 1 else "Probe success=0"
        actions = ["No action"] if value == 1 else [
            "Check service process, network and recent logs"
        ]
    elif name == "cpu":
        status = "Critical" if value > 90 else "Warning" if value > 70 else "Healthy"
        reason = f"CPU observed at {value:.2f}%"
        actions = ["Investigate runaway process and scale capacity"] if status != "Healthy" else ["No action"]
    else:
        status = "Critical" if value > 90 else "Warning" if value > 80 else "Healthy"
        reason = f"Memory observed at {value:.2f}%"
        actions = ["Identify memory pressure and scale capacity"] if status != "Healthy" else ["No action"]
    return status, reason, actions


def load_upstream_report(path):
    try:
        report = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, str(exc)
    if not isinstance(report, dict):
        return None, "report JSON root must be an object"
    return report, None


def _upstream_result(name, report, error=None):
    if error:
        return {"status": "failed", "reason": f"Cannot load {name} report: {error}"}
    if report is None:
        return {"status": "insufficient_data", "reason": f"Missing {name} report"}
    if not isinstance(report, dict):
        return {"status": "failed", "reason": f"{name} report must be a JSON object"}

    raw_status = report.get("status")
    failures = report.get("failures", [])
    if not isinstance(failures, list):
        return {"status": "failed", "reason": f"{name} report failures must be a list"}
    if raw_status == "failed":
        return {"status": "failed", "reason": f"{name} report status is failed"}
    if raw_status in ("insufficient_data", "skipped", "stopped_by_safety"):
        if any(
            not isinstance(item, dict)
            or item.get("status") not in ("insufficient_data", "skipped", "stopped_by_safety")
            for item in failures
        ):
            return {
                "status": "failed",
                "reason": f"{name} report contains a failed or malformed failure record",
            }
        return {
            "status": "insufficient_data",
            "reason": f"{name} report status is {raw_status}",
        }
    if raw_status != "completed":
        return {
            "status": "failed",
            "reason": f"{name} report has invalid or failed status: {raw_status!r}",
        }
    if failures:
        return {"status": "failed", "reason": f"{name} report contains failures"}

    result = {"status": "completed", "reason": "Validated completed report"}
    if name == "readiness":
        targets = report.get("targets")
        if not isinstance(targets, list) or not targets:
            return {"status": "insufficient_data", "reason": "readiness report has no target evidence"}
        targets_down = report.get("targets_down", [])
        if not isinstance(targets_down, list):
            return {"status": "failed", "reason": "readiness targets_down must be a list"}
        if targets_down or any(
            not isinstance(target, dict) or target.get("health") != "up"
            for target in targets
        ):
            return {"status": "failed", "reason": "readiness report includes DOWN targets"}
        if report.get("missing_metrics") or report.get("insufficient_historical_data"):
            return {
                "status": "insufficient_data",
                "reason": "readiness report includes missing or insufficient metrics",
            }
        node_instances = {
            target.get("instance")
            for target in targets
            if isinstance(target, dict)
            and target.get("job") == "node"
            and target.get("instance")
        }
        if not node_instances:
            return {"status": "insufficient_data", "reason": "readiness report has no Node Exporter targets"}
        metrics = report.get("metrics")
        if not isinstance(metrics, dict):
            return {"status": "failed", "reason": "readiness report metrics must be an object"}
        for metric in REQUIRED_READINESS_METRICS:
            summary = metrics.get(metric)
            if not isinstance(summary, dict):
                return {
                    "status": "insufficient_data",
                    "reason": f"readiness report is missing {metric} evidence",
                }
            if summary.get("status") != "present":
                status = (
                    "insufficient_data"
                    if summary.get("status") in ("missing", "insufficient_data")
                    else "failed"
                )
                return {
                    "status": status,
                    "reason": f"readiness {metric} status is {summary.get('status')!r}",
                }
            coverage = summary.get("coverage_per_instance")
            if not isinstance(coverage, dict) or not coverage:
                return {
                    "status": "insufficient_data",
                    "reason": f"readiness {metric} report has no per-instance coverage",
                }
            if set(coverage) != node_instances:
                return {
                    "status": "insufficient_data",
                    "reason": f"readiness {metric} coverage does not match Node Exporter targets",
                }
            for instance_coverage in coverage.values():
                if not isinstance(instance_coverage, dict):
                    return {"status": "failed", "reason": "readiness coverage entry is malformed"}
                if instance_coverage.get("status") != "present":
                    return {
                        "status": "insufficient_data",
                        "reason": f"readiness {metric} has insufficient instance coverage",
                    }
                try:
                    sample_count = float(instance_coverage["sample_count"])
                    minimum_samples = float(instance_coverage["minimum_samples_required"])
                    sample_coverage = float(instance_coverage["sample_coverage"])
                    time_coverage = float(instance_coverage["time_span_coverage"])
                    required_coverage = float(instance_coverage["required_coverage"])
                except (KeyError, TypeError, ValueError):
                    return {"status": "failed", "reason": "readiness coverage values are malformed"}
                values = (
                    sample_count, minimum_samples, sample_coverage,
                    time_coverage, required_coverage,
                )
                if not all(math.isfinite(value) for value in values):
                    return {"status": "failed", "reason": "readiness coverage values are non-finite"}
                if (
                    sample_count < 0
                    or minimum_samples < 1
                    or not sample_count.is_integer()
                    or not minimum_samples.is_integer()
                    or not 0 < required_coverage <= 1
                    or not 0 <= sample_coverage <= 1
                    or not 0 <= time_coverage <= 1
                ):
                    return {"status": "failed", "reason": "readiness coverage values are out of range"}
                if (
                    sample_count < minimum_samples
                    or sample_coverage < required_coverage
                    or time_coverage < required_coverage
                ):
                    return {
                        "status": "insufficient_data",
                        "reason": f"readiness {metric} does not meet its coverage threshold",
                    }
    elif name == "capacity":
        metrics = report.get("metrics")
        if not isinstance(metrics, dict) or not metrics:
            return {"status": "insufficient_data", "reason": "capacity report has no metric evidence"}
        series_statuses = []
        for metric_report in metrics.values():
            if not isinstance(metric_report, dict):
                return {"status": "failed", "reason": "capacity metric report is malformed"}
            if metric_report.get("status") == "failed":
                return {"status": "failed", "reason": "capacity report contains a failed metric"}
            series = metric_report.get("series")
            if not isinstance(series, list):
                return {"status": "failed", "reason": "capacity metric series must be a list"}
            if any(
                item.get("status") == "forecasted"
                and (not isinstance(item.get("forecast"), list) or not item["forecast"])
                for item in series if isinstance(item, dict)
            ):
                return {"status": "failed", "reason": "capacity forecast series has no forecast values"}
            for item in series:
                if isinstance(item, dict) and item.get("status") == "forecasted":
                    for point in item["forecast"]:
                        if not isinstance(point, dict) or not isinstance(
                            point.get("timestamp"), str
                        ):
                            return {"status": "failed", "reason": "capacity forecast point is malformed"}
                        try:
                            forecast_value = float(point["value"])
                        except (KeyError, TypeError, ValueError):
                            return {"status": "failed", "reason": "capacity forecast value is malformed"}
                        if not math.isfinite(forecast_value):
                            return {"status": "failed", "reason": "capacity forecast value is non-finite"}
            series_statuses.extend(
                item.get("status") for item in series if isinstance(item, dict)
            )
            if any(not isinstance(item, dict) for item in series):
                return {"status": "failed", "reason": "capacity series entry is malformed"}
        if not series_statuses:
            return {"status": "insufficient_data", "reason": "capacity report has no forecast series"}
        if any(status == "invalid data" for status in series_statuses):
            return {"status": "failed", "reason": "capacity report contains invalid series"}
        if any(status == "insufficient data" for status in series_statuses):
            return {"status": "insufficient_data", "reason": "capacity report has insufficient history"}
        if not all(status == "forecasted" for status in series_statuses):
            return {"status": "failed", "reason": "capacity report contains an unknown series status"}
    elif name == "slo":
        services = report.get("services")
        if not isinstance(services, dict):
            return {"status": "failed", "reason": "SLO report services must be an object"}
        severities = {}
        for service in REQUIRED_SLO_SERVICES:
            service_report = services.get(service)
            if not isinstance(service_report, dict):
                return {
                    "status": "insufficient_data",
                    "reason": f"SLO report is missing {service} evidence",
                }
            if service_report.get("status") != "completed":
                status = (
                    "insufficient_data"
                    if service_report.get("status") == "insufficient_data"
                    else "failed"
                )
                return {
                    "status": status,
                    "reason": f"SLO {service} status is {service_report.get('status')!r}",
                }
            try:
                availability = float(service_report["sli_availability_percent"])
                slo_target = float(service_report["slo_percent"])
            except (KeyError, TypeError, ValueError):
                return {
                    "status": "failed",
                    "reason": f"SLO {service} availability or target evidence is missing or invalid",
                }
            if (
                not math.isfinite(availability)
                or not math.isfinite(slo_target)
                or not 0 <= availability <= 100
                or not 0 <= slo_target <= 100
            ):
                return {
                    "status": "failed",
                    "reason": f"SLO {service} availability or target is outside 0-100%",
                }
            severity = service_report.get("slo_status")
            if severity not in ("Healthy", "Warning", "Critical"):
                return {
                    "status": "insufficient_data",
                    "reason": f"SLO {service} has no conclusive SLO assessment",
                }
            if severity in ("Healthy", "Critical") and (
                (availability >= slo_target) != (severity == "Healthy")
            ):
                return {
                    "status": "failed",
                    "reason": f"SLO {service} assessment conflicts with measured availability",
                }
            severities[service] = severity
        result["slo_assessments"] = severities
    return result


def build_report(prom, query_fn=None, upstream_reports=None, upstream_errors=None):
    query_fn = query_fn or query
    upstream_errors = upstream_errors or {}
    checks = []
    for name, expression in EXPRESSIONS.items():
        try:
            results = query_fn(prom, expression)
            if not results:
                checks.append({
                    "name": name,
                    "status": "insufficient_data",
                    "reason": "No metric sample",
                    "actions": ["Verify Prometheus target and scrape history"],
                    "evidence": expression,
                })
                continue
            for item in results:
                try:
                    value = float(item["value"][1])
                    status, reason, actions = assess_value(name, value)
                    checks.append({
                        "name": name,
                        "labels": item.get("metric", {}),
                        "status": status,
                        "reason": reason,
                        "actions": actions,
                        "evidence": expression,
                        "value": value,
                    })
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    checks.append({
                        "name": name,
                        "labels": item.get("metric", {}),
                        "status": "failed",
                        "reason": f"Invalid metric evidence: {exc}",
                        "actions": ["Check Prometheus metric values and query configuration"],
                        "evidence": expression,
                    })
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            checks.append({
                "name": name,
                "status": "failed",
                "reason": f"Metric query failed: {exc}",
                "actions": ["Check Prometheus reachability and metric configuration"],
                "evidence": expression,
            })

    statuses = [check["status"] for check in checks]
    upstream_results = None
    if upstream_reports is not None:
        upstream_results = {
            name: _upstream_result(
                name, upstream_reports.get(name), upstream_errors.get(name)
            )
            for name in UPSTREAM_REPORT_NAMES
        }
    all_statuses = statuses + (
        [item["status"] for item in upstream_results.values()]
        if upstream_results is not None else []
    )
    if "failed" in all_statuses:
        status = "failed"
    elif "insufficient_data" in all_statuses:
        status = "insufficient_data"
    else:
        status = "completed"

    severity_order = {"Healthy": 0, "Warning": 1, "Critical": 2}
    assessed = [item for item in statuses if item in severity_order]
    slo_assessments = []
    if upstream_results is not None:
        slo_result = upstream_results["slo"]
        if slo_result["status"] == "completed":
            slo_assessments = list(slo_result.get("slo_assessments", {}).values())
    assessed.extend(slo_assessments)
    if status != "completed" or len([item for item in statuses if item in severity_order]) != len(checks):
        assessment = "Unknown"
    else:
        assessment = max(assessed, key=severity_order.get)
    actions = list(dict.fromkeys(
        action
        for check in checks
        for action in check["actions"]
        if action != "No action"
    ))
    if assessment == "Healthy":
        actions = ["No action"]
    elif assessment == "Unknown":
        actions = list(dict.fromkeys(actions + ["Restore missing or invalid metric evidence before assessing health"]))
    if upstream_results is not None:
        for name, result in upstream_results.items():
            if result["status"] != "completed":
                actions.append(f"Resolve {name} upstream report: {result['reason']}")
        if any(value in ("Warning", "Critical") for value in slo_assessments):
            actions.append("Review SLO error budgets for services below their targets")
        if assessment == "Healthy" and not any(
            result["status"] != "completed" for result in upstream_results.values()
        ) and not any(value in ("Warning", "Critical") for value in slo_assessments):
            actions = ["No action"]

    report = {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "prometheus": prom,
        "status": status,
        "assessment": assessment,
        "assessment_mode": "integrated" if upstream_results is not None else "health_metrics_only",
        "assessment_scope": (
            "Health metrics and readiness, capacity, and SLO reports"
            if upstream_results is not None
            else "Health metrics only; upstream reports were not included"
        ),
        "checks": checks,
        "recommended_actions": actions,
    }
    if upstream_results is not None:
        report["upstream_reports"] = upstream_results
    return report


def exit_code_for_status(status):
    return {"completed": 0, "failed": 1, "insufficient_data": 3}.get(status, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prom", default="http://localhost:9090")
    parser.add_argument("--out", default="results/health.json")
    parser.add_argument("--readiness-report")
    parser.add_argument("--capacity-report")
    parser.add_argument("--slo-report")
    args = parser.parse_args()

    report_paths = {
        "readiness": args.readiness_report,
        "capacity": args.capacity_report,
        "slo": args.slo_report,
    }
    upstream_reports = None
    upstream_errors = {}
    if any(path is not None for path in report_paths.values()):
        upstream_reports = {}
        for name, path in report_paths.items():
            if path is not None:
                upstream_reports[name], error = load_upstream_report(path)
                if error:
                    upstream_errors[name] = error
    report = build_report(
        args.prom,
        upstream_reports=upstream_reports,
        upstream_errors=upstream_errors,
    )
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return exit_code_for_status(report["status"])


if __name__ == "__main__":
    raise SystemExit(main())
