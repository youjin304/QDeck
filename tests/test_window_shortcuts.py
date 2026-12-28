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

    def test_peripheral_actions_share_settings_and_preserve_system_gesture(self):
        from qdeck_windows import parse_hotkey
        actions = [a for a, *_ in QT_HOTKEY_ACTIONS]
        self.assertEqual(len(actions), len(set(actions)))
        window = SimpleNamespace(peripheral_shortcut=Mock())
        for action in ("toggle_touchpad", "identify_keyboard", "toggle_internal_keyboard"):
            self.assertIn(action, actions)
            Window.on_hotkey(window, action)
            window.peripheral_shortcut.assert_called_with(action)
        self.assertEqual(parse_hotkey("Win+Ctrl+F24"), (0, 0))
        self.assertEqual(parse_hotkey("Ctrl+Alt+K"), parse_hotkey("Alt+Control+k"))

    def test_shortcut_form_rejects_camera_conflict_and_saves_new_binding(self):
        from PySide6.QtWidgets import QLineEdit, QPushButton
        window = Window.__new__(Window)
        QWidget.__init__(window)
        window.options = SimpleNamespace(sim=True, benchmark=False)
        window.cfg = Mock()
        window.cfg.get.side_effect = lambda *keys, **kw: True if len(keys) == 2 else {"toggle_camera": "Ctrl+Alt+C"}
        window.hotkeys = Mock(errors=[])
        window.hotkeys.active_binds.return_value = {}
        frame = Window.hotkey_settings(window)
        editors = frame.findChildren(QLineEdit)
        self.assertEqual(len(editors), len(QT_HOTKEY_ACTIONS))
        fields = dict(zip((a for a, *_ in QT_HOTKEY_ACTIONS), editors))
        self.assertEqual(fields["toggle_camera"].text(), "Ctrl+Alt+C")
        self.assertFalse(fields["toggle_internal_keyboard"].text())
        apply = next(b for b in frame.findChildren(QPushButton) if b.text() == "应用快捷键")
        with patch("qdeck_520.MessageDialog.warning") as warning:
            fields["toggle_touchpad"].setText("Alt+Ctrl+C")
            apply.click()
            warning.assert_called_once()
            window.cfg.set.assert_not_called()
            fields["toggle_touchpad"].setText("Ctrl+Alt+T")
            apply.click()
        values, group = window.cfg.set.call_args.args
        self.assertEqual(group, "hotkeys")
        self.assertEqual(values["toggle_touchpad"], "Ctrl+Alt+T")
        self.assertEqual(values["toggle_camera"], "Ctrl+Alt+C")
        window.hotkeys.apply.assert_not_called()
        frame.deleteLater()
        window.deleteLater()

    def test_shortcuts_use_live_snapshot_and_never_replace_lock_with_verify(self):
        from qdeck_520 import PERIPHERALS
        import qdeck_sampling
        window = Mock(quitting=False, shortcut_pending=False)
        window.options = SimpleNamespace(sim=False, benchmark=False)
        window.pages = {PERIPHERALS: Mock()}
        panel = window.keyboard_panel
        panel.phase = ""
        panel.auto.isChecked.return_value = False
        window.run_io.side_effect = lambda run, done, **kwargs: done(run())
        with patch.object(qdeck_sampling, "_host") as host:
            host.process.poll.return_value = None
            def invoke(name, response):
                window.hotkeys.active_binds.return_value = {name: "Ctrl+Alt+K"}
                host.request.return_value = response
                Window.peripheral_shortcut(window, name)
                host.request.assert_called_with(f"shortcut {name} 75")
            snap = "1 1 setup " + "A" * 64 + ":hid:SElE"
            invoke("toggle_internal_keyboard", "unavailable " + snap)
            panel.toggle_lock.assert_not_called()
            panel.identify_keyboard.assert_not_called()
            window.show_toast.assert_called_once()
            invoke("identify_keyboard", "verify " + snap)
            panel.identify_keyboard.assert_called_once()
            armed = "arm " + snap.replace("setup", "qdeck")
            panel.selected_mode.return_value = None
            invoke("toggle_internal_keyboard", armed)
            panel.toggle_lock.assert_not_called()
            panel.selected_mode.return_value = "qdeck"
            invoke("toggle_internal_keyboard", armed)
            panel.toggle_lock.assert_called_once()
            invoke("toggle_touchpad", "touchpad")
            window.toggle_touchpad.assert_called_once()
            panel.selected_mode.return_value = "filter"
            invoke("toggle_internal_keyboard", armed.replace("qdeck", "filter"))
            self.assertEqual(panel.toggle_lock.call_count, 2)
            panel.selected_mode.return_value = "oem"
            invoke("toggle_internal_keyboard", armed.replace("qdeck", "oem"))
            self.assertEqual(panel.toggle_lock.call_count, 3)
            panel.phase = "locked"
            panel.guard_mode = "oem"
            host.request.reset_mock()
            Window.peripheral_shortcut(window, "toggle_internal_keyboard")
            panel.stop_guard.assert_called_once()
            host.request.assert_not_called()
            panel.stop_guard.reset_mock()
            panel.guard_mode = "filter"
            host.request.reset_mock()
            Window.peripheral_shortcut(window, "toggle_internal_keyboard")
            panel.stop_guard.assert_called_once()
            host.request.assert_not_called()

    def test_shortcut_cancels_on_rebind_timeout_and_read_only_check(self):
        import qdeck_sampling
        window = Mock(quitting=False, shortcut_pending=False)
        window.options = SimpleNamespace(sim=True, benchmark=False)
        action = "identify_keyboard"
        Window.peripheral_shortcut(window, action)
        window.run_io.assert_not_called()
        window.options.sim = False
        window.hotkeys.active_binds.return_value = {action: "Ctrl+Alt+K"}
        Window.peripheral_shortcut(window, action)
        callback = window.run_io.call_args.args[1]
        window.hotkeys.active_binds.return_value = {}
        callback(("verify", None))
        window.reveal.assert_not_called()
        self.assertFalse(window.shortcut_pending)
        with patch.object(qdeck_sampling, "_host") as host, patch.object(qdeck_sampling.time, "monotonic", side_effect=[1, 3]):
            host.process.poll.return_value = None
            host.request.return_value = "wait"
            self.assertIsNone(qdeck_sampling.prepare_peripheral_shortcut(action, 75, 2))
            host.request.assert_called_once()

    def test_legacy_minimize_shortcut_keeps_the_minimize_action(self):
        window = SimpleNamespace(cfg=Mock())
        window.cfg.get.return_value = {"minimize_tray": "Ctrl+Alt+M"}
        self.assertEqual(Window.hotkey_values(window), {"minimize_tray": "Ctrl+Alt+M"})

    def test_legacy_small_window_geometry_uses_fixed_size(self):
        window = Window.__new__(Window)
        QWidget.__init__(window)
        window.options = SimpleNamespace(sim=False, benchmark=False)
        window.window_geometry_timer = Mock()
        window.cfg = Mock()
        saved = {"geometry": "940x580+16+40", "zoomed": False}
        window.cfg.get.side_effect = lambda _section, key, default=None: saved.get(key, default)
        window.restore_window_layout()
        self.assertEqual(window.maximumWidth(), window.minimumWidth())
        self.assertEqual(window.maximumHeight(), window.minimumHeight())
        self.assertLessEqual(window.width(), window.screen().availableGeometry().width())
        window.deleteLater()
