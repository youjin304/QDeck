"""Production host guard and protocol with a memory-only EC. Never start --session on hardware."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from native.build import _compile, build_fan_host
from qdeck_ec import ECController, FanApplyResult
from qdeck_fan_exchange import FanExchangeClient, FanReply
from qdeck_hardware import match_device_profile, firmware_profile

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class PawnIoHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name)
        files = ["FanExchange.cs", "FanProtocol.cs", "PawnIoFanLink.cs", "PawnIoSession.cs"]
        cls.exe = _compile(cls.folder / "replay.exe",
                           [ROOT / "native" / f for f in files] +
                           [ROOT / "tests/PawnIoReplay.cs", ROOT / "tests/PawnIoHostReplay.cs"], [], True)

    def start(self, mode="normal", *, diagnostic_only=False):
        proc = subprocess.Popen([self.exe, mode], cwd=self.folder, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(proc.stderr.close)
        client = FanExchangeClient(proc, diagnostic_only=diagnostic_only)
        self.addCleanup(client.close)
        expected = b"ready diagnostic-1" if mode == "--diagnostic" else b"ready 1"
        self.assertEqual(client._responses.get(timeout=5).strip(), expected)
        return client

    def exchange(self, client, channel, value=None):
        return client.exchange(channel, value, timeout=3)

    def preflight(self, client):
        for ch in ("cpu", "gpu"):
            self.assertEqual(self.exchange(client, ch), FanReply("Read", 255))

    def finish(self, client, code, expected):
        client.close()
        self.assertEqual(client.process.returncode, code)
        self.assertEqual(client.process.stderr.read().strip(), expected)

    def test_module_integrity_preflight_does_not_open_driver(self):
        program = build_fan_host(self.folder, force=True)
        module = self.folder / "LpcACPIEC.bin"
        module.write_bytes(bytes(2612))
        def check():
            return subprocess.run([program, "--check-module"], cwd=self.folder, input=b"",
                                  capture_output=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertNotEqual(check().returncode, 0)
        original = ROOT / "build_setup/pawnio/LpcACPIEC.bin"
        if original.is_file():
            shutil.copyfile(original, module)
            self.assertEqual(check().stdout.strip(), b"verified")

    def test_frozen_launcher_with_memory_only_host(self):
        folder = self.folder / "data"
        folder.mkdir()
        shutil.copyfile(self.exe, folder / "QDeck.Fans.exe")
        with patch("qdeck_fan_exchange.sys.frozen", True, create=True), \
                patch("qdeck_fan_exchange.__file__", str(self.folder / "qdeck_fan_exchange.py")):
            with self.assertRaises(OSError):
                FanExchangeClient.open_pawnio()
            (folder / "LpcACPIEC.bin").write_bytes(b"replay")
            client = FanExchangeClient.open_pawnio()
            self.addCleanup(client.close)
            self.assertTrue(client.diagnostic_only)
            self.assertFalse(client.pulse())
            self.assertEqual(self.exchange(client, "cpu", 35), FanReply("Unavailable"))
            self.assertEqual(self.exchange(client, "gpu"), FanReply("Unavailable"))
            self.assertEqual(self.exchange(client, "cpu"), FanReply("Read", 255))
            self.assertEqual(self.exchange(client, "cpu"), FanReply("Unavailable"))
            self.assertEqual(client.last_answered, 1)
            client.close()
            self.assertEqual(client.process.returncode, 0)

    def test_no_ec_io_on_load_or_pulse(self):
        client = self.start()
        self.assertTrue(client.pulse())
        self.finish(client, 0, b"0 0 255 255")

    def test_both_automatic_and_mains_required(self):
        for mode in ("normal", "battery", "manual"):
            with self.subTest(mode=mode):
                client = self.start(mode)
                self.assertEqual(self.exchange(client, "cpu", 50), FanReply("Unavailable"))
                self.assertEqual(self.exchange(client, "cpu", 255), FanReply("Unavailable"))
                self.exchange(client, "cpu")
                self.exchange(client, "gpu")
                target = 29 if mode == "normal" else 50
                self.assertEqual(self.exchange(client, "cpu", target), FanReply("Unavailable"))
                self.finish(client, 0, b"12 0 255 50" if mode == "manual" else b"12 0 255 255")

    def test_parent_exit_restores_after_partial_pair(self):
        client = self.start()
        self.preflight(client)
        self.assertEqual(self.exchange(client, "cpu", 55), FanReply("Sent", None, True))
        self.finish(client, 4, b"45 3 255 255")

    def test_stalled_parent_has_bounded_lease(self):
        client = self.start("timeout")
        self.preflight(client)
        self.assertEqual(self.exchange(client, "cpu", 55), FanReply("Sent", None, True))
        client.process.wait(timeout=4)
        self.finish(client, 4, b"45 3 255 255")

    def test_lost_submit_is_not_replayed_on_eof(self):
        client = self.start("lost")
        self.preflight(client)
        self.assertEqual(self.exchange(client, "cpu", 55), FanReply("IoError", None, True))
        self.finish(client, 5, b"18 1 55 255")

    def controller(self):
        cfg = Mock(data={"control": {"dry_run": True}})
        cfg.get.side_effect = lambda group, key=None, default=None: (cfg.data[group].get(key, default) if key else cfg.data[group])
        cfg.set.side_effect = lambda value, group, key, **kwargs: cfg.data[group].update({key: value})
        profile = firmware_profile(match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27"),
                                   48, 269, "standard")
        self.enterContext(patch("qdeck_ec.device_profile", return_value=profile))
        self.enterContext(patch("qdeck_ec.is_admin", return_value=True))
        self.enterContext(patch("qdeck_ec.Log"))
        self.enterContext(patch("qdeck_ec._proc_paths", return_value=[]))
        self.enterContext(patch("qdeck_ec.ac_line_status", return_value=1))
        self.enterContext(patch.object(ECController, "_resolve_probe", lambda ec: setattr(ec, "exe", "legacy")))
        self.enterContext(patch.object(ECController, "_sibling_report", return_value=[]))
        self.enterContext(patch.object(ECController, "_run_probe", side_effect=AssertionError("legacy fallback")))
        native = self.enterContext(patch("qdeck_ec.GmWmiSensors")).return_value
        native.native_sku, native.native_protocol = 48, 269
        native.verify_native.return_value = (True, "offline")
        return ECController(cfg)

    def test_native_diagnostic_rejects_writes_and_second_read_without_port_access(self):
        # Bypass the client-side guard in this memory-only replay to test the host.
        client = self.start("--diagnostic")
        for ch, target in (("cpu", 35), ("gpu", 40), ("cpu", 255), ("gpu", None)):
            self.assertEqual(self.exchange(client, ch, target), FanReply("Unavailable"))
        self.assertEqual(self.exchange(client, "cpu"), FanReply("Read", 255))
        self.assertEqual(self.exchange(client, "cpu"), FanReply("Unavailable"))
        self.assertEqual(self.exchange(client, "cpu", 35), FanReply("Unavailable"))
        self.finish(client, 0, b"6 0 255 255")

    def test_diagnostic_controller_refuses_takeover_and_never_writes_on_shutdown(self):
        ec = self.controller()
        client = self.start("--diagnostic", diagnostic_only=True)
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        self.assertFalse(ec.can_control)
        self.assertTrue(ec.dry_run)
        self.assertFalse(ec.set_session_follow(True))
        self.assertIs(ec.apply_result(35, 40), FanApplyResult.READ_ONLY)
        self.assertEqual(self.exchange(client, "cpu", 35), FanReply("Unavailable"))
        self.assertEqual(client.last_answered, 0)
        self.assertTrue(ec.test_pawnio_read()[0])
        self.assertFalse(ec.test_pawnio_read()[0])
        self.assertFalse(ec.restore_required)
        self.assertTrue(ec.restore_auto(force=True))
        self.assertEqual(client.last_answered, 1)
        self.finish(client, 0, b"6 0 255 255")

    def test_replay_only_opt_in_stays_read_only_until_armed_and_never_persists_follow(self):
        ec = self.controller()
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client) as launch:
            self.assertTrue(ec.select_pawnio()[0])
            self.assertFalse(ec.select_pawnio()[0])
            launch.assert_called_once()
        self.assertTrue(ec.dry_run)
        self.assertIs(ec.apply_result(50, 60), FanApplyResult.READ_ONLY)
        self.assertEqual(client.last_answered, 0)
        self.assertTrue(ec.set_session_follow(True))
        self.assertIs(ec.apply_result(0, 60), FanApplyResult.APPLIED)
        self.assertEqual(ec.last_written, (30, 60))
        self.assertTrue(ec.cfg.data["control"]["dry_run"])
        ec.pawnio_watch()
        self.assertFalse(ec.set_session_follow(False))
        self.assertTrue(ec.restore_auto())
        self.assertFalse(ec.restore_required)
        self.finish(client, 0, b"64 4 255 255")

    def test_oem_appearing_before_first_write_revokes_session_consent(self):
        ec = self.controller()
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        self.assertTrue(ec.set_session_follow(True))
        with patch("qdeck_ec._proc_paths", return_value=["oem"]):
            self.assertIs(ec.apply_result(55, 60), FanApplyResult.FAILED)
        self.assertFalse(ec.session_armed)
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.READ_ONLY)
        self.finish(client, 0, b"0 0 255 255")

    def test_channel_report_counts_only_explicit_requests_and_keeps_legacy_separate(self):
        from qdeck_ec_trace import ECActivity
        trace = ECActivity()
        self.enterContext(patch("qdeck_ec.ec_activity", trace))
        ec = self.controller()
        self.assertEqual(ec.fan_backend, "ec-probe")
        self.assertIsNone(ec.fan_process)
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        self.assertIs(ec.fan_process, client.process)
        self.assertEqual(ec.fan_backend, "PawnIO")
        self.assertTrue(ec.set_session_follow(True))
        self.assertEqual(trace.fan_requests(), {})
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.UNCHANGED)
        ec.pawnio_watch()
        self.assertIn("读 4 次，写 2 次", trace.fan_requests()["PawnIO"])
        self.assertTrue(any("PawnIO write cpu 55" in line for line in trace.tail()))
        self.assertFalse(ec.set_session_follow(False))
        self.assertTrue(ec.restore_auto())
        self.assertIn("读 6 次，写 4 次", trace.fan_requests()["PawnIO"])
        self.finish(client, 0, b"64 4 255 255")

    def test_steady_target_heartbeats_do_not_touch_ports_and_release_rearms(self):
        ec = self.controller()
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        with patch("qdeck_ec.time.sleep"):
            for turn in range(3):
                self.assertTrue(ec.set_session_follow(True))
                # Simulate time past the previous write gap without blocking the test.
                ec._last_write_at = None
                self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
                for _ in range(1000):
                    self.assertIs(ec.apply_result(55, 60), FanApplyResult.UNCHANGED)
                    ec.pawnio_watch()
                self.assertFalse(ec.set_session_follow(False))
                self.assertTrue(ec.restore_auto())
                self.assertFalse(ec.restore_required)
        self.finish(client, 0, b"192 12 255 255")

    def test_manual_pair_released_when_oem_starts_without_new_targets(self):
        from qdeck_ec import ControlWorker
        ec = self.controller()
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        self.assertTrue(ec.set_session_follow(True))
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
        ec.cfg.data["control"]["auto_apply"] = False
        worker = ControlWorker(ec.cfg, ec, Mock(), False)
        worker.thread = Mock()
        worker._stop_requested.clear()
        with patch("qdeck_ec._proc_paths", return_value=["OEM"]), patch("qdeck_ec.recent_acpi_events") as query:
            self.assertFalse(worker.prepare_fan_cycle())
            query.assert_not_called()
        self.assertFalse(ec.restore_required)
        self.assertTrue(ec.dry_run)
        self.finish(client, 0, b"64 4 255 255")

    def test_suspend_releases_on_same_host_without_switching_or_rearming(self):
        from qdeck_ec import ControlWorker
        ec = self.controller()
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        self.assertTrue(ec.set_session_follow(True))
        self.assertIs(ec.apply_result(55, 60), FanApplyResult.APPLIED)
        worker = ControlWorker(ec.cfg, ec, Mock(), False)
        worker._stop_requested.clear()
        worker.power_changed(True)
        worker._release_thread.join(3)
        self.assertFalse(ec.restore_required)
        self.assertFalse(ec.can_control)
        worker.power_changed(False)
        worker.latest = {"ok": True}
        worker._accept_wake_sample(worker._power_epoch, Mock(FirmwareReady=True))
        self.assertTrue(ec.can_control)
        self.assertTrue(ec.dry_run)
        self.assertFalse(ec.session_armed)
        self.assertEqual(ec.fan_backend, "PawnIO")
        self.finish(client, 0, b"64 4 255 255")

    def test_no_selection_after_write_or_on_unverified_identity(self):
        ec = self.controller()
        with patch.object(FanExchangeClient, "open_pawnio") as launch:
            ec.write_count = 1
            self.assertFalse(ec.select_pawnio()[0])
            ec.write_count = 0
            ec._pawnio_verified = False
            self.assertFalse(ec.select_pawnio()[0])
            launch.assert_not_called()

    def test_machine_allowlist_excludes_trials_and_native_fans(self):
        s8 = match_device_profile("HASEE", "QNLXS", "TYPE2PROJECTNAME", "SP122", "5.27")
        self.assertFalse(s8.pawnio_eligible)
        self.assertTrue(firmware_profile(s8, 48, 269, "standard").pawnio_eligible)
        self.assertFalse(firmware_profile(s8, 48, 512, "standard").pawnio_eligible)
        other = match_device_profile("COLORFUL", "G15 24", "NLXB", "DQ121", "", cpu="i7-13620H")
        self.assertFalse(firmware_profile(other, 48, 269, "standard").pawnio_eligible)
        unknown = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "6.00")
        self.assertFalse(firmware_profile(unknown, 48, 269, "standard").pawnio_eligible)

    def test_missing_driver_does_not_change_selection(self):
        ec = self.controller()
        with patch.object(FanExchangeClient, "open_pawnio", side_effect=OSError("missing")):
            self.assertEqual(ec.select_pawnio(), (False, "missing"))
        self.assertEqual(ec.exe, "legacy")
        self.assertTrue(ec.dry_run)
        self.assertFalse(ec.pawnio)

    def test_power_or_fuse_required_then_release_on_fuse_loss(self):
        ec = self.controller()
        client = self.start()
        with patch.object(FanExchangeClient, "open_pawnio", return_value=client):
            self.assertTrue(ec.select_pawnio()[0])
        with patch("qdeck_ec.ac_line_status", return_value=0):
            self.assertFalse(ec.set_session_follow(True))
        ec.cfg.data["control"]["ec_fuse_enabled"] = False
        self.assertFalse(ec.set_session_follow(True))
        ec.cfg.data["control"]["ec_fuse_enabled"] = True
        self.assertTrue(ec.set_session_follow(True))
        self.assertIs(ec.apply_result(50, 60), FanApplyResult.APPLIED)
        ec.cfg.data["control"]["ec_fuse_enabled"] = False
        ec.pawnio_watch()
        self.assertFalse(ec.restore_required)
        self.assertTrue(ec.dry_run)
        self.finish(client, 0, b"64 4 255 255")
