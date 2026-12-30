"""Exercise the managed PawnIO contract using only in-memory EC ports."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from native.build import _compile


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class PawnIoFanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = Path(__file__).resolve().parents[1]
        cls.exe = _compile(Path(folder.name) / "pawnio-replay.exe",
                           [root / "native/FanExchange.cs", root / "native/PawnIoFanLink.cs",
                            root / "tests/PawnIoReplay.cs", root / "tests/PawnIoFanCases.cs"], [], True)

    def replay(self, case):
        result = subprocess.run([self.exe, case], cwd=self.exe.parent, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_port_sequence_shapes_and_dual_readback(self):
        self.replay("sequence")

    def test_missing_or_failed_read_never_becomes_zero(self):
        self.replay("reads")

    def test_failure_at_each_write_phase(self):
        self.replay("writes")

    def test_final_status_is_checked_before_unlock(self):
        self.replay("completion")

    def test_system_event_or_burst_yields_before_new_command(self):
        self.replay("system")

    def test_single_missing_final_status_preserves_original_limit(self):
        self.replay("missing")

    def test_second_fault_or_missing_intermediate_status_blocks_recovery(self):
        self.replay("second")

    def test_cancelled_receive_finishes_only_the_selected_read(self):
        self.replay("cancel-read")

    def test_late_data_does_not_cross_channels(self):
        self.replay("late")

    def test_contention_and_abandoned_mutex(self):
        self.replay("gate")

    def test_cancel_before_final_byte(self):
        self.replay("cancel")
