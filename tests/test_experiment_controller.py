import json
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1] / "experiment-controller" / "backend"
sys.path.insert(0, str(BACKEND))

import app
import evaluation_service
import experiment_service


class ControllerApiTests(unittest.TestCase):
    """HTTP tests. Popen is mocked, so no scenario can touch a VM."""

    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

        logs = tempfile.TemporaryDirectory()
        self.addCleanup(logs.cleanup)
        service = experiment_service.ExperimentService()
        patches = [
            mock.patch.object(app, "experiment_service", service),
            mock.patch.object(app, "ALLOWED_HOSTS", {f"127.0.0.1:{self.port}"}),
            mock.patch.object(app.Handler, "log_message", lambda *args: None),
            mock.patch.object(experiment_service, "LOG_DIR", Path(logs.name)),
            mock.patch.object(experiment_service.subprocess, "Popen"),
        ]
        started = [patch.start() for patch in patches]
        self.addCleanup(mock.patch.stopall)
        self.popen = started[-1]
        self.popen.return_value.poll.return_value = None

    def post(self, path, payload, headers=None):
        merged = {"Content-Type": "application/json", **(headers or {})}
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request("POST", path, json.dumps(payload), merged)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def start(self, payload=None, headers=None):
        payload = payload or {"scenario": "cpu", "duration": 300}
        return self.post("/api/experiments/start", payload, headers)[0]

    def test_valid_scenario_starts(self):
        self.assertEqual(self.start(headers={"Origin": "http://localhost:5500"}), 202)
        self.popen.assert_called_once()

    def test_non_json_content_type_is_rejected(self):
        self.assertEqual(self.start(headers={"Content-Type": "text/plain"}), 415)
        self.popen.assert_not_called()

    def test_foreign_origin_is_rejected(self):
        self.assertEqual(self.start(headers={"Origin": "http://evil.example"}), 403)
        self.popen.assert_not_called()

    def test_foreign_host_is_rejected(self):
        self.assertEqual(self.start(headers={"Host": "evil.example:8000"}), 403)
        self.popen.assert_not_called()

    def test_invalid_input_is_rejected(self):
        for payload in (
            {"scenario": "rm -rf"},
            {"scenario": "cpu", "duration": 5},
            {"scenario": "cpu", "duration": "300"},
            ["cpu"],
        ):
            with self.subTest(payload=payload):
                self.assertEqual(self.start(payload), 400)
        self.popen.assert_not_called()

    def test_second_start_conflicts(self):
        self.assertEqual(self.start(), 202)
        self.assertEqual(self.start(), 409)

    def test_stop_terminates_the_running_experiment(self):
        self.start()
        status, body = self.post("/api/experiments/stop", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["stopped"])
        self.popen.return_value.terminate.assert_called_once()

    def test_stop_from_foreign_origin_does_nothing(self):
        self.start()
        status, _ = self.post(
            "/api/experiments/stop", {}, {"Origin": "http://evil.example"}
        )
        self.assertEqual(status, 403)
        self.popen.return_value.terminate.assert_not_called()


class EvaluationTests(unittest.TestCase):
    def evaluate(self, *lines):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        log = Path(directory.name) / "events.log"
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with mock.patch.object(evaluation_service, "EVENT_LOG", log):
            return evaluation_service.get_evaluation()

    def test_spike_is_not_in_the_fault_denominator(self):
        result = self.evaluate(
            "2027-01-01T10:00:00Z INJECT scenario=cpu_high duration=300s",
            "2027-01-01T10:02:50Z DETECTED alert=HighCpuUsage detection_time=170s",
            "2027-01-01T10:06:00Z DONE scenario=cpu_high",
            "2027-01-01T11:00:00Z INJECT scenario=cpu_high duration=30s",
            "2027-01-01T11:04:00Z NOT_DETECTED alert=HighCpuUsage within 240s",
            "2027-01-01T11:04:01Z DONE scenario=cpu_high",
        )["summary"]
        self.assertEqual((result["evaluated"], result["detection_rate"]), (1, 100.0))
        self.assertEqual(result["spikes"]["verified_silent"], 1)

    def test_spike_watched_too_briefly_is_unverified(self):
        result = self.evaluate(
            "2027-01-01T11:00:00Z INJECT scenario=cpu_high duration=30s",
            "2027-01-01T11:00:30Z NOT_DETECTED alert=HighCpuUsage within 30s",
        )["summary"]
        self.assertEqual(result["spikes"]["unverified"], 1)
        self.assertEqual(result["spikes"]["verified_silent"], 0)

    def test_old_disk_alert_miss_is_counted(self):
        result = self.evaluate(
            "2026-11-11T09:50:16Z INJECT scenario=disk_full duration=420s",
            "2026-11-11T09:57:21Z NOT_DETECTED alert=DiskSpaceLow within 420s",
            "2026-11-11T09:57:25Z DONE scenario=disk_full",
        )
        self.assertEqual(result["summary"]["not_detected"], 1)
        self.assertEqual(result["experiments"][0]["observed_alert"], "DiskSpaceLow")

    def test_run_without_done_does_not_poison_the_next_one(self):
        result = self.evaluate(
            "2026-12-29T20:02:50Z INJECT scenario=disk_full duration=420s",
            "2026-12-29T20:04:12Z DETECTED alert=DiskSpaceLowSimulated detection_time=82s",
            "2026-12-29T20:11:46Z INJECT scenario=disk_full duration=420s",
            "2026-12-29T20:13:13Z DETECTED alert=DiskSpaceLowSimulated detection_time=87s",
            "2026-12-29T20:19:27Z DONE scenario=disk_full",
        )["summary"]
        self.assertEqual((result["detected"], result["ambiguous"]), (2, 0))
        self.assertEqual((result["completed"], result["incomplete"]), (1, 1))

    def test_overlapping_runs_stay_ambiguous(self):
        result = self.evaluate(
            "2027-01-01T10:00:00Z INJECT scenario=cpu_high duration=300s",
            "2027-01-01T10:01:00Z INJECT scenario=cpu_high duration=300s",
            "2027-01-01T10:03:00Z DETECTED alert=HighCpuUsage detection_time=120s",
        )["summary"]
        self.assertEqual((result["ambiguous"], result["evaluated"]), (2, 0))


if __name__ == "__main__":
    unittest.main()
