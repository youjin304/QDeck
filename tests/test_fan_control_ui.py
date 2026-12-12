import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

try:
    from PySide6.QtWidgets import QApplication, QLabel
except ImportError:
    QApplication = None

if QApplication is not None:
    from qdeck_520 import Window
    from qdeck_dialogs import MessageDialog


@unittest.skipIf(QApplication is None, "PySide6 is required for the control page tests")
class FanControlUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Window.__new__(Window)
        self.window.ec = None
        self.window.worker = None
        self.window.options = SimpleNamespace(sim=False, dry_run=False)
        self.window.cfg = Mock()
        self.window.cfg.get.return_value = True
        self.window.device_profile = SimpleNamespace(
            has_fan_control=True, uses_native_fan_control=False, requires_session_arm=False,
        )
        self.window.light_panel = None
        self.window.quitting = False
        self.window.fan_restore_pending = False
        self.window.graphics_pending = False
        self.window.fan_restore_confirmed = True
        self.window.status = QLabel()
        self.window.timestamp = QLabel()
        self.window.feedback = QLabel()

    def start_monitor(self, dry_run):
        self.window.ec = SimpleNamespace(
            dry_run=dry_run, can_control=True, restore_required=False, native=None,
            last_probe_failure=None, probe_msg="ready",
        )
        self.window.worker = SimpleNamespace(running=True, status="firmware", latest={})

    def test_control_page_switches_to_live_follow_state_after_startup(self):
        page = self.window.control_settings()
        read_only, follow = self.window.control_group.buttons()
        self.assertTrue(read_only.isChecked())
        self.start_monitor(dry_run=False)
        self.window.update_status()
        self.assertTrue(follow.isChecked())
        self.assertTrue(follow.isEnabled())
        self.assertTrue(self.window.status.text().startswith(follow.text()))
        self.window.ec.dry_run = True
        self.window.update_status()
        self.assertTrue(read_only.isChecked())
        self.assertTrue(self.window.status.text().startswith(read_only.text()))
        page.deleteLater()

    def test_disabled_gpu_is_not_a_missing_sensor_error(self):
        self.start_monitor(dry_run=True)
        page = self.window.control_settings()
        self.window.worker.latest = dict(cpu=41, gpu=None, gpu_disabled=True, ok=False)
        self.window.update_status()
        self.assertIn("独显已禁用", self.window.status.text())
        self.assertFalse(self.window.control_group.buttons()[1].isEnabled())
        self.window.worker.latest.update(gpu_disabled=False)
        self.window.update_status()
        self.assertIn("GPU 温度暂无读数", self.window.status.text())
        page.deleteLater()

    def test_background_refresh_does_not_enable_follow_after_failed_restore(self):
        self.start_monitor(dry_run=True)
        page = self.window.control_settings()
        read_only, follow = self.window.control_group.buttons()
        with patch("qdeck_520.MessageDialog.warning"):
            self.window.report_restore(False)
        self.window.update_status()
        self.assertFalse(follow.isEnabled())
        self.assertTrue(read_only.isEnabled())
        self.assertIn(read_only.text(), self.window.control_readiness.text())
        self.window.report_restore(True)
        self.assertTrue(follow.isEnabled())
        page.deleteLater()

    def test_confirmed_follow_remains_selected_after_dialog_and_timer_refresh(self):
        self.start_monitor(dry_run=True)
        self.window.ec.set_session_follow = Mock(return_value=True)

        def save_mode(value, _section, key, **_kwargs):
            if key == "dry_run":
                self.window.ec.dry_run = value

        self.window.cfg.set.side_effect = save_mode
        page = self.window.control_settings()
        read_only, follow = self.window.control_group.buttons()

        def confirm(*_args, **_kwargs):
            self.window.update_status()
            self.assertTrue(read_only.isChecked())
            return MessageDialog.StandardButton.Yes

        with patch("qdeck_520.MessageDialog.question", side_effect=confirm):
            follow.click()
        self.window.update_status()
        self.assertTrue(follow.isChecked())
        self.assertTrue(self.window.status.text().startswith(follow.text()))
        self.window.ec.set_session_follow.assert_called_once_with(True)
        page.deleteLater()

    def test_read_only_request_is_saved_when_follow_channel_is_unavailable(self):
        self.start_monitor(dry_run=False)
        self.window.ec.can_control = False
        self.window.ec.set_session_follow = Mock(return_value=False)
        self.window.run_io = Mock()
        page = self.window.control_settings()
        read_only, follow = self.window.control_group.buttons()
        self.assertTrue(read_only.isChecked())
        self.assertFalse(follow.isEnabled())
        read_only.click()
        self.window.cfg.set.assert_called_once_with(True, "control", "dry_run")
        self.assertTrue(self.window.fan_restore_pending)
        page.deleteLater()
