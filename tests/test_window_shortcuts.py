import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qdeck_windows import QT_HOTKEY_ACTIONS

try:
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget
    from qdeck_520 import Window, main
except ImportError:
    Window = None


@unittest.skipIf(Window is None, "PySide6 is required for the window tests")
class WindowShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def test_tray_single_click_toggles_and_other_events_do_not(self):
        window = SimpleNamespace(quitting=False, reveal=Mock(), minimize_to_tray=Mock(),
                                 isVisible=Mock(return_value=False), isMinimized=Mock(return_value=False))
        window.toggle_window = lambda: Window.toggle_window(window)
        why = QSystemTrayIcon.ActivationReason
        Window.tray_activated(window, why.Trigger)
        window.reveal.assert_called_once()
        window.isVisible.return_value = True
        Window.tray_activated(window, why.DoubleClick)
        Window.tray_activated(window, why.Context)
        window.minimize_to_tray.assert_not_called()
        Window.tray_activated(window, why.Trigger)
        window.minimize_to_tray.assert_called_once()
        window.isMinimized.return_value = True
        Window.tray_activated(window, why.Trigger)
        self.assertEqual(window.reveal.call_count, 2)

    def test_cancelled_elevation_never_opens_a_window_or_signals_an_instance(self):
        with (patch("qdeck_520.qdeck_windows.is_admin", return_value=False),
              patch("qdeck_520.qdeck_windows.elevate_and_exit", return_value=5) as elevate,
              patch("qdeck_520.QApplication") as app,
              patch("qdeck_520.qdeck_windows.signal_existing_instance") as signal):
            for args in ([], ["--tray"]):
                self.assertEqual(main(args), 0)
            self.assertEqual(elevate.call_count, 2)
            app.assert_not_called()
            signal.assert_not_called()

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

    def test_delayed_surface_release_skips_reopened_windows_and_pending_operations(self):
        window = SimpleNamespace(quitting=False, tray=Mock(), isVisible=Mock(return_value=True),
                                 isHidden=Mock(return_value=False), windowHandle=Mock(),
                                 graphics_pending=False, destroy=Mock())
        Window.release_hidden_surface(window)
        window.destroy.assert_not_called()
        window.isVisible.return_value = False
        window.isHidden.return_value = True
        window.graphics_pending = True
        Window.release_hidden_surface(window)
        window.destroy.assert_not_called()
        window.graphics_pending = False
        Window.release_hidden_surface(window)
        window.destroy.assert_called_once_with()

    def test_lighting_releases_art_but_keeps_edits(self):
        from qdeck_widgets import LightingPreview, colors
        for board, zones in [("NLZD", {3, 4, 5, 7, 8}), ("NL5", {3, 4, 5, 8}), ("", {3})]:
            widget = LightingPreview(zones, lambda: colors("light"), board)
            self.assertFalse(widget.parts)
            widget.show()
            self.app.processEvents()
            self.assertEqual(set(widget.masks), zones)
            widget.set_zone_lighting(3, 42, "breathing")
            widget.hide()
            self.assertFalse(widget.timer.isActive())
            self.assertFalse(widget.parts or widget.layers or widget.masks)
            widget.show()
            self.app.processEvents()
            self.assertEqual(set(widget.masks), zones)
            self.assertEqual(widget.brightness[3], 42)
            self.assertTrue(widget.timer.isActive())
            widget.close()
            widget.deleteLater()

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
