import os
from datetime import datetime, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget

from qdeck_details import ECDiagnostics
from qdeck_ec import History
from qdeck_widgets import card, colors


class RollingHistoryTests(unittest.TestCase):
    def test_hour_of_csv_includes_720_five_second_samples_and_matching_extras(self):
        import csv
        from pathlib import Path
        from tempfile import TemporaryDirectory
        history = History(interval_s=5)
        with patch("qdeck_ec.time.monotonic") as now, TemporaryDirectory() as folder:
            for i in range(900):
                now.return_value = i * 5
                history.add(40, 35, 25, 30, i, i + 1, (1000 + i,))
            path = Path(folder) / "hour.csv"
            self.assertEqual(history.export_csv(path, spreadsheet=True), 720)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))[1:]
            self.assertEqual(len(rows), 720)
            self.assertEqual((int(rows[0][6]), int(rows[-1][6])), (180, 899))
            self.assertEqual((float(rows[0][3]), float(rows[-1][3])), (1180, 1899))

    def test_interval_changes_preserve_recent_history_and_long_gap_expires_it(self):
        history = History(interval_s=10)
        with patch("qdeck_ec.time.monotonic") as now:
            for i in range(180):
                now.return_value = i * 10
                history.add(40, 30, None, None, extras=(i,))
            history.set_interval(5)
            for i in range(360):
                now.return_value = 1800 + i * 5
                history.add(41, 31, None, None, extras=(i + 180,))
            history.set_interval(10)
            self.assertEqual(len(history.snapshot_all()[0]), 540)
            now.return_value = 3600
            self.assertEqual(history.snapshot_all()[1][0], (1,))
            _, version = history.snapshot()
            now.return_value = 7300
            self.assertEqual(history.snapshot(previous_version=version)[0], [])
            self.assertEqual(history.snapshot_all()[1], [])
            history.add(38, 37, None, None)
            history.clear()
            self.assertFalse(history.recent(2))


class ECDiagnosticReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def test_event15_context_survives_rotation_without_polling_hardware(self):
        from qdeck_ec_trace import ECActivity
        import qdeck_diagnostics as diag
        trace = ECActivity()
        event = (100, 71, 15)
        with patch("qdeck_diagnostics.ec_activity", trace), patch("qdeck_diagnostics.Log") as log:
            with patch("qdeck_ec_trace.time", return_value=97):
                with trace.track("ec-probe write GPU"):
                    pass
            self.assertEqual(diag.new_acpi_events([event], None), (71, []))
            log.write.assert_not_called()
            self.assertEqual(diag.new_acpi_events([event, event], 70), (71, [event]))
            self.assertEqual(diag.new_acpi_events([event], 71), (71, []))
            self.assertIn("ACPI 15", log.write.call_args.args[0])
            self.assertIn("ec-probe write GPU", log.write.call_args.args[0])
            log.write.assert_called_once()
            for _ in range(300):
                with trace.track("unrelated"):
                    pass
            self.assertEqual(trace.near(100, 5), [])
            self.assertIn("ec-probe write GPU", trace.event_context(event)[0])
            self.assertEqual(trace.event_context((100, 72, 15)), [])

    def test_acpi15_does_not_count_as_timeout_or_trigger_a_toast(self):
        from qdeck_520 import Window
        from PySide6.QtCore import QProcess
        window = Mock(quitting=False, acpi_record_id=10, acpi_timeouts=0, acpi_unexpected=0)
        window.ec_events.readAllStandardOutput.return_value = b""
        window.ec_events.readAllStandardError.return_value = b""
        with patch("qdeck_diagnostics.Log"), patch("qdeck_diagnostics.parse_acpi_events") as parse:
            parse.return_value = [(100, 11, 15)]
            Window.ec_events_finished(window, 0, QProcess.ExitStatus.NormalExit)
            self.assertEqual((window.acpi_timeouts, window.acpi_unexpected), (0, 1))
            window.show_toast.assert_not_called()
            parse.return_value = [(102, 13, 15), (101, 12, 13), (100, 11, 15)]
            Window.ec_events_finished(window, 0, QProcess.ExitStatus.NormalExit)
            Window.ec_events_finished(window, 0, QProcess.ExitStatus.NormalExit)
            self.assertEqual((window.acpi_timeouts, window.acpi_unexpected), (1, 2))
            self.assertEqual(window.acpi_last_timeout_at, 101)
            window.show_toast.assert_called_once()

    def test_timing_settings_show_effective_floor_without_rewriting_config(self):
        from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox
        from qdeck_520 import Window
        from qdeck_config import DEFAULT_CONFIG
        from qdeck_hardware import match_device_profile
        values = dict(DEFAULT_CONFIG["control"], poll_ms=4250, ec_write_min_gap_s=2.5)
        cfg = Mock()
        cfg.get.side_effect = lambda section, key: values[key]
        profile = match_device_profile("雷神", "911X", "NLXB", "TP122", "5.27")
        owner = SimpleNamespace(cfg=cfg, device_profile=profile, change_ec_setting=Mock())
        page = Window.timing_settings(owner)
        gap = page.findChild(QDoubleSpinBox)
        self.assertEqual((gap.minimum(), gap.value()), (4, 4))
        interval = next(box for box in page.findChildren(QSpinBox) if box.maximum() == 10000)
        self.assertEqual((interval.minimum(), interval.value()), (4000, 4250))
        owner.change_ec_setting.assert_not_called()
        Window.use_default_sampling(owner, interval)
        owner.change_ec_setting.assert_called_once_with("poll_ms", 5000)
        page.deleteLater()

    def test_apply_now_reports_specific_curve_pause(self):
        from qdeck_520 import Window
        from qdeck_ec import FanApplyResult
        owner = Mock()
        owner.ec.dry_run = False
        owner.ec.native = None
        owner.ec.control_notice = "ec-probe 无法确认 0% 目标，请调整曲线。"
        owner.ec.apply_result.return_value = FanApplyResult.FAILED
        owner.cfg.get.return_value = 5000
        owner.worker.latest = dict(ok=True, time=datetime.now(), cpu=65, gpu=70)
        owner.worker.curves.return_value = ([(60, 0), (70, 0)], [(60, 35), (70, 50)])
        owner.run_io.side_effect = lambda work, done, **kw: done(work())
        Window.apply_now(owner)
        owner.ec.apply_result.assert_called_once_with(0, 50, force=True, source="manual")
        owner.curve_notice.assert_called_once_with("应用曲线", owner.ec.control_notice)

    def test_manual_apply_uses_the_same_native_result_and_rechecks_the_queue(self):
        from qdeck_520 import Window
        from qdeck_config import curve_snapshot
        from qdeck_sampling import CurveResult
        owner = Mock()
        owner.ec.dry_run = False
        owner.ec.native = True
        owner.cfg.get.return_value = 5000
        curves = curve_snapshot([(60, 38), (70, 52)], [(60, 30), (70, 40)])
        owner.worker.curves.return_value = curves
        owner.worker.sensors.firmware_temperatures_ready = True
        sample = dict(ok=True, time=datetime.now(), cpu=65, gpu=65, firmware_ready=True,
                      computed=CurveResult(curves, (65, 65), (45, 35)))
        owner.worker.latest = sample
        with patch("qdeck_config.curve_speed", side_effect=AssertionError("duplicate interpolation")):
            Window.apply_now(owner)
        submit, done = owner.run_io.call_args.args
        owner.worker.check_fan_safety.return_value = False
        submit()
        owner.ec.apply_result.assert_not_called()
        owner.worker.check_fan_safety.return_value = True
        submit()
        owner.ec.apply_result.assert_called_once_with(45, 35, force=True, source="manual")
        owner.ec.apply_result.reset_mock()
        owner.worker.curves.return_value = curves[::-1]
        done(submit())
        owner.curve_notice.assert_called_once()
        owner.worker.curves.return_value = curves
        owner.worker.latest = dict(sample)
        self.assertIsNone(submit())
        owner.worker.latest = sample
        sample["time"] -= timedelta(minutes=1)
        self.assertIsNone(submit())
        owner.ec.apply_result.assert_not_called()

    def test_manual_apply_rejects_fallback_sample_even_if_next_firmware_read_is_ready(self):
        from qdeck_520 import Window
        owner = Mock()
        owner.ec.dry_run = False
        owner.ec.native = True
        owner.worker.sensors.firmware_temperatures_ready = True
        owner.worker.latest = dict(ok=True, time=datetime.now(), cpu=65, gpu=65, firmware_ready=False)
        owner.cfg.get.return_value = 5000
        Window.apply_now(owner)
        owner.run_io.assert_not_called()
        owner.curve_notice.assert_called_once()

    def test_apply_now_rejects_missing_curve_before_io(self):
        from qdeck_520 import Window
        owner = Mock()
        owner.ec.dry_run = False
        owner.ec.native = None
        owner.cfg.get.return_value = 5000
        owner.worker.latest = dict(ok=True, time=datetime.now(), cpu=65, gpu=70)
        owner.worker.curves.return_value = ([(60, 38), (70, 52)], [])
        Window.apply_now(owner)
        owner.run_io.assert_not_called()
        owner.curve_notice.assert_called_once()

    def test_selected_event_displays_retained_samples_and_operations(self):
        owner = QWidget()
        owner.overview_card = lambda title, _icon: card(title)
        owner.palette_colors = lambda: colors("light")
        owner.options = SimpleNamespace(sim=False, benchmark=False)
        owner.quitting = False
        owner.export_diagnostics = Mock()
        owner.history = History()
        owner.temp = lambda value: f"{value} °C" if value is not None else "—"
        dialog = ECDiagnostics(owner)

        stamp = datetime.now()
        for offset in (-20, -3, 4):
            with patch("qdeck_ec._dt", SimpleNamespace(
                datetime=Mock(now=Mock(return_value=stamp + timedelta(seconds=offset))),
            )):
                owner.history.add(44, 48, 30, 40, 1300, None, (None,) * 7 + ("软件",))

        current = stamp.timestamp()
        events = [(current, 100, 13), (current - 100, 99, 15)]
        with patch("qdeck_diagnostics.ec_activity.near", return_value=["同期请求 · 收到响应"]) as near:
            dialog.set_records((("事件记录", "应用错误", "应用请求"), events))
            dialog.tabs.button(dialog.replay_tab).click()
            self.assertEqual(dialog.replay_samples.topLevelItemCount(), 3)
            first = dialog.replay_samples.topLevelItem(0)
            self.assertEqual(first.text(0), "-3.0 秒")
            self.assertEqual(first.text(3), "1300 RPM")
            self.assertEqual(first.text(4), "40%")
            self.assertEqual(first.text(5), "软件")
            marker = dialog.replay_samples.topLevelItem(1)
            self.assertIn("ACPI 13", marker.text(0))
            self.assertTrue(marker.isFirstColumnSpanned())
            self.assertEqual(dialog.replay_samples.topLevelItem(2).text(0), "+4.0 秒")
            self.assertIn("同期请求", dialog.replay_operations.toPlainText())
            near.assert_called_with(current, tolerance=15)

            dialog.replay_event.setCurrentIndex(1)
            self.assertEqual(dialog.replay_samples.topLevelItemCount(), 0)
            self.assertIn("没有保留", dialog.replay_summary.text())

            dialog.set_records((("事件记录", "应用错误", "应用请求"), events))
            self.assertEqual(dialog.replay_event.currentIndex(), 1)

        owner.deleteLater()
