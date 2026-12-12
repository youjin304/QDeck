import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import qdeck_mux


class MuxTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(qdeck_mux, "_helper_path", return_value="QDeck.DisplayMux.exe"))

    def test_query_ignores_inherited_write_request(self):
        reply = {"status": "ready", "targets": ["8086:1234", "10DE:5678"],
                 "current": 0, "preferred": "auto", "token": "snapshot"}
        output = SimpleNamespace(returncode=0, stdout=json.dumps(reply).encode())
        with (patch.dict(qdeck_mux.os.environ, {"QDECK_MUX_DESTINATION": "1", "QDECK_MUX_TOKEN": "inherited"}),
              patch.object(qdeck_mux.subprocess, "run", return_value=output) as run):
            self.assertEqual(qdeck_mux.windows_mux().preferred, "auto")
            self.assertEqual(run.call_args.args[0], ["QDeck.DisplayMux.exe"])

    def test_apply_passes_confirmation_and_requires_new_detection(self):
        reply = {"status": "ready", "targets": ["8086:1234", "10DE:5678"],
                 "current": 1, "preferred": "1", "token": ""}
        output = SimpleNamespace(returncode=0, stdout=json.dumps(reply).encode())
        with patch.object(qdeck_mux.subprocess, "run", return_value=output) as run:
            result = qdeck_mux.windows_mux("1", "snapshot")
            self.assertEqual(run.call_args.args[0], ["QDeck.DisplayMux.exe", "--apply", "1", "snapshot"])
            self.assertEqual((result.status, result.current, result.token), ("ready", 1, ""))
            self.assertEqual(qdeck_mux.windows_mux().status, "ambiguous")

    def test_valid_confirmation_is_required_before_calling_windows(self):
        with patch.object(qdeck_mux.subprocess, "run") as run:
            self.assertEqual(qdeck_mux.windows_mux("1").status, "changed")
            self.assertEqual(qdeck_mux.windows_mux("unsupported-target", "snapshot").status, "changed")
        run.assert_not_called()

    def test_duplicate_gpu_identifier_is_ambiguous(self):
        reply = {"status": "ready", "targets": ["10DE:5678", "10DE:5678"],
                 "current": 0, "preferred": "0", "token": "snapshot"}
        output = SimpleNamespace(returncode=0, stdout=json.dumps(reply).encode())
        with patch.object(qdeck_mux.subprocess, "run", return_value=output):
            self.assertEqual(qdeck_mux.windows_mux().status, "ambiguous")


if __name__ == "__main__":
    unittest.main()
