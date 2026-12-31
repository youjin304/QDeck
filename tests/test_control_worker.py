import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qdeck_ec import ControlWorker, ECController, FanApplyResult


class ControlWorkerTests(unittest.TestCase):
    def test_911x_default_and_sampling_floor_are_independent(self):
        from qdeck_hardware import match_device_profile
        from qdeck_sampling import _options
        profile = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        self.assertEqual(profile.default_poll_ms, 5000)
        self.assertEqual(profile.minimum_poll_ms, 4000)
        self.assertEqual(_options(profile)[1], "4000")
        other = match_device_profile("HASEE", "QNLXS", "QNLXS", "SP122", "5.27")
        self.assertEqual(other.default_poll_ms, 4000)

    def test_legacy_gap_and_custom_sampling_config(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from qdeck_config import ConfigStore, effective_write_gap
        from qdeck_ec import ec_timing_text
        with TemporaryDirectory() as temp, patch("qdeck_config.Log.write"):
            path = Path(temp) / "custom.json"
            path.write_text(json.dumps({"version": 6, "control": {"poll_ms": 4250,
                                        "ec_write_min_gap_s": 2.5}}), encoding="utf-8")
            cfg = ConfigStore(str(path), default_poll_ms=5000)
            self.assertEqual(cfg.get("control", "poll_ms"), 4250)
            self.assertIn("最小写入间隔=4.0 s", ec_timing_text(cfg))
            self.assertEqual(effective_write_gap(6.5), 6.5)

    def test_shared_targets_and_missing_inputs(self):
        from qdeck_config import fan_targets
        curve = [(60, 38), (70, 52)]
        self.assertEqual(fan_targets((curve, curve), 65, 0), (45, 38))
        for t in (None, float("nan"), float("inf"), -float("inf")):
            self.assertIsNone(fan_targets((curve, curve), t, 60))
            self.assertIsNone(fan_targets((curve, curve), 60, t))
        self.assertIsNone(fan_targets((curve, []), 60, 60))
        self.assertIsNone(fan_targets(([(40, float("nan"))], curve), 30, 60))

    def test_invalid_target_blocks_control_and_triggers_existing_guard(self):
        ec = Mock(native=True, dry_run=False, last_written=(None, None))
        worker = ControlWorker(Mock(), ec, Mock(), use_sim=False)
        worker.thread = Mock()
        worker._stop_requested.clear()
        worker._guarded = True
        worker.curves = Mock(return_value=([(60, 38), (70, 52)], []))
        frame = SimpleNamespace(Cpu=65, Gpu=65, GpuDisabled=False, FirmwareReady=True,
                                CpuFan=0, GpuFan=0, SystemFan=None)
        worker._control(frame)
        ec.apply.assert_not_called()
        ec.firmware_sample_failed.assert_called_once_with()
        self.assertFalse(worker._current["ok"])

    def test_timeout_context_deduplicates_by_record_not_total_count(self):
        worker = ControlWorker(Mock(), Mock(), Mock(), use_sim=False)
        with (patch("qdeck_ec.ec_activity.near", return_value=["ec-probe read"]) as near,
              patch("qdeck_ec.Log.write") as log):
            worker._log_timeout_context([(102, 8, 13), (101, 7, 13)])
            worker._log_timeout_context([(102, 8, 13)])
            worker._log_timeout_context([(103, 9, 13)])
            self.assertEqual(log.call_count, 2)
            self.assertIn("#8", log.call_args_list[0].args[0])
            self.assertIn("ec-probe read", log.call_args_list[0].args[0])
            near.assert_called_with(103, tolerance=5.0)

    def test_ec_watch_query_outage_and_fuse(self):
        cfg = Mock()
        cfg.get.side_effect = lambda _, key, default=None: 5 if key == "ec_fuse_count" else default
        ec = Mock(dry_run=False, restore_required=True)
        worker = ControlWorker(cfg, ec, Mock(), use_sim=False)
        worker.thread = Mock()
        worker._stop_requested.clear()
        events = [(i, i, 13) for i in range(5)]
        with (patch("qdeck_ec.recent_acpi_events", side_effect=[None, None, [], events[:4], events]) as query,
              patch("qdeck_ec.Log.write") as log,
              patch("qdeck_ec.time.monotonic", side_effect=[0, 60, 120, 180, 240])):
            for _ in range(3):
                worker._ec_safety_watch()
            log.assert_called_once()
            self.assertIn("查询已恢复", log.call_args.args[0])
            worker._ec_safety_watch()
            ec.stop_writes.assert_not_called()
            worker._ec_safety_watch()
            ec.stop_writes.assert_called_once_with()
            ec.restore_auto.assert_called_once_with()
            self.assertEqual([c.kwargs["log_error"] for c in query.call_args_list],
                             [True, False, False, True, True])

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
        self.ec.wrote_anything = True  # 已接管，以下测试从第二次调速开始。
        self.enterContext(patch("qdeck_ec._proc_paths", return_value=[]))
        self.enterContext(patch("qdeck_ec.Log.write"))

    def apply(self, *results):
        self.ec._run_probe.side_effect = results
        return self.ec.apply_result(66, 40, source="auto")

    def test_ambiguous_probe_zero_is_recorded_without_an_extra_request(self):
        from qdeck_ec_trace import ECActivity
        trace = ECActivity()
        reply = SimpleNamespace(stdout="0 (0x00)", stderr="", returncode=0)
        with (patch("qdeck_ec.ec_activity", trace),
              patch("qdeck_ec.subprocess.run", return_value=reply) as run):
            ok, raw = ECController._run_probe(self.ec, ["read", "0x2C"])
        run.assert_called_once()
        self.assertTrue(ok)
        self.assertEqual(raw, reply.stdout)
        self.assertIn("无法区分零值与读取失败", trace.tail()[0])
        self.assertIn("读 1 次，写 0 次", trace.fan_requests()["ec-probe"])

    def test_request_summary_keeps_totals_beyond_trace_and_includes_timeouts(self):
        from qdeck_ec_trace import ECActivity
        trace = ECActivity()
        with patch("qdeck_ec_trace.monotonic", side_effect=[10, 10.5, 11, 11.25]):
            with self.assertRaises(TimeoutError), trace.track("a", backend="ec-probe", verb="read"):
                raise TimeoutError
            with trace.track("b", backend="PawnIO", verb="write"):
                pass
        for index in range(300):
            with trace.track("固件 WMI"):
                pass
        counts = trace.fan_requests()
        self.assertIn("读 1 次，写 0 次，平均 500.0 ms", counts["ec-probe"])
        self.assertIn("读 0 次，写 1 次，平均 250.0 ms", counts["PawnIO"])

    def test_manual_apply_skips_unchanged_channel_even_inside_deadband(self):
        for pair, reg, value in [((56, 40), "0x2C", 56), ((55, 41), "0x2D", 41)]:
            with self.subTest(pair=pair):
                self.ec.last_written = (55, 40)
                self.ec._last_write_at = None
                self.ec._run_probe.reset_mock()
                self.ec._run_probe.side_effect = [(True, ""), (True, str(value))]
                result = self.ec.apply_result(*pair, force=True, source="manual")
                self.assertIs(result, FanApplyResult.APPLIED)
                self.assertEqual(self.ec.last_written, pair)
                self.assertEqual([c.args[0][:2] for c in self.ec._run_probe.call_args_list],
                                 [["write", reg], ["read", reg]])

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
        self.apply((False, "ec-probe 超时"), (True, ""), (True, ""), (True, "255"), (True, "255"))
        self.assertEqual(self.ec.fail_count, 1)


class FanApplyTests(unittest.TestCase):
    def test_manual_result_distinguishes_write_interval_and_same_target(self):
        controller = SimpleNamespace(
            profile=SimpleNamespace(uses_native_fan_control=True), dry_run=False, can_control=True,
            cfg=Mock(), last_written=(50, 55), _last_write_at=10.0, _apply_native=Mock(return_value=FanApplyResult.APPLIED),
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
