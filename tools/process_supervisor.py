#!/usr/bin/env python3
"""Run one command with a deadline and terminate its complete process tree."""

import argparse
import ctypes
import os
import re
import signal
import shutil
import subprocess
import sys
import time
from pathlib import Path


_requested_signal = None


if os.name == "nt":
    from ctypes import wintypes

    class _JobBasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _JobExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JobBasicLimitInformation),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


def _normalize_windows_argument(value):
    if os.name != "nt":
        return value
    match = re.match(r"^/([A-Za-z])/(.*)$", value)
    if not match:
        return value
    remainder = match.group(2).replace("/", "\\")
    return f"{match.group(1).upper()}:\\{remainder}"


def _write_status(path, status):
    if not path:
        return
    try:
        status_path = Path(_normalize_windows_argument(path))
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(f"{status}\n", encoding="ascii")
    except OSError as exc:
        print(f"could not write supervisor status file: {exc}", file=sys.stderr)


def _capture_signal(signum, _frame):
    global _requested_signal
    _requested_signal = signum


def _create_windows_job(process):
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None

    limits = _JobExtendedLimitInformation()
    limits.BasicLimitInformation.LimitFlags = 0x2000
    kernel32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
    )
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    configured = kernel32.SetInformationJobObject(
        job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
    )
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    assigned = configured and kernel32.AssignProcessToJobObject(
        job, wintypes.HANDLE(process._handle)
    )
    if not assigned:
        _close_windows_job(job)
        return None
    return job


def _close_windows_job(job_handle):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle(job_handle)


def _send_tree_signal(process, signum, job_handle=None):
    if os.name == "nt":
        if job_handle:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
            kernel32.TerminateJobObject.restype = wintypes.BOOL
            kernel32.TerminateJobObject(job_handle, 128 + int(signum))
            return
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


def stop_process_tree(process, grace_seconds=90.0, job_handle=None):
    """Stop the complete process tree and reap the supervised process."""

    if os.name == "nt":
        if process.poll() is not None:
            return

        try:
            process.send_signal(signal.SIGTERM)
        except ProcessLookupError:
            return

        deadline = time.monotonic() + grace_seconds

        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)

        if process.poll() is None:
            _send_tree_signal(process, signal.SIGKILL, job_handle)

    else:
        # Send SIGTERM to the entire process group, not only its leader.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

        deadline = time.monotonic() + grace_seconds

        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)

        # The group leader may have exited while descendants are still alive.
        # Always force-clean the group after the grace period or leader exit.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--status-file")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command and args.command[0] == "--" else args.command
    if args.timeout <= 0 or not command:
        parser.error("--timeout must be positive and a command is required")

    args.log = _normalize_windows_argument(args.log)
    args.status_file = (
        _normalize_windows_argument(args.status_file) if args.status_file else None
    )
    command = [_normalize_windows_argument(value) for value in command]
    if os.name == "nt":
        command[0] = shutil.which(command[0]) or command[0]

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
            job_handle = _create_windows_job(process)
            deadline = time.monotonic() + args.timeout
            while process.poll() is None:
                if _requested_signal is not None:
                    stop_process_tree(process, job_handle=job_handle)
                    output.write(
                        f"INTERRUPTED by signal {_requested_signal}\n".encode("utf-8")
                    )
                    output.flush()
                    status = 128 + _requested_signal
                    _write_status(args.status_file, status)
                    if job_handle:
                        _close_windows_job(job_handle)
                    return status
                if time.monotonic() >= deadline:
                    stop_process_tree(process, job_handle=job_handle)
                    output.write(
                        f"TIMEOUT after {args.timeout:g}s\n".encode("utf-8")
                    )
                    output.flush()
                    _write_status(args.status_file, 124)
                    if job_handle:
                        _close_windows_job(job_handle)
                    return 124
                time.sleep(0.05)
            status = process.returncode
            if status < 0:
                status = 128 + abs(status)
            _write_status(args.status_file, status)
            if job_handle:
                _close_windows_job(job_handle)
            return status
    except OSError as exc:
        print(f"process supervisor could not start command: {exc}", file=sys.stderr)
        _write_status(args.status_file, 127)
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
