from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qdeck_520 import TRAY_REFRESH_MS, UI_REFRESH_MS, Window
from qdeck_ec import History
from qdeck_hardware import acpi_thermal_zone_c


class IdleEfficiencyTests(unittest.TestCase):
    def test_hidden_refresh_slows_until_an_operation_is_pending(self):
        clock = Mock()
        clock.interval.return_value = UI_REFRESH_MS
        window = SimpleNamespace(clock=clock, jobs=[], isVisible=lambda: False)

        Window.update_refresh_interval(window)
        clock.setInterval.assert_called_once_with(TRAY_REFRESH_MS)

        clock.interval.return_value = TRAY_REFRESH_MS
        clock.setInterval.reset_mock()
        Window.update_refresh_interval(window)
        clock.setInterval.assert_not_called()

        window.jobs.append(object())
        Window.update_refresh_interval(window)
        clock.setInterval.assert_called_once_with(UI_REFRESH_MS)

    def test_history_returns_no_copy_when_revision_matches(self):
        history = History()
        history.add(37, 41, 24, 28)
        rows, version = history.snapshot()
        self.assertEqual(len(rows), 1)
        self.assertEqual(history.snapshot(previous_version=version), (None, version))

        history.clear()
        self.assertEqual(history.snapshot(previous_version=version), ([], version + 1))

    def test_unavailable_thermal_zone_is_cached_and_retried_after_interval(self):
        clr = SimpleNamespace(AddReference=Mock(side_effect=OSError("No thermal zone")))
        with (patch.dict("sys.modules", {"clr": clr}),
              patch("qdeck_hardware._ACPI_TZ_CACHE", [None, None]),
              patch("qdeck_hardware.time.monotonic") as monotonic):
            monotonic.return_value = 1
            self.assertIsNone(acpi_thermal_zone_c())
            monotonic.return_value = 299
            self.assertIsNone(acpi_thermal_zone_c())
            clr.AddReference.assert_called_once()
            monotonic.return_value = 301
            self.assertIsNone(acpi_thermal_zone_c())
            self.assertEqual(clr.AddReference.call_count, 2)
