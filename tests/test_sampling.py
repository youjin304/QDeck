import struct
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import qdeck_diagnostics as diagnostics
import qdeck_ec
from qdeck_hardware import GmWmiSensors, NullSensors, SensorsProxy, match_device_profile
from qdeck_sampling import Sample, close_sampler, sampler, sampling_process


class SamplingTests(unittest.TestCase):
    def tearDown(self):
        close_sampler()

    def test_three_fans_and_invalid_readings(self):
        host = sampler()
        data = struct.pack("<8I", 0, 41, 37, 2199, 2200, 0, 0, 0)
        system = struct.pack("<8I", 0, 36, 0x10000 + 1800, 0, 0, 0, 0, 0)
        frame = host.decode(data, system)
        self.assertTrue(frame.FirmwareReady)
        self.assertEqual((frame.CpuFan, frame.GpuFan, frame.SystemFan), (2199, 2200, 1800))
        invalid = host.decode(struct.pack("<8I", 0, 150, 0, 20000, 0, 0, 0, 0), None)
        self.assertFalse(invalid.FirmwareReady)
        self.assertEqual((invalid.Cpu, invalid.Gpu, invalid.CpuFan, invalid.GpuFan), (None,) * 4)

    def test_fallback_never_authorizes_native_control(self):
        gm = object.__new__(GmWmiSensors)
        gm.profile = match_device_profile("HASEE", "QNLXS", "TYPE2PROJECTNAME", "SP122", "5.27")
        gm.native_verified = gm.available = True
        gm._identity_prefix = bytes(20)
        gm._smi = Mock(return_value=struct.pack("<8I", 1, 44, 0, 2300, 2500, 0, 0, 0))
        backup = Sample()
        backup.Cpu, backup.Gpu = 60.0, 39.0
        proxy = SensorsProxy(gm, Mock(read_frame=Mock(return_value=backup)))
        frame = proxy.read_frame()
        self.assertEqual((frame.Cpu, frame.Gpu, frame.CpuFan), (44, 39, 2300))
        self.assertFalse(proxy.firmware_temperatures_ready)
        self.assertFalse(frame.FirmwareReady)
        gm._smi.assert_called_once_with(512)

    def test_missing_frame_does_not_repeat_previous_temperature(self):
        gm = object.__new__(GmWmiSensors)
        gm.profile = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        gm.available = True
        gm.native_verified = False
        gm._identity_prefix = None
        gm._smi = Mock(side_effect=[struct.pack("<8I", 1, 44, 39, 2300, 2500, 0, 0, 0), None])
        proxy = SensorsProxy(gm, NullSensors())
        self.assertEqual(proxy.read(), (44, 39))
        self.assertEqual(proxy.read(), (None, None))
        self.assertFalse(proxy.firmware_temperatures_ready)

    def test_simulated_monitor_stops_during_long_wait(self):
        received = threading.Event()
        history = qdeck_ec.History()
        cfg = Mock()
        cfg.get.side_effect = lambda *keys, default: 10000 if keys[-1] == "poll_ms" else default
        cfg.mode_curve.return_value = [(0, 30), (100, 100)]
        controller = Mock(native=None, dry_run=True, profile=SimpleNamespace(fan_register_control=False))
        worker = qdeck_ec.ControlWorker(cfg, controller, history, True)
        with patch.object(worker, "_ec_safety_watch", side_effect=received.set):
            worker.start()
            try:
                self.assertTrue(received.wait(6))
            finally:
                worker.stop(restore=False)
        self.assertFalse(worker.thread.is_alive())
        self.assertIsNone(sampling_process())
        self.assertTrue(worker.latest["ok"])
        self.assertEqual(len(history.extra[0]), 15)
        self.assertIsNone(history.extra[0][11])
        controller.apply.assert_not_called()
        controller._read_reg_verified.assert_not_called()

    def test_simulation_refuses_firmware_and_thermal_access(self):
        host = sampler()
        for command in ("probe", "zone", "open board", "lhm", "exchange -"):
            with self.assertRaises(OSError):
                host.request(command)
        self.assertIsNone(host.metrics(host.thermal("simulate")).Zone)
        profile = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        with self.assertRaises(RuntimeError):
            sampler(profile)
        self.assertIs(host, sampler())

    def test_background_ticks_and_stop_on_disconnect(self):
        host = sampler()
        host.request("schedule 500")
        self.assertTrue(host.tick.wait(2))
        host.tick.clear()
        host.process.terminate()
        self.assertTrue(host.tick.wait(2))
        with self.assertRaises(OSError):
            host.request("simulate")

    def test_scheduler_is_one_shot_and_replaces_previous_wait(self):
        host = sampler()
        host.request("schedule 10000")
        host.request("schedule 500")
        self.assertTrue(host.tick.wait(2))
        host.tick.clear()
        self.assertFalse(host.tick.wait(0.65))
        host.request("schedule 500")
        self.assertTrue(host.tick.wait(2))
        self.assertIsNone(host.process.poll())

    def test_memory_report_counts_child_once(self):
        child = Mock(_handle=456)
        def memory(kind, handle=None):
            counters = kind()
            counters.WorkingSetSize = 10 if handle is None else 4
            counters.PrivateWorkingSetSize = 8 if handle is None else 3
            counters.PrivateUsage = 12 if handle is None else 5
            return counters

        with patch("qdeck_sampling.sampling_process", return_value=child), \
                patch.object(diagnostics, "_process_memory_info", side_effect=memory) as read:
            self.assertEqual(diagnostics.process_memory_counts(), {
                "working_set": 14, "private_working_set": 11, "private_commit": 17})
            self.assertEqual(read.call_count, 2)
            read.assert_called_with(diagnostics._MemoryCountersEx2, 456)
            self.assertEqual(diagnostics.process_memory_mb(), (14 / 1048576, 17 / 1048576))

    def test_pipe_requests_survive_concurrent_timer(self):
        host = sampler()
        host.request("schedule 500")
        frames = []
        def collect():
            for _ in range(10):
                frames.append(host.metrics(Sample()))

        thread = threading.Thread(target=collect)
        thread.start()
        for _ in range(10):
            self.assertIsNotNone(host.thermal("simulate").Cpu)
        self.assertTrue(host.tick.wait(3))
        thread.join(timeout=3)
        self.assertEqual(len(frames), 10)
        self.assertTrue(all(frame.RamTotal and frame.Zone is None for frame in frames))
