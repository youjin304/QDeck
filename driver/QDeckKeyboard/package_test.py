"""No driver calls. Exercise INF binding restrictions and uninstall audit rules."""
import tempfile
import unittest
from pathlib import Path
from audit_lab import EXTENSION, issues, published
from package_lab import select, render


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.key = dict(primary=r"HID\VEN_TEST&DEV_1234&COL01", parent=r"ACPI\TEST1234\1",
                        role="typing", local=True, policy=1, problem=0, count=1)
        self.second = dict(self.key, primary=r"HID\VEN_TEST&DEV_1234&COL02")
        self.usb = dict(self.key, primary=r"HID\VID_1234&PID_5678", parent=r"USB\VID_1234\1",
                        local=False, policy=3)

    def test_only_typing_collections(self):
        special = dict(self.key, role="special")
        self.assertEqual(select([special, self.second]), [self.second["primary"]])
        self.assertEqual(select([self.key, dict(self.second, role="special")]), [self.key["primary"]])
        for rows in ([special], [self.key, dict(self.second, role="unknown")], [self.key, special]):
            with self.assertRaises(ValueError):
                select(rows)

    def test_specific_extension(self):
        inf = render([self.usb, self.second, self.key], "01/01/2026")
        self.assertEqual(inf.count("%Display%=Board,"), 2)
        self.assertNotIn(self.usb["primary"], inf)
        self.assertIn("Class=Extension", inf)
        self.assertIn("ExtensionId=" + EXTENSION, inf)
        self.assertIn("AddFilter=QDeckKeyboard,,Upper", inf)
        for token in ("AddReg", "DelReg", "UpperFilters", "LowerFilters", "DefaultInstall", "ClassInstall32"):
            self.assertNotIn(token.lower(), inf.lower())

    def test_ambiguous_or_unsafe(self):
        for changes in (dict(count=2), dict(policy=3), dict(local=None), dict(parent=None),
                        dict(problem=22), dict(primary="HID_DEVICE_SYSTEM_KEYBOARD"),
                        dict(primary="HID\\*"), dict(primary=self.key["primary"]+"\n[Install]")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                select([dict(self.key, **changes)])
        for rows in ([self.usb], [self.key,self.key], [self.key,dict(self.second,parent=r"ACPI\XYZ\2")]):
            with self.assertRaises(ValueError):
                select(rows)

    def test_ownership_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"oem12.inf").write_text("QDeckKeyboard.sys", encoding="utf-16")
            (root/"oem23.inf").write_text(EXTENSION.upper(), encoding="ascii")
            (root/"oem77.inf").write_text("kbdhid.sys", encoding="ascii")
            self.assertEqual(published(root), ["oem12.inf", "oem23.inf"])

    def test_uninstall_checks(self):
        baseline = {"filters":{"UpperFilters":["vendor","kbdclass"]}, "service":False}
        self.assertEqual(issues(baseline, baseline), [])
        for key in ("service","connected_stack","driver_store","control_class","published_inf","system_driver"):
            self.assertIn(key, issues(dict(baseline, **{key:True}), baseline))
        self.assertTrue(issues({"filters":{"UpperFilters":["kbdclass"]}},baseline))
        self.assertTrue(issues({"filters":{"LowerFilters":["qdeckkeyboard"]}}))


if __name__ == "__main__":
    unittest.main()
