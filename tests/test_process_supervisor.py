import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SUPERVISOR = ROOT / "tools" / "process_supervisor.py"

# Parent starts a grandchild, records both PIDs, then waits: a two-level process tree.
TREE_CODE = (
    "import os, subprocess, sys, time; "
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
    "tmp = sys.argv[1] + '.tmp'; "
    "open(tmp, 'w').write(f'{os.getpid()} {child.pid}'); "
    "os.replace(tmp, sys.argv[1]); "
    "child.wait()"
)


def is_alive(pid):
    if os.name == "nt":
        # os.kill(pid, 0) is not a harmless probe on Windows, so ask the kernel.
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A killed process that nobody has reaped yet (zombie) is not running.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return True
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


class ProcessSupervisorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.log = self.directory / "supervisor.log"
        self.status = self.directory / "supervisor.status"
        self.pids = self.directory / "tree.pids"

    def supervisor(self, timeout, *command):
        return [
            sys.executable, str(SUPERVISOR), "--timeout", str(timeout),
            "--log", str(self.log), "--status-file", str(self.status), "--", *command,
        ]

    def assert_tree_stopped(self):
        pids = [int(value) for value in self.pids.read_text().split()]
        deadline = time.time() + 5
        while any(is_alive(pid) for pid in pids) and time.time() < deadline:
            time.sleep(0.05)
        survivors = [pid for pid in pids if is_alive(pid)]
        for pid in survivors:  # do not leave strays behind when the test fails
            os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        self.assertEqual(survivors, [], "processes survived the supervisor")

    def test_timeout_stops_the_whole_tree(self):
        command = self.supervisor(3, sys.executable, "-c", TREE_CODE, str(self.pids))
        result = subprocess.run(command, cwd=ROOT, timeout=20)
        self.assertEqual(result.returncode, 124)
        self.assertEqual(self.status.read_text().strip(), "124")
        self.assertIn("TIMEOUT after", self.log.read_text(encoding="utf-8"))
        self.assert_tree_stopped()

    def test_interruption_stops_the_whole_tree(self):
        command = self.supervisor(20, sys.executable, "-c", TREE_CODE, str(self.pids))
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        process = subprocess.Popen(command, cwd=ROOT, creationflags=flags)
        try:
            deadline = time.time() + 10
            while not self.pids.exists() and time.time() < deadline:
                time.sleep(0.05)
            self.assertTrue(self.pids.exists(), "supervised tree did not start")
            sent = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM
            process.send_signal(sent)
            expected = 128 + signal.SIGBREAK if os.name == "nt" else 143
            self.assertEqual(process.wait(timeout=10), expected)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
        self.assertIn("INTERRUPTED by signal", self.log.read_text(encoding="utf-8"))
        self.assert_tree_stopped()

    def test_child_exit_status_is_preserved(self):
        command = self.supervisor(10, sys.executable, "-c", "import sys; sys.exit(7)")
        result = subprocess.run(command, cwd=ROOT, timeout=20)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(self.status.read_text().strip(), "7")


if __name__ == "__main__":
    unittest.main()
