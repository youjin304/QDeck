import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from native.build import _compile, build_keyboard_setup, keyboard_session_sources
import qdeck_windows as win

ROOT = Path(__file__).resolve().parents[1]


class KeyboardSetupTests(unittest.TestCase):
    def test_transaction_and_selection_offline(self):
        files = [ROOT / "native" / f for f in ("KeyboardInstall.cs", "KeyboardPackage.cs",
                 "KeyboardFilter.cs", "Keyboards.cs")]
        with tempfile.TemporaryDirectory() as folder:
            fixture = _compile(Path(folder) / "Offline.exe", [
                *files, ROOT / "native/KeyboardMachine.cs", *keyboard_session_sources(),
                ROOT / "tests/KeyboardInstallSmoke.cs"],
                ["System.IO.Compression.dll", "System.ServiceProcess.dll"], True)
            subprocess.run([fixture], check=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
            manager = build_keyboard_setup(Path(folder), force=True)
            # No unattended command-line entry point can install the driver.
            for action in ("--install", "--force", "--remove --force"):
                result = subprocess.run([manager, action], timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(result.returncode, 2)

    def test_recovery_only_on_real_elevated_startup_with_record(self):
        args = SimpleNamespace(sim=False, dry_run=False, keyboard_check=False)
        with patch.object(sys, "frozen", True, create=True), patch.object(win, "is_admin", return_value=True), \
                patch("winreg.OpenKey") as registry, patch("subprocess.run") as run:
            for mode in ("sim", "dry_run", "keyboard_check"):
                with patch.object(args, mode, True):
                    win.recover_keyboard_driver(args)
            with patch.object(win, "is_admin", return_value=False):
                win.recover_keyboard_driver(args)
            registry.assert_not_called()
            registry.side_effect = FileNotFoundError
            win.recover_keyboard_driver(args)
            run.assert_not_called()
            registry.side_effect = None
            run.return_value.returncode = 3010
            win.recover_keyboard_driver(args)
            self.assertEqual(args.keyboard_recovery, 3010)
            self.assertEqual(run.call_args.args[0][1:], ["--recover"])

    def test_button_and_active_session_interlock(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.cfg = None
        owner.options = SimpleNamespace(sim=False, benchmark=False, dry_run=False)
        owner.run_io = Mock()
        owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        self.assertFalse(panel.driver.isHidden())
        panel.phase = "locked"
        panel.render()
        panel.manage_driver()
        self.assertFalse(panel.driver.isEnabled())
        owner.run_io.assert_not_called()
        panel.phase = ""
        panel.render()
        panel.driver.click()
        owner.run_io.assert_called_once()
        self.assertFalse(panel.driver.isEnabled())
        self.assertFalse(panel.auto.isEnabled())
        self.assertFalse(panel.lock.isEnabled())
        owner.run_io.call_args.args[1](0)
        self.assertTrue(panel.driver.isEnabled())
        owner.refresh_peripherals.assert_called_once_with(force=True)
        owner.close()
        self.assertIsNotNone(app)
