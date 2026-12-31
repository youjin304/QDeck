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

    def test_pending_pawnio_can_finish_after_settings_panel_is_discarded(self):
        self.start_monitor(dry_run=True)
        w = self.window
        w.ec.write_count = 0
        w.ec.select_pawnio = Mock()
        w.pawnio_button = Mock()
        w.run_io = Mock()
        w.curve_notice = Mock()
        with patch.object(MessageDialog, "question", return_value=MessageDialog.StandardButton.Yes):
            w.choose_pawnio()
        self.assertTrue(w.pawnio_pending)
        w.pawnio_button = None
        w.run_io.call_args.args[1]((False, "unavailable"))
        self.assertFalse(w.pawnio_pending)
        w.curve_notice.assert_called_once_with("PawnIO", "unavailable", warning=True)

    def test_locked_pawnio_explains_disabled_follow_and_apply(self):
        self.start_monitor(dry_run=False)
        w = self.window
        w.ec.pawnio = True
        w.ec.pawnio_diagnostic_only = True
        w.ec.probe_msg = "PawnIO 仅供单次读回诊断"
        controls = w.control_settings()
        follow = w.control_group.buttons()[1]
        # Even a stale control snapshot cannot make a diagnostic host follow.
        self.assertFalse(follow.isChecked())
        self.assertFalse(follow.isEnabled())
        w.ec.pawnio_locked = w.ec.dry_run = True
        w.ec.can_control = False
        w.ec.probe_msg = "0x2C 读取超时"
        w.curve_notice = Mock()
        w.update_device_controls()
        self.assertFalse(follow.isChecked())
        self.assertFalse(follow.isEnabled())
        self.assertIn("已锁定", follow.text())
        self.assertIn("0x2C", w.control_readiness.text())
        self.assertIn("读取超时", follow.toolTip())
        self.assertNotIn("重启 QDeck", follow.toolTip())
        w.apply_now()
        w.curve_notice.assert_called_once_with("跟随曲线已锁定", w.control_readiness.text(), warning=False)
        w.fan_restore_confirmed = False
        w.update_device_controls()
        self.assertNotIn("重启", w.control_readiness.text())
        self.assertIn("交还", w.control_readiness.text())
        self.assertFalse(follow.toolTip())
        controls.deleteLater()

    def test_read_test_requires_consent_and_survives_page_disposal(self):
        self.start_monitor(dry_run=True)
        w = self.window
        w.ec.can_test_pawnio_read = True
        w.ec.test_pawnio_read = Mock(return_value=(True, "只读"))
        w.run_io = Mock()
        w.curve_notice = Mock()
        w.pawnio_read_button = Mock()
        with patch.object(MessageDialog, "question", return_value=MessageDialog.StandardButton.No):
            w.check_pawnio_read()
        w.run_io.assert_not_called()
        with patch.object(MessageDialog, "question", return_value=MessageDialog.StandardButton.Yes):
            w.check_pawnio_read()
            w.check_pawnio_read()
        w.run_io.assert_called_once()
        self.assertTrue(w.pawnio_pending)
        self.assertFalse(w.fan_control_state()[0])
        w.pawnio_read_button = None
        action, done = w.run_io.call_args.args
        done(action())
        self.assertFalse(w.pawnio_pending)
        self.assertTrue(w.ec.dry_run)
        w.cfg.set.assert_not_called()

    def test_pawnio_diagnostic_cannot_enable_follow_or_save_a_mode(self):
        self.start_monitor(dry_run=True)
        w = self.window
        w.device_profile.pawnio_eligible = True
        w.device_profile.minimum_poll_ms = 4000
        w.device_profile.default_poll_ms = 5000
        w.ec.write_count = 0
        w.ec.pawnio = False
        w.ec.set_session_follow = Mock(return_value=True)
        w.cfg.get.side_effect = lambda _, key: {"poll_ms": 5000, "ec_write_min_gap_s": 4}.get(key, 1)
        page = w.timing_settings()
        controls = w.control_settings()
        w.curve_notice = Mock()
        w.run_io = Mock(side_effect=lambda work, done, **kwargs: done(work()))

        def select():
            w.ec.pawnio = True
            w.ec.pawnio_diagnostic_only = True
            w.ec.probe_msg = "PawnIO 仅供单次读回诊断"
            return True, "ready"

        w.ec.select_pawnio = Mock(side_effect=select)
        with patch.object(MessageDialog, "question", return_value=MessageDialog.StandardButton.No):
            w.pawnio_button.click()
            w.ec.select_pawnio.assert_not_called()
        with patch.object(MessageDialog, "question", return_value=MessageDialog.StandardButton.Yes):
            w.pawnio_button.click()
            w.ec.select_pawnio.assert_called_once()
            self.assertFalse(w.pawnio_button.isEnabled())
            w.ec.set_session_follow.assert_not_called()
            self.assertFalse(w.control_group.buttons()[1].isEnabled())
            with patch.object(MessageDialog, "warning") as warning:
                w.change_mode(False)
                warning.assert_called_once()
        w.ec.set_session_follow.assert_not_called()
        w.cfg.set.assert_not_called()
        controls.deleteLater()
        page.deleteLater()

    def test_live_rpm_distinguishes_zero_missing_and_third_fan(self):
        w = self.window
        w.fan_readings = {"cpu": QLabel(), "gpu": QLabel()}
        w.system_fan_reading = QLabel()
        w.update_fan_readings({"fan_rpm1": 0})
        self.assertEqual(w.fan_readings["cpu"].text(), "0 RPM")
        self.assertEqual(w.fan_readings["gpu"].text(), "—")
        self.assertTrue(w.system_fan_reading.isHidden())
        w.device_profile.fan_count = 3
        w.ec = SimpleNamespace(native=SimpleNamespace(native_verified=True))
        w.update_fan_readings({"fan_rpm1": 10000, "fan_rpm2": 2300, "fan_rpm3": 1500})
        self.assertEqual(w.fan_readings["cpu"].text(), "10,000 RPM")
        self.assertEqual(w.system_fan_reading.text(), "系统风扇 1,500 RPM")
        w.system_fan_reading.close()

    def test_history_uses_measured_rpm_without_fan_duty(self):
        from qdeck_ec import History
        w = self.window
        w.cfg.get.side_effect = lambda *args, default=None: default
        w.last_chart = None
        w.history = History()
        page = w.history_page()
        self.addCleanup(page.close)
        rpm, pct = w.fan_history_units.buttons()
        w.history.add(35, 42, None, None, 10001, 0)
        w.charts(10)
        self.assertTrue(rpm.isChecked())
        self.assertFalse(pct.isEnabled())
        self.assertGreaterEqual(w.history_fans.ticks[-1], 10001)
        self.assertEqual([rows[-1][1] for _, rows in w.history_fans.series], [10001, 0])
        w.history.add(37, 41, 31, 38, 2020, 2048)
        w.charts(10)
        self.assertTrue(pct.isEnabled())
        pct.setChecked(True)
        w.last_chart = None
        w.charts(10)
        self.assertEqual([rows[-1][1] for _, rows in w.history_fans.series], [31, 38])
        self.assertEqual(w.history_fans.ticks[-1], 100)
        w.history.clear()
        w.history.add(40, 37, None, None)
        w.charts(10)
        self.assertEqual(w.history_fans.empty_text, "这段时间未读取到风扇转速")

    def test_curve_notice_shows_pause_and_unconfirmed_restore(self):
        self.start_monitor(dry_run=True)
        self.window.ec.control_notice = "ec-probe 无法确认 0% 目标，请调整曲线。"
        self.window.update_status()
        self.assertIn("0%", self.window.status.text())
        self.window.ec.restore_required = True
        self.window.update_status()
        self.assertTrue(self.window.status.text().startswith("风扇恢复未确认"))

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
