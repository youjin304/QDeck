import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from qdeck_theme_pack import MODES, load_theme, low_contrast, validate, library
from qdeck_desktop import DESKTOP


def defaults():
    from copy import deepcopy
    theme = dict(version=1, name="我的主题", icons={},
                 style=dict(popup=1, corners=1, density=1, type=1, motion=0),
                 **deepcopy(DESKTOP["themes"]))
    for mode in MODES:
        colors = theme[mode]
        colors.update(popup_bg=colors["card"], popup_line=colors["line"])
    return theme


class ThemePackTests(unittest.TestCase):
    def test_default_palette(self):
        self.assertEqual(defaults()["style"]["motion"], 0)
        theme = validate(defaults())
        for mode in MODES:
            self.assertFalse(low_contrast(theme[mode]))

    def test_reject_invalid_content(self):
        for key, bad in (("version", True), ("icons", {"search": "path"}),
                         ("icons", {"unknown": "x"}), ("script", "run"), ("name", [])):
            with self.assertRaises(ValueError):
                validate(dict(defaults(), **{key: bad}))
        for target, key, bad in (("style", "motion", 8), ("light", "card", "url(a)")):
            theme = defaults()
            theme[target][key] = bad
            with self.assertRaises(ValueError):
                validate(theme)

    def test_bad_saved_theme_does_not_hide_valid_theme(self):
        from unittest.mock import Mock
        cfg = Mock()
        cfg.get.return_value = [None, {}, defaults()]
        self.assertEqual(list(library(cfg)), ["我的主题"])

    def test_theme_file(self):
        import base64
        theme = defaults()
        theme["icons"]["fan"] = base64.b64encode(bytes([0, 10, 90, 255]) * 48**2).decode()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "my.theme.json"
            path.write_text(json.dumps(theme), encoding="utf8")
            self.assertEqual(load_theme(path), theme)
            path.write_bytes(b" " * 262145)
            with self.assertRaises(ValueError):
                load_theme(path)

    def test_dynamic_lifecycle(self):
        from PySide6.QtWidgets import QApplication
        from qdeck_navigation import Dock
        with patch.dict("os.environ", {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication.instance() or QApplication([])
        old = app.property("qdeckMotion")
        self.addCleanup(app.setProperty, "qdeckMotion", old)
        app.setProperty("qdeckMotion", True)
        dock = Dock(lambda: defaults()["light"])
        self.addCleanup(dock.close)
        dock.show()
        self.assertIsNone(dock.pulse)
        dock.set_effect(1)
        self.assertTrue(dock.pulse.isActive())
        dock.hide()
        self.assertFalse(dock.pulse.isActive())
        dock.show()
        self.assertTrue(dock.pulse.isActive())
        dock.set_effect(0)
        self.assertFalse(dock.pulse.isActive())
