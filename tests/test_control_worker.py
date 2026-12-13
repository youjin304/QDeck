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


class FanReadbackTests(unittest.TestCase):
    def setUp(self):
        cfg = Mock(data={"control": {"dry_run": False}})
        cfg.get.side_effect = lambda *keys, default=None: default
        profile = SimpleNamespace(has_fan_control=True, fan_register_control=True,
                                  uses_native_fan_control=False, requires_session_arm=False)
        with patch("qdeck_ec.device_profile", return_value=profile):
            self.ec = ECController(cfg, simulated=True)
        self.ec._run_probe = Mock()
        self.ec.simulated = False
        self.ec.exe = "mock"
        self.ec.probe_ok = True
        self.ec.last_written = (55, 40)
        self.enterContext(patch("qdeck_ec._proc_paths", return_value=[]))
        self.enterContext(patch("qdeck_ec.Log.write"))

    def apply(self, *results):
        self.ec._run_probe.side_effect = results
        return self.ec.apply_result(66, 40, source="auto")

    def test_delayed_readback_does_not_repeat_write(self):
        result = self.apply((True, ""), (True, "55"), (True, "66 (0x42)"))
        self.assertEqual(result, FanApplyResult.APPLIED)
        self.assertEqual([c.args[0][0] for c in self.ec._run_probe.call_args_list], ["write", "read", "read"])
        self.assertIn("55%", self.ec.last_fan_check)
        self.assertIn("66%", self.ec.last_fan_check)
        self.assertIsNone(self.ec.last_probe_failure)

    def test_mismatch_restores_and_latches_read_only(self):
        result = self.apply((True, ""), (True, "55"), (True, "54"),
                            (True, ""), (True, ""), (True, "255"), (True, "255"))
        self.assertEqual(result, FanApplyResult.FAILED)
        self.assertEqual((self.ec.fail_count, self.ec.confirm_fail_count), (0, 1))
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.restore_required)
        self.assertIn("已恢复自动调度", self.ec.probe_msg)
        self.assertNotEqual(self.ec.startup_probe_msg, self.ec.probe_msg)

    def test_automatic_mode_is_not_retried(self):
        self.apply((True, ""), (True, "255 (0xFF)"), (True, ""), (True, ""), (True, "255"), (True, "255"))
        self.assertIn("自动档", self.ec.last_fan_check)
        self.assertEqual(self.ec._run_probe.call_count, 6)

    def test_read_timeout_is_not_a_second_write_error(self):
        self.apply((True, ""), (False, "ec-probe 超时"), (True, ""), (True, ""), (True, "255"), (True, "255"))
        self.assertEqual((self.ec.read_fail_count, self.ec.fail_count, self.ec.confirm_fail_count), (1, 0, 0))
        self.assertIn("超时", self.ec.last_error)

    def test_invalid_readback_and_stop_do_not_retry(self):
        with patch.object(self.ec, "_fan_control_failure", return_value=False):
            self.ec._run_probe.return_value = (True, "66 (0x00)")
            self.assertFalse(self.ec._confirm_fan("0x2C", 66, "auto"))
            self.assertEqual(self.ec._run_probe.call_count, 1)
            self.ec.stop_writes()
            self.ec._run_probe.return_value = (True, "55")
            self.assertFalse(self.ec._confirm_fan("0x2C", 66, "auto"))
            self.assertEqual(self.ec._run_probe.call_count, 2)

    def test_write_error_counted_once(self):
        self.apply((False, "ec-probe 超时"))
        self.assertEqual(self.ec.fail_count, 1)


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
