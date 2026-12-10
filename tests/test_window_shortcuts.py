import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qdeck_windows import QT_HOTKEY_ACTIONS

try:
    from PySide6.QtWidgets import QApplication, QWidget
    from qdeck_520 import Window
except ImportError:
    Window = None


@unittest.skipIf(Window is None, "PySide6 is required for the window tests")
class WindowShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def test_close_exits_even_when_tray_is_available(self):
        window = SimpleNamespace(exit_allowed=False, tray=Mock(), shutdown=Mock())
        event = Mock()
        Window.closeEvent(window, event)
        event.ignore.assert_called_once_with()
        window.shutdown.assert_called_once_with()

    def test_each_minimize_hides_to_tray_and_shows_a_notice(self):
        window = SimpleNamespace(quitting=False, tray=Mock(), active_page=0, hide=Mock(),
                                 save_window_geometry=Mock(), showMinimized=Mock(), show_toast=Mock())
        Window.minimize_to_tray(window)
        Window.minimize_to_tray(window)

        self.assertEqual(window.hide.call_count, 2)
        self.assertEqual(window.show_toast.call_count, 2)
        window.showMinimized.assert_not_called()

    def test_minimize_falls_back_to_taskbar_when_tray_is_unavailable(self):
        window = SimpleNamespace(quitting=False, tray=None, save_window_geometry=Mock(), showMinimized=Mock())
        Window.minimize_to_tray(window)
        window.showMinimized.assert_called_once_with()

    def test_camera_shortcut_dispatches_to_existing_camera_action(self):
        self.assertIn("toggle_camera", {action for action, *_ in QT_HOTKEY_ACTIONS})
        window = SimpleNamespace(toggle_camera=Mock())
        Window.on_hotkey(window, "toggle_camera")
        window.toggle_camera.assert_called_once_with()

    def test_legacy_minimize_shortcut_keeps_the_minimize_action(self):
        window = SimpleNamespace(cfg=Mock())
        window.cfg.get.return_value = {"minimize_tray": "Ctrl+Alt+M"}
        self.assertEqual(Window.hotkey_values(window), {"minimize_tray": "Ctrl+Alt+M"})

    def test_legacy_small_window_geometry_remains_resizable(self):
        window = Window.__new__(Window)
        QWidget.__init__(window)
        window.options = SimpleNamespace(sim=False, benchmark=False)
        window.window_geometry_timer = Mock()
        window.cfg = Mock()
        saved = {"geometry": "940x580+16+40", "zoomed": False}
        window.cfg.get.side_effect = lambda _section, key, default=None: saved.get(key, default)
        window.restore_window_layout()
        self.assertGreater(window.maximumWidth(), window.minimumWidth())
        self.assertGreater(window.maximumHeight(), window.minimumHeight())
        self.assertLessEqual(window.width(), window.screen().availableGeometry().width())
        window.deleteLater()
