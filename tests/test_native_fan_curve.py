import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from native.build import _compile, build_monitor
from qdeck_config import DEFAULT_CONFIG, MODE_ORDER, curve_speed


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class FanCurveTests(unittest.TestCase):
    def test_default_curves(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            out = Path(folder)
            monitor = build_monitor(out)
            check = _compile(out / "check.exe", [root / "tests/FanCurveSmoke.cs"],
                             [monitor, "System.Windows.Forms.dll"], True)
            lines = subprocess.check_output([check], cwd=out, timeout=15).splitlines()
        self.assertEqual(len(lines), 1928)
        results = iter(map(float, lines))
        for mode in MODE_ORDER:
            for chip in ("cpu", "gpu"):
                curve = DEFAULT_CONFIG["mode_curves"][mode][chip]
                for step in range(241):
                    temp = step / 2
                    self.assertAlmostEqual(next(results), curve_speed(curve, temp),
                                           places=10, msg=f"{mode}/{chip} at {temp}")

    def test_custom_curves_and_missing_readings(self):
        office = [(60, 38), (70, 52)]
        cases = [
            (office, 65), (office, 0), ([], 65), ([(40, 26)], 70),
            ([(38.25, 22.25), (66.5, 88)], 47.75),
            ([(40, 20), (70, 60), (70, 80)], 70),
            ([(40, 20), (40, 35), (70, 80)], 40),
            ([(40, 20), (55, 30), (55, 50), (70, 80)], 55),
            ([(40, 20), (55, 30), (55, 50), (70, 80)], 55.25),
        ]
        readings = ["missing", "NaN", "Infinity", "-Infinity"]
        rows = [" ".join([str(t), *(str(v) for point in curve for v in point)])
                for curve, t in cases]
        rows.extend(t + " 60 38 70 52" for t in readings)
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            check = _compile(Path(folder) / "cases.exe",
                             [root / "native/FanCurve.cs", root / "tests/FanCurveCases.cs"], [], True)
            lines = subprocess.check_output([check], input="\n".join(rows), text=True,
                                            cwd=folder, timeout=15).splitlines()
        self.assertEqual(float(lines[0]), 45.0)
        self.assertEqual(lines[len(cases):], ["missing"] * len(readings))
        for (curve, temp), result in zip(cases, lines):
            self.assertAlmostEqual(float(result), curve_speed(curve, temp), places=10)
