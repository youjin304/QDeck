import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QComboBox
from PySide6.QtTest import QTest
import qdeck_display as display
import qdeck_windows
from qdeck_screen_panel import display_settings


class DisplayTests(unittest.TestCase):
    def test_clone_hotplug_and_modes(self):
        app = QApplication.instance() or QApplication([])
        window = SimpleNamespace(options=SimpleNamespace(dry_run=True), quitting=False,
                                 screen=app.primaryScreen, isMinimized=lambda: False,
                                 run_io=lambda fn, cb, **kw: cb(fn()))
        targets = [display.Monitor("d", "a", "BOE", 165)]
        mode = SimpleNamespace(dmPelsWidth=2560, dmPelsHeight=1440, dmDisplayFrequency=165)
        choices = {(2560, 1440): [60, 165], (1920, 1080): [60]}
        with patch.object(display, "active_displays", return_value={"d": targets}), \
             patch.object(display, "profiles", return_value=([], "")), \
             patch.object(qdeck_windows, "display_mode", return_value=mode), \
             patch.object(qdeck_windows, "display_choices", return_value=choices), \
             patch.object(qdeck_windows, "set_refresh_rate") as write:
            panel = display_settings(window)
            self.addCleanup(panel.close)
            panel.show()
            QTest.qWait(50)
            monitors = panel.findChild(QComboBox, "displayTarget")
            self.assertEqual(monitors.count(), 1)
            targets.append(display.Monitor("d", "b", "HD TO USB", 60))
            panel.display_watch.changed()
            QTest.qWait(250)
            self.assertEqual(monitors.count(), 2)
            monitors.setCurrentIndex(1)
            self.assertIn("60 Hz", monitors.currentText())
            panel.findChild(QComboBox, "displaySize").setCurrentIndex(1)
            hz = panel.findChild(QComboBox, "displayHz")
            self.assertEqual((hz.count(), hz.currentData()), (2, 165))
            targets.pop()
            panel.display_watch.changed()
            QTest.qWait(250)
            self.assertEqual(monitors.count(), 1)
            write.assert_not_called()
