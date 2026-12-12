from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qdeck_520 import TRAY_REFRESH_MS, UI_REFRESH_MS, Window
from qdeck_ec import History
from qdeck_hardware import acpi_thermal_zone_c


class IdleEfficiencyTests(unittest.TestCase):
    def test_tray_preserves_power_checks_and_resumes_for_jobs(self):
        clock = Mock()
        clock.interval.return_value = UI_REFRESH_MS
        window = SimpleNamespace(clock=clock, jobs=[], isVisible=lambda: False,
                                 cfg=SimpleNamespace(data={"perf_mode": {"auto_ac": True}}),
                                 options=SimpleNamespace(sim=False))

        Window.update_refresh_interval(window)
        clock.start.assert_called_once_with(TRAY_REFRESH_MS)

        clock.interval.return_value = TRAY_REFRESH_MS
        clock.start.reset_mock()
        Window.update_refresh_interval(window)
        clock.start.assert_not_called()

        window.jobs.append(object())
        Window.update_refresh_interval(window)
        clock.start.assert_called_once_with(UI_REFRESH_MS)

    def test_tray_stops_ui_polling_without_power_linkage(self):
        clock = Mock()
        window = SimpleNamespace(clock=clock, jobs=[], isVisible=lambda: False,
                                 cfg=SimpleNamespace(data={"perf_mode": {}}),
                                 options=SimpleNamespace(sim=False))
        Window.update_refresh_interval(window)
        clock.stop.assert_called_once()
        clock.isActive.return_value = False
        window.jobs.append(object())
        Window.update_refresh_interval(window)
        clock.start.assert_called_once_with(UI_REFRESH_MS)

    def test_power_linkage_before_fan_page_is_open(self):
        window = SimpleNamespace(mode=lambda: "办公模式", cfg=Mock(), load_curves=Mock())
        Window.select_mode(window, "游戏模式")
        window.cfg.set.assert_called_once_with("游戏模式", "current_mode")
        window.load_curves.assert_not_called()

    def test_hidden_sample_refreshes_protection_notice_without_ui_timer(self):
        window = SimpleNamespace(worker=Mock(), quitting=False, isVisible=lambda: False,
                                 update_ec_notice=Mock())
        Window.on_sample(window)
        window.update_ec_notice.assert_called_once()
        window.quitting = True
        Window.on_sample(window)
        window.update_ec_notice.assert_called_once()

    def test_history_returns_no_copy_when_revision_matches(self):
        history = History()
        history.add(37, 41, 24, 28)
        rows, version = history.snapshot()
        self.assertEqual(len(rows), 1)
        self.assertEqual(history.snapshot(previous_version=version), (None, version))

        history.clear()
        self.assertEqual(history.snapshot(previous_version=version), ([], version + 1))

    def test_unavailable_thermal_zone_is_cached_and_retried_after_interval(self):
        host = Mock()
        host.request.side_effect = OSError("No thermal zone")
        with (patch("qdeck_hardware.sampler", return_value=host),
              patch("qdeck_hardware._ACPI_TZ_CACHE", [None, None]),
              patch("qdeck_hardware.time.monotonic") as monotonic):
            monotonic.return_value = 1
            self.assertIsNone(acpi_thermal_zone_c())
            monotonic.return_value = 299
            self.assertIsNone(acpi_thermal_zone_c())
            host.request.assert_called_once_with("zone")
            monotonic.return_value = 301
            self.assertIsNone(acpi_thermal_zone_c())
            self.assertEqual(host.request.call_count, 2)
