import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import qdeck_windows as windows

from qdeck_520 import Window


class PerformanceModeTests(unittest.TestCase):
    def test_ac_restore_mode_matches_oem_and_is_read_back(self):
        registry = MagicMock(REG_DWORD=4)
        handle = registry.OpenKey.return_value.__enter__.return_value
        with (patch.dict("sys.modules", winreg=registry),
              patch.object(windows, "find_official_cc_exe", return_value=r"C:\OEM\ControlCenter.exe"),
              patch.object(windows, "find_cc_registry", return_value="test"),
              patch.object(windows, "ac_line_status", return_value=1) as ac,
              patch.object(windows.Log, "write")):
            for mode in (0, 1, 2):
                registry.QueryValueEx.side_effect = [("C:\\OEM\\", 1), ((mode + 1) % 3, 4), (mode, 4)]
                self.assertTrue(windows.set_control_center_mode(mode))
                registry.SetValueEx.assert_called_once_with(handle, "ModeBeforeDC", 0, 4, mode)
                registry.SetValueEx.reset_mock()
            for folder, current, expected in [(r"C:\OEM", (1, 4), True), (r"C:\Other", (1, 4), False),
                                              (r"C:\OEM", (1, 1), False), (r"C:\OEM", (7, 4), False)]:
                registry.QueryValueEx.side_effect = [(folder, 1), current]
                self.assertEqual(windows.set_control_center_mode(1), expected)
            for power in (0, 255, None):
                ac.return_value = power
                windows.set_control_center_mode(2)
            ac.side_effect = [1, 0]
            registry.QueryValueEx.side_effect = [(r"C:\OEM", 1), (0, 4)]
            self.assertFalse(windows.set_control_center_mode(1))
            registry.SetValueEx.assert_not_called()
            ac.side_effect = None
            ac.return_value = 1
            registry.QueryValueEx.side_effect = [(r"C:\OEM", 1), (0, 4), (0, 4)]
            self.assertFalse(windows.set_control_center_mode(1))

    def test_changed_windows_plan_cancels_stale_firmware_or_registry_write(self):
        with (patch.object(windows, "activate_performance", return_value=(True, "")),
              patch.object(windows, "set_control_center_mode") as sync,
              patch.object(windows.Log, "write")):
            for schemes, writes in [(["Game", "Game"], 0), (["Game", "PowerSaving", "Game"], 1)]:
                source = Mock()
                source.support_new_power_mode.return_value = 262
                source.set_power_mode.return_value = True, ""
                window = SimpleNamespace(current_performance=Mock(side_effect=schemes),
                                         firmware_backend=Mock(return_value=source))
                _, detail = Window.switch_performance(window, "PowerSaving", source)
                self.assertTrue(detail)
                self.assertEqual(source.set_power_mode.call_count, writes)
                sync.assert_not_called()

    def test_background_exception_runs_performance_cleanup(self):
        future = Future()
        future.set_exception(OSError("power scheme query failed"))
        window = SimpleNamespace(
            jobs=[], executor=Mock(), performance_pending=True, quitting=True,
            show_performance=Mock(), current_performance=Mock(return_value="PowerSaving"),
            update_refresh_interval=Mock(),
        )
        window.executor.submit.return_value = future

        def complete(result):
            Window.performance_finished(window, result, "游戏", True, True)

        Window.run_io(window, Mock(), complete, failure_result=(False, "切换失败"))
        with patch("qdeck_520.qdeck_data.Log.exception"), patch("qdeck_520.MessageDialog.warning") as warning:
            Window.tick(window)
        self.assertFalse(window.performance_pending)
        self.assertFalse(window.jobs)
        warning.assert_called_once_with(window, "性能模式", "切换失败")

    def test_reselecting_current_mode_only_shows_a_manual_notice(self):
        for manual in (True, False):
            with self.subTest(manual=manual):
                window = SimpleNamespace(
                    current_performance=Mock(return_value="PowerSaving"),
                    show_performance=Mock(),
                    show_toast=Mock(),
                    options=SimpleNamespace(sim=False, benchmark=False),
                    quitting=False,
                    performance_pending=False,
                    graphics_pending=False,
                    firmware_backend=Mock(),
                    run_io=Mock(),
                )

                Window.apply_performance(window, "PowerSaving", manual=manual)

                window.show_performance.assert_called_once_with("PowerSaving")
                window.firmware_backend.assert_not_called()
                window.run_io.assert_not_called()
                if manual:
                    window.show_toast.assert_called_once_with("已经在「办公」了")
                else:
                    window.show_toast.assert_not_called()

    @patch("qdeck_520.qdeck_windows.set_active_power_scheme")
    def test_mode_that_became_current_while_queued_skips_both_writes(self, set_scheme):
        window = SimpleNamespace(current_performance=Mock(return_value="PowerSaving"))
        firmware = Mock()

        self.assertEqual(Window.switch_performance(window, "PowerSaving", firmware), (None, ""))
        set_scheme.assert_not_called()
        firmware.set_power_mode.assert_not_called()


if __name__ == "__main__":
    unittest.main()
