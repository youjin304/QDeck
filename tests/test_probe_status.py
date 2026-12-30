"""Check the actual NBFC dependency without loading a Windows hardware plugin."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from native.build import _compile


ROOT = Path(__file__).resolve().parents[1]
LPC = ROOT / "build_setup/StagWare.Hardware.LPC.dll"


@unittest.skipUnless(os.name == "nt" and LPC.is_file(), "Needs the local NBFC packaging dependency")
class ProbeStatusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        out = Path(folder.name)
        library = Path(shutil.copy2(LPC, out))
        cls.exe = _compile(out / "replay.exe", [ROOT / "tests/ProbeStatusCases.cs"], [library], True)

    def replay(self, *args):
        return subprocess.check_output([self.exe, *args], cwd=self.exe.parent, timeout=10, text=True).splitlines()

    def test_legacy_reuse_skips_output_ready_after_21_consecutive_timeouts(self):
        # Characterize the unmodified DLL, not the desired contract for a future adapter.
        rows = self.replay("session")
        self.assertEqual(len(rows), 25)
        for attempt, row in enumerate(rows, 1):
            index, ok, value, polls, reads, fresh_ok, reset_ok = row.split()
            with self.subTest(attempt=attempt):
                self.assertEqual(int(index), attempt)
                self.assertEqual(fresh_ok, "False")
                self.assertEqual(reset_ok, str(attempt == 20))
                if attempt <= 21:
                    self.assertEqual((ok, value, polls, reads), ("False", "0", "503", "0"))
                else:
                    self.assertEqual((ok, value, polls, reads), ("True", "55", "3", str(attempt - 21)))

    def test_timeout_and_valid_zero_are_distinct_only_before_public_wrapper(self):
        rows = self.replay()
        ready, busy = (row.split() for row in rows)
        # busy, legacy value, status reads, writes to fake ports, read OK, value, write OK
        self.assertEqual(ready[:2], ["False", "0"])
        self.assertEqual(ready[3:], ["3", "True", "0", "True"])
        self.assertEqual(busy, ["True", "0", "2500", "0", "False", "0", "False"])
