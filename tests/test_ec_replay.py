import os
from datetime import datetime, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget

from qdeck_details import ECDiagnostics
from qdeck_ec import History
from qdeck_widgets import card, colors


class ECDiagnosticReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def test_selected_event_displays_retained_samples_and_operations(self):
        owner = QWidget()
        owner.overview_card = lambda title, _icon: card(title)
        owner.palette_colors = lambda: colors("light")
        owner.options = SimpleNamespace(sim=False, benchmark=False)
        owner.quitting = False
        owner.export_diagnostics = Mock()
        owner.history = History()
        owner.temp = lambda value: f"{value} °C" if value is not None else "—"
        dialog = ECDiagnostics(owner)

        stamp = datetime.now()
        for offset in (-20, -3, 4):
            with patch("qdeck_ec._dt", SimpleNamespace(
                datetime=Mock(now=Mock(return_value=stamp + timedelta(seconds=offset))),
            )):
                owner.history.add(44, 48, 30, 40, 1300, None, (None,) * 7 + ("软件",))

        current = stamp.timestamp()
        events = [(current, 100, 13), (current - 100, 99, 15)]
        with patch("qdeck_diagnostics.ec_activity.near", return_value=["同期请求 · 收到响应"]) as near:
            dialog.set_records((("事件记录", "应用错误", "应用请求"), events))
            dialog.tabs.button(dialog.replay_tab).click()
            self.assertEqual(dialog.replay_samples.topLevelItemCount(), 3)
            first = dialog.replay_samples.topLevelItem(0)
            self.assertEqual(first.text(0), "-3.0 秒")
            self.assertEqual(first.text(3), "1300 RPM")
            self.assertEqual(first.text(4), "40%")
            self.assertEqual(first.text(5), "软件")
            marker = dialog.replay_samples.topLevelItem(1)
            self.assertIn("ACPI 13", marker.text(0))
            self.assertTrue(marker.isFirstColumnSpanned())
            self.assertEqual(dialog.replay_samples.topLevelItem(2).text(0), "+4.0 秒")
            self.assertIn("同期请求", dialog.replay_operations.toPlainText())
            near.assert_called_with(current, tolerance=15)

            dialog.replay_event.setCurrentIndex(1)
            self.assertEqual(dialog.replay_samples.topLevelItemCount(), 0)
            self.assertIn("没有保留", dialog.replay_summary.text())

            dialog.set_records((("事件记录", "应用错误", "应用请求"), events))
            self.assertEqual(dialog.replay_event.currentIndex(), 1)

        owner.deleteLater()
