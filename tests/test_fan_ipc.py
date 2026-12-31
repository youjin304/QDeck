"""A real pipe and .NET process, with only an in-memory two-channel link."""
from concurrent.futures import ThreadPoolExecutor
import os
import threading
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from native.build import _compile
from qdeck_diagnostics import fan_failure_details
from qdeck_ec import ControlWorker, ECController, FanApplyResult
from qdeck_fan_exchange import FanExchangeClient, FanReply, _decode
from qdeck_hardware import firmware_profile, match_device_profile


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class FanIpcTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = Path(__file__).resolve().parents[1]
        cls.exe = _compile(Path(folder.name) / "replay.exe",
                           [root / "native/FanExchange.cs", root / "native/FanProtocol.cs",
                            root / "native/PawnIoFanLink.cs", root / "native/PawnIoSession.cs",
                            root / "tests/PawnIoReplay.cs",
                            root / "tests/ReplayLink.cs", root / "tests/FanReplayHost.cs"], [], True)

    def start(self, scenario="normal"):
        process = subprocess.Popen([self.exe, scenario], cwd=self.exe.parent,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        client = FanExchangeClient(process)
        self.addCleanup(client.close)
        return client

    def controller(self, scenario="normal"):
        client = self.start(scenario)
        self.client = client
        self.calls = []

        def request(channel, target=None, *, timeout, cancel_on_pause=False):
            # Short deadlines only after preflight, for deliberately missing replies.
            if scenario == "hung" and len(self.calls) >= 2:
                timeout = 0.08
            elif (scenario, len(self.calls)) in (("late", 2), ("late-read", 4)):
                timeout = 0.12
            result = exchange(channel, target, timeout=timeout, cancel_on_pause=cancel_on_pause)
            self.calls.append((channel, target, result))
            return result

        exchange = client.exchange
        self.enterContext(patch.object(client, "exchange", side_effect=request))
        profile = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        profile = firmware_profile(profile, 48, 269, "standard")
        cfg = Mock(data={"control": {"dry_run": False}})
        cfg.get.side_effect = lambda *keys, default=None: default
        cfg.set.side_effect = lambda value, section, key: cfg.data[section].update({key: value})
        self.enterContext(patch("qdeck_ec.device_profile", return_value=profile))
        self.enterContext(patch("qdeck_ec.is_admin", return_value=True))
        self.enterContext(patch("qdeck_ec._proc_paths", return_value=[]))
        self.enterContext(patch("qdeck_ec.Log"))
        self.delay = self.enterContext(patch("qdeck_ec.time.sleep"))
        native = self.enterContext(patch("qdeck_ec.GmWmiSensors")).return_value
        native.native_sku, native.native_protocol = 48, 269
        native.verify_native.return_value = (True, "offline")
        self.enterContext(patch.object(ECController, "_resolve_probe", lambda ec: setattr(ec, "_exchange", client)))
        self.enterContext(patch.object(ECController, "_run_probe", side_effect=AssertionError("legacy fallback")))
        ec = ECController(cfg)
        self.assertTrue(ec.can_control)
        self.assertIsNone(ec.exe)
        self.assertEqual(self.calls, [])
        return ec

    def writes(self):
        return [(c, v) for c, v, _ in self.calls if v is not None]

    @patch("qdeck_ec.ac_line_status", return_value=1)
    def test_one_shot_read_cannot_arm_or_skip_next_preflight(self, _ac):
        ec = self.controller()
        ec.pawnio = True
        ec.session_armed = False
        self.assertTrue(ec.test_pawnio_read()[0])
        self.assertIn("自动档", ec.pawnio_read_test)
        self.assertFalse(ec.test_pawnio_read()[0])
        self.assertFalse(ec.session_armed)
        self.assertFalse(ec.restore_required)
        self.assertTrue(ec.dry_run)
        self.assertEqual([(c, v) for c, v, _ in self.calls], [("cpu", None)])
        self.assertTrue(ec.set_session_follow(True))
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.APPLIED)
        self.assertEqual([(c, v) for c, v, _ in self.calls[1:3]], [("cpu", None), ("gpu", None)])
        self.assertTrue(ec.restore_auto())

    @patch("qdeck_ec.ac_line_status", return_value=1)
    def test_one_shot_timeout_stays_read_only_and_never_restores(self, ac):
        ec = self.controller("timeout-receive")
        ec.pawnio = True
        ec.session_armed = False
        ac.return_value = 0
        self.assertFalse(ec.test_pawnio_read()[0])
        self.assertFalse(self.calls)
        ac.return_value = 1
        self.assertFalse(ec.test_pawnio_read()[0])
        self.assertIn("等待 EC 返回数据", ec.pawnio_read_test)
        self.assertTrue(ec.pawnio_locked)
        self.assertFalse(ec.test_pawnio_read()[0])
        self.assertFalse(ec.set_session_follow(True))
        self.assertTrue(ec.restore_auto())
        self.assertEqual([(c, v) for c, v, _ in self.calls], [("cpu", None)])

    def test_both_channels_and_verified_zero_use_one_session(self):
        ec = self.controller("initial-zero")
        self.assertIs(ec.apply_result(0, 60), FanApplyResult.APPLIED)
        self.assertEqual(ec.last_written, (0, 60))
        self.assertIs(ec.apply_result(0, 60), FanApplyResult.UNCHANGED)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(self.calls[0][2], FanReply("Read", 0))
        self.assertEqual(self.calls[4][2], FanReply("Read", 0))
        ec.stop_writes()
        self.assertTrue(ec.restore_auto())
        self.assertFalse(ec.restore_required)
        self.assertEqual(self.writes(), [("cpu", 0), ("gpu", 60), ("cpu", 255), ("gpu", 255)])
        self.assertEqual([item[2].value for item in self.calls[-2:]], [255, 255])
        self.assertTrue(self.client.connected)

    def test_pawnio_two_channels_zero_and_restoration(self):
        ec = self.controller("pawnio")
        self.assertIs(ec.apply_result(0, 60), FanApplyResult.APPLIED)
        self.assertIs(ec.apply_result(0, 60), FanApplyResult.UNCHANGED)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [0, 60])
        ec.stop_writes()
        self.assertTrue(ec.restore_auto())
        self.assertFalse(ec.restore_required)
        self.assertEqual(self.writes(), [("cpu", 0), ("gpu", 60), ("cpu", 255), ("gpu", 255)])
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])

    def test_pawnio_short_read_blocks_preflight(self):
        ec = self.controller("pawnio-empty")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[0][2], FanReply("IoError"))
        self.assertFalse(ec.restore_required)
        self.assertEqual(self.writes(), [])

    def test_pawnio_event_prevents_takeover_without_a_restore(self):
        ec = self.controller("pawnio-event")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls, [("cpu", None, FanReply("Busy"))])
        self.assertFalse(ec.restore_required)
        self.assertEqual(self.writes(), [])

    def test_pawnio_missing_final_status_releases_without_repeating_target(self):
        ec = self.controller("pawnio-status")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[2][2], FanReply("StatusReadFailed", None, True))
        self.assertEqual(self.writes(), [("cpu", 45), ("cpu", 255), ("gpu", 255)])
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])
        self.assertTrue(ec.dry_run)
        self.assertFalse(ec.restore_required)
        self.assertEqual(ec.fail_count, 1)

    def test_pawnio_release_with_status_gap_requires_both_readbacks_but_no_duplicate_ff(self):
        ec = self.controller("pawnio-release-status")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.APPLIED)
        ec.stop_writes()
        self.assertTrue(ec.restore_auto())
        self.assertEqual(self.calls[6][2], FanReply("StatusReadFailed", None, True))
        self.assertEqual(self.writes()[2:], [("cpu", 255), ("gpu", 255)])
        self.assertEqual([r.value for _, _, r in self.calls[8:]], [255, 255])
        self.assertFalse(ec.restore_required)
        self.assertEqual(ec.fail_count, 1)

    def test_pawnio_release_with_status_gap_and_mismatch_retries_only_unconfirmed_side(self):
        ec = self.controller("pawnio-release-ignored")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.APPLIED)
        ec.stop_writes()
        self.assertTrue(ec.restore_auto())
        self.assertEqual(self.calls[6][2], FanReply("StatusReadFailed", None, True))
        self.assertEqual([r.value for _, _, r in self.calls[8:10]], [45, 255])
        self.assertEqual(self.writes()[2:], [("cpu", 255), ("gpu", 255), ("cpu", 255)])
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])
        self.assertFalse(ec.restore_required)

    def test_pawnio_lost_write_keeps_restore_obligation(self):
        ec = self.controller("pawnio-lost")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[2][2], FanReply("IoError", None, True))
        self.assertEqual(len(self.calls), 4)  # One recovery request discovered the shared fault.
        self.assertFalse(ec.restore_auto())
        self.assertEqual(len(self.calls), 5)  # Only an explicit retry sent another request.
        self.assertTrue(ec.restore_required)
        self.assertTrue(ec.dry_run)
        self.assertTrue(all(r == FanReply("Unresolved") for _, _, r in self.calls[3:]))
        self.assertEqual([(c, v) for c, v in self.writes() if v != 255], [("cpu", 45)])
        report = dict(fan_failure_details(ec))
        self.assertIn("IoError", report["最近调速通信异常"])
        self.assertIn("0x2C", report["最近调速通信异常"])
        self.assertIn("Unresolved", report["最近交还通信异常"])
        self.assertIn("未确认", report["最近交还结果"])
        self.assertEqual(len(self.calls), 5)

    def test_pawnio_unexpected_output_after_send_preserves_uncertainty(self):
        ec = self.controller("pawnio-stale")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[2][2], FanReply("UnexpectedOutput", None, True))
        self.assertEqual(self.calls[3][2], FanReply("Unresolved"))
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(ec.restore_required)
        self.assertTrue(self.client.connected)

    def test_pawnio_incomplete_restore_read_stops_both_channels(self):
        ec = self.controller("pawnio-release-read")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.APPLIED)
        self.assertFalse(ec.restore_auto())
        self.assertTrue(ec.restore_required)
        self.assertEqual(len(self.calls), 10)
        self.assertEqual([r.status for _, _, r in self.calls[-2:]], ["IoError", "Unresolved"])

    def test_pawnio_successful_port_io_does_not_prove_target(self):
        ec = self.controller("pawnio-ignored")
        self.assertIs(ec.apply_result(45, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[2][2], FanReply("Sent", None, True))
        self.assertEqual(self.calls[4][2], FanReply("Read", 255))
        self.assertFalse(ec.restore_required)
        self.assertTrue(ec.dry_run)

    def test_monitor_displays_verified_zero_but_not_automatic_as_duty(self):
        ec = self.controller("initial-zero")
        ec.cfg.set(True, "control", "dry_run")
        worker = ControlWorker(ec.cfg, ec, Mock(), use_sim=False)
        self.assertEqual(worker._read_ec_fan(ec.REG_CPU), 0)
        self.assertIsNone(worker._read_ec_fan(ec.REG_GPU))
        self.assertEqual(self.writes(), [])

    def test_busy_before_submission_never_restores(self):
        ec = self.controller("busy")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[-1][2], FanReply("Busy"))
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(ec.restore_required)
        self.assertEqual(ec.write_count, 0)

    def test_lost_write_reply_recovers_without_repeating_target(self):
        ec = self.controller("lost")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        reply = self.calls[2][2]
        self.assertEqual(reply.status, "Timeout")
        self.assertTrue(reply.may_have_written)
        self.assertIn("底层调用抛出超时异常", reply.detail)
        self.assertEqual(self.writes(), [("cpu", 55), ("cpu", 255), ("gpu", 255)])
        self.assertFalse(ec.restore_required)
        self.assertTrue(ec.dry_run)

    def test_write_timeout_keeps_phase_and_submission_boundary(self):
        for stage, label in (("start", "等待发送写命令"), ("input", "等待发送寄存器地址"),
                             ("target", "等待发送目标值"), ("finish", "等待 EC 处理目标值")):
            with self.subTest(stage=stage):
                ec = self.controller("write-" + stage)
                self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
                reply = self.calls[2][2]
                self.assertEqual(reply.status, "Timeout")
                self.assertIs(reply.may_have_written, stage == "finish")
                self.assertIn("8 次轮询", reply.detail)
                self.assertIn(label, ec.control_notice)
                self.assertIn("目标值可能已发出" if stage == "finish" else "目标值未发出", reply.detail)
                self.assertEqual(self.writes(), [("cpu", 55)] +
                                 ([("cpu", 255), ("gpu", 255)] if stage == "finish" else []))
                self.assertFalse(ec.restore_required)
                self.assertTrue(ec.dry_run)
                self.assertIn(label, dict(fan_failure_details(ec))["最近调速通信异常"])

    def test_pawnio_release_busy_uses_same_round_pair_and_keeps_fault_visible(self):
        for mode in ("auto", "manual"):
            with self.subTest(mode=mode), patch("qdeck_ec.ac_line_status", return_value=1):
                ec = self.controller("release-busy-" + mode)
                ec.pawnio = ec.session_armed = True
                self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
                self.assertTrue(ec.restore_auto())
                self.assertFalse(ec.restore_required)
                self.assertTrue(ec.pawnio_locked)
                expected = [("cpu", 255), ("gpu", 255)] + ([("cpu", 255)] if mode == "manual" else [])
                self.assertEqual(self.writes()[2:], expected)
                self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])
                report = dict(fan_failure_details(ec))
                self.assertIn("Busy", report["最近交还通信异常"])
                self.assertIn("已确认自动调度", report["最近交还结果"])

    def test_expired_success_reply_is_discarded_during_recovery(self):
        ec = self.controller("late")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[2][2], FanReply("ReplyTimeout", None, True))
        self.assertEqual(self.client.late_replies, 1)
        # The next request is also a CPU write. Its real reply is Busy, not the old Sent.
        self.assertEqual(self.calls[3][2], FanReply("Busy"))
        self.assertEqual(self.writes(), [("cpu", 55), ("cpu", 255), ("gpu", 255), ("cpu", 255)])
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])
        self.assertFalse(ec.restore_required)

    def test_late_matching_readback_does_not_rescue_a_timed_out_command(self):
        ec = self.controller("late-read")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[4][2], FanReply("ReplyTimeout"))
        self.assertEqual(self.client.late_replies, 1)
        self.assertEqual(self.writes(), [("cpu", 55), ("gpu", 60), ("cpu", 255), ("gpu", 255)])
        self.assertEqual(ec.read_fail_count, 1)
        self.assertTrue(ec.dry_run)
        self.assertFalse(ec.restore_required)

    def test_many_independent_targets_use_the_same_child(self):
        ec = self.controller()
        for cpu in range(0, 101, 5):
            ec._last_write_at = None  # Advance past the throttle only in this synthetic workload.
            self.assertIs(ec.apply_result(cpu, 100 - cpu, force=True), FanApplyResult.APPLIED)
            self.assertEqual(ec.last_written, (cpu, 100 - cpu))
            self.assertIs(ec.apply_result(cpu, 100 - cpu), FanApplyResult.UNCHANGED)
        self.assertTrue(ec.restore_auto())
        self.assertEqual(len(self.calls), 2 + 4 * 21 + 4)
        self.assertEqual(self.client.late_replies, 0)
        self.assertTrue(self.client.connected)

    @patch("qdeck_ec.ac_line_status", return_value=1)
    def test_pawnio_preflight_timeout_stages_stop_after_cpu(self, _ac):
        for stage, reason in (("start", "等待发送读命令"), ("input", "等待发送寄存器地址"),
                              ("receive", "等待 EC 返回数据"), ("exception", "底层调用抛出超时异常")):
            with self.subTest(stage=stage):
                ec = self.controller("timeout-" + stage)
                ec.pawnio = ec.session_armed = True
                self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
                self.assertIn("读取超时", ec.control_notice)
                self.assertIn(reason, ec.control_notice)
                self.assertNotIn("处于自动调度", ec.control_notice)
                self.assertEqual(ec.read_fail_count, 1)
                self.assertFalse(ec.restore_required)
                self.assertTrue(ec.dry_run)
                self.assertTrue(ec.pawnio_locked)
                # A latched stop rejects even a new request before entering _apply_locked.
                self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
                self.assertEqual(len(self.calls), 1)
                channel, target, reply = self.calls[0]
                self.assertEqual((channel, target, reply.status), ("cpu", None, "Timeout"))
                self.assertEqual(ec.last_probe_failure[-1], reply.diagnostic)
                if stage != "exception":
                    self.assertIn("8 次轮询", reply.detail)
                    self.assertIn("输入忙=" + ("0" if stage == "receive" else "1"), reply.detail)

    def test_preflight_nonautomatic_is_distinct_from_read_error(self):
        ec = self.controller("initial-zero")
        ok, reason = ec._check_registers(require_auto=True)
        self.assertFalse(ok)
        self.assertIn("处于自动调度", reason)
        self.assertEqual(ec.read_fail_count, 0)
        self.assertEqual(len(self.calls), 1)

    def test_receive_trace_keeps_busy_output_and_rejects_inconsistent_samples(self):
        trace = "13" + "0" * 30
        def decode(samples):
            return _decode(["cpu", "Timeout:Receive:32:0:" + samples + ":15678", "-", "0"], "cpu", False)
        reply = decode(trace)
        self.assertEqual(reply.status, "Timeout")
        self.assertIn("观察到输出就绪 1 次", reply.detail)
        self.assertIn("15.678 ms", reply.detail)
        self.assertFalse(reply.may_have_written)
        for malformed in ("0" * 31, "2" + "0" * 31, "0" * 31 + "1"):
            with self.assertRaises(ValueError):
                decode(malformed)

    def test_timeout_metadata_must_agree_with_direction_phase_and_submission(self):
        self.assertEqual(_decode(["cpu", "Timeout", "-", "0"], "cpu", False), FanReply("Timeout"))
        for status, value, flag, writing in (("Timeout:Start:8:1", "-", "0", True),
                                              ("Timeout:Write:Start:8:1", "-", "0", False),
                                              ("Timeout:Write:Receive:8:0", "-", "0", True),
                                              ("Timeout:Write:Finish:8:1", "-", "0", True),
                                              ("Timeout:Write:Target:8:1", "-", "1", True),
                                              ("Timeout:Write:Finish:8:1", "255", "1", True),
                                              ("Timeout:Write:Target:9999999999:1", "-", "0", True),
                                              ("Timeout:Write:Start:32:5", "-", "0", True),
                                              ("Timeout:Write:Finish:32:0", "-", "1", True),
                                              ("Timeout:Receive:32:2", "-", "0", False),
                                              ("Timeout:Start:8:1", "255", "0", False),
                                              ("Timeout:Start:8:1", "-", "1", False),
                                              ("Timeout:Unknown:8:1", "-", "0", False),
                                              ("Timeout:Receive:0:0", "-", "0", False),
                                              ("Timeout:Receive:8:8", "-", "0", False)):
            with self.assertRaises(ValueError):
                _decode(["cpu", status, value, flag], "cpu", writing)

    def test_cpu_readback_missing_never_uses_matching_data(self):
        ec = self.controller("no-ready")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[4][2].status, "Timeout")
        self.assertIn("等待 EC 返回数据", self.calls[4][2].detail)
        self.assertEqual(ec.read_fail_count, 1)
        self.assertEqual(self.writes(), [("cpu", 55), ("gpu", 60), ("cpu", 255), ("gpu", 255)])
        self.assertFalse(ec.restore_required)

    def test_cancel_between_targets_only_allows_release(self):
        ec = self.controller()
        self.delay.side_effect = lambda seconds: ec.stop_writes()
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        self.assertEqual(self.writes(), [("cpu", 55), ("cpu", 255), ("gpu", 255)])
        self.assertFalse(ec.restore_required)
        self.assertFalse(ec._write_reg(ec.REG_GPU, 60, allow_in_dry=True))
        self.assertEqual(len(self.calls), 7)

    def wait_for_submission(self, ordinal):
        # The replay host holds this reply until the next command. No sleep-based races.
        sent = threading.Event()
        stream = self.client.process.stdin
        flush = stream.flush

        def submitted():
            flush()
            if len(self.calls) + 1 == ordinal:
                sent.set()

        self.enterContext(patch.object(stream, "flush", side_effect=submitted))
        return sent

    def test_pause_before_preflight_consumes_no_sequence_number(self):
        client = self.start()
        client.pause()
        self.assertEqual(client.exchange("cpu", 60, timeout=3), FanReply("WaitCancelled"))
        self.assertEqual(client.exchange("cpu", timeout=3, cancel_on_pause=True), FanReply("WaitCancelled"))
        client.resume()
        self.assertEqual(client.exchange("cpu", timeout=3), FanReply("Read", 255))
        self.assertEqual(client.last_answered, 1)

    def test_fast_resume_never_revives_previous_request(self):
        client = self.start("hold-1")
        stream = client.process.stdin
        flush = stream.flush

        def rearm():
            flush()
            client.pause()
            client.resume()

        with patch.object(stream, "flush", side_effect=rearm):
            self.assertEqual(client.exchange("cpu", 55, timeout=3), FanReply("WaitCancelled", None, True))
        self.assertEqual(client.exchange("cpu", 255, timeout=3), FanReply("Sent", None, True))
        self.assertEqual(client.late_replies, 1)
        self.assertEqual(client.exchange("cpu", timeout=3), FanReply("Read", 255))

    def test_cancel_pending_preflight_has_no_release_obligation(self):
        ec = self.controller("hold-1")
        sent = self.wait_for_submission(1)
        with ThreadPoolExecutor(1) as pool:
            apply = pool.submit(ec.apply_result, 55, 60)
            self.assertTrue(sent.wait(3))
            ec.stop_writes()
            self.assertIs(apply.result(timeout=2), FanApplyResult.READ_ONLY)
        self.assertEqual(self.calls, [("cpu", None, FanReply("WaitCancelled"))])
        self.assertIsNone(ec.last_probe_failure)
        self.assertFalse(ec.restore_required)

    def test_switch_to_readonly_during_cpu_write_recovers_then_resumes(self):
        ec = self.controller("hold-3")
        sent = self.wait_for_submission(3)
        with ThreadPoolExecutor(1) as pool:
            apply = pool.submit(ec.apply_result, 55, 60)
            self.assertTrue(sent.wait(3))
            ec.set_session_follow(False)
            ec.cfg.set(True, "control", "dry_run")
            self.assertIs(apply.result(timeout=2), FanApplyResult.READ_ONLY)
        self.assertEqual(self.calls[2][2], FanReply("WaitCancelled", None, True))
        self.assertEqual(self.client.late_replies, 1)
        self.assertEqual(self.writes(), [("cpu", 55), ("cpu", 255), ("gpu", 255)])
        self.assertFalse(ec.restore_required)
        self.assertIsNone(ec.last_probe_failure)
        self.assertTrue(ec.set_session_follow(True))
        ec.cfg.set(False, "control", "dry_run")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.assertTrue(ec.restore_auto())

    def test_shutdown_during_confirmation_waits_for_release_then_closes_host(self):
        ec = self.controller("hold-5")
        sent = self.wait_for_submission(5)
        worker = ControlWorker(ec.cfg, ec, Mock(), use_sim=False)
        with ThreadPoolExecutor(2) as pool, patch("qdeck_ec.close_sampler"):
            apply = pool.submit(ec.apply_result, 55, 60)
            self.assertTrue(sent.wait(3))
            shutdown = pool.submit(worker.stop)
            self.assertIs(apply.result(timeout=2), FanApplyResult.READ_ONLY)
            self.assertTrue(shutdown.result(timeout=3))
        self.assertEqual(self.calls[4][2], FanReply("WaitCancelled"))
        self.assertEqual(self.writes()[-2:], [("cpu", 255), ("gpu", 255)])
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])
        self.assertIsNone(ec.last_probe_failure)
        self.assertFalse(ec.restore_required)
        self.assertFalse(self.client.connected)
        self.assertFalse(self.client._reader.is_alive())

    def test_transport_close_interrupts_wait_but_cannot_confirm_restore(self):
        ec = self.controller("hold-3")
        sent = self.wait_for_submission(3)
        with ThreadPoolExecutor(2) as pool:
            apply = pool.submit(ec.apply_result, 55, 60)
            self.assertTrue(sent.wait(3))
            closing = pool.submit(self.client.close)
            closing.result(timeout=3)
            self.assertIs(apply.result(timeout=2), FanApplyResult.FAILED)
        self.assertTrue(ec.restore_required)
        self.assertIn("未确认", ec.control_notice)
        self.assertFalse(self.client._reader.is_alive())

    def test_cancel_with_failed_release_keeps_host_for_manual_retry(self):
        ec = self.controller("retry-release")
        sent = self.wait_for_submission(3)
        with ThreadPoolExecutor(1) as pool:
            apply = pool.submit(ec.apply_result, 55, 60)
            self.assertTrue(sent.wait(3))
            ec.set_session_follow(False)
            ec.cfg.set(True, "control", "dry_run")
            self.assertIs(apply.result(timeout=2), FanApplyResult.FAILED)
        self.assertTrue(ec.restore_required)
        ec.close_fan_session()
        self.assertTrue(self.client.connected)
        self.assertFalse(ec.set_session_follow(True))
        self.assertIn("未确认", ec.control_notice)
        self.assertTrue(ec.restore_auto())
        self.assertFalse(ec.restore_required)
        self.assertEqual([r.value for _, _, r in self.calls[-2:]], [255, 255])
        ec.close_fan_session()
        self.assertFalse(self.client.connected)

    def test_final_close_unblocks_writer_waiting_for_hung_child(self):
        client = self.start("hung")
        self.assertEqual(client.exchange("cpu", timeout=3).status, "Read")
        self.assertEqual(client.exchange("gpu", timeout=3).status, "Read")
        stream = client.process.stdin
        flush = stream.flush
        stuck = threading.Event()

        def blocked():
            flush()
            stuck.set()
            client.process.wait(timeout=5)
            raise BrokenPipeError

        with ThreadPoolExecutor(2) as pool, patch.object(stream, "flush", side_effect=blocked):
            reply = pool.submit(client.exchange, "cpu", 55, timeout=8)
            self.assertTrue(stuck.wait(3))
            pool.submit(client.close).result(timeout=3)
            self.assertEqual(reply.result(timeout=1), FanReply("Disconnected", None, True))
        self.assertFalse(client._reader.is_alive())

    def test_stalled_host_does_not_accumulate_three_rounds_of_recovery(self):
        ec = self.controller("hung")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertTrue(ec.restore_required)
        self.assertTrue(ec.dry_run)
        self.assertIn("未确认", ec.control_notice)
        self.assertEqual(self.client.last_answered, 2)
        self.assertEqual(self.writes(), [("cpu", 55), ("cpu", 255), ("gpu", 255)])
        self.assertEqual([r.status for _, _, r in self.calls[2:]], ["ReplyTimeout"] * 5)
        self.assertTrue(self.client.connected)
        self.client.close()
        self.assertFalse(self.client.connected)
        self.assertFalse(self.client._reader.is_alive())
        self.assertTrue(ec.restore_required)

    def test_child_exits_after_accepting_first_write(self):
        ec = self.controller("exit-write")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertEqual(self.calls[2][2], FanReply("Disconnected", None, True))
        self.assertEqual(self.writes(), [("cpu", 55)])
        self.assertTrue(ec.restore_required)
        self.assertFalse(ec.restore_auto())
        self.assertFalse(ec.can_control)
        self.assertIn("未确认", ec.control_notice)

    def test_disconnect_after_success_precedes_unchanged_optimization(self):
        ec = self.controller("exit-after-confirm")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.client.process.wait(timeout=3)
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertTrue(ec.restore_required)
        self.assertTrue(ec.dry_run)
        self.assertIn("未确认", ec.control_notice)

    def test_partial_release_cannot_clear_ownership(self):
        ec = self.controller("exit-release")
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
        ec.stop_writes()
        self.assertFalse(ec.restore_auto())
        self.assertTrue(ec.restore_required)
        self.assertEqual(self.writes()[-2:], [("cpu", 255), ("gpu", 255)])
        self.assertEqual(ec.last_written, (55, 60))

    def test_invalid_write_replies_preserve_uncertainty(self):
        for scenario in ("wrong-channel", "bad-flag", "bad-completion", "future"):
            with self.subTest(scenario=scenario):
                client = self.start(scenario)
                for channel in ("cpu", "gpu"):
                    self.assertEqual(client.exchange(channel, timeout=3), FanReply("Read", 255))
                self.assertEqual(client.exchange("cpu", 55, timeout=3), FanReply("ProtocolError", None, True))
                self.assertFalse(client.connected)

    def test_untrusted_status_cannot_supply_a_zero(self):
        for scenario in ("invalid-zero", "malformed", "stale", "bad-read"):
            with self.subTest(scenario=scenario):
                client = self.start(scenario)
                result = client.exchange("cpu", timeout=3)
                self.assertEqual(result.status, "UnexpectedOutput" if scenario == "stale" else "ProtocolError")
                self.assertIsNone(result.value)
                self.assertFalse(result.may_have_written)

    def test_invalid_client_input_and_host_replay_protection(self):
        client = self.start()
        for channel, target in (("other", 20), ("cpu", -1), ("gpu", 101), ("cpu", True)):
            with self.assertRaises(ValueError):
                client.exchange(channel, target, timeout=3)
        for timeout in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                client.exchange("cpu", 55, timeout=timeout)
        self.assertEqual(client.exchange("cpu", 55, timeout=3), FanReply("Sent", None, True))
        client.process.stdin.write(b"1 cpu 60\n")
        client.process.stdin.flush()
        self.assertEqual(client.process.wait(timeout=3), 3)
