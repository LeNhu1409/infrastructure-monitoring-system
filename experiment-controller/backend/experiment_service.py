import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from scenario_service import build_command, get_scenario

REPO_ROOT = Path(__file__).resolve().parents[2]
SUPERVISOR = REPO_ROOT / "tools" / "process_supervisor.py"
LOG_DIR = Path(__file__).resolve().parent / "logs"


class ExperimentService:
    def __init__(self):
        self._lock = threading.RLock()
        self._process = None
        self._active = None
        self._last = None

    def _refresh_locked(self):
        if self._process is not None and self._process.poll() is not None:
            code = self._process.returncode

            if self._active:
                if self._active.get("stop_requested") and code == 143:
                    status = "stopped"
                else:
                    status = "completed" if code == 0 else "failed"

                self._active["status"] = status
                self._active["exit_code"] = code
                self._active["finished_at"] = datetime.now(timezone.utc).isoformat()
                self._last = self._active.copy()

            self._process = None
            self._active = None

    def status(self):
        with self._lock:
            self._refresh_locked()
            return {"running": self._process is not None, "active": self._active.copy() if self._active else None,
                    "last": self._last.copy() if self._last else None}

    def start(self, scenario_id, duration=None):
        with self._lock:
            self._refresh_locked()
            if self._process is not None:
                raise RuntimeError("An experiment is already running. Stop or wait for it to finish.")
            scenario = get_scenario(scenario_id)
            if duration is None:
                duration = scenario["default_duration"]
            command = build_command(scenario_id, duration)
            if not SUPERVISOR.is_file():
                raise FileNotFoundError(f"Process supervisor not found: {SUPERVISOR}")

            LOG_DIR.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            log_path = LOG_DIR / f"{scenario_id}-{stamp}.log"
            status_path = LOG_DIR / f"{scenario_id}-{stamp}.status"
            # The CPU script watches for at least 240s even on a short spike.
            timeout = max(duration, 240) + 390
            supervisor_command = [
                sys.executable, str(SUPERVISOR), "--timeout", str(timeout),
                "--log", str(log_path), "--status-file", str(status_path), "--", *command,
            ]
            env = os.environ.copy()
            env.setdefault("PROM_URL", "http://localhost:9090")
            process = subprocess.Popen(
                supervisor_command,
                cwd=str(REPO_ROOT),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            now = datetime.now(timezone.utc).isoformat()
            self._process = process
            self._active = {
                "scenario_id": scenario_id,
                "scenario_name": scenario["name"],
                "target": scenario["target"],
                "alert": scenario["alert"],
                "duration": duration,
                "status": "running",
                "started_at": now,
                "log_file": str(log_path),
            }
            return self._active.copy()

    def stop(self):
        with self._lock:
            self._refresh_locked()

            if self._process is None:
                return {
                    "stopped": False,
                    "message": "No experiment is running."
                }

            process = self._process

            if self._active:
                self._active["stop_requested"] = True

            try:
                process.terminate()
            except ProcessLookupError:
                pass

        try:
            process.wait(timeout=100)
        except subprocess.TimeoutExpired:
            return {
                "stopped": False,
                "message": (
                    "Stop is taking longer than expected. "
                    "Supervisor is still running."
                )
            }

        with self._lock:
            self._refresh_locked()

        return {
            "stopped": True,
            "message": (
                "Supervisor stopped. Check scenario events for RECOVER "
                "and DONE to confirm cleanup."
            )
        }


experiment_service = ExperimentService()
