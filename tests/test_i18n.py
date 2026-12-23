import unittest

from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QWidget
import qdeck_i18n as lang


class LanguageTests(unittest.TestCase):
    def test_switch_and_restore(self):
        app = QApplication.instance() or QApplication([])
        self.addCleanup(lang.load, lang.current)
        for code in lang.LANGUAGES:
            lang.load(code)
            self.assertEqual(lang.current, code)
            if code != "zh-CN":
                self.assertTrue(lang.messages)
        lang.load("zh-CN")
        root = QWidget()
        caption = QLabel("设置", root)
        saved = []
        combo = lang.selector(QComboBox(root), "zh-CN", saved.append, root)
        combo.setCurrentIndex(combo.findData("en"))
        self.assertEqual(caption.text(), lang.tr("设置"))
        self.assertNotEqual(caption.text(), "设置")
        combo.setCurrentIndex(combo.findData("zh-CN"))
        self.assertEqual(caption.text(), "设置")
        self.assertEqual(saved, ["en", "zh-CN"])
        self.assertEqual(combo.itemText(combo.findData("ja")), "日本語")
