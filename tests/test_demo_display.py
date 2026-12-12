import unittest
from dataclasses import replace

from qdeck_demo_display import DemoDisplayState, DisplayMode, demo_vga_generation


class DemoDisplayTests(unittest.TestCase):
    def setUp(self):
        self.n911x = DemoDisplayState(0x30, 1, DisplayMode.HYBRID, DisplayMode.HYBRID)

    def test_manual_page_is_skipped_only_for_known_dynamic_display(self):
        for sku in (0x30, 0x31):
            with self.subTest(sku=sku):
                state = replace(self.n911x, sku=sku)
                self.assertEqual(state.generation, "legacy")
                self.assertTrue(state.can_use_demo_page)
                state = replace(state, dds=2)
                self.assertFalse(state.can_use_demo_page)
                result, decision = state.simulate(DisplayMode.DISCRETE)
                self.assertIs(result, state)
                self.assertEqual(decision.status, "dynamic_display")

    def test_legacy_hybrid_to_discrete_requires_restart(self):
        state = self.n911x
        pending, decision = state.simulate(DisplayMode.DISCRETE)
        self.assertEqual(decision.status, "ready")
        self.assertTrue(decision.restart)
        self.assertEqual(pending.current, DisplayMode.HYBRID)
        self.assertEqual(pending.decide(DisplayMode.INTEGRATED).status, "restart_pending")
        after_restart = pending.simulate_restart()
        self.assertEqual((after_restart.current, after_restart.boot), (DisplayMode.DISCRETE, DisplayMode.DISCRETE))
        self.assertEqual(after_restart.decide(DisplayMode.DISCRETE).status, "already_active")
        self.assertEqual(after_restart.decide(DisplayMode.INTEGRATED).status, "hybrid_first")
        self.assertTrue(after_restart.decide(DisplayMode.HYBRID).restart)

    def test_legacy_hybrid_to_integrated_and_back_uses_driver_branch(self):
        state = self.n911x
        integrated, decision = state.simulate(DisplayMode.INTEGRATED)
        self.assertEqual((decision.gpu_action, decision.restart), ("disable", False))
        self.assertEqual(integrated.current, DisplayMode.INTEGRATED)
        hybrid, decision = integrated.simulate(DisplayMode.HYBRID)
        self.assertEqual((decision.gpu_action, decision.restart), ("enable", False))
        self.assertEqual(hybrid.current, DisplayMode.HYBRID)
        self.assertEqual(integrated.decide(DisplayMode.DISCRETE).gpu_action, "enable")

    def test_new_branch_does_not_use_legacy_driver_action(self):
        for sku in (0x34, 0x35, 0x3F):
            with self.subTest(sku=sku):
                state = replace(self.n911x, sku=sku, current=DisplayMode.INTEGRATED)
                self.assertEqual(state.generation, "new")
                decision = state.decide(DisplayMode.HYBRID)
                self.assertEqual((decision.status, decision.restart, decision.gpu_action), ("ready", True, ""))
        self.assertIsNone(demo_vga_generation(0x40))

    def test_incomplete_and_blocked_states_do_not_submit(self):
        base = self.n911x
        for state, mode, status in (
            (replace(base, dds=None), DisplayMode.DISCRETE, "unknown_capability"),
            (replace(base, dds=True), DisplayMode.DISCRETE, "unknown_capability"),
            (replace(base, dds=0), DisplayMode.DISCRETE, "unknown_capability"),
            (replace(base, boot="bad"), DisplayMode.DISCRETE, "unknown_mode"),
            (replace(base, sku=0x40), DisplayMode.DISCRETE, "unknown_capability"),
            (replace(base, current=None), DisplayMode.DISCRETE, "unknown_mode"),
            (replace(base, hdmi_connected=True), DisplayMode.INTEGRATED, "hdmi"),
            (replace(base, bitlocker_blocks=True), DisplayMode.DISCRETE, "bitlocker"),
        ):
            with self.subTest(status=status):
                result, decision = state.simulate(mode)
                self.assertIs(result, state)
                self.assertEqual(decision.status, status)


if __name__ == "__main__":
    unittest.main()
