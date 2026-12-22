import ctypes
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import qdeck_windows as win
from native.build import _compile


class KeyboardTests(unittest.TestCase):
    def test_device_grouping_and_lease_recovery(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            # Compile the lease into a test harness without the live device operations.
            program = _compile(Path(tmp) / "Smoke.exe", [root / "native/Keyboards.cs",
                               root / "native/KeyboardLease.cs", root / "native/KeyboardFilter.cs",
                               root / "tests/KeyboardSmoke.cs"], ["System.Windows.Forms.dll"], True)
            subprocess.run([program], check=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_cleaning_deadline_is_independent_of_ui(self):
        keys = win.KeyBlocker()
        event = win._KBDLLHOOKSTRUCT()
        event.vkCode = 65
        with (patch.object(keys, "_ensure_running", return_value=True),
              patch.object(win.time, "monotonic", side_effect=[10, 70]),
              patch.object(ctypes.windll.user32, "CallNextHookEx", return_value=77)):
            self.assertTrue(keys.start_cleaning(70))
            self.assertEqual(keys._hook_cb(0, win.WM_KEYDOWN, ctypes.addressof(event)), 1)
            self.assertEqual(keys._hook_cb(0, win.WM_KEYDOWN, ctypes.addressof(event)), 77)

    def test_cleaning_preserves_shortcut_options(self):
        keys = win.KeyBlocker()
        with (patch.object(keys, "_ensure_running", return_value=True),
              patch.object(keys, "active", return_value=True), patch.object(keys, "stop") as stop):
            keys.set_options({"win": True})
            keys.start_cleaning(100)
            keys.end_cleaning()
            self.assertTrue(keys._opts["win"])
            stop.assert_not_called()

    def test_simulation_never_uses_devices(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=True, benchmark=False, dry_run=True)
        owner.keyboard = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        panel.update_devices((1, 2, None))
        self.assertFalse(panel.lock.isEnabled())
        self.assertTrue(panel.clean.isEnabled())
        self.assertIn("Windows", panel.hint.text())
        panel.update_devices((1, 2, "filter"))
        self.assertIn("Interception", panel.hint.text())
        panel.update_devices((1, 1, True))
        panel.toggle_lock()
        self.assertEqual(panel.phase, "locked")
        self.assertFalse(panel.clean.isEnabled())
        panel.toggle_lock()
        panel.toggle_clean()
        self.assertFalse(panel.lock.isEnabled())
        panel.deadline = 0
        panel.render()
        self.assertEqual(panel.phase, "")
        owner.keyboard.start_cleaning.assert_not_called()
        self.assertIsNone(panel.process)
        owner.close()
