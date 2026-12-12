import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import qdeck_oem_display as bridge


class BridgeTests(unittest.TestCase):
    def test_ticket_and_reply_validation(self):
        for target, token in (("bad", "a" * 32), ("uma", ""), ("", "a" * 32)):
            self.assertEqual(bridge.oem_display(None, target, token).status, "changed")
        for reply in ("ready missing", "ready xxx 1 1 0", "verified", "restart"):
            self.assertEqual(bridge.parse_page(reply, 48, False).status, "failed")

    def test_visible_modes(self):
        def page(sku, values):
            return bridge.parse_page("ready " + "f" * 32 + " " + values, sku, False)
        self.assertEqual(page(48, "1 1 0").restart, ("discrete",))
        self.assertEqual(page(48, "2 2 0").modes, ("hybrid",))
        self.assertEqual(page(48, "1 1 1").modes, ("discrete",))
        self.assertEqual(page(52, "1 1 0").restart, ("discrete", "uma"))
        self.assertEqual(page(52, "1 1 2").status, "failed")

    def test_simulated_controller_cannot_submit(self):
        with patch.object(bridge, "sampler") as host:
            self.assertEqual(bridge.oem_display(SimpleNamespace(simulated=True)).status, "blocked")
            host.assert_not_called()

    def test_panel_requires_confirmation_and_discards_token_after_apply(self):
        try:
            from PySide6.QtWidgets import QApplication, QPushButton
        except ImportError:
            self.skipTest("requires PySide6")
        import qdeck_screen_panel as panel
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication.instance() or QApplication([])
        window = SimpleNamespace(quitting=False, graphics_pending=False, ec=None, performance_pending=False,
                                 light_write_pending=False, fan_restore_pending=False,
                                 options=SimpleNamespace(dry_run=False),
                                 run_io=lambda action, done, **kwargs: done(action()))
        with (patch.object(panel, "oem_display") as call,
              patch.object(panel.MessageDialog, "question") as question):
            widget = panel.graphics_settings(window)
            buttons = {b.text(): b for b in widget.findChildren(QPushButton)}
            detect = buttons["检测显卡模式"]
            self.assertFalse(buttons["核显模式"].isEnabled())
            question.return_value = panel.MessageDialog.StandardButton.No
            detect.click()
            call.assert_not_called()
            question.return_value = panel.MessageDialog.StandardButton.Yes
            call.return_value = bridge.OemPage("ready", ("uma",), "token", "hybrid")
            detect.click()
            self.assertFalse(buttons["独显直连"].isEnabled())
            call.return_value = bridge.OemPage("verified")
            buttons["核显模式"].click()
            call.assert_called_with(None, "uma", "token")
            self.assertFalse(buttons["核显模式"].isEnabled())
            self.assertFalse(window.graphics_pending)
            widget.deleteLater()
            app.processEvents()
