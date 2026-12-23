"""Local presentation strings. Device keys, user input and theme JSON stay unchanged."""
import json
import re
from pathlib import Path

from PySide6.QtCore import QLocale, QSignalBlocker
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QMenu, QWidget

LANGUAGES = {
    "zh-CN": "简体中文", "zh-TW": "繁體中文", "en": "English", "ja": "日本語",
    "ko": "한국어", "de": "Deutsch", "fr": "Français", "es": "Español",
    "pt-BR": "Português (Brasil)", "it": "Italiano", "ru": "Русский",
    "tr": "Türkçe", "id": "Bahasa Indonesia", "vi": "Tiếng Việt", "pl": "Polski",
}
SYSTEM = dict(zip(LANGUAGES, [
    "跟随系统","跟隨系統","System default","システム設定","시스템 기본값","Systemstandard",
    "Langue du système","Idioma del sistema","Idioma do sistema","Lingua di sistema",
    "Как в системе","Sistem dili","Bahasa sistem","Theo hệ thống","Język systemu"]))
NAMES = dict(zip(LANGUAGES, [
    "语言","語言","Language","言語","언어","Sprache","Langue","Idioma","Idioma",
    "Lingua","Язык","Dil","Bahasa","Ngôn ngữ","Język"]))
current = "zh-CN"
messages = {}
_han = re.compile("[一-鿿]+")
_parts = re.compile(r"([一-鿿]+|[A-Za-z]+[一-鿿]+)")


def resolve(code):
    if code == "system":
        locale = QLocale.system()
        if locale.language() == QLocale.Language.Chinese:
            return "zh-TW" if locale.script() == QLocale.Script.TraditionalHanScript else "zh-CN"
        code = locale.name().split("_")[0]
        if code == "pt":
            code = "pt-BR"
        return code if code in LANGUAGES else "en"
    return code if isinstance(code, str) and code in LANGUAGES else "zh-CN"


def load(code):
    global current, messages
    current = resolve(code)
    messages = {}
    if current != "zh-CN":
        try:
            path = Path(__file__).parent / "data" / "languages" / (current + ".json")
            messages = json.loads(path.read_text("utf8"))
        except (OSError, ValueError):
            current = "zh-CN"
    messages["语言"] = NAMES[current]


def tr(value):
    if current == "zh-CN" or not isinstance(value, str) or not _han.search(value):
        return value
    if value in messages:
        return messages[value]
    if "\n" in value:
        return "\n".join(tr(line) for line in value.split("\n"))
    def replace(match):
        word = match.group()
        if word in messages:
            return messages[word]
        return word
    return _parts.sub(replace, value)


def bind(obj, attr, setter, value):
    if not value:
        return
    source, last = getattr(obj, "_lang_" + attr, (value, value))
    if last != value:
        source = value
    if not _han.search(source):
        return
    result = tr(source)
    setattr(obj, "_lang_" + attr, (source, result))
    if value != result:
        setter(result)


def put(widget, source):
    result = tr(source)
    widget._lang_text = (source, result)
    widget.setText(result)


def refresh(widget):
    if getattr(widget, "_literal", False):
        return
    if isinstance(widget, (QLabel, QAbstractButton)) and widget.text():
        bind(widget, "text", widget.setText, widget.text())
    if isinstance(widget, QComboBox) and not widget.isEditable():
        with QSignalBlocker(widget):
            for i in range(widget.count()):
                bind(widget, "item"+str(i), lambda s: widget.setItemText(i,s), widget.itemText(i))
    if isinstance(widget, QLineEdit):
        bind(widget, "placeholder", widget.setPlaceholderText, widget.placeholderText())
    if isinstance(widget, QMenu):
        for action in widget.actions():
            if not getattr(action, "_literal", False):
                bind(action, "text", action.setText, action.text())
    if widget.isWindow():
        bind(widget, "title", widget.setWindowTitle, widget.windowTitle())
    bind(widget, "tip", widget.setToolTip, widget.toolTip())
    bind(widget, "name", widget.setAccessibleName, widget.accessibleName())


def translate_tree(root):
    if not messages:
        return
    refresh(root)
    for widget in root.findChildren(QWidget):
        refresh(widget)
    root.update()


def selector(combo, selected, save, root):
    combo._literal = True
    combo.setObjectName("uiLanguage")
    combo.setAccessibleName("Language")
    combo.addItem(SYSTEM[current], "system")
    for code, name in LANGUAGES.items():
        combo.addItem(name, code)
    combo.setCurrentIndex(max(0, combo.findData(selected if isinstance(selected, str) else "system")))
    combo.setMaxVisibleItems(16)
    def change(index):
        if index < 0:
            return
        code = combo.itemData(index)
        save(code)
        load(code)
        combo.setItemText(0, SYSTEM[current])
        translate_tree(root)
        for child in root.findChildren(QWidget):
            if child.isVisible():
                child.update()
    combo.currentIndexChanged.connect(change)
    return combo
