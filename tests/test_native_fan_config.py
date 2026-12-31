import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from native.build import _compile, _desktop_style
from qdeck_config import ConfigStore, DEFAULT_CONFIG


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class FanCompatibilityTests(unittest.TestCase):
    def test_roundtrip(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            out = Path(folder)
            check = _compile(out / "check.exe",
                             [root / "native/FanCurve.cs", root / "native/FanConfig.cs",
                              root / "tests/FanConfigSmoke.cs",
                              _desktop_style(root / "native", out)],
                             ["System.Drawing.dll", "System.Web.Extensions.dll"], True)
            source, saved, edited = (out / n for n in ("original.json", "copy.json", "edited.json"))
            for version in (1, 3, 5, 6):
                with self.subTest(version=version):
                    data = json.loads(json.dumps(DEFAULT_CONFIG))
                    data["version"] = version
                    data["extra"] = {"foreign": True, "memo": "中文 & A"}
                    data["current_mode"] = "自定义模式"
                    data["mode_curves"]["游戏模式"]["gpu"][0] = [32, 33]
                    data["mode_curves"]["自定义模式"]["cpu"] = [
                        [115, 110], [38, 22.25], [38.25, 30], [15, -20]]
                    data["profiles"] = [{"name": "轻负载", "cpu": [[25, 18], [95, 98]],
                                         "gpu": [[42, 33.25], [66.5, 88]]}, {"name": "备用"}]
                    data["profile_index"] = 7
                    original = json.dumps(data, ensure_ascii=False).encode("utf-8")
                    source.write_bytes(original)
                    subprocess.run([check, source, saved, edited], check=True, timeout=15, cwd=out)
                    self.assertEqual(source.read_bytes(), original)
                    before, after = ConfigStore(str(source)), ConfigStore(str(saved))
                    for key in ("current_mode", "mode_curves", "profiles", "profile_index",
                                "extra", "control", "ui", "perf_mode"):
                        self.assertEqual(before.data[key], after.data[key], key)
                    changed = ConfigStore(str(edited))
                    self.assertEqual(changed.data["profiles"][-1]["name"], "更新")
                    self.assertEqual(changed.mode_curve("自定义模式", "cpu")[1], [47, 33])
                    self.assertEqual(changed.data["profiles"][-1]["gpu"],
                                     before.mode_curve("自定义模式", "gpu"))
