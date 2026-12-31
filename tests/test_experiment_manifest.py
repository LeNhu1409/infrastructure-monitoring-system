import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "experiment_manifest.py"
SPEC = importlib.util.spec_from_file_location("experiment_manifest", SCRIPT)
MANIFEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MANIFEST)


class ExperimentManifestTests(unittest.TestCase):
    def test_module_result_status_is_required_to_be_recognized(self):
        with tempfile.TemporaryDirectory() as directory:
            result_file = Path(directory) / "result.json"
            result_file.write_text(json.dumps({"status": "insufficient data"}), encoding="utf-8")
            self.assertEqual(MANIFEST.classify_result_file(result_file), "insufficient_data")
            result_file.write_text(json.dumps({"status": "stopped_by_safety"}), encoding="utf-8")
            self.assertEqual(MANIFEST.classify_result_file(result_file), "stopped_by_safety")
            result_file.write_text(json.dumps({"status": "unknown"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unrecognized"):
                MANIFEST.classify_result_file(result_file)
            result_file.write_text(json.dumps({"status": "implemented"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unrecognized"):
                MANIFEST.classify_result_file(result_file)
            result_file.write_text(json.dumps({
                "status": "completed",
                "failures": [{"reason": "query failed"}],
            }), encoding="utf-8")
            self.assertEqual(MANIFEST.classify_result_file(result_file), "failed")

    def test_required_failure_and_insufficient_data_fail_experiment(self):
        for module_status in ("failed", "insufficient_data", "stopped_by_safety"):
            with self.subTest(module_status=module_status):
                data = {"modules": []}
                MANIFEST.record_module(
                    data, "required module", module_status, True, "module did not complete"
                )
                MANIFEST.finish_manifest(data, "completed")
                self.assertEqual(data["status"], "failed")
                self.assertEqual(data["modules"][0]["status"], module_status)
                self.assertEqual(data["failures"][0]["required"], True)

    def test_optional_skip_is_separate_and_does_not_fail_experiment(self):
        data = {"modules": []}
        MANIFEST.record_module(data, "optional module", "skipped", False, "not configured")
        MANIFEST.finish_manifest(data, "completed")
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["skipped_modules"][0]["status"], "skipped")
        self.assertEqual(data.get("optional_failures", []), [])

    def test_optional_insufficient_data_and_safety_stop_are_not_success(self):
        insufficient = {"modules": []}
        MANIFEST.record_module(insufficient, "capacity", "insufficient_data", False)
        MANIFEST.finish_manifest(insufficient, "completed")
        self.assertEqual(insufficient["status"], "completed_with_optional_failures")
        self.assertEqual(insufficient["optional_failures"][0]["status"], "insufficient_data")

        safety = {"modules": []}
        MANIFEST.record_module(safety, "benchmark", "stopped_by_safety", False)
        MANIFEST.finish_manifest(safety, "completed")
        self.assertEqual(safety["status"], "stopped_by_safety")

    def test_required_module_cannot_be_skipped(self):
        with self.assertRaisesRegex(ValueError, "cannot be skipped"):
            MANIFEST.record_module({}, "required module", "skipped", True)


if __name__ == "__main__":
    unittest.main()
