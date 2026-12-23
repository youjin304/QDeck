"""Qt Widgets shared by QDeck's monitor and editor pages."""

from __future__ import annotations

import math
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
    QStyle, QStyleOptionComboBox, QVBoxLayout, QWidget,
)

import qdeck_config
import qdeck_data
import qdeck_windows
import qdeck_i18n as lang
from qdeck_desktop import DESKTOP


GRID = 4
GAP = 2 * GRID
SECTION_GAP = 4 * GRID
PAGE_INSET = 6 * GRID
UI_FONT = "Microsoft YaHei UI"
NUMERIC_FONT = "Consolas"

def colors(mode):
    return DESKTOP["themes"][mode].copy()


def style_card(layout, density):
    inset = (11, 16, 20)[density]
    layout.setContentsMargins(inset, inset, inset, inset)
    layout.setSpacing((6, 8, 10)[density])


def stylesheet(c, family="", scale=1, style=None):
    style = style or {}
    c = {"popup_bg": c["card"], "popup_line": c["line"], **c}
    corners = style.get("corners", 1)
    emphasis = style.get("type", 1) - 1
    name = (family or UI_FONT).replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
    font = f'font-family: "{name}"; font-size: {9 * scale:g}pt;'
    # The application palette and font already supply the defaults.
    base = "QWidget { " + font + " }" if family or scale != 1 else ""
    return base + """
    QFrame[card="true"], QFrame[card="true"] QWidget[panel="true"] {{
        background: {card}; border: 0; border-radius: {card_radius}px;
    }}
    QFrame[surface="rail"] {{ background: {soft}; }}
    QFrame[surface="toolbar"] {{ background: {card}; border-radius: 12px; }}
    QFrame[surface="lightingControls"] {{ background: {bg}; border-radius: 10px; }}
    QLabel[role="title"] {{ font-size: {title_size}px; font-weight: 700; }}
    QLabel[role="section"] {{ font-size: {section_size}px; font-weight: 700; }}
    QLabel[role="metric"] {{ font-size: {metric_size}px; font-weight: 700; }}
    QLabel[role="muted"] {{ color: {muted}; }}
    QLabel[numeric="true"], QSpinBox, QDoubleSpinBox {{
        font-family: "{numeric_font}";
    }}
    QPlainTextEdit {{ font-family: "{numeric_font}"; }}
    QPushButton, QToolButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QKeySequenceEdit {{
        background: {soft}; border: 1px solid transparent; border-radius: {button_radius}px;
        padding: 6px 12px; min-height: 20px;
    }}
    QPushButton:hover, QToolButton:hover, QComboBox:hover {{ background: {line}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {line}; }}
    QPushButton:checked, QToolButton:checked {{ background: {selection}; color: {accent}; }}
    QFrame[surface="dock"] {{ background: {card}; border: 1px solid {line}; border-radius: 23px; }}
    QWidget[dockTile="true"] {{ background: transparent; font-weight: 600; }}
    QPushButton[groupHeader="true"] {{ background: transparent; color: {muted}; text-align: left;
        font-weight: 600; padding: 6px; }}
    QPushButton[groupHeader="true"]:hover {{ color: {accent}; }}
    QPushButton[search="true"] {{ color: {muted}; text-align: left; }}
    QWidget[motionNavigation="true"] {{ background: transparent; }}
    QWidget[modeTrack="true"] {{ background: {soft}; border-radius: 9px; }}
    QFrame[navSelection="true"] {{ background: {selection}; border: 0; border-radius: 16px; }}
    QFrame[sectionSelection="true"] {{ background: {selection}; border: 0; border-radius: 8px; }}
    QFrame[railSelection="true"] {{ background: {card}; border: 0; border-radius: 8px; }}
    QPushButton[side="true"] {{ text-align: left; background: transparent; border-color: transparent; }}
    QPushButton[side="true"]:hover {{ background: {card}; }}
    QPushButton[side="true"]:checked {{ font-weight: 700; color: {accent}; background: transparent;
        border-left: 3px solid {accent}; padding-left: 8px; }}
    QPushButton[segment="true"] {{ background: transparent; border-color: transparent; font-weight: 600; }}
    QPushButton[segment="true"]:hover {{ color: {accent}; background: transparent; }}
    QPushButton[segment="true"]:checked {{ color: {accent}; background: transparent; }}
    QPushButton[segment="true"]:focus {{ border-color: transparent; }}
    QPushButton[segment="true"]:disabled {{ background: transparent; color: {muted}; border-color: transparent; }}
    QPushButton[segment="true"]:checked:disabled {{ color: {accent}; }}
    QPushButton[peripheralAction="true"] {{ background: transparent; border: 1px solid transparent;
        border-radius: 10px; min-height: 58px; padding: 6px; }}
    QPushButton[peripheralAction="true"]:hover {{ background: {soft}; }}
    QPushButton[peripheralAction="true"]:focus {{ border-color: {accent}; }}
    QFrame[peripheralDivider="true"] {{ background: {line}; border: 0; }}
    QPushButton[ecNotice="true"] {{ color: {warning}; background: transparent; border-color: transparent;
        padding: 1px 6px; min-height: 16px; }}
    QPushButton[ecNotice="true"]:hover {{ background: {soft}; border-color: {line}; }}
    QLabel[role="settingGroup"] {{ color: {muted}; font-weight: 600; padding: 8px 4px 4px; }}
    QWidget[settingRow="true"] {{ background: transparent; }}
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
        background: {soft}; color: {text}; border: 0; border-radius: 8px;
        selection-background-color: {selection}; selection-color: {text};
        outline: 0; padding: 4px;
    }}
    QListWidget::item {{ padding: 6px; }}
    QListWidget::item:selected {{ color: {accent}; background: {selection}; border-radius: 6px; }}
    QTreeWidget[deviceTable="true"] {{ background: {card}; border: 0;
        alternate-background-color: {soft}; }}
    QTreeWidget[deviceTable="true"] QHeaderView::section {{ background: {soft}; color: {text};
        border: 0; padding: 8px 12px; font-weight: 600; }}
    QTreeWidget[deviceTable="true"]::item {{ padding: 8px 12px; }}
    QTreeWidget[thermalReplay="true"]::item {{ padding: 4px 12px; }}
    QMenu {{ background: {card}; border: 1px solid {line}; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; }}
    QToolTip {{ background: {card}; color: {text}; border: 1px solid {line}; padding: 7px; }}
    QScrollBar::handle:vertical:hover {{ background: {muted}; }}
    QMenu::item:selected {{ background: {selection}; color: {accent}; border-radius: 5px; }}
    QPushButton[primary="true"]:hover:!pressed {{ background: {text}; color: {on_accent}; }}
    QLabel[resource="ram"] {{ color: {ram}; }}
    QProgressBar[resource="ram"] {{ background: {ram_track}; }}
    QProgressBar[resource="ram"]::chunk {{ background: {ram}; }}
    QLabel[resource="pagefile"] {{ color: {pagefile}; }}
    QProgressBar[resource="pagefile"] {{ background: {pagefile_track}; }}
    QProgressBar[resource="pagefile"]::chunk {{ background: {pagefile}; }}
    QLabel[resource="gpu"] {{ color: {gpu}; }}
    QProgressBar[resource="gpu"] {{ background: {gpu_track}; }}
    QProgressBar[resource="gpu"]::chunk {{ background: {gpu}; }}
    QScrollArea {{ border: 0; }}
    QFrame[dialogSurface="true"], QFrame[toastSurface="true"] {{
        background: {popup_bg}; border: 1px solid {popup_line}; border-radius: {popup_radius}px;
    }}
    QDialog[translucent="true"], QFrame[translucent="true"] {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; }}
    QScrollBar::handle:vertical {{ background: {line}; border-radius: 4px; min-height: 22px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QProgressBar {{ background: {soft}; border: 0; border-radius: 4px; }}
    QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
    QSlider::groove:horizontal {{ background: {soft}; height: 5px; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {card}; border: 2px solid {accent};
        border-radius: 7px; width: 10px; margin: -5px 0; }}
    """.format(**c, numeric_font=NUMERIC_FONT, popup_radius=(6, 18, 26)[style.get("popup", 1)],
               card_radius=(4, 12, 18)[corners], button_radius=(4, 8, 14)[corners],
               title_size=round((22 + 2*emphasis) * scale), section_size=round((16 + emphasis) * scale),
               metric_size=round(34 * scale))


def draw_readout(painter, bounds, point, lines, colors, ink):
    """Keep the live value inside the plot, opposite the pointer."""
    painter.save()
    metrics = painter.fontMetrics()
    gap = metrics.height() + 2
    width = min(bounds.width() - 2, max(metrics.horizontalAdvance(s) for s in lines) + 20)
    height = gap * len(lines) + 10
    x = point.x() + 12 if point.x()+width+12 <= bounds.right() else point.x()-width-12
    x = max(bounds.left(), min(x, bounds.right()-width))
    y = max(bounds.top(), min(point.y()-height/2, bounds.bottom()-height))
    painter.setPen(QPen(ink, 1, Qt.PenStyle.DashLine))
    painter.drawLine(QPointF(point.x(), bounds.top()), QPointF(point.x(), bounds.bottom()))
    painter.setBrush(ink)
    painter.setPen(QPen(QColor(colors["card"]), 2))
    painter.drawEllipse(point, 5, 5)
    painter.setBrush(QColor(colors["text"]))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(x, y, width, height), 8, 8)
    painter.setPen(QColor(colors["card"]))
    for i, line in enumerate(lines):
        painter.drawText(QRectF(x+5, y+5+i*gap, width-10, gap), Qt.AlignmentFlag.AlignCenter, line)
    painter.restore()


class TemperatureTrend(QWidget):
    """Recent samples only. Missing readings break the line."""
    def __init__(self, chip, palette, temperature):
        super().__init__()
        self.chip = chip.lower()
        self.colors = palette
        self.temperature = temperature
        self.values = []
        self.setMinimumSize(140, 80)
        self.setAccessibleName(chip + " 温度趋势")
        self.setMouseTracking(True)
        self.samples = []
        self.hover = None

    def set_samples(self, samples):
        if self.samples != samples:
            self.samples = samples
            self.values = [row[1 if self.chip == "cpu" else 2] for row in samples]
            self.update()

    def mouseMoveEvent(self, event):
        self.hover = event.position().x()
        self.update()

    def leaveEvent(self, event):
        self.hover = None
        self.update()
        super().leaveEvent(event)

    def readout(self, index):
        sample = self.samples[index]
        rpm = sample[5 if self.chip == "cpu" else 6]
        speed = "—" if rpm is None else f"{rpm:,.0f} RPM"
        return (sample[0].strftime("%H:%M:%S") + "  " + self.temperature(self.values[index]),
                "风扇  " + speed)

    def paintEvent(self, event):
        valid = [v for v in self.values if v is not None]
        lo, hi = (min(valid), max(valid)) if valid else (0, 0)
        middle = (lo + hi) / 2
        span = max(20, hi - lo)
        colors = self.colors()
        ink = QColor(colors[self.chip])
        top = self.fontMetrics().height() + 8
        height = self.height() - top - 8
        step = (self.width()-12) / max(1, len(self.values)-1)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor(colors["muted"]))
            bounds = self.rect().adjusted(0, 0, 0, top-6-self.height())
            caption = lang.tr("温度趋势 ·") + f" {len(self.values)}" if valid else lang.tr("等待温度采样")
            painter.drawText(bounds, Qt.AlignmentFlag.AlignLeft, caption)
            if valid:
                painter.drawText(bounds, Qt.AlignmentFlag.AlignRight,
                                 f"{self.temperature(lo)} – {self.temperature(hi)}")
            painter.setPen(QPen(QColor(colors["line"]), 1, Qt.PenStyle.DotLine))
            for pos in (.15, .5, .85):
                y = top + round(height*pos)
                painter.drawLine(6, y, self.width()-5, y)
            gradient = QLinearGradient(0, top, 0, self.height())
            shade = QColor(ink)
            shade.setAlpha(48)
            gradient.setColorAt(0, shade)
            shade.setAlpha(0)
            gradient.setColorAt(1, shade)
            painter.setPen(QPen(ink, 2))
            path = None
            for i, value in enumerate(self.values):
                if value is not None:
                    point = QPointF(self.width()-5-step*(len(self.values)-1-i),
                                    top + height*(.5-(value-middle)/span))
                    if path is None:
                        path = QPainterPath(point)
                        start = point.x()
                    else:
                        path.lineTo(point)
                if path is not None and (value is None or i == len(self.values)-1):
                    painter.drawPath(path)
                    path.lineTo(point.x(), self.height())
                    path.lineTo(start, self.height())
                    painter.fillPath(path, gradient)
                    path = None
            if self.values and self.values[-1] is not None:
                painter.setBrush(ink)
                painter.drawEllipse(point, 2.5, 2.5)
            if self.hover is not None and self.values:
                i = max(0, min(len(self.values)-1, round((self.hover-7)/step)))
                x = self.width()-5-step*(len(self.values)-1-i)
                value = self.values[i]
                y = top + height/2 if value is None else top + height*(.5-(value-middle)/span)
                draw_readout(painter, QRectF(0, top, self.width(), self.height()-top),
                             QPointF(x, y), self.readout(i), colors, ink)


class ActionButton(QPushButton):
    """Small local feedback. Hardware choices change only on readback."""
    confirmed_only = False
    feedback = None

    def __init__(self, *args):
        super().__init__(*args)
        self.pressed.connect(self._press)

    def nextCheckState(self):
        if not self.confirmed_only:
            super().nextCheckState()

    def _press(self):
        if not self.isVisible() or not motion_enabled() or (self.property("segment") and not self.confirmed_only):
            return
        if self.feedback is None:
            self.feedback = QVariantAnimation(self)
            self.feedback.setDuration(DESKTOP["motion"]["feedbackMs"])
            self.feedback.setStartValue(1.)
            self.feedback.setEndValue(0.)
            self.feedback.valueChanged.connect(self._redraw)
        self.feedback.stop()
        self.feedback.start()

    def _redraw(self, _):
        self.update()

    def hideEvent(self, event):
        if self.feedback:
            self.feedback.setCurrentTime(self.feedback.duration())
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        keyboard = (self.hasFocus() and self.property("segment") and
                    self.window().testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange))
        pulse = self.feedback.currentValue() if self.feedback and motion_enabled() else 0
        if not (pulse or keyboard):
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            ink = self.palette().highlight().color()
            painter.setPen(QPen(ink, 1.5) if keyboard else Qt.PenStyle.NoPen)
            ink.setAlpha(round((18 if self.property("segment") else 40) * pulse))
            painter.setBrush(ink)
            variant = getattr(QApplication.instance(), "dashboard", {}).get("highlight")
            radius = 16 if variant == 3 else 8 if self.property("segment") or self.property("side") else 7
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)


class PerformanceButton(ActionButton):
    def __init__(self, text, key):
        super().__init__(text)
        self.key = key
        self.mode_name = text
        self.setAccessibleName(text)
        self.face_timer = None
        self.frames = []
        self.setIconSize(QSize(24, 24))
        self.toggled.connect(self.refresh_face)

    def refresh_face(self):
        if self.face_timer:
            self.face_timer.stop()
        icons = getattr(QApplication.instance(), "state_icons", {})
        only = not self.property("segmentFan") and getattr(QApplication.instance(), "dashboard", {}).get("mode_icons") and self.key in icons
        lang.put(self, "" if only else self.mode_name)
        self.setToolTip(self.mode_name if only else "")
        self.frames = icons.get(self.key, []) if self.isChecked() else icons.get(self.key, [])[:1] if only else []
        self.frame = 0
        self.setIcon(self.frames[0] if self.frames else QIcon())
        if len(self.frames) > 1 and motion_enabled() and self.isVisible():
            if self.face_timer is None:
                self.face_timer = QTimer(self, interval=160)
                self.face_timer.timeout.connect(self.advance_face)
            self.face_timer.start()

    def advance_face(self):
        if not self.isVisible() or not motion_enabled() or not self.frames:
            self.refresh_face()
            return
        self.frame = (self.frame + 1) % len(self.frames)
        self.setIcon(self.frames[self.frame])

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_face()

    def hideEvent(self, event):
        if self.face_timer:
            self.face_timer.stop()
        super().hideEvent(event)


def button(text, action, *, primary=False, icon=None):
    widget = ActionButton(text)
    widget.clicked.connect(action)
    if primary:
        widget.setProperty("primary", True)
    if icon:
        widget.setProperty("glyph", icon)
    return widget


def row(parent, *widgets):
    layout = QHBoxLayout()
    layout.setSpacing(GAP)
    for widget in widgets:
        layout.addWidget(widget)
    layout.addStretch()
    parent.addLayout(layout)
    return layout


def label(text="", role="", *, numeric=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setProperty("role", role)
    if numeric:
        widget.setProperty("numeric", True)
    return widget


def card(title=""):
    frame = QFrame()
    frame.setProperty("card", True)
    layout = QVBoxLayout(frame)
    density = QApplication.instance().property("cardDensity")
    style_card(layout, 1 if density is None else density)
    if title:
        layout.addWidget(label(title, "section"))
    return frame, layout


def setting_row(parent, title, *controls, last=False):
    layout = QHBoxLayout()
    layout.setContentsMargins(0, GRID, 0, 0 if last else GRID)
    layout.setSpacing(GAP)
    caption = label(title)
    caption.setWordWrap(True)
    caption.setBuddy(controls[0])
    layout.addWidget(caption, 1)
    for control in controls:
        layout.addWidget(control)
    parent.addLayout(layout)


def motion_enabled():
    app = QApplication.instance()
    return app is not None and app.property("qdeckMotion") is not False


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


class Selection(QFrame):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.property("sectionSelection") and not getattr(QApplication.instance(), "dashboard", {}).get("highlight"):
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self.palette().highlight())
                width = min(36, self.width() * .34)
                painter.drawRoundedRect(QRectF((self.width()-width)/2, self.height()-3, width, 2.5), 1.25, 1.25)


class Navigation(QWidget):
    def __init__(self, *, vertical=False, subtle=False):
        super().__init__()
        self.setProperty("motionNavigation", True)
        self.buttons = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        self.buttons.setContentsMargins(0, 0, 0, 0)
        self.buttons.setSpacing(4)
        self.selected = None
        self.indicator = Selection(self)
        self.indicator.setProperty("railSelection" if vertical else "sectionSelection" if subtle else "navSelection", True)
        self.indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.indicator.hide()
        self.animation = QPropertyAnimation(self.indicator, b"geometry", self)
        self.animation.setDuration(DESKTOP["motion"]["segmentMs" if subtle else "selectMs"])
        self.animation.setEasingCurve(QEasingCurve.Type.InOutQuad if subtle else QEasingCurve.Type.OutCubic)

    def set_mode_track(self):
        self.setProperty("modeTrack", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.buttons.setContentsMargins(3, 3, 3, 3)

    def select(self, button):
        if self.selected is button:
            # A second status refresh must not restart a transition already in flight.
            if button is not None and self.isVisible():
                self._sync_indicator()
            return
        if self.selected is not None:
            self.selected.removeEventFilter(self)
        self.selected = button
        self.animation.stop()
        if button is None:
            self.indicator.hide()
            return
        button.installEventFilter(self)
        if not self.isVisible():
            return
        geometry = button.geometry()
        if motion_enabled():
            inset = geometry.width() // 3
            start = self.indicator.geometry() if self.indicator.isVisible() else geometry.adjusted(inset, 0, -inset, 0)
            self.animation.setStartValue(start)
            self.animation.setEndValue(geometry)
            self.animation.start()
        else:
            self.indicator.setGeometry(geometry)
        self.indicator.show()
        self.indicator.lower()

    def _sync_indicator(self):
        if self.selected is None:
            return
        geometry = self.selected.geometry()
        if self.animation.state() != QPropertyAnimation.State.Running or self.animation.endValue() != geometry:
            self.animation.stop()
            self.indicator.setGeometry(geometry)
        self.indicator.show()
        self.indicator.lower()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_indicator()

    def hideEvent(self, event):
        self.animation.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.selected and self.isVisible() and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._sync_indicator()
        return super().eventFilter(watched, event)

    def event(self, event):
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self.isVisible():
            self._sync_indicator()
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
            shape = getattr(QApplication.instance(), "dashboard", {}).get("switch", 0)
            radius = (10, 5, 10)[shape]
            painter.drawRoundedRect(track, radius, radius)
            painter.setBrush(palette.highlightedText().color() if self.isChecked() else palette.base().color())
            thumb = QRectF(3 + 16 * self.position, track.y() + 3, 14, 14)
            if shape == 1:
                painter.drawRoundedRect(thumb, 3, 3)
            else:
                painter.drawEllipse(thumb)
            slot = "switch_on" if self.isChecked() else "switch_off"
            frames = getattr(QApplication.instance(), "state_icons", {}).get(slot)
            if frames:
                frames[0].paint(painter, thumb.toRect())
            elif shape == 2:
                painter.setPen(QPen(track_color, 2))
                painter.drawLine(thumb.center() - QPointF(0, 3),
                                 thumb.center() + QPointF(0, 3))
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
    for coords in GLYPHS.get(name, ()):
        stroke(painter, coords)
    if name == "gpu":
        painter.drawEllipse(QRectF(6.5, 8, 6, 6))
    if name == "disk":
        painter.drawRoundedRect(QRectF(3, 13, 18, 6), 1.3, 1.3)
    if name == "ec":
        painter.drawRoundedRect(QRectF(2.5, 4, 19, 16), 2.5, 2.5)
    if name == "search":
        painter.drawEllipse(QRectF(3, 3, 14, 14))
        stroke(painter, (15, 15, 21, 21))
    if name == "keyboard":
        painter.drawRoundedRect(QRectF(2.5, 6, 19, 12), 2.5, 2.5)


def custom_icon(name):
    return getattr(QApplication.instance(), "theme_icons", {}).get(name)


def glyph_icon(name, ink):
    custom = custom_icon(name)
    if custom:
        return custom
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(2, 2)
        draw_glyph(painter, name, ink)
    return QIcon(pixmap)


class PeripheralControl(ActionButton):
    def __init__(self, name, caption, *, settings=False):
        super().__init__()
        self.name = name
        self.settings = settings
        self.state = None
        self.pending = False
        self.setProperty("peripheralAction", True)
        self.setAccessibleName(caption)
        self.setToolTip(caption)

    def set_state(self, state, pending, description):
        if (self.state, self.pending, self.accessibleDescription()) == (state, pending, description):
            return
        self.state, self.pending = state, pending
        self.setToolTip(f"{self.accessibleName()} · {description}")
        self.setAccessibleDescription(description)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        palette = self.palette()
        accent = palette.highlight().color()
        active = self.state is True and not self.pending
        ink = accent if active else palette.windowText().color()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(1 if self.isEnabled() else 0.58)
            painter.translate(self.width() / 2 - 22, self.height() / 2 - 19)
            painter.scale(1.55, 1.55)
            custom = custom_icon(self.name)
            if custom:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(QRectF(1, 1, 22, 22), custom.pixmap(48, 48), QRectF(0, 0, 48, 48))
            else:
                draw_glyph(painter, self.name, ink)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent if active else palette.mid().color())
            painter.drawEllipse(QRectF(17, 13, 12, 12))
            painter.setPen(QPen(palette.highlightedText().color(), 1.25, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if self.settings:
                painter.drawLine(QPointF(21, 21), QPointF(25, 17))
                stroke(painter, (21, 17, 25, 17, 25, 21))
            elif self.pending or self.state is None:
                painter.drawArc(QRectF(20, 16, 6, 6), 0, 240 * 16)
            elif active:
                stroke(painter, (20, 19, 22, 21, 26, 17))
            else:
                painter.drawLine(QPointF(21, 17), QPointF(25, 21))
                painter.drawLine(QPointF(25, 17), QPointF(21, 21))


class LightingPreview(QWidget):
    zone_clicked = Signal(int)
    DEFAULT_COLORS = {3: "#78A7FF", 4: "#BA92FF", 5: "#64E4E9", 7: "#FFA778", 8: "#FFCF72"}
    KEYBOARD_ZONES = frozenset({3, 4, 5})

    def __init__(self, zones, palette, board):
        super().__init__()
        self.palette_colors = palette
        self.zone_colors = {zone: QColor(self.DEFAULT_COLORS[zone]) for zone in zones}
        self.brightness = dict.fromkeys(zones, 100)
        self.effects = dict.fromkeys(zones, "static")
        self.lights_on = dict.fromkeys(zones, True)
        self.active_zone = min(zones)
        self.parts = []
        self.masks = {}
        self.layers = {}
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.update)
        self.art_dir = Path(qdeck_data.resource_dir(), "data", "lighting")
        self.board = board
        groups = bool(zones & self.KEYBOARD_ZONES) + len(zones & {7, 8})
        self.setFixedHeight(336 if groups > 1 else 206)
        self.setAccessibleName("键盘、顶盖和尾灯的灯区颜色示意")
        self.setProperty("settingRow", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def load_art(self):
        if self.parts:
            return
        zones = self.zone_colors.keys()
        if zones & self.KEYBOARD_ZONES:
            single = zones & self.KEYBOARD_ZONES == {3}
            self.add_view("键盘背光" if single else "键盘三区", 520, "keyboard",
                          {3: "keyboard-left", 4: "keyboard-mid", 5: "keyboard-right"})
            if single and 3 in self.masks:
                mask = self.masks[3]
                with QPainter(mask) as painter:
                    for side in ("mid", "right"):
                        painter.drawPixmap(0, 0, QPixmap(str(self.art_dir / f"keyboard-{side}.png")))
        if 8 in zones:
            if self.board == "NLZD":
                self.add_view("顶盖 Logo", 218, "zero-cover", {8: "zero-cover-logo"})
            else:
                self.add_view("Logo 灯", 180, None, {8: "logo"}, inset=42)
        if 7 in zones:
            self.add_view("尾灯", 208, "zero-rear", {7: "zero-rear-lightbar"})

    def add_view(self, title, width, image, masks, *, inset=12):
        base = QPixmap(str(self.art_dir / (image + ".png"))) if image is not None else None
        zones = tuple(zone for zone in masks if zone in self.zone_colors)
        for zone in zones:
            mask = QPixmap(str(self.art_dir / (masks[zone] + ".png")))
            if base is None and not mask.isNull():
                base = mask.copy()
                with QPainter(base) as painter:
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                    painter.fillRect(base.rect(), QColor("#596562"))
            if base is not None and not mask.isNull() and mask.size() == base.size():
                self.masks[zone] = mask
        self.parts.append((title, width, inset, base if base is not None else QPixmap(), zones))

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

    def lighting_group(self, zone):
        if zone in self.KEYBOARD_ZONES:
            return self.KEYBOARD_ZONES.intersection(self.zone_colors)
        return (zone,)

    def set_zone_lighting(self, zone, brightness, effect):
        for member in self.lighting_group(zone):
            self.brightness[member] = brightness
            self.effects[member] = effect
        self.refresh_animation()
        self.update()

    def set_lights_on(self, zone, enabled):
        for member in self.lighting_group(zone):
            self.lights_on[member] = enabled
        self.refresh_animation()
        self.update()

    def reset_zone(self, zone):
        self.set_zone_color(zone, QColor(self.DEFAULT_COLORS[zone]))
        self.set_lights_on(zone, True)
        self.set_zone_lighting(zone, 100, "static")

    def refresh_animation(self):
        animated = self.isVisible() and any(
            self.lights_on[zone] and self.brightness[zone] and effect != "static"
            for zone, effect in self.effects.items())
        if animated and not self.timer.isActive():
            self.timer.start()
        elif not animated:
            self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.load_art()
        self.refresh_animation()

    def hideEvent(self, event):
        self.timer.stop()
        self.parts.clear()
        self.layers.clear()
        self.masks.clear()
        super().hideEvent(event)

    def paint_lights(self, painter, art, source, zones):
        phase = monotonic() / 3 % 1
        for zone in zones:
            if zone not in self.masks or not self.lights_on[zone] or not self.brightness[zone]:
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

    def tile_layout(self):
        if not self.parts:
            return
        if len(self.parts) > 1:
            yield from self.tile_row(self.parts[:1], 0, 184)
            yield from self.tile_row(self.parts[1:], 184 + GAP, self.height() - 184 - GAP)
        else:
            yield from self.tile_row(self.parts, 0, self.height())

    def tile_row(self, parts, top, row_height):
        total = sum(view[1] for view in parts)
        gap = 10
        gaps = gap * (len(parts) - 1)
        scale = max(1, self.width() - gaps - 2) / total
        x = (self.width() - total * scale - gaps) / 2
        height = row_height - self.fontMetrics().height() - 10
        for title, width, inset, base, zones in parts:
            width *= scale
            tile = QRectF(x, top + 1, width, height)
            art = QRectF()
            if not base.isNull():
                fit = min(max(1, tile.width() - 2 * inset) / base.width(), (height - 24) / base.height())
                art = QRectF(0, 0, base.width() * fit, base.height() * fit)
                art.moveCenter(tile.center())
            caption = QRectF(x, top + height + 5, width, row_height - height - 5)
            yield title, tile, caption, art, base, zones
            x += width + gap

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position()
            for _, tile, caption, art, _, zones in self.tile_layout():
                if not zones or not (tile.contains(point) or caption.contains(point)):
                    continue
                zone = self.active_zone if self.active_zone in zones else zones[0]
                if len(zones) > 1 and art.contains(point):
                    fraction_x = (point.x() - art.x()) / art.width()
                    fraction_y = (point.y() - art.y()) / art.height()
                    opacity = {}
                    for member in zones:
                        mask = self.masks.get(member)
                        if mask is not None:
                            image = mask.toImage()
                            x = min(image.width() - 1, int(fraction_x * image.width()))
                            y = min(image.height() - 1, int(fraction_y * image.height()))
                            opacity[member] = image.pixelColor(x, y).alpha()
                    zone = (max(opacity, key=opacity.get) if any(opacity.values()) else
                            zones[min(len(zones) - 1, int(fraction_x * len(zones)))])
                self.zone_clicked.emit(zone)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        theme = self.palette_colors()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            for title, tile, caption, art, base, zones in self.tile_layout():
                active = self.active_zone in zones
                painter.setPen(QPen(QColor(theme["accent" if active else "line"])))
                painter.setBrush(QColor(theme["soft"]))
                painter.drawRoundedRect(tile, 9, 9)
                painter.setPen(QColor(theme["text"]))
                if base.isNull():
                    painter.drawText(tile, Qt.AlignmentFlag.AlignCenter, "预览图不可用")
                else:
                    source = QRectF(base.rect())
                    painter.drawPixmap(art, base, source)
                    self.paint_lights(painter, art, source, zones)
                painter.drawText(caption, Qt.AlignmentFlag.AlignCenter, title)


class OverviewIcon(QWidget):
    def __init__(self, name, palette, *, large=False):
        super().__init__()
        self.name, self.palette_colors = name, palette
        size = 28 if large else 24
        self.setFixedSize(size, size)
        self.replacement = None

    def refresh_header(self):
        app = QApplication.instance()
        mode = app.dashboard["headers"].get(self.name, 0)
        entry = app.artwork.get(self.name)
        self.replacement = entry if mode % 3 == 1 else None
        if self.caption.parentWidget() is not None or mode >= 3:
            self.caption.setVisible(mode < 3)
        self.setAccessibleName(self.caption.text())
        self.setToolTip(self.caption.text())
        size = min(42, max(24, entry[0]["size"])) if self.replacement else 24
        self.setFixedSize(size, size)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            if self.replacement:
                data, image = self.replacement
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.setOpacity(max(.5, data["opacity"]/100))
                painter.drawPixmap(self.rect(), image)
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            offset = (self.width() - 20) / 2
            painter.translate(offset, offset)
            painter.scale(20 / 24, 20 / 24)
            draw_glyph(painter, self.name, self.palette_colors()["muted"])


class BatteryIcon(QWidget):
    """The latest Windows reading is authoritative. Only the painted fill eases."""
    def __init__(self, palette):
        super().__init__()
        self.setFixedSize(52, 28)
        self.palette_colors = palette
        self.battery = {}
        self.level = None
        self.fill = QVariantAnimation(self)
        self.fill.setDuration(DESKTOP["motion"]["segmentMs"])
        self.fill.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.fill.valueChanged.connect(self._level)
        self.pulse = QVariantAnimation(self)
        self.pulse.setDuration(DESKTOP["motion"]["chargeMs"])
        self.pulse.setStartValue(0.)
        self.pulse.setEndValue(1.)
        self.pulse.valueChanged.connect(lambda _: self.update())

    def _level(self, value):
        self.level = value
        self.update()

    def settle(self):
        self.fill.stop()
        self.pulse.stop()
        self._level(self.battery.get("percent"))

    def hideEvent(self, event):
        self.settle()
        super().hideEvent(event)

    def set_battery(self, status):
        state = {key: status.get(key) for key in
                 ("percent", "ac", "charging", "saver_on", "no_battery", "low", "critical")}
        if state["no_battery"]:
            state.update(percent=None, ac=False, charging=False, saver_on=False)
        previous = self.battery
        if previous == state:
            return
        self.battery = state
        target = state["percent"]
        if not motion_enabled() or not self.isVisible():
            self.settle()
            return
        if previous.get("percent") != target:
            self.fill.stop()
            if target is None or self.level is None:
                self.level = target
            else:
                self.fill.setStartValue(float(self.level))
                self.fill.setEndValue(float(target))
                self.fill.start()
        if not state["charging"]:
            self.pulse.stop()
        elif not previous.get("charging"):
            self.pulse.start()
        self.update()

    def paintEvent(self, event):
        colors, state = self.palette_colors(), self.battery
        surface = QColor(colors["card"])
        ink = QColor(colors["muted"])
        low = state.get("critical") or state.get("low")
        # Windows can keep AC online while the battery is idle near full.
        powered = state.get("ac") or state.get("charging")
        bar = QColor(colors["warning" if low else "gpu" if powered else "accent"])
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(bar if low else ink, 1.6))
            p.drawRoundedRect(QRectF(1, 3.5, 44, 21), 5, 5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ink)
            p.drawRoundedRect(QRectF(47.5, 10, 3, 8), 1.5, 1.5)
            if self.level is None and not powered:
                p.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                stroke(p, (17, 20, 29, 8) if state.get("no_battery") else (18, 14, 28, 14))
            elif self.level is not None:
                inner = QRectF(4, 6.5, 38, 15)
                p.save()
                p.setClipRect(QRectF(inner.x(), inner.y(), inner.width() * self.level / 100, inner.height()))
                p.setBrush(bar)
                p.drawRoundedRect(inner, 2.5, 2.5)
                p.restore()
            if powered:
                p.save()
                p.translate(23, 14)
                if self.pulse.state() == QVariantAnimation.State.Running and motion_enabled():
                    scale = 1 + .23 * math.sin(math.pi * self.pulse.currentValue())
                    p.scale(scale, scale)
                bolt = (1, -5.4, -3.1, .4, 2.8, .4, -.8, 5.6)
                for color, width in ((surface, 4.6), (bar, 1.65)):
                    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine,
                                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    stroke(p, bolt)
                p.restore()
            if state.get("saver_on"):
                p.translate(29, -1)
                leaf = QPainterPath(QPointF(10.8, 11.8))
                leaf.quadTo(9.5, 4, 19.5, 2.3)
                leaf.quadTo(18.3, 12, 10.8, 11.8)
                p.setPen(QPen(surface, 2.2))
                p.setBrush(QColor(colors["gpu"]))
                p.drawPath(leaf)


class ComboBox(QComboBox):
    def showPopup(self):
        super().showPopup()
        popup = self.view().window()
        if popup is not self.window() and popup.isVisible():
            area = self.screen().availableGeometry()
            rect = popup.geometry()
            rect.setSize(rect.size().boundedTo(area.size()))
            rect.moveLeft(max(area.left(), min(rect.left(), area.right() - rect.width() + 1)))
            rect.moveTop(max(area.top(), min(rect.top(), area.bottom() - rect.height() + 1)))
            popup.setGeometry(rect)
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


def data_font(original):
    font = QFont(original)
    font.setFamily(NUMERIC_FONT)
    return font


def trace_pen(palette, token):
    style = Qt.PenStyle.DashLine if token == "gpu" else Qt.PenStyle.SolidLine
    return QPen(QColor(palette[token]), 1.8, style, Qt.PenCapStyle.RoundCap)


class TraceSwatch(QWidget):
    def __init__(self, palette, token):
        super().__init__()
        self.palette_colors, self.token = palette, token
        self.setFixedSize(6 * GRID, 3 * GRID)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setPen(trace_pen(self.palette_colors(), self.token))
            painter.drawLine(0, self.height() // 2, self.width() - 1, self.height() // 2)


def temperature_ticks(low, high):
    if low is None or high is None:
        return (0, 25, 50, 75, 100)
    step = max(5, 5 * math.ceil((high - low + 4) / 20))
    start = math.floor((low - 2) / step) * step
    while start + 4 * step < high + 2:
        step += 5
        start = math.floor((low - 2) / step) * step
    return tuple(start + i * step for i in range(5))


class Plot(QWidget):
    def __init__(self, palette, unit, *, percent=False):
        super().__init__()
        self.palette_colors = palette
        self.unit = unit
        self.percent = percent
        self.rpm = False
        self.empty_text = "等待采样"
        self.series = []
        self.window = 5
        self.ticks = temperature_ticks(None, None)
        self.setMinimumHeight(170)

    def set_series(self, series, window, *, temperature_range=(None, None), fan_unit=None):
        self.series = series
        self.window = window
        self.rpm = fan_unit == "rpm"
        self.percent = fan_unit == "percent"
        self.empty_text = "等待采样"
        if self.rpm:
            peak = max((v for _, rows in series for _, v in rows if v is not None), default=None)
            if peak is None and any(rows for _, rows in series):
                self.empty_text = "这段时间未读取到风扇转速"
            step = max(1, math.ceil((peak or 0) / 2000)) * 500
            self.ticks = tuple(i * step for i in range(5))
        else:
            self.ticks = temperature_ticks(*temperature_range) if not self.percent else temperature_ticks(None, None)
        self.update()

    def bounds(self):
        metrics = QFontMetrics(data_font(self.font()))
        if self.rpm:
            captions = (f"{self.ticks[-1]:,}",)
        elif self.percent:
            captions = ("100%",)
        else:
            captions = (qdeck_windows.fmt_temp(value, self.unit(), with_unit=True)
                        for value in (self.ticks[0], self.ticks[-1]))
        left = max(12 * GRID, max(metrics.horizontalAdvance(text) for text in captions) + 3 * GRID)
        return QRectF(left, 3 * GRID, max(1, self.width() - left - 3 * GRID),
                      max(1, self.height() - 40))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, rect = self.palette_colors(), self.bounds()
        p.fillRect(self.rect(), QColor(c["card"]))
        p.setFont(data_font(self.font()))
        for i, value in enumerate(reversed(self.ticks)):
            y = rect.top() + rect.height() * i / 4
            p.setPen(QColor(c["line"]))
            p.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            p.setPen(QColor(c["muted"]))
            if self.rpm:
                caption = f"{value:,}"
            elif self.percent:
                caption = f"{value}%"
            else:
                caption = qdeck_windows.fmt_temp(value, self.unit(), with_unit=True)
            p.drawText(QRectF(0, y - 10, rect.left() - 7, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, caption)
        p.setPen(QColor(c["muted"]))
        timeline = QRectF(rect.left(), rect.bottom() + 6, rect.width(), 20)
        p.drawText(timeline, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"−{self.window} " + lang.tr("分钟"))
        p.drawText(timeline, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                   f"−{self.window / 2:g} " + lang.tr("分钟"))
        p.drawText(timeline, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, lang.tr("现在"))
        if not any(value is not None for _, rows in self.series for _, value in rows):
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, lang.tr(self.empty_text))
        p.setClipRect(rect.adjusted(-1, -2, 1, 2))
        low, high = self.ticks[0], self.ticks[-1]
        for token, rows in self.series:
            p.setPen(trace_pen(c, token))
            path = QPainterPath()
            previous = None
            for fraction, value in rows:
                if value is None:
                    previous = None
                    continue
                point = QPointF(rect.left() + rect.width() * fraction,
                                rect.bottom() - rect.height() * (value - low) / (high - low))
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
        self.hover = None
        self.setMouseTracking(True)
        self.points = []
        self.drag = None
        self.editable = False
        self.setMinimumHeight(214)
        self.markers = QVariantAnimation(self)
        self.markers.setDuration(DESKTOP["motion"]["segmentMs"])
        self.markers.setStartValue(0.)
        self.markers.setEndValue(1.)
        self.markers.valueChanged.connect(self._refresh_markers)

    def _refresh_markers(self, _progress):
        # Repaint only the markers. Never interpolate the actual control points.
        rect = self.bounds()
        for temperature, percent in self.points:
            center = self.point_at(temperature, percent, rect).toPoint()
            self.update(center.x() - 10, center.y() - 10, 21, 21)

    def hideEvent(self, event):
        self.markers.stop()
        self.hover = None
        super().hideEvent(event)

    def leaveEvent(self, event):
        self.hover = None
        self.update()
        super().leaveEvent(event)

    def hover_value(self, rect):
        if self.drag is not None:
            return self.points[self.drag]
        if self.hover is None or not rect.adjusted(-5, -5, 5, 5).contains(self.hover):
            return None
        closest = min(self.points, key=lambda pt: (self.point_at(*pt, rect)-self.hover).manhattanLength())
        if (self.point_at(*closest, rect)-self.hover).manhattanLength() <= 12:
            return closest
        temp = max(20, min(110, round(20+90*(self.hover.x()-rect.left())/rect.width(), 1)))
        return temp, qdeck_config.curve_speed(self.points, temp)

    def load(self, points, editable):
        previous = self.points
        self.points = [list(point) for point in points]
        if previous and previous != self.points and self.isVisible() and motion_enabled():
            self.markers.stop()
            self.markers.start()
        self.editable = editable
        self.drag = None
        self.setCursor(Qt.CursorShape.CrossCursor if editable else Qt.CursorShape.ArrowCursor)
        self.update()

    def point_at(self, temperature, percent, rect=None):
        if rect is None:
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
            point = self.point_at(20, value, r)
            p.setPen(QColor(c["line"]))
            p.drawLine(point, QPointF(r.right(), point.y()))
            p.setPen(QColor(c["muted"]))
            p.drawText(QRectF(0, point.y() - 10, r.left() - 7, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value}%")
        line = self.fontMetrics().height()
        for temp in (20, 40, 60, 80, 100):
            x = self.point_at(temp, 0, r).x()
            p.drawText(QRectF(x - 17, r.bottom() + 4, 34, line),
                       Qt.AlignmentFlag.AlignCenter, qdeck_windows.fmt_temp(temp, self.unit()))
        p.drawText(QRectF(r.left(), r.bottom() + 5 + line, r.width(), line),
                   Qt.AlignmentFlag.AlignCenter, f"{lang.tr('温度')} {qdeck_windows.TEMP_UNIT_LABEL[self.unit()]}")
        if not self.points:
            return
        path = QPainterPath()
        for i, temp in enumerate([20, *(t for t, _ in self.points), 110]):
            point = self.point_at(temp, qdeck_config.curve_speed(self.points, temp), r)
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
        radius = 4
        if self.markers.state() == QVariantAnimation.State.Running and motion_enabled():
            radius += 2.5 * math.sin(math.pi * self.markers.currentValue())
        shape = getattr(QApplication.instance(), "dashboard", {}).get("marker", 0)
        if shape == 2:
            radius *= .82
        for point in self.points:
            center = self.point_at(*point, r)
            if shape == 3:
                p.save()
                p.translate(center)
                p.drawEllipse(QPointF(0, 0), radius, radius)
                for _ in range(6):
                    p.drawLine(QPointF(0, 0), QPointF(0, -radius-2))
                    p.drawLine(QPointF(0, -radius+.6), QPointF(1.6, -radius-1))
                    p.rotate(60)
                p.restore()
            elif shape:
                p.save()
                p.translate(center)
                if shape == 2:
                    p.rotate(45)
                p.drawRoundedRect(QRectF(-radius, -radius, 2*radius, 2*radius), 1, 1)
                p.restore()
            else:
                p.drawEllipse(center, radius, radius)
        hovered = self.hover_value(r)
        if hovered is not None:
            temp, pct = hovered
            value = qdeck_windows.fmt_temp(temp, self.unit(), digits=1, with_unit=True)
            draw_readout(p, r, self.point_at(temp, pct, r),
                         (f"{self.token.upper()}  {value}", lang.tr("目标转速") + f"  {pct:.1f}%"), c, color)

    def mousePressEvent(self, event):
        if not self.editable or not self.bounds().contains(event.position()):
            return
        if self.markers.state() == QVariantAnimation.State.Running:
            self.markers.stop()
            self.update()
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
        self.hover = event.position()
        if self.drag is None:
            self.update()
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
            self.update()
