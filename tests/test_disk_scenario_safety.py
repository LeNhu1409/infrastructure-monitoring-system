import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HELPER_PATH = ROOT / "vagrant" / "provision" / "disk_scenario_safety.py"
LIFECYCLE_PATH = ROOT / "scenarios" / "vm" / "disk_scenario_lifecycle.sh"
def bash_path(path):
    value = Path(path).resolve().as_posix()

    if sys.platform == "win32" and len(value) >= 3 and value[1:3] == ":/":
        return f"/mnt/{value[0].lower()}{value[2:]}"

    return value
sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location("disk_scenario_safety", HELPER_PATH)
SAFETY = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SAFETY
SPEC.loader.exec_module(SAFETY)


class FakeCommandRunner:
    def __init__(self, mountpoint):
        self.mountpoint = str(mountpoint)
        self.mounted_source = None
        self.loop_backings = {}
        self.fail_on = None
        self.interrupt_on = None
        self.commands = []

    def __call__(self, command, check=False, capture_output=False, text=False):
        self.commands.append(command)
        name = command[0]
        stdout = ""
        status = 0
        if name == "mkfs.ext4":
            pass
        elif name == "mount":
            self.mounted_source = "/dev/loop-test"
            self.loop_backings[self.mounted_source] = command[-2]
        elif name == "fallocate":
            if self.interrupt_on == name:
                raise KeyboardInterrupt("mock interruption")
            if self.fail_on == name:
                status = 1
        elif name == "findmnt":
            if "--mountpoint" in command:
                stdout = self.mounted_source or ""
                status = 0 if self.mounted_source else 1
            elif "--source" in command:
                device = command[-1]
                stdout = self.mountpoint if self.mounted_source == device else ""
                status = 0 if stdout else 1
        elif name == "losetup":
            if command[-1] in self.loop_backings and "BACK-FILE" in command:
                if "--associated" not in command:
                    stdout = self.loop_backings[command[-1]]
                else:
                    image = command[-1]
                    stdout = "\n".join(
                        f"{device} {backing}"
                        for device, backing in self.loop_backings.items()
                        if backing == image
                    )
            elif "--associated" in command:
                image = command[-1]
                stdout = "\n".join(
                    f"{device} {backing}"
                    for device, backing in self.loop_backings.items()
                    if backing == image
                )
            elif "--detach" in command:
                device = command[-1]
                self.loop_backings.pop(device, None)
            else:
                status = 1
        elif name == "umount":
            self.mounted_source = None
            self.loop_backings.clear()
        else:
            status = 1

        if self.fail_on == name:
            status = 1
        return subprocess.CompletedProcess(command, status, stdout, "")


class DiskScenarioSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.paths = SAFETY.ResourcePaths(
            lock=root / "lock",
            mountpoint=root / "mount",
            image=root / "image.img",
            metric=root / "node-exporter" / "hkdn_disk.prom",
        )
        self.paths.metric.parent.mkdir()
        self.runner = FakeCommandRunner(self.paths.mountpoint)
        self.run_id = "test-run-123"

    def tearDown(self):
        self.temporary.cleanup()

    def prepare(self):
        SAFETY.claim_resources(self.run_id, self.paths)
        SAFETY.prepare_resources(
            self.run_id, self.paths, self.runner, image_size_bytes=4096
        )

    def test_successful_setup_cleans_only_owned_resources(self):
        self.prepare()
        self.assertTrue(self.paths.image.exists())
        self.assertTrue(self.paths.metric.exists())
        SAFETY.cleanup_resources(self.run_id, self.paths, self.runner)
        self.assertFalse(self.paths.image.exists())
        self.assertFalse(self.paths.mountpoint.exists())
        self.assertFalse(self.paths.metric.exists())
        self.assertFalse(self.paths.lock.exists())

    def test_failure_during_setup_cleans_owned_partial_image(self):
        SAFETY.claim_resources(self.run_id, self.paths)
        self.runner.fail_on = "mkfs.ext4"
        with self.assertRaises(SAFETY.SafetyError):
            SAFETY.prepare_resources(
                self.run_id, self.paths, self.runner, image_size_bytes=4096
            )
        self.assertFalse(self.paths.image.exists())
        self.assertFalse(self.paths.lock.exists())

    def test_interruption_during_fill_unmounts_and_cleans_owned_resources(self):
        SAFETY.claim_resources(self.run_id, self.paths)
        self.runner.interrupt_on = "fallocate"
        with self.assertRaises(KeyboardInterrupt):
            SAFETY.prepare_resources(
                self.run_id, self.paths, self.runner, image_size_bytes=4096
            )
        self.assertFalse(self.paths.image.exists())
        self.assertFalse(self.paths.mountpoint.exists())
        self.assertFalse(self.paths.metric.exists())
        self.assertFalse(self.paths.lock.exists())
        self.assertTrue(any(command[0] == "umount" for command in self.runner.commands))

    def test_preexisting_resources_are_refused_and_preserved(self):
        for resource in (self.paths.image, self.paths.mountpoint, self.paths.metric):
            with self.subTest(resource=resource):
                if resource == self.paths.mountpoint:
                    resource.mkdir()
                else:
                    resource.write_text("pre-existing", encoding="utf-8")
                with self.assertRaises(SAFETY.SafetyError):
                    SAFETY.claim_resources(self.run_id, self.paths)
                self.assertTrue(resource.exists())
                self.assertFalse(self.paths.lock.exists())
                if resource == self.paths.mountpoint:
                    resource.rmdir()
                else:
                    resource.unlink()

    def test_replaced_image_is_never_deleted_or_unmounted(self):
        self.prepare()
        self.paths.image.unlink()
        self.paths.image.write_text("not the scenario image", encoding="utf-8")
        with self.assertRaisesRegex(SAFETY.SafetyError, "ownership cannot be verified"):
            SAFETY.cleanup_resources(self.run_id, self.paths, self.runner)
        self.assertTrue(self.paths.image.exists())
        self.assertTrue(self.paths.metric.exists())
        self.assertFalse(any(command[0] == "umount" for command in self.runner.commands))

    def test_cleanup_is_idempotent(self):
        self.prepare()
        SAFETY.cleanup_resources(self.run_id, self.paths, self.runner)
        SAFETY.cleanup_resources(self.run_id, self.paths, self.runner)
        self.assertFalse(self.paths.lock.exists())

    @unittest.skipUnless(shutil.which("bash"), "Bash is required for trap test")
    def test_term_signal_runs_cleanup_once(self):
        marker = Path(self.temporary.name) / "cleanup-called"
        script = (
            f"source '{bash_path(LIFECYCLE_PATH)}'; "
            f"cleanup_test() {{ printf x >> '{bash_path(marker)}'; }}; "
            "scenario_install_cleanup_traps cleanup_test; kill -TERM \"$$\""
        )
        result = subprocess.run(
            [shutil.which("bash"), "-c", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertEqual(marker.read_text(encoding="ascii"), "x")


if __name__ == "__main__":
    unittest.main()
