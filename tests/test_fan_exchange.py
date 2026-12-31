"""Compile the offline C# exchange independently of NBFC and all driver plugins."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from native.build import _compile


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class FanExchangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = Path(__file__).resolve().parents[1]
        cls.exe = _compile(Path(folder.name) / "exchange.exe",
                           [root / "native/FanExchange.cs", root / "tests/ReplayLink.cs",
                            root / "tests/FanExchangeCases.cs"], [], True)

    def replay(self, name):
        result = subprocess.run([self.exe, name], cwd=self.exe.parent, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_25_consecutive_output_timeouts_and_recovery(self):
        self.replay("session")

    def test_preflight_early_response_preserves_recovery_timing_and_poll_budget(self):
        self.replay("receive-timing")

    def test_verified_zero_is_not_io_failure(self):
        self.replay("zero")

    def test_late_reply_cannot_confirm_other_channel(self):
        self.replay("stale")

    def test_status_lock_and_disconnect(self):
        self.replay("faults")

    def test_submission_uncertainty_and_no_resend(self):
        self.replay("lost")

    def test_stop_between_channels_and_interrupted_recovery(self):
        self.replay("cancel")

    def test_invalid_input_never_opens_link(self):
        self.replay("invalid")
