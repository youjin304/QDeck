import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_theme_pack import defaults
from qdeck_theme_pack import SLOTS, library, load_theme, validate


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.image = base64.b64encode(bytes([1, 2, 3, 255]) * 160**2).decode()
        self.layer = dict(image=self.image, opacity=100, size=50, align=1)
        self.theme = dict(defaults(), version=2, layers={"cpu": self.layer})

    def test_all_slots(self):
        theme = dict(self.theme, layers=dict.fromkeys(SLOTS, self.layer))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "theme.json"
            path.write_text(json.dumps(theme), encoding="utf8")
            self.assertEqual(load_theme(path), theme)
            path.write_bytes(b" " * 2097153)
            with self.assertRaises(ValueError):
                load_theme(path)

    def test_reject_invalid_layers(self):
        for extra in [dict(size=201), dict(align=True), dict(opacity=0), dict(path="a"),
                      dict(image="!"*136536), dict(image="A"*136534+"==")]:
            with self.assertRaises(ValueError):
                validate(dict(self.theme, layers={"tile": dict(self.layer, **extra)}))

    def test_reject_unknown(self):
        for extra in [dict(layers={"other": self.layer}), dict(qss="x"), dict(version=1)]:
            with self.assertRaises(ValueError):
                validate(dict(self.theme, **extra))

    def test_library_skips_invalid(self):
        cfg = Mock()
        cfg.get.return_value = [dict(defaults(), name="old"), self.theme, dict(self.theme, layers=None)]
        self.assertEqual(set(library(cfg)), {"old", self.theme["name"]})
