import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QWidget

import qdeck_display as display
import qdeck_windows as win
from qdeck_screen_panel import DisplayConfirmation, MessageDialog, display_settings


class DisplayTransactions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.owner = QWidget()
        self.owner.options = SimpleNamespace(dry_run=False)
        self.owner.quitting = False
        self.owner.run_io = lambda fn, cb, **kw: cb(fn())
        self.mode = SimpleNamespace(dmPelsWidth=2560, dmPelsHeight=1440, dmDisplayFrequency=165)
        self.targets = [display.Monitor("test", "panel", "BOE", 165)]
        mock = stack.enter_context
        mock(patch.object(display, "active_displays", return_value={"test": self.targets}))
        mock(patch.object(display, "profiles", return_value=None))
        mock(patch.object(win, "display_mode", return_value=self.mode))
        mock(patch.object(win, "display_choices", return_value={
            (2560, 1440): [60, 165], (1920, 1080): [60, 165], (1600, 1200): [60]}))
        self.calls = []

        def write(device, desired, fields, persist):
            self.calls.append((desired, fields, persist))
            self.mode.dmPelsWidth, self.mode.dmPelsHeight, self.mode.dmDisplayFrequency = desired
            return True, ""

        self.native_apply = win._apply_display
        self.write = mock(patch.object(win, "_apply_display", side_effect=write))
        self.warning = mock(patch.object(MessageDialog, "warning"))
        self.answer = mock(patch.object(DisplayConfirmation, "exec", return_value=MessageDialog.StandardButton.No))
        self.panel = display_settings(self.owner)
        self.addCleanup(self.panel.close)
        self.panel.show()
        QTest.qWait(30)
        self.sizes = self.panel.findChild(QComboBox, "displaySize")
        self.rates = self.panel.findChild(QComboBox, "displayHz")
        self.size_button = self.panel.findChild(QPushButton, "applyResolution")
        self.rate_button = self.panel.findChild(QPushButton, "applyRefreshRate")

    def test_resolution_ignores_pending_refresh_and_restores(self):
        self.sizes.setCurrentIndex(1)
        self.rates.setCurrentIndex(0)
        self.size_button.click()
        self.assertEqual(self.calls, [((1920, 1080, 165), 0x180000, False),
                                      ((2560, 1440, 165), 0x180000, False)])

    def test_refresh_does_not_resize(self):
        self.answer.return_value = MessageDialog.StandardButton.Yes
        self.sizes.setCurrentIndex(1)
        self.rates.setCurrentIndex(0)
        self.rate_button.click()
        self.assertEqual(self.calls, [((2560, 1440, 60), win.DM_DISPLAYFREQUENCY, persist)
                                      for persist in (False, True)])

    def test_unsupported_old_hz_selects_supported_pair(self):
        self.sizes.setCurrentIndex(2)
        self.size_button.click()
        self.assertEqual([x[0] for x in self.calls], [(1600, 1200, 60), (2560, 1440, 165)])

    def test_driver_error_is_visible(self):
        self.write.side_effect = None
        self.write.return_value = False, "DISP_CHANGE_BADMODE (-2)"
        self.sizes.setCurrentIndex(1)
        self.size_button.click()
        self.assertIn("-2", self.warning.call_args.args[-1])
        self.answer.assert_not_called()

    def test_device_change_aborts_with_notice(self):
        self.sizes.setCurrentIndex(1)
        self.targets.clear()
        self.size_button.click()
        self.write.assert_not_called()
        self.warning.assert_called_once()

    def test_deadline_and_center_after_move(self):
        with patch("qdeck_screen_panel.time.monotonic", return_value=100) as now:
            dialog = DisplayConfirmation(self.owner, "test", (2560, 1440, 165), (1920, 1080, 165))
            dialog.show()
            self.assertEqual(dialog.seconds.text(), "15 s")
            dialog.move(-5000, -5000)
            now.return_value = 114.2
            dialog.tick()
            self.assertEqual(dialog.seconds.text(), "1 s")
            self.assertEqual(dialog.geometry().center(), self.owner.screen().availableGeometry().center())
            now.return_value = 115.1
            dialog.tick()
            self.assertFalse(dialog.isVisible())
            self.assertNotEqual(dialog.result(), MessageDialog.StandardButton.Yes.value)

    def test_keep_click_checks_deadline_before_next_timer_tick(self):
        buttons = MessageDialog.StandardButton
        for elapsed, expected in ((14.999, buttons.Yes), (15, buttons.No), (15.001, buttons.No)):
            with self.subTest(elapsed=elapsed), patch("qdeck_screen_panel.time.monotonic", return_value=100) as now:
                dialog = DisplayConfirmation(self.owner, "test", (2560, 1440, 165), (1920, 1080, 165))
                dialog.show()
                now.return_value = 114.9
                dialog.tick()
                self.assertEqual(dialog.seconds.text(), "1 s")
                now.return_value = 100 + elapsed
                dialog.button(buttons.Yes).click()
                self.assertEqual(dialog.result(), expected.value)
                self.assertFalse(dialog.clock.isActive())
                self.assertFalse(dialog.isVisible())

    def test_readback_mismatch_is_not_success(self):
        with patch.object(win, "_matching_mode", return_value=win.DEVMODEW()), \
             patch.object(win.ctypes, "WinDLL") as user32, patch.object(win.time, "sleep"):
            user32.return_value.ChangeDisplaySettingsExW.return_value = 0
            ok, message = self.native_apply("test", (1920, 1080, 165), 0x180000, False)
            self.assertFalse(ok)
            self.assertIn("2560", message)

    def test_persistence_failure_restores_previous_mode(self):
        self.answer.return_value = MessageDialog.StandardButton.Yes
        write = self.write.side_effect
        def fail_save(device, desired, fields, persist):
            if persist and desired[0] == 1920:
                return False, "save failed"
            return write(device, desired, fields, persist)
        self.write.side_effect = fail_save
        self.sizes.setCurrentIndex(1)
        self.size_button.click()
        self.assertEqual(win.desktop_mode("test"), (2560, 1440, 165))
        self.warning.assert_called_once()
