#!/usr/bin/env python3
"""Run one command with a deadline and terminate its complete process tree."""

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


_requested_signal = None


def _capture_signal(signum, _frame):
    global _requested_signal
    _requested_signal = signum


def _send_tree_signal(process, signum):
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            if process.poll() is None:
                process.kill()
        return
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass


def stop_process_tree(process, grace_seconds=1.0):
    _send_tree_signal(process, signal.SIGTERM)
    deadline = time.monotonic() + grace_seconds
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if os.name != "nt":
        _send_tree_signal(process, signal.SIGKILL)
    elif process.poll() is None:
        _send_tree_signal(process, signal.SIGKILL)
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command and args.command[0] == "--" else args.command
    if args.timeout <= 0 or not command:
        parser.error("--timeout must be positive and a command is required")

    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    watched_signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        watched_signals.append(signal.SIGHUP)
    if hasattr(signal, "SIGBREAK"):
        watched_signals.append(signal.SIGBREAK)
    for signum in watched_signals:
        signal.signal(signum, _capture_signal)

    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    try:
        with log_path.open("ab") as output:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                creationflags=creationflags,
            )
            deadline = time.monotonic() + args.timeout
            while process.poll() is None:
                if _requested_signal is not None:
                    stop_process_tree(process)
                    output.write(
                        f"INTERRUPTED by signal {_requested_signal}\n".encode("utf-8")
                    )
                    output.flush()
                    return 128 + _requested_signal
                if time.monotonic() >= deadline:
                    stop_process_tree(process)
                    output.write(
                        f"TIMEOUT after {args.timeout:g}s\n".encode("utf-8")
                    )
                    return 124
                time.sleep(0.05)
            return process.returncode
    except OSError as exc:
        print(f"process supervisor could not start command: {exc}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
