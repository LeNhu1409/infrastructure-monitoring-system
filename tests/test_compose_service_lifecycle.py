import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools import compose_service_lifecycle as lifecycle


OLD_ID = "a" * 64
NEW_ID = "b" * 64
STOPPED_ID = "c" * 64


def docker_record(container_id, service, status, project="test-project"):
    return {
        "Id": container_id,
        "Config": {
            "Labels": {
                "com.docker.compose.project": project,
                "com.docker.compose.service": service,
            }
        },
        "State": {"Status": status},
    }


class FakeDocker:
    def __init__(self, containers):
        self.containers = {item["Id"]: item for item in containers}
        self.calls = []
        self.unavailable = False

    def __call__(self, command, check=False, capture_output=False, text=False, timeout=None):
        self.calls.append(command)
        if self.unavailable:
            raise FileNotFoundError("docker daemon/CLI unavailable")
        if command[1:4] == ["compose", "ps", "--all"]:
            ids = [container_id for container_id in self.containers]
            return subprocess.CompletedProcess(command, 0, "\n".join(ids), "")
        if command[1] == "inspect":
            records = [self.containers[item] for item in command[2:]]
            return subprocess.CompletedProcess(command, 0, json.dumps(records), "")
        if command[1] == "stop":
            for container_id in command[4:]:
                self.containers[container_id]["State"]["Status"] = "exited"
            return subprocess.CompletedProcess(command, 0, "stopped", "")
        return subprocess.CompletedProcess(command, 2, "", "unexpected command")


class ComposeServiceLifecycleTests(unittest.TestCase):
    def test_snapshot_records_container_ids_states_and_running_services(self):
        docker = FakeDocker([
            docker_record(OLD_ID, "prometheus", "running"),
            docker_record(STOPPED_ID, "grafana", "exited"),
        ])
        snapshot = lifecycle.snapshot_containers("docker", docker)
        self.assertEqual(len(snapshot["containers"]), 2)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "snapshot.json"
            services = Path(directory) / "services.txt"
            lifecycle.write_snapshot(snapshot, output, services)
            self.assertEqual(
                services.read_text(encoding="utf-8"), "prometheus\n"
            )
            loaded = lifecycle.read_snapshot(output)
            with self.assertRaisesRegex(
                lifecycle.ComposeLifecycleError, "pre-existing non-running"
            ):
                lifecycle.require_existing_containers_running(loaded)

    def test_cleanup_stops_only_new_running_container_ids(self):
        docker = FakeDocker([docker_record(OLD_ID, "prometheus", "running")])
        before = lifecycle.snapshot_containers("docker", docker)
        with tempfile.TemporaryDirectory() as directory:
            snapshot_file = Path(directory) / "before.json"
            lifecycle.write_snapshot(before, snapshot_file)
            docker.containers[NEW_ID] = docker_record(NEW_ID, "grafana", "running")
            docker.containers[STOPPED_ID] = docker_record(
                STOPPED_ID, "alertmanager", "exited"
            )
            stopped = lifecycle.stop_new_containers(snapshot_file, "docker", docker)
            self.assertEqual(
                lifecycle.stop_new_containers(snapshot_file, "docker", docker), []
            )
        self.assertEqual(stopped, [NEW_ID])
        stop_call = next(call for call in docker.calls if call[1] == "stop")
        self.assertEqual(stop_call[4:], [NEW_ID])
        self.assertEqual(docker.containers[OLD_ID]["State"]["Status"], "running")
        self.assertEqual(docker.containers[STOPPED_ID]["State"]["Status"], "exited")

    def test_daemon_unavailable_is_reported_without_cleanup_attempt(self):
        docker = FakeDocker([])
        docker.unavailable = True
        with self.assertRaisesRegex(
            lifecycle.ComposeLifecycleError, "could not complete"
        ):
            lifecycle.snapshot_containers("docker", docker)
        self.assertEqual(len(docker.calls), 1)

    def test_invalid_inspect_record_fails_closed(self):
        class InvalidInspect(FakeDocker):
            def __call__(self, command, **kwargs):
                if len(command) > 1 and command[1] == "inspect":
                    self.calls.append(command)
                    return subprocess.CompletedProcess(command, 0, "[null]", "")
                return super().__call__(command, **kwargs)

        docker = InvalidInspect([docker_record(OLD_ID, "prometheus", "running")])
        with self.assertRaisesRegex(
            lifecycle.ComposeLifecycleError, "invalid container"
        ):
            lifecycle.snapshot_containers("docker", docker)

    def test_failed_stop_is_reported_if_created_container_remains_running(self):
        class StopFailure(FakeDocker):
            def __call__(self, command, **kwargs):
                if len(command) > 1 and command[1] == "stop":
                    self.calls.append(command)
                    return subprocess.CompletedProcess(command, 1, "", "stop failed")
                return super().__call__(command, **kwargs)

        docker = StopFailure([docker_record(OLD_ID, "prometheus", "running")])
        before = lifecycle.snapshot_containers("docker", docker)
        with tempfile.TemporaryDirectory() as directory:
            snapshot_file = Path(directory) / "before.json"
            lifecycle.write_snapshot(before, snapshot_file)
            docker.containers[NEW_ID] = docker_record(NEW_ID, "grafana", "running")
            with self.assertRaisesRegex(lifecycle.ComposeLifecycleError, "stop failed"):
                lifecycle.stop_new_containers(snapshot_file, "docker", docker)
        self.assertEqual(docker.containers[NEW_ID]["State"]["Status"], "running")


if __name__ == "__main__":
    unittest.main()
