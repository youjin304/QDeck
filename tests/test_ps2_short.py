"""Two-process timer and fallback checks. Compile out all real device I/O."""

import mmap
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time
import unittest
import uuid


@unittest.skipUnless(os.name == "nt", "Windows named mapping and .NET Framework")
class ShortTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.remove_fixture, work)
        cls.exe = Path(work.name) / "fixture.exe"
        csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([
            csc, "/nologo", "/codepage:65001", "/platform:x64", "/optimize+",
            "/define:PS2_FIXTURE", "/nowarn:0649,0169", "/main:Ps2ShortTest",
            "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll", f"/out:{cls.exe}",
            root / "tools/Ps2ShortTest.cs", root / "native/Ps2Layout.cs",
            root / "native/Ps2Protocol.cs", root / "native/Ps2Kb2Hid.cs",
            root / "native/KeyboardPolicy.cs", root / "tests/Ps2Reports.cs",
        ], cwd=root, check=True, timeout=30)

    @staticmethod
    def remove_fixture(work):
        # On a worker crash the guard signals success before its executable
        # mapping is released. Windows holds the file until process teardown.
        deadline = time.monotonic() + 4
        while True:
            try:
                work.cleanup()
                return
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.04)

    def exercise(self, fault, expected):
        name = "Local\\QDeck.Ps2.Short." + uuid.uuid4().hex
        with mmap.mmap(-1, 256, tagname=name) as data:
            result = subprocess.run([self.exe, str(fault), name], capture_output=True,
                                    timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, expected, result.stdout)
            if fault != 4:
                # Recovery can finish after the worker has exited.
                limit = time.monotonic() + 4
                while not data[96] and time.monotonic() < limit:
                    time.sleep(.01)
                self.assertEqual(struct.unpack_from("<i", data, 96)[0], 1)
            self.assertEqual(data[:2], b"\0\0")
            if fault == 0:
                self.assertIn(b"observedBlocked=True", result.stdout)
                elapsed = int(result.stdout.split(b"elapsedToClearMs=")[1].split()[0])
                self.assertGreaterEqual(elapsed, 3000)
            if fault == 5:
                self.assertIn(b"exit=-1 forced=True deadDetected=True", result.stdout)
                self.assertIn(b"observedBlocked=True disabled=True selectionReset=True", result.stdout)
                self.assertIn(b"workerRestored=0", result.stdout)
                self.assertIn(b"fallback=False finalClear=True crashRecovery=True", result.stdout)

    def test_timer(self):
        self.exercise(0, 0)

    def test_worker_exit_after_enable(self):
        self.exercise(1, 42)

    def test_lost_ack(self):
        self.exercise(2, 1)

    def test_stalled_worker(self):
        self.exercise(3, 1)

    def test_guard_exit(self):
        self.exercise(4, 0)

    def test_kill_only_parked_worker_and_check_guard_recovery(self):
        self.exercise(5, 0)
