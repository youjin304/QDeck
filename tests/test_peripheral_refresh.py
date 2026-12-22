import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import qdeck_sampling
from qdeck_520 import Window


class PeripheralTests(unittest.TestCase):
    def test_existing_sampler_only(self):
        fallback = Mock(return_value=True)
        with patch.object(qdeck_sampling, "_host", None):
            self.assertTrue(qdeck_sampling.touchpad_state(fallback))
        fallback.reset_mock()
        try:
            host = qdeck_sampling.sampler()
            self.assertFalse(qdeck_sampling.touchpad_state(fallback))
            self.assertIs(host, qdeck_sampling.sampler())
            fallback.assert_not_called()
        finally:
            qdeck_sampling.close_sampler()

    def test_unknown_and_old_hosts(self):
        fallback = Mock(return_value=False)
        host = Mock()
        host.process.poll.return_value = None
        host.request.side_effect = ["on", "unknown", OSError("old host")]
        with patch.object(qdeck_sampling, "_host", host):
            self.assertTrue(qdeck_sampling.touchpad_state(fallback))
            self.assertIsNone(qdeck_sampling.touchpad_state(fallback))
            fallback.assert_not_called()
            self.assertFalse(qdeck_sampling.touchpad_state(fallback))
            fallback.assert_called_once()

    def test_hidden_and_stale_results(self):
        toggle = Mock()
        toggle.isVisible.return_value = False
        w = SimpleNamespace(peripheral_controls={"camera": toggle}, quitting=False,
                            camera_pending=False, touchpad_target=None, peripheral_check_pending=False,
                            next_peripheral_check=0, peripheral_revision=0, peripheral_states={},
                            options=SimpleNamespace(sim=False, benchmark=False, dry_run=True),
                            read_peripherals=Mock(), run_io=Mock())
        w.show_peripheral_states = lambda: Window.show_peripheral_states(w)
        Window.refresh_peripherals(w)
        w.run_io.assert_not_called()
        toggle.isVisible.return_value = True
        Window.refresh_peripherals(w)
        Window.refresh_peripherals(w)
        w.run_io.assert_called_once()
        stale = w.run_io.call_args.args[1]
        w.camera_pending = True
        Window.refresh_peripherals(w, force=True)
        stale({"camera": (False, "")})
        self.assertEqual(w.peripheral_states, {})
        w.camera_pending = False
        Window.refresh_peripherals(w, force=True)
        w.run_io.call_args.args[1]({"camera": (True, "")})
        toggle.set_state.assert_called_with(True, False, "已开启")
        toggle.setEnabled.assert_called_with(False)
