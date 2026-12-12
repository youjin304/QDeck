import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qdeck_ec import ControlWorker, ECController, FanApplyResult


class ControlWorkerTests(unittest.TestCase):
    def test_sensor_initialization_failure_stops_monitoring(self):
        controller = Mock()
        worker = ControlWorker(Mock(), controller, Mock(), use_sim=False)
        with (patch("qdeck_ec.build_sensors", side_effect=RuntimeError("sensor startup failed")),
              patch("qdeck_ec.Log.exception") as log):
            worker.start()
            worker.thread.join(timeout=2)
        self.assertFalse(worker.thread.is_alive())
        self.assertFalse(worker.running)
        controller.firmware_sample_failed.assert_called_once_with()
        log.assert_called_once()

    def test_simulated_failure_and_shutdown_never_restore_hardware(self):
        controller = Mock()
        worker = ControlWorker(Mock(), controller, Mock(), use_sim=True)
        with patch("qdeck_ec.build_sensors", side_effect=RuntimeError), patch("qdeck_ec.Log.exception"):
            worker.start()
            worker.thread.join(timeout=2)
            self.assertTrue(worker.stop())
        controller.firmware_sample_failed.assert_not_called()
        controller.restore_auto.assert_not_called()


class FanApplyTests(unittest.TestCase):
    def test_manual_result_distinguishes_write_interval_and_same_target(self):
        controller = SimpleNamespace(
            profile=SimpleNamespace(uses_native_fan_control=True), dry_run=False, can_control=True,
            cfg=Mock(), last_written=(50, 55), _last_write_at=10.0, _apply_native=Mock(return_value=True),
        )
        controller.cfg.get.side_effect = lambda *_keys, default: default

        with patch("qdeck_ec.time.monotonic", return_value=13.0):
            self.assertIs(ECController._apply_locked(controller, 60, 65, True, "manual"),
                          FanApplyResult.THROTTLED)
            self.assertIs(ECController._apply_locked(controller, 50, 55, True, "manual"),
                          FanApplyResult.UNCHANGED)
        controller._apply_native.assert_not_called()

        with patch("qdeck_ec.time.monotonic", return_value=14.0):
            self.assertIs(ECController._apply_locked(controller, 60, 65, True, "manual"),
                          FanApplyResult.APPLIED)
        controller._apply_native.assert_called_once_with(60, 65, "manual")
