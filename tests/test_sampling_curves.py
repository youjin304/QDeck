"""Real sampling pipe in --sim mode. All firmware frames are synthetic."""
import os
from pathlib import Path
import struct
import threading
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from qdeck_config import ConfigStore, DEFAULT_CONFIG, MODE_ORDER, curve_snapshot, fan_targets
from qdeck_ec import ControlWorker
from qdeck_hardware import GmWmiSensors, SensorsProxy, match_device_profile
from qdeck_sampling import Sample, SamplingHost, _curve_packet, close_sampler, sampler


OFFICE = curve_snapshot([(60, 38), (70, 52)], [(60, 30), (70, 40)])
GAME = curve_snapshot([(60, 70), (70, 90)], [(60, 60), (70, 80)])


def packet(cpu=65, gpu=65):
    return struct.pack("<8I", 1, cpu, gpu, 2300, 2500, 0, 0, 0)


def worker_for(curves):
    cfg = Mock()
    cfg.fan_curve_snapshot.return_value = curves
    cfg.get.side_effect = lambda *keys, default=None: default
    ec = Mock(native=True, dry_run=False, last_written=(None, None))
    ec.profile.trial_registers = False
    worker = ControlWorker(cfg, ec, Mock(), use_sim=False)
    worker.thread = Mock()
    worker._stop_requested.clear()
    worker._guarded = True
    return worker


@unittest.skipUnless(os.name == "nt", "Requires .NET Framework")
class SamplingCurveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = sampler()
        cls.addClassCleanup(close_sampler)

    def test_all_firmware_temperatures_and_presets_over_one_pipe(self):
        host = self.host
        process = host.process
        for mode in MODE_ORDER:
            entry = DEFAULT_CONFIG["mode_curves"][mode]
            curves = curve_snapshot(entry["cpu"], entry["gpu"])
            for cpu in range(1, 150):
                gpu = 150 - cpu
                frame = host.decode(packet(cpu, gpu), None, curves)
                self.assertEqual(frame.Computed.temperatures, (cpu, gpu))
                self.assertEqual(frame.Computed.targets, fan_targets(curves, cpu, gpu), (mode, cpu, gpu))
        self.assertIs(host.process, process)

    def test_automatic_control_reuses_result_without_extra_request_or_python_interpolation(self):
        worker = worker_for(OFFICE)
        with (patch.object(self.host, "request", wraps=self.host.request) as requests,
              patch("qdeck_config.curve_speed", side_effect=AssertionError("duplicate interpolation"))):
            frame = self.host.decode(packet(), None, OFFICE)
            worker._control(frame)
            requests.assert_called_once()
        worker.ec.apply.assert_called_once_with(45, 35, source="auto")
        worker.ec.firmware_sample_failed.assert_not_called()

    def test_manual_and_automatic_use_fresh_curves_after_in_place_edit(self):
        with TemporaryDirectory() as folder, patch.object(ConfigStore, "load"):
            cfg = ConfigStore(str(Path(folder) / "config.json"))
            mode = cfg.get("current_mode")
            cfg.set({"cpu": [[60, 38], [70, 52]], "gpu": [[60, 30], [70, 40]]},
                    "mode_curves", mode, save=False)
            frame = self.host.decode(packet(), None, cfg.fan_curve_snapshot())
            cfg.mode_curve(mode, "cpu")[1][1] = 72
            updated = cfg.fan_curve_snapshot()
            self.assertEqual(frame.Computed.curves, OFFICE)
            self.assertEqual(fan_targets(updated, 65, 65, frame.Computed), (55, 35))
            worker = worker_for(updated)
            worker._control(frame)
            worker.ec.apply.assert_called_once_with(55, 35, source="auto")
            self.assertEqual(self.host.decode(packet(), None, updated).Computed.targets, (55, 35))

    def test_mode_swap_missing_reading_and_plain_requests_do_not_reuse_last_target(self):
        first = self.host.decode(packet(), None, OFFICE)
        self.assertEqual(self.host.decode(packet(), None, GAME).Computed.targets, (80, 70))
        self.assertIsNone(self.host.decode(packet(), None).Computed)
        self.assertIsNone(self.host.decode(packet(65, 0), None, GAME).Computed)
        self.assertIsNone(self.host.decode(packet(150, 65), None, OFFICE).Computed)
        self.assertEqual(fan_targets(OFFICE, 70, 65, first.Computed), (52, 35))
        self.assertEqual(fan_targets(GAME, 65, 65, first.Computed), (80, 70))

    def test_unmodified_pairs_only_send_the_revision_and_old_references_are_rejected(self):
        with patch("qdeck_sampling._curve_packet", wraps=_curve_packet) as encode:
            self.host.decode(packet(), None, OFFICE)
            encode.reset_mock()
            old = self.host._curve_id
            self.host.decode(packet(70, 65), None, OFFICE)
            self.host.decode(packet(), None)
            self.host.decode(packet(), None, OFFICE)
            encode.assert_not_called()
            self.host.decode(packet(), None, GAME)
            encode.assert_called_once_with(GAME)
            with self.assertRaises(OSError):
                self.host.request(f"simulate @{old}")
            with self.assertRaises(OSError):
                self.host.request(f"simulate @{old}:" + _curve_packet(OFFICE))
            self.assertEqual(self.host.decode(packet(), None, GAME).Computed.targets, (80, 70))

    def test_wrong_acknowledgement_invalidates_cache(self):
        host = object.__new__(SamplingHost)
        host._lock = threading.Lock()
        host.process = Mock()
        host.process.poll.return_value = None
        host._responses = Mock()
        host._responses.get.return_value = b"ok 65 65 1 2 3 4 5 6 45 35 @2"
        host._loaded_curves = OFFICE
        host._curve_id = 3
        with self.assertRaises(ValueError):
            host.thermal("simulate", OFFICE)
        self.assertIsNone(host._loaded_curves)
        host._responses.get.return_value = b"ok 65 65 1 2 3 4 5 6 45 35 @4"
        self.assertEqual(host.thermal("simulate", OFFICE).Computed.targets, (45, 35))
        self.assertIn(b"@4:", host.process.stdin.write.call_args.args[0])

    def test_corrupt_second_curve_cannot_poison_last_valid_pair(self):
        host = self.host
        host.decode(packet(), None, OFFICE)
        bad = _curve_packet(GAME).split(".")[0] + ".AAAA"
        for invalid in (bad, "broken", _curve_packet((((40, 101),), OFFICE[1])),
                        _curve_packet((((50, 40), (49, 60)), OFFICE[1])),
                        _curve_packet((((float("nan"), 50),), OFFICE[1]))):
            with self.assertRaises(OSError):
                host.request(f"simulate @{host._curve_id + 1}:" + invalid)
            self.assertEqual(host.decode(packet(), None, OFFICE).Computed.targets, (45, 35))

    def test_invalid_editor_input_preserves_temperature_but_revokes_control(self):
        for bad in ([], [None], [(50, 110)], [(50, float("nan"))], [(60, 30), (40, 55)]):
            curves = curve_snapshot(OFFICE[0], bad)
            frame = self.host.decode(packet(), None, curves)
            worker = worker_for(curves)
            worker._control(frame)
            self.assertEqual(frame.Cpu, 65)
            self.assertIsNone(frame.Computed)
            self.assertFalse(worker._current["ok"])
            worker.ec.apply.assert_not_called()
            worker.ec.firmware_sample_failed.assert_called_once()

    def test_reply_must_include_both_valid_targets_or_neither_for_missing_input(self):
        for invalid in ("65 65 1 2 3 4 5 6", "65 65 1 2 3 4 5 6 nan 0",
                        "65 65 1 2 3 4 5 6 0 101", "65 65 1 2 3 4 5 6 0 -",
                        "65  1 2 3 4 5 6 20 50"):
            host = Mock()
            host.request.return_value = invalid
            with self.assertRaises(ValueError):
                SamplingHost.thermal(host, "simulate", OFFICE)

    def test_disabled_gpu_and_fallback_never_bypass_native_protection(self):
        gm = object.__new__(GmWmiSensors)
        gm.profile = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        gm.native_verified = False
        gm.available = True
        gm._reader = self.host
        gm._identity_prefix = None
        gm._smi = Mock(side_effect=[packet(), packet(65, 0), None])
        fallback = Mock()
        fallback.read_frame.side_effect = [Sample(70, 70), self.host.thermal("simulate", OFFICE)]
        proxy = SensorsProxy(gm, fallback)
        worker = worker_for(OFFICE)
        with patch("qdeck_hardware.nvidia_disabled", side_effect=[True, False, False]):
            disabled = proxy.read_frame(OFFICE)
            self.assertIsNone(disabled.Computed)
            self.assertIsNone(disabled.Gpu)
            mixed = proxy.read_frame(OFFICE)
            self.assertEqual((mixed.Cpu, mixed.Gpu), (65, 70))
            self.assertIsNone(mixed.Computed)
            backup = proxy.read_frame(OFFICE)
            self.assertIsNotNone(backup.Computed)
            for frame in (disabled, mixed, backup):
                self.assertFalse(frame.FirmwareReady)
                worker._control(frame)
        worker.ec.apply.assert_not_called()
        self.assertEqual(worker.ec.firmware_sample_failed.call_count, 3)
