"""Qt Widgets shared by QDeck's monitor and editor pages."""

from __future__ import annotations

import math
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
    QStyle, QStyleOptionComboBox, QVBoxLayout, QWidget,
)

import qdeck_config
import qdeck_data
import qdeck_windows


PALETTES = {
    "light": ("#eaf1f2", "#f8fcfc", "#dceae9", "#102829", "#43605e",
              "#bfd4d3", "#11665e", "#ffffff", "#245b9a", "#a24b26"),
    "dark": ("#101c1d", "#182829", "#243b3c", "#ecf7f5", "#a7bfbc",
             "#355151", "#8edbd0", "#102625", "#a6c9ff", "#ffb690"),
}
TOKENS = ("bg", "card", "soft", "text", "muted", "line", "accent", "on_accent",
          "cpu", "gpu")


def colors(mode):
    return dict(zip(TOKENS, PALETTES[mode]))


def stylesheet(c, family="", scale=1):
    font_rules = []
    if family:
        name = family.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
        font_rules.append(f'font-family: "{name}";')
    if scale != 1:
        font_rules.append(f"font-size: {9 * scale:g}pt;")
    return """
    QWidget {{ background: {bg}; color: {text}; {font} }}
    QLabel {{ background: transparent; }}
    QFrame[card="true"], QFrame[card="true"] QWidget[panel="true"] {{
        background: {card}; border: 1px solid {line}; border-radius: 16px;
    }}
    QFrame[surface="rail"], QFrame[surface="summary"] {{
        background: {soft}; border-color: {line};
    }}
    QFrame[surface="summary"] {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {card}, stop:1 {soft});
    }}
    QFrame[surface="toolbar"] {{ background: {card}; }}
    QLabel[role="title"] {{ font-size: {title_size}px; font-weight: 700; }}
    QLabel[role="section"] {{ font-size: {section_size}px; font-weight: 700; }}
    QLabel[role="metric"] {{ font-size: {metric_size}px; font-weight: 700; }}
    QLabel[role="muted"] {{ color: {muted}; }}
    QLabel[role="metric"][chip="CPU"] {{ color: {cpu}; }}
    QLabel[role="metric"][chip="GPU"] {{ color: {gpu}; }}
    QLabel[legend="cpu"] {{ color: {cpu}; font-weight: 600; }}
    QLabel[legend="gpu"] {{ color: {gpu}; font-weight: 600; }}
    QPushButton, QToolButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QKeySequenceEdit {{
        background: {card}; border: 1px solid {line}; border-radius: 7px;
        padding: 6px 10px; min-height: 20px;
    }}
    QPushButton:hover, QToolButton:hover, QComboBox:hover {{ background: {soft}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {line}; }}
    QPushButton:checked, QToolButton:checked {{ background: {soft}; color: {accent};
        border-color: {accent}; }}
    QPushButton[nav="true"] {{
        background: transparent; border-color: transparent; border-radius: 12px; font-weight: 600;
    }}
    QPushButton[nav="true"]:hover {{ background: {card}; }}
    QPushButton[nav="true"]:checked {{
        color: {on_accent}; background: transparent; border-color: transparent;
    }}
    QWidget[motionNavigation="true"] {{ background: transparent; }}
    QFrame[navSelection="true"] {{ background: {accent}; border: 0; border-radius: 12px; }}
    QFrame[sectionSelection="true"] {{ background: {soft}; border: 1px solid {accent}; border-radius: 9px; }}
    QFrame[railSelection="true"] {{ background: {card}; border: 1px solid {line}; border-radius: 9px; }}
    QPushButton[side="true"] {{ text-align: left; background: transparent; border-color: transparent; }}
    QPushButton[side="true"]:hover {{ background: {card}; }}
    QPushButton[side="true"]:checked {{ font-weight: 700; color: {accent}; background: transparent;
        border-left: 3px solid {accent}; padding-left: 8px; }}
    QPushButton[segment="true"] {{ background: transparent; border-color: transparent; font-weight: 600; }}
    QPushButton[segment="true"]:hover {{ background: {soft}; }}
    QPushButton[segment="true"]:checked {{ color: {accent}; background: transparent; }}
    QPushButton[segment="true"]:focus {{ border-color: {accent}; }}
    QPushButton[peripheralAction="true"] {{ background: transparent; border: 1px solid transparent;
        border-radius: 10px; min-height: 68px; padding: 9px; }}
    QPushButton[peripheralAction="true"]:hover {{ background: {soft}; }}
    QPushButton[peripheralAction="true"]:pressed {{ background: {line}; }}
    QPushButton[peripheralAction="true"]:focus {{ border-color: {accent}; }}
    QFrame[peripheralDivider="true"] {{ background: {line}; border: 0; }}
    QPushButton[ecNotice="true"] {{ color: {gpu}; background: transparent; border-color: transparent;
        padding: 1px 6px; min-height: 16px; }}
    QPushButton[ecNotice="true"]:hover {{ background: {soft}; border-color: {line}; }}
    QLabel[role="settingGroup"] {{ color: {muted}; font-weight: 600; padding: 5px 3px 2px; }}
    QWidget[settingRow="true"] {{ background: transparent; border-bottom: 1px solid {line}; }}
    QWidget[settingRow="true"][last="true"] {{ border: 0; }}
    QPushButton[primary="true"] {{ background: {accent}; color: {on_accent};
        border-color: {accent}; }}
    QPushButton[primary="true"]:pressed {{ background: {text}; }}
    QPushButton[quiet="true"] {{ border-color: transparent; background: transparent; }}
    QPushButton[quiet="true"]:hover {{ background: {soft}; }}
    QPushButton:disabled {{ background: {soft}; color: {muted}; border-color: {line}; }}
    QPushButton[peripheralAction="true"]:disabled {{ background: transparent; border-color: transparent; }}
    QPushButton:focus, QToolButton:focus, QComboBox:focus, QSpinBox:focus,
    QDoubleSpinBox:focus, QLineEdit:focus {{
        border-color: {accent};
    }}
    QComboBox {{ padding-right: 23px; }}
    QComboBox::drop-down {{
        width: 23px; subcontrol-origin: padding; border: none; background: transparent;
    }}
    QComboBox QAbstractItemView, QListWidget, QPlainTextEdit {{
        background: {card}; color: {text}; border: 1px solid {line};
        selection-background-color: {soft}; selection-color: {text};
        outline: 0; padding: 4px;
    }}
    QListWidget::item {{ padding: 6px; }}
    QTreeWidget[deviceTable="true"] {{ background: {card}; border: 0;
        alternate-background-color: {soft}; }}
    QTreeWidget[deviceTable="true"] QHeaderView::section {{ background: {soft}; color: {text};
        border: 0; border-bottom: 1px solid {line}; padding: 8px 10px; font-weight: 600; }}
    QTreeWidget[deviceTable="true"]::item {{ padding: 7px 10px; }}
    QMenu {{ background: {card}; border: 1px solid {line}; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; }}
    QMenu::item:selected {{ background: {soft}; }}
    QScrollArea {{ border: 0; }}
    QFrame[dialogSurface="true"], QFrame[toastSurface="true"] {{
        background: {card}; border: 1px solid {line}; border-radius: 18px;
    }}
    QDialog[translucent="true"], QFrame[translucent="true"] {{ background: transparent; }}
    QScrollBar:vertical {{ background: {bg}; width: 10px; }}
    QScrollBar::handle:vertical {{ background: {line}; border-radius: 4px; min-height: 22px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QProgressBar {{ background: {soft}; border: 0; border-radius: 4px; }}
    QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
    QProgressBar[vram="true"]::chunk {{ background: {gpu}; }}
    QSlider::groove:horizontal {{ background: {soft}; height: 5px; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {card}; border: 2px solid {accent};
        border-radius: 7px; width: 10px; margin: -5px 0; }}
    """.format(**c, font=" ".join(font_rules), title_size=round(28 * scale), section_size=round(16 * scale),
               metric_size=round(29 * scale))


def button(text, action, *, primary=False, icon=None):
    widget = QPushButton(text)
    widget.clicked.connect(action)
    if primary:
        widget.setProperty("primary", True)
    if icon:
        widget.setProperty("glyph", icon)
    return widget


def row(parent, *widgets):
    layout = QHBoxLayout()
    layout.setSpacing(7)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    parent.addLayout(layout)
    return layout


def label(text="", role=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    return widget


def card(title=""):
    frame = QFrame()
    frame.setProperty("card", True)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(15, 13, 15, 13)
    layout.setSpacing(8)
    if title:
        layout.addWidget(label(title, "section"))
    return frame, layout


def setting_row(parent, title, *controls, last=False):
    item = QWidget()
    item.setProperty("settingRow", True)
    item.setProperty("last", last)
    layout = QHBoxLayout(item)
    layout.setContentsMargins(0, 5, 0, 6)
    layout.setSpacing(8)
    caption = label(title)
    caption.setWordWrap(True)
    caption.setBuddy(controls[0])
    layout.addWidget(caption, 1)
    for control in controls:
        layout.addWidget(control)
    parent.addWidget(item)
    return item


def motion_enabled():
    app = QApplication.instance()
    return app is not None and app.property("qdeckMotion") is not False


@contextmanager
def crossfade(widget):
    image = widget.grab() if widget.isVisible() and motion_enabled() else None
    yield
    if image is not None and not image.isNull():
        old = widget.findChild(TransitionLayer, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if old is not None:
            old.setParent(None)
            old.hide()
            old.deleteLater()
        TransitionLayer(widget, image)


class TransitionLayer(QWidget):
    def __init__(self, parent, image):
        super().__init__(parent)
        self.image = image
        self.opacity = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(parent.rect())
        self.raise_()
        self.show()
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(230)
        self.animation.setStartValue(1.0)
        self.animation.setEndValue(0.0)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.animation.valueChanged.connect(self.set_opacity)
        self.animation.finished.connect(self.deleteLater)
        self.animation.start()

    def set_opacity(self, opacity):
        self.opacity = opacity
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setOpacity(self.opacity)
            painter.drawPixmap(0, 0, self.image)


def fade_window(widget, opacity, duration=175, finished=None):
    previous = getattr(widget, "_window_fade", None)
    if previous is not None:
        previous.stop()
        previous.deleteLater()
    animation = QPropertyAnimation(widget, b"windowOpacity", widget)
    widget._window_fade = animation
    animation.setDuration(duration)
    animation.setStartValue(widget.windowOpacity())
    animation.setEndValue(opacity)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    if finished:
        animation.finished.connect(finished)
    animation.start()


class AnimatedMenu(QMenu):
    def showEvent(self, event):
        super().showEvent(event)
        if motion_enabled():
            self.setWindowOpacity(0.28)
            fade_window(self, 1.0)
        else:
            self.setWindowOpacity(1.0)


class Navigation(QWidget):
    def __init__(self, *, vertical=False, subtle=False):
        super().__init__()
        self.setProperty("motionNavigation", True)
        self.buttons = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        self.buttons.setContentsMargins(0, 0, 0, 0)
        self.buttons.setSpacing(4)
        self.selected = None
        self.indicator = QFrame(self)
        self.indicator.setProperty("railSelection" if vertical else "sectionSelection" if subtle else "navSelection", True)
        self.indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.indicator.hide()
        self.animation = QPropertyAnimation(self.indicator, b"geometry", self)
        self.animation.setDuration(190)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def select(self, button):
        if self.selected is button and self.indicator.geometry() == button.geometry():
            return
        self.selected = button
        self.animation.stop()
        geometry = button.geometry()
        if self.indicator.isVisible() and motion_enabled():
            self.animation.setStartValue(self.indicator.geometry())
            self.animation.setEndValue(geometry)
            self.animation.start()
        else:
            self.indicator.setGeometry(geometry)
        self.indicator.show()
        self.indicator.lower()

    def event(self, event):
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and getattr(self, "selected", None):
            geometry = self.selected.geometry()
            if self.animation.state() != QPropertyAnimation.State.Running or self.animation.endValue() != geometry:
                self.animation.stop()
                self.indicator.setGeometry(geometry)
        return handled


class Switch(QCheckBox):
    def __init__(self, text=""):
        super().__init__(text)
        self.position = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(155)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self._move_thumb)
        self.toggled.connect(self._toggle)

    def _move_thumb(self, value):
        self.position = value
        self.update()

    def _toggle(self, checked):
        self.animation.stop()
        if self.isVisible() and motion_enabled():
            self.animation.setStartValue(self.position)
            self.animation.setEndValue(float(checked))
            self.animation.start()
        else:
            self._move_thumb(float(checked))

    def sizeHint(self):
        return QSize(36 + (10 + self.fontMetrics().horizontalAdvance(self.text()) if self.text() else 0),
                     max(25, self.fontMetrics().height() + 4))

    def hitButton(self, position):
        return self.rect().contains(position)

    def paintEvent(self, event):
        palette = self.palette()
        accent = palette.highlight().color()
        muted = palette.mid().color()
        track_color = QColor.fromRgbF(*(a + (b - a) * self.position
                                        for a, b in zip(muted.getRgbF(), accent.getRgbF())))
        width, height = 36, 20
        track = QRectF(0, (self.height() - height) / 2, width, height)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(1 if self.isEnabled() else 0.45)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track_color)
            painter.drawRoundedRect(track, 10, 10)
            painter.setBrush(palette.highlightedText().color() if self.isChecked() else palette.base().color())
            painter.drawEllipse(QRectF(3 + 16 * self.position, track.y() + 3, 14, 14))
            if self.hasFocus():
                painter.setPen(QPen(accent, 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(track.adjusted(0.5, -1, 1, 1), 10, 10)
            painter.setPen(palette.windowText().color())
            painter.drawText(self.rect().adjusted(46, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


GLYPHS = {
    "touchpad": ((3, 5, 21, 5, 21, 19, 3, 19, 3, 5), (3, 15, 21, 15), (12, 15, 12, 19)),
    "camera": ((3, 6, 15, 6, 15, 18, 3, 18, 3, 6), (15, 10, 21, 6, 21, 18, 15, 14)),
    "disk": ((3, 13, 6, 6, 18, 6, 21, 13, 3, 13), (7, 16, 8, 16), (11, 16, 12, 16)),
    "model": ((3, 4, 21, 4, 21, 16, 3, 16, 3, 4), (12, 16, 12, 20), (8, 20, 16, 20)),
    "cpu": ((6, 6, 18, 6, 18, 18, 6, 18, 6, 6), (10, 10, 14, 10, 14, 14, 10, 14, 10, 10),
            (9, 3, 9, 6), (15, 3, 15, 6), (9, 18, 9, 21), (15, 18, 15, 21),
            (3, 9, 6, 9), (3, 15, 6, 15), (18, 9, 21, 9), (18, 15, 21, 15)),
    "ec": ((5.5, 12, 8, 12, 10.5, 8, 13.5, 16, 16, 12, 18.5, 12),),
    "gpu": ((3, 5, 21, 5, 21, 17, 3, 17, 3, 5), (7, 17, 7, 20, 16, 20, 16, 17),
            (16, 9, 18, 9), (16, 13, 18, 13)),
    "memory": ((3, 7, 21, 7, 21, 16, 3, 16, 3, 7), (7, 10, 7, 13), (12, 10, 12, 13),
               (17, 10, 17, 13), (7, 16, 7, 19), (12, 16, 12, 19), (17, 16, 17, 19)),
    "keyboard": ((6, 10, 6, 10.1), (10, 10, 10, 10.1), (14, 10, 14, 10.1), (18, 10, 18, 10.1),
                 (6, 14, 6, 14.1), (10, 14, 14, 14), (18, 14, 18, 14.1)),
    "performance": ((13, 3, 5, 13, 11, 13, 10, 21, 19, 10, 13, 10, 13, 3),),
    "disclosure": ((5, 9, 12, 16, 19, 9),),
    "fullscreen": ((3, 9, 3, 3, 9, 3), (15, 3, 21, 3, 21, 9),
                   (21, 15, 21, 21, 15, 21), (9, 21, 3, 21, 3, 15)),
    "compact": ((3, 9, 9, 9, 9, 3), (15, 3, 15, 9, 21, 9),
                (21, 15, 15, 15, 15, 21), (9, 21, 9, 15, 3, 15)),
}


def stroke(painter, coords):
    path = QPainterPath(QPointF(*coords[:2]))
    for x, y in zip(coords[2::2], coords[3::2]):
        path.lineTo(x, y)
    painter.drawPath(path)


def draw_glyph(painter, name, ink):
    painter.setPen(QPen(QColor(ink), 1.8, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    for coords in GLYPHS[name]:
        stroke(painter, coords)
    if name == "gpu":
        painter.drawEllipse(QRectF(6.5, 8, 6, 6))
    if name == "disk":
        painter.drawRoundedRect(QRectF(3, 13, 18, 6), 1.3, 1.3)
    if name == "ec":
        painter.drawRoundedRect(QRectF(2.5, 4, 19, 16), 2.5, 2.5)
    if name == "keyboard":
        painter.drawRoundedRect(QRectF(2.5, 6, 19, 12), 2.5, 2.5)


def glyph_icon(name, ink):
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(2, 2)
        draw_glyph(painter, name, ink)
    return QIcon(pixmap)


class PeripheralControl(QPushButton):
    def __init__(self, name, caption, *, settings=False):
        super().__init__()
        self.name = name
        self.caption = caption
        self.settings = settings
        self.state = None
        self.pending = False
        self.setProperty("peripheralAction", True)
        self.setAccessibleName(caption)
        self.setToolTip(caption)
        self.setCheckable(not settings)

    def nextCheckState(self):
        # Refresh the button from the confirmed device state.
        pass

    def set_state(self, state, pending, description):
        if (self.state, self.pending, self.accessibleDescription()) == (state, pending, description):
            return
        self.state, self.pending = state, pending
        self.setChecked(state is True and not pending)
        self.setToolTip(f"{self.caption} · {description}")
        self.setAccessibleDescription(description)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        palette = self.palette()
        accent = palette.highlight().color()
        ink = accent if self.isChecked() else palette.windowText().color()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(1 if self.isEnabled() else 0.52)
            painter.translate(self.width() / 2 - 22, self.height() / 2 - 19)
            painter.scale(1.55, 1.55)
            draw_glyph(painter, self.name, ink)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent if self.isChecked() else palette.mid().color())
            painter.drawEllipse(QRectF(17, 13, 12, 12))
            painter.setPen(QPen(palette.highlightedText().color(), 1.25, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self.settings:
                painter.drawLine(QPointF(21, 21), QPointF(25, 17))
                stroke(painter, (21, 17, 25, 17, 25, 21))
            elif self.pending or self.state is None:
                painter.drawArc(QRectF(20, 16, 6, 6), 0, 240 * 16)
            elif self.state:
                stroke(painter, (20, 19, 22, 21, 26, 17))
            else:
                painter.drawLine(QPointF(21, 17), QPointF(25, 21))
                painter.drawLine(QPointF(25, 17), QPointF(21, 21))


class LightingPreview(QWidget):
    DEFAULT_COLORS = {3: "#78A7FF", 4: "#BA92FF", 5: "#64E4E9", 7: "#FFA778", 8: "#FFCF72"}

    def __init__(self, zones, palette, board):
        super().__init__()
        self.palette_colors = palette
        self.zone_colors = {zone: QColor(self.DEFAULT_COLORS[zone]) for zone in zones}
        self.brightness = dict.fromkeys(zones, 100)
        self.effects = dict.fromkeys(zones, "static")
        self.active_zone = min(zones)
        self.parts = []
        self.masks = {}
        self.layers = {}
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.update)
        self.art_dir = Path(qdeck_data.resource_dir(), "data", "lighting")
        if zones & {3, 4, 5}:
            self.add_view("键盘三区", 520, "keyboard", {3: "keyboard-left", 4: "keyboard-mid", 5: "keyboard-right"})
        if 8 in zones:
            if board == "NLZD":
                self.add_view("顶盖 Logo", 218, "zero-cover", {8: "zero-cover-logo"})
            else:
                self.add_view("Logo 灯", 180, "logo", {8: "logo"}, inset=42)
        if 7 in zones:
            self.add_view("尾灯", 208, "zero-rear", {7: "zero-rear-lightbar"})
        self.setFixedHeight(206)
        self.setAccessibleName("键盘、顶盖和尾灯的灯区颜色示意")

    def add_view(self, title, width, image, masks, *, inset=12):
        base = QPixmap(str(self.art_dir / (image + ".png")))
        zones = tuple(zone for zone in masks if zone in self.zone_colors)
        self.parts.append((title, width, inset, base, zones))
        for zone in zones:
            mask = QPixmap(str(self.art_dir / (masks[zone] + ".png")))
            if not mask.isNull() and mask.size() == base.size():
                self.masks[zone] = mask
                self.tint_zone(zone)

    def tint_zone(self, zone, color=None):
        mask = self.masks[zone]
        color = self.zone_colors[zone] if color is None else color
        previous = self.layers.get(zone)
        if previous and color == previous[0]:
            return previous[1]
        layer = mask.copy()
        with QPainter(layer) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(layer.rect(), color)
        self.layers[zone] = (color, layer)
        return layer

    def select_zone(self, zone):
        self.active_zone = zone
        self.update()

    def set_zone_color(self, zone, color):
        if color.isValid() and color != self.zone_colors[zone]:
            self.zone_colors[zone] = QColor(color)
            self.update()

    def set_zone_lighting(self, zone, brightness, effect):
        self.brightness[zone] = brightness
        self.effects[zone] = effect
        self.refresh_animation()
        self.update()

    def reset_zone(self, zone):
        self.set_zone_color(zone, QColor(self.DEFAULT_COLORS[zone]))
        self.set_zone_lighting(zone, 100, "static")

    def refresh_animation(self):
        animated = self.isVisible() and any(
            self.brightness[zone] and effect != "static" for zone, effect in self.effects.items())
        if animated and not self.timer.isActive():
            self.timer.start()
        elif not animated:
            self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_animation()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paint_lights(self, painter, art, source, zones):
        phase = monotonic() / 3 % 1
        for zone in zones:
            if zone not in self.masks or not self.brightness[zone]:
                continue
            opacity = self.brightness[zone] / 100
            effect = self.effects[zone]
            color = self.zone_colors[zone]
            if effect == "breathing":
                opacity *= 0.15 + 0.85 * (1 + math.cos(phase * math.tau)) / 2
            elif effect == "cycle":
                color = QColor.fromHsv(round(phase * 359), 220, 255)
            elif effect == "wave":
                opacity *= 0.15 + 0.85 * (1 + math.cos((phase - (zone - 3) / 3) * math.tau)) / 2
            painter.setOpacity(opacity)
            painter.drawPixmap(art, self.tint_zone(zone, color), source)
        painter.setOpacity(1)

    def paintEvent(self, event):
        if not self.parts:
            return
        theme = self.palette_colors()
        total = sum(view[1] for view in self.parts)
        gap = 10
        gaps = gap * (len(self.parts) - 1)
        scale = min(1.0, max(1, self.width() - gaps) / total)
        x = (self.width() - total * scale - gaps) / 2
        height = self.height() - self.fontMetrics().height() - 12
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            for title, width, inset, base, zones in self.parts:
                width *= scale
                tile = QRectF(x, 1, width, height)
                active = self.active_zone in zones
                painter.setPen(QPen(QColor(theme["accent" if active else "line"])))
                painter.setBrush(QColor(theme["soft"]))
                painter.drawRoundedRect(tile, 9, 9)
                painter.setPen(QColor(theme["text"]))
                if base.isNull():
                    painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, "预览图不可用")
                else:
                    fit = min(max(1, tile.width() - 2 * inset) / base.width(),
                              (height - 24) / base.height())
                    art = QRectF(0, 0, base.width() * fit, base.height() * fit)
                    art.moveCenter(tile.center())
                    source = QRectF(base.rect())
                    painter.drawPixmap(art, base, source)
                    self.paint_lights(painter, art, source, zones)
                caption = QRectF(x, height + 5, width, self.height() - height - 5)
                painter.drawText(caption, Qt.AlignmentFlag.AlignCenter, title)
                x += width + gap


class OverviewIcon(QWidget):
    def __init__(self, name, palette, *, large=False):
        super().__init__()
        self.name, self.palette_colors = name, palette
        self.battery = {}
        size = 36 if large else 30
        self.setFixedSize(size, size)

    def set_battery(self, status):
        state = {key: status.get(key) for key in
                 ("percent", "charging", "saver_on", "no_battery", "low", "critical")}
        if state != self.battery:
            self.battery = state
            self.update()

    def paintEvent(self, event):
        colors = self.palette_colors()
        surface = QColor(colors["soft" if self.name in ("disk", "battery", "model") else "card"])
        dark = surface.lightness() < 128
        state = self.battery
        ink = QColor(colors.get(self.name, colors["accent"]))
        if self.name == "battery":
            if state.get("no_battery"):
                ink = QColor(colors["muted"])
            elif state.get("saver_on"):
                ink = QColor("#ffd273" if dark else "#916014")
            elif state.get("charging"):
                ink = QColor("#7fdfa9" if dark else "#087447")
            elif state.get("critical") or state.get("low"):
                ink = QColor("#ffad95" if dark else "#a83e20")
            elif state.get("percent") is None:
                ink = QColor(colors["muted"])
        elif self.name == "memory":
            ink = QColor("#c5a8ff" if dark else "#6947a7")
        weight = 0.22 if dark else 0.12
        tile = QColor.fromRgbF(*(a * (1 - weight) + b * weight for a, b in
                                 zip(surface.getRgbF()[:3], ink.getRgbF()[:3])))
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tile)
            painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
            size = 23 if self.name == "battery" else 18
            offset = (self.width() - size) / 2
            painter.translate(offset, offset)
            painter.scale(size / 24, size / 24)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self.name == "battery":
                self.draw_battery(painter, ink, tile)
            else:
                draw_glyph(painter, self.name, ink)

    def draw_battery(self, painter, ink, tile):
        painter.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawRoundedRect(QRectF(1.4, 6, 18.5, 12), 2.6, 2.6)
        painter.drawLine(QPointF(22.2, 10), QPointF(22.2, 14))
        percent = self.battery.get("percent")
        if percent:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            painter.drawRoundedRect(QRectF(3.7, 8.3, 13.9 * percent / 100, 7.4), 1.15, 1.15)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.battery.get("saver_on") and not self.battery.get("no_battery"):
            leaf = QPainterPath(QPointF(10.8, 11.8))
            leaf.quadTo(9.5, 4, 19.5, 2.3)
            leaf.quadTo(18.3, 12, 10.8, 11.8)
            painter.setPen(QPen(tile, 2.2))
            painter.setBrush(ink)
            painter.drawPath(leaf)
        elif self.battery.get("charging"):
            bolt = (11.8, 3, 7.9, 12.3, 12.1, 12.3, 9.9, 20.8)
            painter.setPen(QPen(tile, 4.1, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            stroke(painter, bolt)
            painter.setPen(QPen(ink, 1.7, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            stroke(painter, bolt)


class ComboBox(QComboBox):
    def showPopup(self):
        super().showPopup()
        popup = self.view().window()
        if popup is not self.window() and popup.isVisible():
            self.popup_window = popup
            if motion_enabled():
                popup.setWindowOpacity(0.28)
                fade_window(popup, 1.0)
            else:
                popup.setWindowOpacity(1.0)

    def paintEvent(self, event):
        super().paintEvent(event)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        arrow = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self)
        x, y = arrow.center().x(), arrow.center().y()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(self.palette().color(QPalette.ColorRole.ButtonText), 1.5,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x - 3.5, y - 1.5), QPointF(x, y + 2))
            painter.drawLine(QPointF(x, y + 2), QPointF(x + 3.5, y - 1.5))


class Plot(QWidget):
    def __init__(self, palette, unit, *, percent=False):
        super().__init__()
        self.palette_colors = palette
        self.unit = unit
        self.percent = percent
        self.series = []
        self.window = 5
        self.setMinimumHeight(170)

    def set_series(self, series, window):
        self.series = series
        self.window = window
        self.update()

    def bounds(self):
        caption = qdeck_windows.fmt_temp(100, self.unit(), with_unit=True)
        left = max(42, self.fontMetrics().horizontalAdvance("100%") + 12,
                   self.fontMetrics().horizontalAdvance(caption) + 12)
        return QRectF(left, 12, max(1, self.width() - left - 11),
                      max(1, self.height() - 40))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, rect = self.palette_colors(), self.bounds()
        p.fillRect(self.rect(), QColor(c["card"]))
        for i in range(5):
            y = rect.top() + rect.height() * i / 4
            p.setPen(QColor(c["line"]))
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            p.setPen(QColor(c["muted"]))
            value = 100 - i * 25
            caption = f"{value}%" if self.percent else qdeck_windows.fmt_temp(value, self.unit(), with_unit=True)
            p.drawText(QRectF(0, y - 10, rect.left() - 7, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, caption)
        p.setPen(QColor(c["muted"]))
        timeline = QRectF(rect.left(), rect.bottom() + 6, rect.width(), 20)
        p.drawText(timeline, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"−{self.window} 分钟")
        p.drawText(timeline, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "现在")
        if not any(value is not None for _, rows in self.series for _, value in rows):
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "等待采样")
        p.setClipRect(rect.adjusted(-1, -2, 1, 2))
        for token, rows in self.series:
            p.setPen(QPen(QColor(c[token]), 2))
            path = QPainterPath()
            previous = None
            for fraction, value in rows:
                if value is None:
                    previous = None
                    continue
                point = QPointF(rect.left() + rect.width() * fraction,
                                rect.bottom() - rect.height() * value / 100)
                if previous is None:
                    path.moveTo(point)
                    p.drawPoint(point)
                else:
                    path.lineTo(point)
                previous = point
            p.drawPath(path)


class CurvePlot(Plot):
    edited = Signal(object)

    def __init__(self, palette, unit, token):
        super().__init__(palette, unit, percent=True)
        self.token = token
        self.points = []
        self.drag = None
        self.editable = False
        self.setMinimumHeight(214)

    def load(self, points, editable):
        self.points = [list(point) for point in points]
        self.editable = editable
        self.drag = None
        self.setCursor(Qt.CursorShape.CrossCursor if editable else Qt.CursorShape.ArrowCursor)
        self.update()

    def point_at(self, temperature, percent):
        rect = self.bounds()
        return QPointF(rect.left() + (temperature - 20) * rect.width() / 90,
                       rect.bottom() - percent * rect.height() / 100)

    def bounds(self):
        rect = super().bounds()
        rect.setHeight(max(1, self.height() - rect.top() - 2 * self.fontMetrics().height() - 12))
        return rect

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, r = self.palette_colors(), self.bounds()
        p.fillRect(self.rect(), QColor(c["card"]))
        for value in (0, 25, 50, 75, 100):
            point = self.point_at(20, value)
            p.setPen(QColor(c["line"]))
            p.drawLine(point, QPointF(r.right(), point.y()))
            p.setPen(QColor(c["muted"]))
            p.drawText(QRectF(0, point.y() - 10, r.left() - 7, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value}%")
        line = self.fontMetrics().height()
        for temp in (20, 40, 60, 80, 100):
            x = self.point_at(temp, 0).x()
            p.drawText(QRectF(x - 17, r.bottom() + 4, 34, line),
                       Qt.AlignmentFlag.AlignCenter, qdeck_windows.fmt_temp(temp, self.unit()))
        p.drawText(QRectF(r.left(), r.bottom() + 5 + line, r.width(), line),
                   Qt.AlignmentFlag.AlignCenter, f"温度 {qdeck_windows.TEMP_UNIT_LABEL[self.unit()]}")
        if not self.points:
            return
        path = QPainterPath()
        for i, temp in enumerate([20, *(t for t, _ in self.points), 110]):
            point = self.point_at(temp, qdeck_config.curve_speed(self.points, temp))
            if i:
                path.lineTo(point)
            else:
                path.moveTo(point)
        color = QColor(c[self.token])
        fill = QColor(color)
        fill.setAlpha(30)
        area = QPainterPath(path)
        area.lineTo(r.bottomRight())
        area.lineTo(r.bottomLeft())
        area.closeSubpath()
        p.fillPath(area, fill)
        p.setPen(QPen(color, 2))
        p.drawPath(path)
        p.setBrush(QColor(c["card"]))
        for point in self.points:
            p.drawEllipse(self.point_at(*point), 4, 4)

    def mousePressEvent(self, event):
        if not self.editable or not self.bounds().contains(event.position()):
            return
        distances = [(self.point_at(*pt) - event.position()).manhattanLength()
                     for pt in self.points]
        index = min(range(len(distances)), key=distances.__getitem__)
        near = distances[index] < 15
        if event.button() == Qt.MouseButton.RightButton and near and len(self.points) > 2:
            self.points.pop(index)
            self.edited.emit(self.points)
        elif event.button() == Qt.MouseButton.LeftButton:
            if near:
                self.drag = index
            elif len(self.points) < 32:
                r = self.bounds()
                t = round(20 + 90 * (event.position().x() - r.left()) / r.width())
                if all(abs(t - point[0]) >= 2 for point in self.points):
                    pct = round(100 * (r.bottom() - event.position().y()) / r.height())
                    self.points = sorted(self.points + [[t, pct]])
                    self.edited.emit(self.points)
        self.update()

    def mouseMoveEvent(self, event):
        if self.drag is None:
            return
        r = self.bounds()
        i = self.drag
        lo = self.points[i - 1][0] + 2 if i else 20
        hi = self.points[i + 1][0] - 2 if i + 1 < len(self.points) else 110
        temp = round(20 + 90 * (event.position().x() - r.left()) / r.width())
        pct = round(100 * (r.bottom() - event.position().y()) / r.height())
        self.points[i] = [min(hi, max(lo, temp)), max(0, min(100, pct))]
        self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            self.drag = None
            self.edited.emit(self.points)
