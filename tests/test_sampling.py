import csv
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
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

    def test_simulated_sampler_never_arms_a_peripheral_shortcut(self):
        self.assertEqual(sampler().request("shortcut toggle_internal_keyboard 75"), "unavailable")
        self.assertEqual(sampler().request("shortcut clean_keyboard 75"), "unavailable")

    def test_pagefile_is_not_inferred_from_commit(self):
        import qdeck_hardware as hw
        with patch.object(hw, "_pagefile_bytes", return_value=(8 * 1024**3, 0)):
            info = hw.pagefile_status()
            self.assertEqual(info["pagefile_used"], 0)
            self.assertEqual(info["pagefile_pct"], 0)
            self.assertEqual(info["phys_used"], info["phys_total"] - info["phys_avail"])
        with patch.object(hw, "_pagefile_bytes", return_value=(None, None)):
            self.assertIsNone(hw.pagefile_status()["pagefile_pct"])

    def test_chipset_smoke(self):
        import subprocess
        from native.build import _compile
        root = Path(__file__).resolve().parents[1]
        names = ("Sampling.cs", "Chipset.cs", "CpuMetrics.cs", "GpuMetrics.cs")
        with TemporaryDirectory() as tmp:
            program = _compile(Path(tmp) / "ChipsetSmoke.exe",
                               [root / "native" / name for name in names] +
                               [root / "tests/ChipsetSmoke.cs"], ["System.Management.dll"], True)
            subprocess.run([program], check=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_csv_chipset_temperature_is_optional_and_keeps_its_column(self):
        history = qdeck_ec.History()
        history.add(42, 40, 21, 20)
        history.add(44, 41, 22, 21, extras=(None,) * 8 + (30, 41, 52.3, 29))
        with TemporaryDirectory() as temp:
            path = Path(temp) / "history.csv"
            for spreadsheet, name, width in [(False, "南桥温度", 22), (True, "南桥 PCH\n°C", 23)]:
                self.assertEqual(history.export_csv_counts(path, spreadsheet=spreadsheet), (2, 1))
                with path.open(encoding="utf-8-sig", newline="") as file:
                    header, empty, filled = csv.reader(file)
                self.assertEqual([len(r) for r in (header, empty, filled)], [width] * 3)
                i = header.index(name)
                self.assertEqual(empty[i], "")
                self.assertEqual(filled[i-1:i+2], ["41.0", "52.3", "29.0"])
            self.assertEqual(history.export_csv(path), 2)
        host = sampler()
        frame = Sample(41, 39, Bridge=47.5)
        self.assertEqual(host.metrics(frame).Bridge, 47.5)
        self.assertIsNone(host.metrics(Sample(41, 39)).Bridge)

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

    def test_platform_csv_from_dual_and_triple_fan_frames(self):
        from qdeck_hardware import DeviceProfile, firmware_profile
        host = sampler()
        raw = struct.pack("<8I", 0, 41, 37, 2100, 2200, 0, 0, 0)
        third = struct.pack("<8I", 0, 36, 1800, 0, 0, 0, 0, 0)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "platform.csv"
            for sku in range(0x30, 0x40):
                profile = firmware_profile(DeviceProfile("OEM", ""), sku, 0x200, "standard")
                triple = sku in (0x34, 0x35)
                self.assertEqual(GmWmiSensors.CODE_SYSTMP in profile.firmware_reads, triple)
                history = qdeck_ec.History()
                ec = Mock(native=True, dry_run=True, profile=profile)
                cfg = Mock()
                cfg.get.side_effect = lambda *keys, default: default
                cfg.fan_curve_snapshot.return_value = (((20, 30), (100, 100)),) * 2
                worker = qdeck_ec.ControlWorker(cfg, ec, history, True)
                worker._guarded = False
                with patch.object(worker, "_ec_safety_watch"):
                    for packet in (None, third, bytes(32)):
                        frame = host.decode(raw, packet if triple else None)
                        worker._control(frame)
                        host.metrics(frame, history_only=True, skip_gpu_metrics=True)
                        worker._publish(frame)
                ec.apply.assert_not_called()
                self.assertEqual(history.export_csv_counts(path, spreadsheet=True), (3, 0))
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    header, *rows = csv.reader(stream)
                self.assertEqual(len(header), 24 if triple else 23)
                if triple:
                    self.assertEqual(header[-1], "系统风扇\nRPM")
                    self.assertEqual([row[-1] for row in rows], ["", "1800", "0"])

    @patch("qdeck_hardware.nvidia_disabled", return_value=False)
    def test_fallback_never_authorizes_native_control(self, _disabled):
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

    @patch("qdeck_hardware.nvidia_disabled", return_value=False)
    def test_missing_frame_does_not_repeat_previous_temperature(self, _disabled):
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

    def test_disabled_gpu_ignores_stale_reading_and_resumes_after_enable(self):
        gm = Mock(available=True)
        gm.read_frame.side_effect = [Sample(44, 39, 2300, 2500, FirmwareReady=True),
                                     Sample(), Sample(43, 37, FirmwareReady=True)]
        fallback = Mock(read_frame=Mock(return_value=Sample(40, 55)))
        factory = Mock(return_value=fallback)
        proxy = SensorsProxy(gm, NullSensors(), fallback_factory=factory)
        with patch("qdeck_hardware.nvidia_disabled", side_effect=[True, True, False]):
            frame = proxy.read_frame()
            self.assertEqual((frame.Cpu, frame.Gpu, frame.GpuFan), (44, None, 2500))
            self.assertTrue(frame.GpuDisabled)
            self.assertFalse(frame.FirmwareReady)
            factory.assert_not_called()
            backup = proxy.read_frame()
            self.assertEqual((backup.Cpu, backup.Gpu), (40, None))
            restored = proxy.read_frame()
            self.assertEqual((restored.Gpu, restored.GpuDisabled), (37, False))
        host = sampler()
        for history in (True, False):
            host.metrics(frame, history_only=history)
            self.assertIsNotNone(frame.RamTotal)
            self.assertIsNone(frame.GpuPower)
            self.assertIsNone(frame.GpuMemoryTotal)
        ec = Mock(native=None, dry_run=True)
        worker = qdeck_ec.ControlWorker(Mock(), ec, Mock(), use_sim=False)
        worker._guarded = True
        worker._control(frame)
        self.assertFalse(worker._current["ok"])
        self.assertTrue(worker._current["gpu_disabled"])
        self.assertEqual(worker._misses, 0)
        ec.apply.assert_not_called()
        ec.firmware_sample_failed.assert_called_once()

    def test_simulated_monitor_stops_during_long_wait(self):
        received = threading.Event()
        history = qdeck_ec.History()
        cfg = Mock()
        cfg.get.side_effect = lambda *keys, default: 10000 if keys[-1] == "poll_ms" else default
        cfg.fan_curve_snapshot.return_value = (((20, 30), (100, 100)),) * 2
        controller = Mock(native=None, dry_run=True, profile=SimpleNamespace(fan_register_control=False))
        worker = qdeck_ec.ControlWorker(cfg, controller, history, True, on_sample=received.set)
        with patch.object(worker, "_ec_safety_watch") as watch:
            worker.start()
            try:
                self.assertTrue(received.wait(6))
            finally:
                worker.stop(restore=False)
        watch.assert_not_called()
        self.assertFalse(worker.thread.is_alive())
        self.assertIsNone(sampling_process())
        self.assertTrue(worker.latest["ok"])
        self.assertEqual(worker.latest["computed"].targets,
                         (worker.latest["curve_cpu"], worker.latest["curve_gpu"]))
        self.assertEqual(len(history.extra[0]), 16)
        self.assertIsNone(history.extra[0][11])
        controller.apply.assert_not_called()
        controller._read_reg_verified.assert_not_called()

    def test_light_gpu_keeps_thermal_data_and_clears_only_optional_metrics(self):
        host = sampler()
        frame = Sample(41, 37, 2100, 2200, FirmwareReady=True)
        frame.GpuMemoryTotal = 123
        frame.GpuCoreMhz = 1000
        with patch.object(host, "request", wraps=host.request) as request:
            host.metrics(frame, history_only=True, skip_gpu_metrics=True)
            request.assert_called_with("metrics zone history no-gpu")
            self.assertEqual((frame.Cpu, frame.Gpu, frame.CpuFan, frame.GpuFan), (41, 37, 2100, 2200))
            self.assertTrue(frame.FirmwareReady)
            self.assertFalse(frame.GpuDisabled)
            self.assertIsNotNone(frame.RamTotal)
            self.assertIsNone(frame.GpuMemoryTotal)
            self.assertIsNone(frame.GpuCoreMhz)
            host.metrics(frame)
            request.assert_called_with("metrics zone")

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
        child.poll.return_value = None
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
            self.assertEqual(diagnostics.memory_breakdown_mb(), (10 / 1048576, 4 / 1048576, 17 / 1048576))

    def test_resident_fan_host_counted_until_exit_without_launching_anything(self):
        fan = Mock(_handle=789)
        fan.poll.return_value = None
        worker = Mock(_handle=456)
        worker.poll.return_value = None

        def read(kind, handle=None):
            value = {None: 10, 456: 4, 789: 7}[handle]
            counters = kind()
            counters.WorkingSetSize = value * 1048576
            counters.PrivateWorkingSetSize = value
            counters.PrivateUsage = value * 2
            return counters

        with patch("qdeck_sampling.sampling_process", return_value=worker), \
                patch.object(diagnostics, "_process_memory_info", side_effect=read):
            self.assertEqual(diagnostics.working_sets_mb(fan), (10, 4, 7))
            self.assertEqual(diagnostics.process_memory_counts(fan), {
                "working_set": 21 * 1048576, "private_working_set": 21, "private_commit": 42})
            fan.poll.return_value = 0
            self.assertEqual(diagnostics.working_sets_mb(fan), (10, 4, 0))
            self.assertEqual(diagnostics.working_sets_mb(), (10, 4, 0))

    def test_exited_host_during_memory_read_does_not_hide_live_access_errors(self):
        fan = Mock(_handle=789)
        fan.poll.side_effect = [None, 1, None, None]
        with patch.object(diagnostics, "_process_memory_info", side_effect=OSError):
            self.assertIsNone(diagnostics._child_memory(diagnostics._MemoryCountersEx2, fan))
            with self.assertRaises(OSError):
                diagnostics._child_memory(diagnostics._MemoryCountersEx2, fan)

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
