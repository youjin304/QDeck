import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QEvent, QObject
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

    def test_theme_page_never_shows_detached_controls(self):
        shown = []

        class Watch(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                    shown.append((type(obj).__name__, obj.accessibleName()))
                return False

        window = SimpleNamespace(
            theme_choice="custom", navigation=SimpleNamespace(rail=False, zoom_enabled=True),
            cfg=None, selected_theme=lambda: {"name": "Ocean"})
        for name in ("set_theme", "set_motion", "set_nav_position", "set_zoom", "delete_theme",
                     "choose_theme", "import_theme", "theme_download"):
            setattr(window, name, lambda *_: None)
        window.refresh_themes = lambda: Window.refresh_themes(window)
        watcher = Watch()
        self.app.installEventFilter(watcher)
        try:
            with patch("qdeck_theme_pack.library", return_value={"Ocean": {}}):
                frame = Window.theme_settings(window)
                self.assertIs(window.theme_library.window(), frame)
                self.assertIs(window.delete_theme_button.window(), frame)
                self.assertEqual(shown, [])
        finally:
            self.app.removeEventFilter(watcher)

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
