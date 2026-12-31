"""Replay the 911X control lifecycle without any firmware or process access."""
import subprocess
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qdeck_ec import ControlWorker, ECController, FanApplyResult
from qdeck_diagnostics import ec_fuse_state
from qdeck_hardware import firmware_profile, match_device_profile


class FanLifecycleTests(unittest.TestCase):
    def setUp(self):
        profile = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        profile = firmware_profile(profile, 48, 269, "standard")
        self.control = {"dry_run": True, "hysteresis_pct": 5}
        cfg = Mock(data={"control": self.control})
        cfg.set.side_effect = lambda value, section, key: self.control.update({key: value})
        cfg.get.side_effect = lambda section, key=None, default=None: (
            self.control.get(key, default) if key else self.control)
        self.enterContext(patch("qdeck_ec.device_profile", return_value=profile))
        self.enterContext(patch("qdeck_ec.Log"))
        self.enterContext(patch("qdeck_ec.is_admin", return_value=True))
        self.enterContext(patch("qdeck_ec._proc_paths", return_value=[]))
        self.enterContext(patch.object(ECController, "_resolve_probe", lambda ec: setattr(ec, "exe", "mock")))
        self.enterContext(patch.object(ECController, "_sibling_report", return_value=[]))
        native = self.enterContext(patch("qdeck_ec.GmWmiSensors")).return_value
        native.native_sku, native.native_protocol = 48, 269
        native.verify_native.return_value = (True, "ok")
        self.delay = self.enterContext(patch("qdeck_ec.time.sleep"))
        self.run = self.enterContext(patch("qdeck_ec.subprocess.run"))
        self.ec = ECController(cfg)
        self.cpu, self.gpu = self.ec.REG_CPU, self.ec.REG_GPU
        self.run.assert_not_called()
        self.assertTrue(self.ec.restore_auto())
        self.run.assert_not_called()
        self.assertTrue(self.ec.set_session_follow(True))
        self.control["dry_run"] = False

    def replay(self, *outputs):
        self.run.reset_mock()
        self.run.side_effect = [
            out if isinstance(out, (Exception, SimpleNamespace)) else SimpleNamespace(returncode=0, stdout=out, stderr="")
            for out in outputs]

    def commands(self):
        return [call.args[0][1:] for call in self.run.call_args_list]

    def writes(self):
        return [args[1:] for args in self.commands() if args[0] == "write"]

    def worker(self):
        worker = ControlWorker(self.ec.cfg, self.ec, Mock(), False)
        worker.thread = Mock()
        worker._stop_requested.clear()
        return worker

    def test_threshold_before_first_command_never_touches_either_register(self):
        worker = self.worker()
        self.control.update(ec_fuse_window_min=10, ec_fuse_count=5)
        with patch("qdeck_ec.recent_acpi_events", return_value=[(i, i, 13) for i in range(5)]) as log:
            self.assertFalse(worker.prepare_fan_cycle())
            self.assertFalse(worker.check_fan_safety())
        log.assert_called_once_with(timeouts_only=True, minutes=10, log_error=True)
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.restore_required)
        self.assertEqual(ec_fuse_state(worker), "已阻止曲线接管")
        self.run.assert_not_called()

    def test_automatic_and_manual_share_query_and_recheck_changed_limit(self):
        worker = self.worker()
        self.control.update(ec_fuse_count=5)
        events = [(i, i, 13) for i in range(4)]
        with patch("qdeck_ec.recent_acpi_events", return_value=events) as query:
            self.assertTrue(worker.prepare_fan_cycle())
            self.assertTrue(worker.check_fan_safety())
            self.assertEqual(query.call_count, 1)
            self.control["ec_fuse_count"] = 4
            self.assertFalse(worker.check_fan_safety())
            self.assertEqual(query.call_count, 2)
        self.run.assert_not_called()

    def test_manual_idle_and_readonly_skip_event_query(self):
        worker = self.worker()
        self.control["auto_apply"] = False
        with patch("qdeck_ec.recent_acpi_events", return_value=[]) as query:
            self.assertFalse(worker.prepare_fan_cycle())
            query.assert_not_called()
            self.assertTrue(worker.check_fan_safety())
            self.control["dry_run"] = True
            self.assertFalse(worker.prepare_fan_cycle())
            self.assertFalse(worker.check_fan_safety())
            query.assert_called_once()
        self.run.assert_not_called()

    def test_fuse_after_takeover_restores_and_verifies_only_automatic_targets(self):
        self.replay("255", "255", "", "", "55", "60")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.replay("", "", "255", "255")
        worker = self.worker()
        with patch("qdeck_ec.recent_acpi_events", return_value=[(i, i, 13) for i in range(5)]):
            self.assertFalse(worker.prepare_fan_cycle())
        self.assertFalse(self.ec.restore_required)
        self.assertTrue(self.ec.dry_run)
        self.assertEqual(ec_fuse_state(worker), "已确认自动调度")
        self.assertEqual(self.commands(), [["write", self.cpu, "0xff"], ["write", self.gpu, "0xff"],
                                           ["read", self.cpu], ["read", self.gpu]])

    def test_unchanged_pair_yields_to_new_oem_process(self):
        self.replay("255", "255", "", "", "55", "60")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.replay("", "", "255", "255")
        with patch("qdeck_ec._proc_paths", return_value=["OEM"]):
            self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.restore_required)
        self.assertEqual(self.writes(), [[self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertEqual(self.ec.fail_count, 0)
        self.assertIn("官方控制台", self.ec.control_notice)

    def test_sleep_interrupts_pair_and_wake_requires_fresh_sample_and_consent(self):
        worker = self.worker()
        self.replay("255", "255", "", "", "", "255", "255")
        self.delay.side_effect = lambda _: worker.power_changed(True)
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        worker._release_thread.join(3)
        self.assertFalse(worker._release_thread.is_alive())
        self.assertEqual(self.writes(), [[self.cpu, "0x37"], [self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertFalse(self.ec.restore_required)
        self.assertTrue(self.control["dry_run"])
        self.assertFalse(self.ec.can_control)
        stale = worker._power_epoch
        worker.power_changed(False)
        frame = SimpleNamespace(FirmwareReady=True)
        worker.latest = {"ok": True}
        worker._accept_wake_sample(stale, frame)
        self.assertFalse(self.ec.can_control)
        worker._accept_wake_sample(worker._power_epoch, SimpleNamespace(FirmwareReady=False))
        self.assertFalse(self.ec.can_control)
        worker._accept_wake_sample(worker._power_epoch, frame)
        self.assertTrue(self.ec.can_control)
        self.assertTrue(self.ec.dry_run)
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.READ_ONLY)

    def test_missed_notification_stale_frame_forces_read_only_without_probe(self):
        worker = self.worker()
        self.assertTrue(worker._allow_frame(0, 44.99, True))
        self.assertFalse(worker._allow_frame(0, 45, True))
        worker._release_thread.join(3)
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.can_control)
        self.run.assert_not_called()

    def test_resume_while_release_pending_cannot_rearm_or_duplicate_release(self):
        worker = self.worker()
        self.ec.wrote_anything = True
        self.replay("", "", "255", "255")
        entered, finish = threading.Event(), threading.Event()
        release = self.ec.release_for_sleep

        def delayed_release():
            entered.set()
            if not finish.wait(3):
                raise TimeoutError("release gate")
            return release()

        worker.latest = {"ok": True}
        frame = SimpleNamespace(FirmwareReady=True)
        with patch.object(self.ec, "release_for_sleep", side_effect=delayed_release) as calls:
            worker.power_changed(True)
            first = worker._release_thread
            try:
                self.assertTrue(entered.wait(2))
                worker.power_changed(False)
                self.assertIs(first, worker._release_thread)
                worker._accept_wake_sample(worker._power_epoch, frame)
                self.assertFalse(self.ec.can_control)
            finally:
                finish.set()
                first.join(3)
            self.assertFalse(first.is_alive())
            calls.assert_called_once()
        self.assertEqual(self.writes(), [[self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertFalse(self.ec.restore_required)
        self.assertTrue(self.ec.power_hold)
        worker._accept_wake_sample(worker._power_epoch, frame)
        self.assertTrue(self.ec.can_control)
        self.assertTrue(self.ec.dry_run)

    def test_lost_resume_expires_only_after_suspend_then_requires_another_frame(self):
        worker = self.worker()
        with patch("qdeck_ec.time.monotonic", return_value=100) as clock:
            worker.power_changed(True)
            worker._release_thread.join(3)
            sleeping = worker._power_epoch
            # A long sampling gap could have started before suspend.
            clock.return_value = 101
            self.assertFalse(worker._allow_frame(sleeping, 60, True))
            self.assertTrue(worker._sleeping)
            clock.return_value = 145
            self.assertFalse(worker._allow_frame(sleeping, 5, True))
            self.assertFalse(worker._sleeping)
        worker.latest = {"ok": True}
        frame = SimpleNamespace(FirmwareReady=True)
        worker._accept_wake_sample(sleeping, frame)
        self.assertTrue(self.ec.power_hold)
        worker._accept_wake_sample(worker._power_epoch, frame)
        self.assertTrue(self.ec.can_control)
        self.assertTrue(self.ec.dry_run)
        self.run.assert_not_called()

    def test_timeout_cannot_override_a_newer_suspend(self):
        worker = self.worker()
        original = worker.power_changed

        def suspend_before_timeout(*args, **kwargs):
            original(True)
            original(*args, **kwargs)

        with patch.object(worker, "power_changed", side_effect=suspend_before_timeout):
            self.assertFalse(worker._allow_frame(0, 45, True))
        worker._release_thread.join(3)
        self.assertTrue(worker._sleeping)
        self.assertEqual(worker._power_epoch, 1)
        self.assertTrue(self.ec.power_hold)
        self.run.assert_not_called()

    def test_lost_resume_never_replays_failed_release_or_clears_ownership(self):
        worker = self.worker()
        self.ec.wrote_anything = True
        self.replay("", "", "255", "60", "", "255", "60", "", "255", "60")
        with patch("qdeck_ec.time.monotonic", return_value=100) as clock:
            worker.power_changed(True)
            worker._release_thread.join(3)
            self.assertTrue(self.ec.restore_required)
            self.run.reset_mock()
            clock.return_value = 160
            self.assertFalse(worker._allow_frame(worker._power_epoch, 60, False))
            self.assertFalse(worker._sleeping)
            worker.latest = {"ok": True}
            worker._accept_wake_sample(worker._power_epoch, SimpleNamespace(FirmwareReady=True))
        self.assertTrue(self.ec.restore_required)
        self.assertTrue(self.ec.power_hold)
        self.assertFalse(self.ec.can_control)
        self.run.assert_not_called()

    def test_sleep_failed_readback_blocks_resume_until_verified_manual_release(self):
        worker = self.worker()
        self.ec.wrote_anything = True
        self.replay("", "", "255", "60", "", "255", "60", "", "255", "60")
        worker.power_changed(True)
        worker._release_thread.join(3)
        self.assertIn("未确认", self.ec.control_notice)
        self.assertTrue(self.ec.restore_required)
        self.replay("", "", "255", "255")
        self.assertTrue(self.ec.restore_auto())
        worker.power_changed(False)
        worker.latest = {"ok": True}
        worker._accept_wake_sample(worker._power_epoch, SimpleNamespace(FirmwareReady=True))
        self.assertTrue(self.ec.can_control)
        self.assertTrue(self.ec.dry_run)

    def test_sleep_during_read_only_never_starts_a_release(self):
        worker = self.worker()
        self.control["dry_run"] = True
        worker.power_changed(True)
        worker.power_changed(False)
        self.assertIsNone(worker._release_thread)
        self.run.assert_not_called()

    def test_native_suspend_releases_owner_and_requires_readback(self):
        self.ec.profile = firmware_profile(self.ec.profile, 48, 512, "standard")
        self.ec.native_fan_supported = True
        self.ec.wrote_anything = True
        self.ec.native.fan_owner.return_value = 0
        worker = self.worker()
        worker.power_changed(True)
        worker._release_thread.join(3)
        self.ec.native.set_fan_owner.assert_called_once_with(0)
        self.ec.native.write_native_fans.assert_called_once_with(255, 255, 255)
        self.ec.native.fan_owner.assert_called_once()
        self.assertFalse(self.ec.restore_required)
        self.assertTrue(self.ec.dry_run)
        self.run.assert_not_called()

    def test_ambiguous_zero_does_not_authorize_takeover(self):
        self.replay("255", "0 (0x00)")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.writes(), [])
        self.assertFalse(self.ec.restore_required)
        self.assertTrue(self.ec.dry_run)
        self.assertIn("0x2D", self.ec.last_fan_check)
        self.assertIn("真实零值", self.ec.last_fan_check)

    def test_zero_target_blocks_whole_pair_without_probe_and_can_be_edited(self):
        self.assertIs(self.ec.apply_result(55, 0.49, force=True), FanApplyResult.FAILED)
        self.run.assert_not_called()
        self.assertTrue(self.ec.dry_run)
        self.assertTrue(self.ec.can_control)
        self.assertIsNone(self.ec.last_probe_failure)
        self.assertIn("0%", self.ec.control_notice)
        self.assertTrue(self.ec.set_session_follow(True))
        self.assertFalse(self.ec.control_notice)
        self.control["dry_run"] = False
        self.replay("255", "255", "", "", "55", "60")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.APPLIED)

    def test_zero_target_during_follow_releases_even_inside_minimum_interval(self):
        self.replay("255", "255", "", "", "55", "60", "", "", "255", "255")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.assertIs(self.ec.apply_result(0, 70), FanApplyResult.FAILED)
        self.assertEqual(self.writes(), [[self.cpu, "0x37"], [self.gpu, "0x3c"],
                                         [self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.restore_required)
        self.assertIn("已恢复", self.ec.probe_msg)

    def test_unconfirmed_release_prevents_resume_even_after_edit(self):
        self.ec.wrote_anything = True
        self.replay("", "", "255", "60", "", "255", "60", "", "255", "60")
        self.assertIs(self.ec.apply_result(0, 60), FanApplyResult.FAILED)
        self.assertTrue(self.ec.restore_required)
        self.assertFalse(self.ec.can_control)
        self.assertIn("未确认", self.ec.probe_msg)

    def test_ambiguous_zero_cannot_confirm_a_zero_write(self):
        self.replay("0x00")
        self.assertFalse(self.ec._confirm_fan(self.cpu, 0, "test"))
        self.assertEqual(self.run.call_count, 1)
        self.assertIn("无法确认", self.ec.last_fan_check)
        self.assertEqual(self.ec.confirm_fail_count, 1)

    def test_slow_probe_recheck_fits_budget_and_reports_each_duration(self):
        from qdeck_fan_exchange import FanReply
        now = [0.0]
        def read(reg, source, *, timeout, cancel_on_pause):
            self.assertEqual(reg, self.gpu)
            if source == "写入确认":
                now[0] += 1.295
                return FanReply("AmbiguousZero")
            self.assertGreaterEqual(timeout, 1.285)
            now[0] += 1.285
            return FanReply("Read", 52)
        def delay(seconds):
            now[0] += seconds
            return False
        with patch("qdeck_ec.time.monotonic", side_effect=lambda: now[0]), \
                patch.object(self.ec._stop_writes, "wait", side_effect=delay), \
                patch.object(self.ec, "_read_fan", side_effect=read) as calls:
            self.assertTrue(self.ec._confirm_fan(self.gpu, 52, "auto"))
        self.assertEqual(calls.call_count, 2)
        self.assertIn("1295 ms", self.ec.last_fan_check)
        self.assertIn("1285 ms", self.ec.last_fan_check)
        self.assertIn("2700 ms", self.ec.last_fan_check)
        self.run.assert_not_called()

    def test_recheck_retains_short_ipc_deadline_and_bounds_slow_probe(self):
        from qdeck_fan_exchange import FanReply
        for backend, elapsed, expected in ((Mock(), 1.2, 1), (None, 7.9, 1.1), (None, 1.4, 2.5)):
            with self.subTest(elapsed=elapsed), patch.object(self.ec, "_exchange", backend), \
                    patch.object(self.ec._stop_writes, "wait", return_value=False), \
                    patch("qdeck_ec.time.monotonic", return_value=0) as clock:
                def read(*args, **kwargs):
                    if clock.return_value == 0:
                        clock.return_value = elapsed
                        return FanReply("Read", 51)
                    self.assertAlmostEqual(kwargs["timeout"], expected)
                    return FanReply("Read", 52)
                with patch.object(self.ec, "_read_fan", side_effect=read):
                    self.assertTrue(self.ec._confirm_fan(self.gpu, 52, "auto"))

    def test_nonzero_target_with_two_zero_replies_still_releases(self):
        self.replay("255", "255", "", "", "0", "0", "", "", "255", "255")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.run.call_count, 10)
        self.assertFalse(self.ec.restore_required)
        self.assertEqual(self.ec.confirm_fail_count, 1)
        self.assertEqual(self.writes()[-2:], [[self.cpu, "0xff"], [self.gpu, "0xff"]])

    def test_preflight_only_on_takeover_and_no_traffic_for_stable_target(self):
        self.replay("255", "255", "", "", "55", "60")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.UNCHANGED)
        self.assertEqual(self.commands(), [["read", self.cpu], ["read", self.gpu],
                         ["write", self.cpu, "0x37"], ["write", self.gpu, "0x3c"],
                         ["read", self.cpu], ["read", self.gpu]])
        self.replay("", "", "255", "255")
        self.assertTrue(self.ec.restore_auto())
        self.assertEqual(self.run.call_count, 4)
        self.ec._last_write_at = None
        self.replay("255", "broken")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.writes(), [])
        self.assertTrue(self.ec.dry_run)

    def test_cancel_between_writes_releases_without_recording_a_probe_failure(self):
        self.replay("255", "255", "", "", "", "255", "255")
        self.delay.side_effect = lambda seconds: self.control.update(dry_run=True)
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        self.assertEqual(self.writes(), [[self.cpu, "0x37"], [self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertIsNone(self.ec.last_probe_failure)
        self.assertFalse(self.ec.restore_required)
        self.assertFalse(self.ec._stop_writes.is_set())

    def test_stop_during_preflight_never_issues_a_target(self):
        self.replay("255", "255")
        replies = self.run.side_effect

        def cancel(*args, **kwargs):
            self.ec.stop_writes()
            return next(replies)

        self.run.side_effect = cancel
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        self.assertEqual(self.writes(), [])
        self.assertFalse(self.ec.restore_required)

    def test_only_retry_unconfirmed_channel_but_require_both_in_same_round(self):
        self.ec.wrote_anything = True
        self.ec._dir_cpu, self.ec._dir_gpu = 1, -1
        self.replay("", "", "255", "60", "", "55", "255", "", "255", "255")
        self.assertTrue(self.ec.restore_auto())
        self.assertEqual(self.run.call_count, 10)
        self.assertEqual(self.writes(), [[reg, "0xff"] for reg in (self.cpu, self.gpu, self.gpu, self.cpu)])
        self.assertEqual((self.ec._dir_cpu, self.ec._dir_gpu), (0, 0))
        self.assertFalse(self.ec.restore_required)

    def test_restore_write_timeout_still_requires_confirmation(self):
        self.ec.wrote_anything = True
        self.replay("", subprocess.TimeoutExpired("mock", 6), "255", "255", "", "255", "255")
        self.assertTrue(self.ec.restore_auto())
        self.assertEqual(self.run.call_count, 7)
        self.assertEqual(self.writes()[-1], [self.gpu, "0xff"])

    def test_failed_release_keeps_recovery_pending(self):
        self.ec.wrote_anything = True
        self.replay("", "", "255", "60", "", "255", "60", "", "255", "60")
        self.assertFalse(self.ec.restore_auto())
        self.assertTrue(self.ec.restore_required)
        self.assertEqual(self.run.call_count, 10)
        self.assertEqual(self.writes().count([self.cpu, "0xff"]), 1)

    def test_first_write_timeout_and_config_failure_still_restore(self):
        self.ec.cfg.set.side_effect = OSError("save unavailable")
        self.replay("255", "255", subprocess.TimeoutExpired("mock", 6), "", "", "255", "255")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.writes()[-2:], [[self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.restore_required)

    def test_first_command_rejected_before_io_never_attempts_restoration(self):
        self.replay("255", "255", SimpleNamespace(returncode=0, stdout="", stderr="Could not acquire EC lock"))
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.ec.write_count, 0)
        self.assertFalse(self.ec.restore_required)
        self.assertEqual(self.run.call_count, 3)
        self.assertIn("acquire EC lock", self.ec.last_error)

    def test_lock_failure_on_second_channel_still_releases_first(self):
        refused = SimpleNamespace(returncode=0, stdout="", stderr="Could not acquire EC lock")
        self.replay("255", "255", "", refused, "", "", "255", "255")
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.writes()[-2:], [[self.cpu, "0xff"], [self.gpu, "0xff"]])
        self.assertEqual(self.ec.fail_count, 1)
        self.assertFalse(self.ec.restore_required)

    def test_stdout_cannot_mask_diagnostic_on_stderr(self):
        self.replay(SimpleNamespace(returncode=0, stdout="255", stderr="unexpected diagnostic"))
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.ec.read_fail_count, 1)
        self.assertEqual(self.writes(), [])

    def test_zero_deadband_accepts_one_point_change(self):
        self.ec.last_written = (55, 60)
        self.ec.wrote_anything = True
        self.control["hysteresis_pct"] = 0
        self.replay("", "56")
        self.assertIs(self.ec.apply_result(56, 60), FanApplyResult.APPLIED)
        self.assertEqual(self.writes(), [[self.cpu, "0x38"]])

    def test_native_cancel_before_and_after_claim(self):
        self.ec.profile = firmware_profile(self.ec.profile, 48, 512, "standard")
        self.ec.native_fan_supported = True
        native = self.ec.native

        def cancel_query():
            self.control["dry_run"] = True
            return 0

        native.fan_owner.side_effect = cancel_query
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        native.set_fan_owner.assert_not_called()
        native.write_native_fans.assert_not_called()

        def cancel_claim(owner):
            self.control["dry_run"] = True
            return True

        self.control["dry_run"] = False
        native.fan_owner.side_effect = [0, 0]
        native.set_fan_owner.side_effect = cancel_claim
        self.assertIs(self.ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        self.assertEqual([c.args[0] for c in native.set_fan_owner.call_args_list], [1, 0])
        native.write_native_fans.assert_called_once_with(255, 255, 255)
        self.assertFalse(self.ec.restore_required)
