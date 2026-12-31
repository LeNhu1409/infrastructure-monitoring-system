#!/usr/bin/env python3
"""Record currently running Docker Compose service names without changing them."""

import argparse
import os
import subprocess
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        result = subprocess.run(
            [os.environ.get("DOCKER_CLI", "docker"), "compose", "ps",
             "--status", "running", "--services"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"service detection could not start Docker Compose: {exc}", file=sys.stderr)
        return 127
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0:
        return result.returncode
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result.stdout, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
