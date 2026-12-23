"""Shared in-app dialogs for QDeck."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit,
    QVBoxLayout,
)

import qdeck_i18n as lang
from qdeck_widgets import GAP, ActionButton, PAGE_INSET, SECTION_GAP, fade_window, label, motion_enabled


StandardButton = QDialogButtonBox.StandardButton


class DialogMotion:
    closing = False

    def showEvent(self, event):
        lang.translate_tree(self)
        super().showEvent(event)
        self.closing = False
        if motion_enabled():
            self.setWindowOpacity(0.28)
            fade_window(self, 1.0)
        else:
            self.setWindowOpacity(1.0)

    def done(self, result):
        if self.closing:
            return
        if self.isVisible() and motion_enabled():
            self.closing = True
            fade_window(self, 0.0, 135, lambda: self.finish_close(result))
        else:
            self.finish_close(result)

    def finish_close(self, result):
        self.closing = False
        super().done(result)


class PanelDialog(DialogMotion, QDialog):
    def __init__(self, owner, title):
        super().__init__(owner, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(title)
        self.setProperty("translucent", True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.surface = QFrame(self)
        self.surface.setProperty("dialogSurface", True)
        outer.addWidget(self.surface)
        self.body = QVBoxLayout(self.surface)
        self.body.setContentsMargins(PAGE_INSET, SECTION_GAP, PAGE_INSET, SECTION_GAP)
        self.body.setSpacing(SECTION_GAP)
        heading = QHBoxLayout()
        heading.setSpacing(GAP)
        from qdeck_art import Art
        heading.addWidget(Art("popup",36))
        heading.addWidget(label(title, "section"), 1)
        close = ActionButton("×")
        close.setProperty("quiet", True)
        close.setAccessibleName("关闭")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        heading.addWidget(close)
        self.body.addLayout(heading)

    def showEvent(self, event):
        super().showEvent(event)
        owner = self.parentWidget()
        if owner:
            center = owner.window().frameGeometry().center()
            screen = QApplication.screenAt(center) or owner.screen()
            area = screen.availableGeometry()
            self.move(max(area.left(), min(center.x() - self.width() // 2, area.right() - self.width() + 1)),
                      max(area.top(), min(center.y() - self.height() // 2, area.bottom() - self.height() + 1)))

    def actions(self, choices):
        bar = QDialogButtonBox(choices)
        for choice, caption in ((StandardButton.Ok, "确定"), (StandardButton.Cancel, "取消"),
                                (StandardButton.Yes, "确认"), (StandardButton.No, "取消")):
            action = bar.button(choice)
            if action:
                action.setText(caption)
                action.setProperty("primary", choice in (StandardButton.Ok, StandardButton.Yes))
        self.body.addWidget(bar)
        return bar


class MessageDialog(PanelDialog):
    StandardButton = StandardButton

    def __init__(self, owner, title, text, choices=StandardButton.Ok):
        super().__init__(owner, title)
        self.setMinimumWidth(365)
        self.setMaximumWidth(500)
        self.message = label(text)
        self.message.setWordWrap(True)
        self.body.addWidget(self.message)
        self.bar = self.actions(choices)
        self.bar.clicked.connect(lambda action: self.done(self.bar.standardButton(action).value))
        self.setDefaultButton(StandardButton.No if self.button(StandardButton.No) else StandardButton.Ok)

    def setText(self, text):
        lang.put(self.message, text)

    def button(self, choice):
        return self.bar.button(choice)

    def setDefaultButton(self, choice):
        for action in self.bar.buttons():
            action.setDefault(action is self.button(choice))
        self.button(choice).setFocus()

    def exec(self):
        result = super().exec()
        return StandardButton(result) if result else StandardButton.NoButton

    @classmethod
    def information(cls, owner, title, text):
        return cls(owner, title, text).exec()

    warning = information

    @classmethod
    def question(cls, owner, title, text, *, defaultButton=StandardButton.No):
        dialog = cls(owner, title, text, StandardButton.Yes | StandardButton.No)
        dialog.setDefaultButton(defaultButton)
        return dialog.exec()


def dialog_text(owner, title, caption):
    dialog = PanelDialog(owner, title)
    dialog.setMinimumWidth(360)
    field = QLineEdit()
    field.setPlaceholderText(caption)
    field.setAccessibleName(caption)
    dialog.body.addWidget(field)
    actions = dialog.actions(StandardButton.Ok | StandardButton.Cancel)
    actions.accepted.connect(dialog.accept)
    actions.rejected.connect(dialog.reject)
    field.setFocus()
    return field.text() if dialog.exec() == QDialog.DialogCode.Accepted else None


def dialog_color(owner, initial):
    dialog = PanelDialog(owner, "选择颜色")
    dialog.setMinimumWidth(365)
    field = QLineEdit(initial.name())
    field.setPlaceholderText("#RRGGBB")
    field.setAccessibleName("十六进制颜色")
    field.setMaxLength(7)
    preview = QFrame()
    preview.setFixedHeight(42)
    dialog.body.addWidget(preview)
    dialog.body.addWidget(field)
    presets = QHBoxLayout()
    for hex_color in ("#11665e", "#376ad0", "#754ab7", "#af4a68", "#a25429", "#287248", "#eaf1f2", "#142529"):
        swatch = ActionButton()
        swatch.setAutoDefault(False)
        swatch.setFixedSize(30, 30)
        swatch.setStyleSheet(f"background: {hex_color}; border-radius: 9px;")
        swatch.setAccessibleName(hex_color)
        swatch.clicked.connect(lambda _checked=False, value=hex_color: field.setText(value))
        presets.addWidget(swatch)
    dialog.body.addLayout(presets)
    actions = dialog.actions(StandardButton.Ok | StandardButton.Cancel)
    actions.accepted.connect(dialog.accept)
    actions.rejected.connect(dialog.reject)

    def update():
        color = QColor(field.text())
        valid = len(field.text()) == 7 and field.text().startswith("#") and color.isValid()
        actions.button(StandardButton.Ok).setEnabled(valid)
        if valid:
            preview.setStyleSheet(f"background: {color.name()}; border-radius: 10px;")

    field.textChanged.connect(update)
    field.selectAll()
    update()
    return QColor(field.text()) if dialog.exec() == QDialog.DialogCode.Accepted else QColor()


class FilePicker(DialogMotion, QFileDialog):
    pass


def dialog_file(owner, title, directory="", filters="", *, save=False, folder=False):
    dialog = FilePicker(owner, title, directory, filters)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
    if folder:
        dialog.setFileMode(QFileDialog.FileMode.Directory)
    elif save:
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    else:
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    role = QFileDialog.DialogLabel
    dialog.setLabelText(role.Accept, "选择" if folder else "保存" if save else "打开")
    dialog.setLabelText(role.Reject, "取消")
    dialog.setLabelText(role.LookIn, "位置")
    dialog.setLabelText(role.FileName, "目录" if folder else "文件名")
    dialog.setLabelText(role.FileType, "文件类型")
    return dialog.selectedFiles()[0] if dialog.exec() == QDialog.DialogCode.Accepted else ""
