#!/usr/bin/env python3
"""Compare measured benchmark JSON run records."""

import argparse
import glob
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", default="results/benchmarks")
    parser.add_argument("--out", default="results/benchmark_comparison.json")
    args = parser.parse_args()

    records = []
    for path in sorted(glob.glob(str(Path(args.directory) / "*.json"))):
        try:
            record = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(record, dict) and "run_id" in record:
                records.append(record)
        except json.JSONDecodeError:
            continue

    result = {
        "status": "insufficient data" if len(records) < 2 else "compared",
        "run_count": len(records),
        "runs": [
            {
                "run_id": record["run_id"],
                "profile": record["profile"],
                "started_at": record.get("started_at"),
                "finished_at": record.get("finished_at"),
                "runs": record.get("runs", []),
                "recovery_time_seconds": record.get("recovery_time_seconds"),
            }
            for record in records
        ],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
