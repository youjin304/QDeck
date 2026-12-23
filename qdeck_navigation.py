"""Qt presentation of the shared desktop routes. This module has no device access."""
from math import cos, hypot, pi, sin

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QAbstractButton, QBoxLayout, QLabel, QLineEdit, QListWidget,
    QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QVBoxLayout, QWidget,
)

import qdeck_i18n as lang
from qdeck_desktop import DESKTOP, destinations
from qdeck_dialogs import PanelDialog
from qdeck_widgets import Navigation, label, motion_enabled


DOCK = DESKTOP["dock"]


class ToolbarAction(QPushButton):
    """Animate just the icon, including changes made through keyboard shortcuts."""
    def __init__(self, kind, action):
        super().__init__()
        self.kind = kind
        self.clicked.connect(action)
        self.progress = 1.0
        self.transition = QVariantAnimation(self)
        self.transition.setDuration(DESKTOP["motion"][kind + "Ms"])
        self.transition.setStartValue(0.)
        self.transition.setEndValue(1.)
        self.transition.valueChanged.connect(self.step)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def step(self, value):
        self.progress = value
        self.update()

    def display(self, caption, icon):
        changed = bool(self.text()) and caption != self.text()
        lang.put(self, caption)
        self.setIcon(icon)
        if changed:
            self.transition.stop()
            if motion_enabled() and self.isVisible():
                self.step(0.)
                self.transition.start()
            else:
                self.step(1.)

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        icon = self.icon()
        option.text = ""
        option.icon = QIcon()
        with QPainter(self) as p:
            self.style().drawControl(QStyle.ControlElement.CE_PushButton, option, p, self)
            x = (self.width() - self.fontMetrics().horizontalAdvance(self.text()) - 22) / 2
            p.setPen(self.palette().buttonText().color())
            p.drawText(self.rect().adjusted(round(x + 22), 0, 0, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.translate(x + 9, self.height() / 2)
            t = self.progress if motion_enabled() else 1.
            if self.kind == "theme":
                p.rotate(-75 * (1 - t)**2)
                scale = 1 - .38 * (1 - t)**2 + .1 * sin(pi * t)
            else:
                scale = 1 + (.24 if self.window().isFullScreen() else -.24) * sin(pi * t)
            if self.isDown() and motion_enabled():
                scale *= .86
            p.scale(scale, scale)
            pixmap = icon.pixmap(48, 48)
            p.drawPixmap(QRectF(-9, -9, 18, 18), pixmap, QRectF(pixmap.rect()))


class StatusLabel(QLabel):
    """Long diagnostics may elide, never push the dock out of view."""

    def __init__(self):
        super().__init__()
        self.setProperty("role", "muted")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def setText(self, text):
        if text != self.text():
            super().setText(text)
            self.setToolTip(text)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setPen(self.palette().windowText().color())
            painter.drawText(self.rect(), self.alignment(), self.fontMetrics().elidedText(
                self.text(), Qt.TextElideMode.ElideRight, self.width()))


class Tile(QAbstractButton):
    def __init__(self, dock, entry):
        super().__init__(dock)
        self.dock = dock
        self.setProperty("dockTile", True)
        self.setProperty("glyph", entry["icon"])
        lang.put(self, entry["label"])
        self.setAccessibleName(self.text())
        self.setCheckable(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(52)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.zoom = self.shift = 0
        self.badge = ""

    def sizeHint(self):
        if self.dock.rail: return QSize(110,42)
        return QSize(DOCK["cell"], DOCK["peak"] + self.fontMetrics().height() + 11)

    def mouseMoveEvent(self, event):
        self.dock.track(self.mapTo(self.dock, event.position()))
        super().mouseMoveEvent(event)

    def enterEvent(self, event):
        self.dock.track(self.mapTo(self.dock, event.position()))
        super().enterEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        if self.dock.rail:
            key = {Qt.Key.Key_Up: Qt.Key.Key_Left, Qt.Key.Key_Down: Qt.Key.Key_Right}.get(key, key)
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
            tiles = self.dock.tiles
            index = tiles.index(self) + (1 if key == Qt.Key.Key_Right else -1)
            if key in (Qt.Key.Key_Home, Qt.Key.Key_End):
                index = 0 if key == Qt.Key.Key_Home else -1
            tile = tiles[index % len(tiles)]
            tile.setFocus(Qt.FocusReason.TabFocusReason)
            tile.click()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() != Qt.FocusReason.MouseFocusReason
        super().focusInEvent(event)

    def paintEvent(self, event):
        colors = self.dock.palette_colors()
        keyboard_focus = self.hasFocus() and getattr(self, "keyboard_focus", True)
        active = self.isChecked()
        variant = getattr(QApplication.instance(), "dashboard", {}).get("highlight", 0)
        radius = 16 if variant == 3 else 14
        if self.dock.rail:
            with QPainter(self) as p:
                p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
                p.setPen(Qt.PenStyle.NoPen)
                if self.underMouse() and not active:
                    p.setBrush(QColor(colors["soft"]))
                    p.drawRoundedRect(self.rect(),8,8)
                if active and not variant:
                    p.setBrush(QColor(colors["accent"]))
                    p.drawRoundedRect(1,10,4,22,2,2)
                p.save()
                if active and self.dock.effect and motion_enabled():
                    wave=(1-cos(self.dock.phase*pi/32))/2
                    if self.dock.effect==1:p.setOpacity(1-.38*wave)
                    else:p.translate(0,-2*wave)
                size = 19 + (DOCK["peak"] - 19) * self.zoom
                if self.isDown() and motion_enabled():
                    size -= 2
                mid = 24 + 3 * self.zoom if self.width() > 76 else self.width() / 2
                icon = self.icon().pixmap(64, 64)
                rect = QRectF(mid - size / 2, (self.height() - size) / 2 + self.shift, size, size)
                p.drawPixmap(rect, icon, QRectF(icon.rect()))
                p.restore()
                p.setPen(QColor(colors["accent" if active else "text"]))
                if self.width()>76:
                    p.drawText(self.rect().adjusted(46 + round(5 * self.zoom),0,0,0),Qt.AlignmentFlag.AlignVCenter,self.text())
                if self.badge:
                    p.setPen(QColor(colors["warning"]))
                    p.drawText(self.rect().adjusted(0,0,-5,0),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,self.badge)
                if keyboard_focus:
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),radius,radius)
            return
        ink = colors["accent" if active else "muted"]
        size = DOCK["icon"] + (DOCK["peak"] - DOCK["icon"]) * self.zoom
        if self.isDown() and motion_enabled():
            size -= 2
        mid = self.width() / 2
        left = mid + self.shift - size / 2
        bottom = DOCK["peak"] + 3
        with QPainter(self) as p:
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            if active and self.dock.effect and motion_enabled():
                wave = (1 - cos(self.dock.phase * pi / 32)) / 2
                if self.dock.effect == 1:
                    p.setOpacity(1 - .38 * wave)
                else:
                    p.translate(0, -2.5 * wave)
            icon = self.icon().pixmap(64, 64)
            p.drawPixmap(QRectF(left, bottom - size, size, size), icon, QRectF(icon.rect()))
            p.resetTransform()
            p.setOpacity(1)
            p.setPen(QColor(ink))
            p.drawText(self.rect().adjusted(0, bottom + 1, 0, -3), Qt.AlignmentFlag.AlignCenter, self.text())
            if keyboard_focus and self.window().isActiveWindow():
                p.setPen(QPen(QColor(colors["accent"]), 1.5))
                p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)
            if self.badge:
                font = self.font()
                font.setPixelSize(10)
                p.setFont(font)
                w = 9 if self.badge == "•" else p.fontMetrics().horizontalAdvance(self.badge) + 8
                rect = QRectF(min(mid + 9, self.width() - w - 1), 3, w, 9 if w == 9 else 16)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(colors["warning"]))
                p.drawRoundedRect(rect, 8, 8)
                if w != 9:
                    p.setPen(QColor(colors["card"]))
                    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.badge)


class Dock(Navigation):
    def __init__(self, palette_colors, rail=False):
        super().__init__(vertical=rail)
        self.rail = rail
        if rail:
            self.indicator.setProperty("railSelection",False)
            self.indicator.setProperty("navSelection",True)
        self.palette_colors = palette_colors
        self.setMouseTracking(True)
        self.effect = 0
        self.phase = 0
        self.pulse = None
        self.tiles = []
        self.buttons.setSpacing(2)
        self.buttons.setContentsMargins(0, 0, 0, 0)
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(0.65)
        self.animation.setEasingCurve(curve)
        self.zoom_enabled = True
        self.pointer = None
        self.strength = 0.0
        self.approach = QVariantAnimation(self)
        self.approach.setDuration(DOCK["durationMs"])
        self.approach.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.approach.valueChanged.connect(self.apply_zoom)

    def set_rail(self, enabled):
        self.reset_zoom()
        self.rail = enabled
        direction = QBoxLayout.Direction
        self.buttons.setDirection(direction.TopToBottom if enabled else direction.LeftToRight)
        for tile in self.tiles:
            tile.updateGeometry()
            tile.update()
        self.buttons.invalidate()
        self.updateGeometry()

    def add_tile(self, entry):
        tile = Tile(self, entry)
        self.tiles.append(tile)
        self.buttons.addWidget(tile, 1)
        return tile

    def badge(self, tile, value, description):
        if (tile.badge, tile.toolTip()) != (value, description):
            tile.badge = value
            tile.setToolTip(description)
            tile.setAccessibleDescription(description)
            tile.update()

    def track(self, pos):
        if not self.zoom_enabled or not motion_enabled():
            return
        self.pointer = pos
        self.apply_zoom(self.strength)
        self.animate_to(1.0)

    def animate_to(self, end):
        if self.approach.endValue() == end:
            return
        self.approach.stop()
        self.approach.setStartValue(self.strength)
        self.approach.setEndValue(end)
        self.approach.start()

    def mouseMoveEvent(self, event):
        self.track(event.position())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self.pointer is not None:
            self.animate_to(0.0)
        super().leaveEvent(event)

    def reset_zoom(self):
        self.approach.stop()
        self.approach.setEndValue(0.0)
        self.pointer = None
        self.apply_zoom(0.0)

    def set_effect(self, effect):
        self.effect = effect
        self.phase = 0
        if self.pulse:
            self.pulse.stop()
        if effect and motion_enabled() and self.isVisible():
            if self.pulse is None:
                self.pulse = QTimer(self, interval=50)
                self.pulse.timeout.connect(self.advance_effect)
            self.pulse.start()
        if self.selected:
            self.selected.update()

    def advance_effect(self):
        if self.window().isMinimized() or not motion_enabled():
            return
        self.phase = (self.phase + 1) % 64
        if self.selected:
            self.selected.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.set_effect(self.effect)

    def hideEvent(self, event):
        if self.pulse:
            self.pulse.stop()
        self.reset_zoom()
        super().hideEvent(event)

    def apply_zoom(self, strength):
        self.strength = strength
        for tile in self.tiles:
            zoom = shift = 0
            if self.pointer is not None and strength:
                delta = QPointF(tile.geometry().center()) - self.pointer
                distance = abs(delta.y()) if self.rail else hypot(delta.x(), delta.y())
                extent = tile.height() if self.rail else tile.width()
                t = min(1.0, distance / (max(1, extent) * DOCK["radius"]))
                zoom = strength * (1 + cos(pi * t)) / 2
                axis = delta.y() if self.rail else delta.x()
                shift = DOCK["push"] * zoom * max(-1, min(1, axis / 28))
            if (tile.zoom, tile.shift) != (zoom, shift):
                tile.zoom, tile.shift = zoom, shift
                tile.update()


class SectionHeader(QPushButton):
    angle = 0

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(self.parent().colors()["muted"]), 1.65, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap))
            p.translate(self.width() - 12, self.height() / 2)
            p.rotate(self.angle)
            p.drawPolyline([QPointF(-2, -4), QPointF(2, 0), QPointF(-2, 4)])


class Section(QWidget):
    """One clipped, animated list. Keep the actual button geometry stable."""
    def __init__(self, title, palette_colors):
        super().__init__()
        self.setProperty("motionNavigation", True)
        self.colors = palette_colors
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.header = SectionHeader(title)
        self.header.setProperty("groupHeader", True)
        self.header.setCheckable(True)
        box.addWidget(self.header)
        self.clip = QWidget()
        self.clip.setProperty("motionNavigation", True)
        self.clip.setFixedHeight(0)
        box.addWidget(self.clip)
        self.items = Navigation(vertical=True, subtle=True)
        self.items.setParent(self.clip)
        self.items.setEnabled(False)
        self.expanded = False
        self.last = None
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(DESKTOP["motion"]["sectionMs"])
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.valueChanged.connect(self.apply_height)
        self.slide.finished.connect(self.sync)
        self.apply_height(0)

    def apply_height(self, value):
        self.clip.setFixedHeight(value)
        fraction = min(1, value / max(1, self.items.height()))
        self.header.angle = fraction * 90
        self.header.update()

    def sync(self):
        self.items.resize(self.clip.width(), self.items.sizeHint().height())
        if self.slide.state() != QVariantAnimation.State.Running:
            self.apply_height(self.items.height() if self.expanded else 0)

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and hasattr(self, "slide"):
            self.sync()
        return result

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync()

    def expand(self, enabled):
        self.header.setChecked(enabled)
        if self.expanded == enabled:
            return
        self.expanded = enabled
        self.slide.stop()
        self.items.setEnabled(enabled)
        self.items.resize(self.clip.width(), self.items.sizeHint().height())
        target = self.items.height() if enabled else 0
        if not motion_enabled() or not self.isVisible():
            self.apply_height(target)
            return
        self.slide.setStartValue(self.clip.height())
        self.slide.setEndValue(target)
        self.slide.start()


class Query(QLineEdit):
    accept_row = Signal()
    move_row = Signal(int)
    composing = False
    committing = False

    def inputMethodEvent(self, event):
        self.composing = bool(event.preeditString())
        if event.commitString():
            # Some input methods pass on the same Return that selected a candidate.
            self.committing = True
            QTimer.singleShot(0, self, self.finish_commit)
        super().inputMethodEvent(event)

    def finish_commit(self):
        self.committing = False

    def keyPressEvent(self, event):
        key = event.key()
        if self.composing:
            event.accept()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not self.committing and not event.isAutoRepeat():
                self.accept_row.emit()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.move_row.emit(1 if key == Qt.Key.Key_Down else -1)
        else:
            super().keyPressEvent(event)


class CommandPanel(PanelDialog):
    def __init__(self, owner):
        super().__init__(owner, "快速跳转")
        self.setFixedSize(min(500, owner.width() - 32), min(432, owner.height() - 32))
        self.query = Query()
        self.query.setPlaceholderText("搜索功能、拼音首字母或英文")
        self.query.setAccessibleName("搜索功能")
        self.body.addWidget(self.query)
        self.results = QListWidget()
        self.results.setAccessibleName("匹配的功能")
        self.body.addWidget(self.results, 1)
        self.hint = label("", "muted")
        self.body.addWidget(self.hint)
        self.route = None
        self.query.textChanged.connect(self.filter)
        self.query.move_row.connect(self.move_row)
        self.query.accept_row.connect(self.choose)
        self.results.itemClicked.connect(self.choose)
        self.results.itemActivated.connect(self.choose)
        self.filter("")
        self.query.setFocus()

    def filter(self, text):
        self.results.clear()
        self.matches = list(destinations(text))
        if text.strip() and lang.current != "zh-CN":
            for route in destinations(""):
                entry = route[1]
                words = lang.tr(entry["label"]) + " " + lang.tr(entry.get("group", ""))
                if route not in self.matches and all(t in words.casefold() for t in text.casefold().split()):
                    self.matches.append(route)
        for section, item in self.matches:
            prefix = item.get("group", "概览" if section == "dialogs" else "")
            title = lang.tr(item["label"])
            self.results.addItem(f"{lang.tr(prefix)}   /   {title}" if prefix else title)
        self.results.setCurrentRow(0)
        lang.put(self.hint, "↑ ↓ 选择     Enter 打开     Esc 返回" if self.matches else "没有匹配的功能")

    def move_row(self, delta):
        if self.matches:
            self.results.setCurrentRow((self.results.currentRow() + delta) % len(self.matches))

    def choose(self):
        row = self.results.currentRow()
        if row >= 0 and not self.closing and not self.query.composing:
            section, item = self.matches[row]
            self.route = section, item["id"]
            self.accept()
