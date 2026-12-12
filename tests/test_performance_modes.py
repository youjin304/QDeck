import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qdeck_520 import Window


class PerformanceModeTests(unittest.TestCase):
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
