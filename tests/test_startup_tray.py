from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import qdeck_tray as tray
from qdeck_sampling import Sample, sampler, close_sampler


class StartupTrayTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.options = SimpleNamespace(tray=True, sim=True, benchmark=False, no_elevate=True,
                                       dry_run=True, config=Path(directory.name, "cfg.json"),
                                       memory_report=None, cpu_pl1_worker=None)
        self.cfg, self.profile = tray.load_config(self.options)

    def test_only_readonly_without_shortcuts_or_fan_linkage(self):
        self.assertTrue(tray.eligible(self.cfg))
        for group, key, value in (("control", "dry_run", False), ("keys", "block_on_start", True),
                                  ("hotkeys", "toggle_camera", "Ctrl+Alt+C"),
                                  ("hotkeys", "toggle_touchpad", "Ctrl+Alt+T"),
                                  ("hotkeys", "identify_keyboard", "Ctrl+Alt+K"),
                                  ("hotkeys", "toggle_internal_keyboard", "Ctrl+Alt+I"),
                                  ("perf_mode", "auto_fan", True)):
            with self.subTest(key=key), patch.dict(self.cfg.data[group], {key: value}):
                self.assertFalse(tray.eligible(self.cfg))

    def test_no_native_tray_for_window_benchmark(self):
        self.options.memory_report = Path("test.json")
        with patch.object(tray, "sampler") as create:
            self.assertIsNone(tray.prepare(self.options))
            create.assert_not_called()

    def test_shell_failure_leaves_controller_to_qt(self):
        host = Mock()
        host.request.return_value = "shell-5"
        host.process.poll.return_value = None
        with patch.object(tray, "sampler", return_value=host), patch.object(tray.qdeck_data.Log, "write"), \
                patch.object(tray.qdeck_ec, "ECController") as controller:
            session = tray.prepare(self.options)
            self.assertIsNone(session.worker)
            controller.assert_not_called()
            host.request.assert_called_with("tray off")

    def test_handoff_is_simulated_even_when_only_benchmark_flag_is_set(self):
        self.options.sim = self.options.dry_run = False
        self.options.benchmark = True
        host = Mock()
        host.request.return_value = "ready"
        host.process.poll.return_value = None
        host.tray_events.get.return_value = "menu"
        with patch.object(tray, "sampler", return_value=host) as create, \
                patch.object(tray.qdeck_ec, "ECController") as controller, \
                patch.object(tray.qdeck_ec, "ControlWorker") as worker:
            session = tray.prepare(self.options)
            create.assert_called_once_with(None)
            controller.assert_called_once_with(session.cfg, simulated=True)
            self.assertIs(session.worker, worker.return_value)
            self.assertTrue(session.worker.history_only)
            self.assertEqual(session.action, "menu")
            self.assertTrue(session.cfg.get("control", "dry_run"))
            self.assertFalse(session.cfg.get("control", "read_ec_in_readonly"))
            host.request.assert_called_with("tray off")

    def test_hidden_monitor_still_samples_history(self):
        self.addCleanup(close_sampler)
        host = sampler()
        frame = host.thermal("simulate")
        frame.GpuMemoryUsed = 10
        host.metrics(frame, history_only=True)
        self.assertIsNotNone(frame.Cpu)
        self.assertIsNotNone(frame.RamTotal)
        self.assertIsNone(frame.GpuMemoryUsed)
        self.assertIsNone(frame.Zone)
        self.assertIsNotNone(host.metrics(Sample()).RamTotal)
