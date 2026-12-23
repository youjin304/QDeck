import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QVBoxLayout, QWidget
from qdeck_520 import Window, segmented
from qdeck_widgets import PerformanceButton
from qdeck_theme_pack import check_layout, default_layout


class ThemeSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_first_theme_can_be_deleted_and_no_legacy_entry(self):
        custom = QPushButton()
        combo = QComboBox()
        item = {"name": "Ocean"}
        window = SimpleNamespace(cfg=None, theme_library=combo, delete_theme_button=QPushButton(),
                                 theme_group=SimpleNamespace(buttons=lambda: [custom]),
                                 selected_theme=lambda: item)
        with patch("qdeck_theme_pack.library", return_value={"Ocean": item}):
            Window.refresh_themes(window)
        self.assertEqual(combo.count(), 1)
        self.assertEqual(combo.currentData(), "Ocean")
        self.assertTrue(window.delete_theme_button.isEnabled())
        window.selected_theme = lambda: None
        with patch("qdeck_theme_pack.library", return_value={}):
            Window.refresh_themes(window)
        self.assertEqual(combo.count(), 0)
        self.assertTrue(custom.isHidden())

    def test_face_does_not_change_fan_mode_key(self):
        owner = QWidget()
        events = []
        buttons = segmented(QVBoxLayout(owner), [(True, "read"), (False, "follow")],
                            True, events.append, faces={True: "fan_read", False: "fan_follow"})
        follow = buttons.buttons()[1]
        self.assertIsInstance(follow, PerformanceButton)
        follow.click()
        self.assertEqual(events, [False])
        self.assertEqual(follow.key, "fan_follow")

    def test_highlight_type_and_range(self):
        check_layout(default_layout())
        for invalid in (True, -1, 4, "color", None):
            with self.assertRaises(ValueError):
                check_layout(dict(default_layout(), highlight=invalid))
