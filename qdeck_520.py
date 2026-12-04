"""QDeck desktop frontend."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

from PySide6.QtCore import (
    QEasingCurve, QEvent, QFileSystemWatcher, QIODevice, QParallelAnimationGroup, QPoint, QPointF, QProcess,
    QPropertyAnimation, QSaveFile,
    QRect, QRegularExpression, QSignalBlocker, Qt, QTimer, QUrl, Signal,
)
from PySide6.QtGui import (
    QColor, QDesktopServices, QFontDatabase, QIcon, QKeySequence, QPainter, QPalette,
    QPen, QPixmap, QPixmapCache, QRegularExpressionValidator, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QButtonGroup, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QProgressBar,
    QScrollArea, QSlider, QSpinBox, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

import qdeck_config
import qdeck_cpu_pl1_test
import qdeck_data
import qdeck_diagnostics
import qdeck_ec
import qdeck_ec_trace
import qdeck_hardware
import qdeck_power
import qdeck_windows
from qdeck_camera import built_in_camera, set_camera_enabled
from qdeck_dialogs import MessageDialog, PanelDialog, dialog_color, dialog_file, dialog_text
from qdeck_power import EnergySaverNotifications
from qdeck_widgets import (
    AnimatedMenu, ComboBox, CurvePlot, LightingPreview, Navigation, OverviewIcon, PeripheralControl,
    Plot, Switch, button, card, colors, crossfade, fade_window, glyph_icon, label, motion_enabled,
    row, setting_row, stylesheet,
)


APP_VERSION = "5.35.4"
TEXT_SIZES = (80, 90, 100, 110, 125, 140)
FAN_CONTROL_UNAVAILABLE = "风扇由固件调速。当前机型的写入通道尚未验证，无法启用跟随曲线。"
THEMES = (("light", "浅色"), ("dark", "深色"), ("system", "跟随系统"), ("custom", "自定义"))
OVERVIEW, FANS, PERIPHERALS, HISTORY, SETTINGS, HELP = range(6)
ICONS = ("layout-dashboard", "fan", "keyboard", "chart-no-axes-combined", "settings", "circle-question-mark")


def themed_icon(key, color):
    if key == "keyboard":
        return glyph_icon(key, color)
    path = Path(qdeck_data.resource_dir(), "data", "icons", "lucide", key + ".png")
    icon = QPixmap(str(path))
    if not icon.isNull():
        with QPainter(icon) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(icon.rect(), QColor(color))
    return QIcon(icon)


class FontChoices(ComboBox):
    def __init__(self, current):
        super().__init__()
        self.populated = False
        self.addItem("系统默认", "")
        if current:
            self.addItem(current, current)
            self.setCurrentIndex(1)

    def showPopup(self):
        if not self.populated:
            self.populated = True
            for family in QFontDatabase.families():
                if not family.startswith("@") and self.findData(family) < 0:
                    self.addItem(family, family)
        super().showPopup()


def segmented(layout, values, current, changed):
    navigation = Navigation(subtle=True)
    layout.addWidget(navigation)
    group = QButtonGroup(navigation)
    for key, caption in values:
        widget = button(caption, lambda checked=False, key=key: changed(key))
        widget.setProperty("segment", True)
        widget.setCheckable(True)
        group.addButton(widget)
        navigation.buttons.addWidget(widget, 1)
        widget.toggled.connect(lambda checked, tab=widget: navigation.select(tab) if checked else None)
        widget.setChecked(key == current)
    return group


def scroll_page():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(4, 2, 9, 8)
    layout.setSpacing(12)
    scroll.setWidget(body)
    return scroll, layout


def system_theme():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "dark"


class HotkeyRecorder(PanelDialog):
    def __init__(self, parent, caption):
        super().__init__(parent, f"录制快捷键 · {caption}")
        body = self.body
        body.addWidget(label("按下带 Ctrl、Alt、Shift 或 Win 的组合键。"))
        self.preview = label("等待按键", "section")
        body.addWidget(self.preview)
        buttons = self.actions(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm.setEnabled(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.value = ""

    def keyPressEvent(self, event):
        if event.isAutoRepeat():
            return
        modifiers = event.modifiers()
        mods = sum(flag for modifier, flag in (
            (Qt.KeyboardModifier.ControlModifier, qdeck_windows.MOD_CONTROL),
            (Qt.KeyboardModifier.AltModifier, qdeck_windows.MOD_ALT),
            (Qt.KeyboardModifier.ShiftModifier, qdeck_windows.MOD_SHIFT),
            (Qt.KeyboardModifier.MetaModifier, qdeck_windows.MOD_WIN),
        ) if modifiers & modifier)
        if not mods:
            super().keyPressEvent(event)
            return
        vk = event.nativeVirtualKey()
        if not vk:
            key = QKeySequence(event.key()).toString(QKeySequence.SequenceFormat.PortableText)
            implied, vk = qdeck_windows.parse_hotkey(f"Ctrl+{key}")
            mods |= implied & qdeck_windows.MOD_SHIFT
        value = qdeck_windows.format_hotkey(mods, vk)
        if value:
            self.value = value
            self.preview.setText(value)
            self.confirm.setEnabled(True)


class Window(QWidget):
    activation = Signal()
    hotkey = Signal(str)
    energy_saver_changed = Signal(bool)

    def __init__(self, cfg, options):
        super().__init__()
        self.cfg, self.options = cfg, options
        self.update_installer = None
        self.ec = self.worker = None
        self.monitor_starting = True
        self.light_panel = None
        self.history = qdeck_ec.History(interval_s=cfg.get("control", "poll_ms") / 1000)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qdeck-io")
        self.jobs = []
        self.last_sample = None
        self.last_chart = None
        self.last_details = 0
        self.quitting = False
        self.exit_allowed = False
        self.exit_requested = False
        self.data_destination = None
        self.fuse_warned = False
        self.probe_warned = False
        self.acpi_record_id = None
        self.acpi_last_timeout_at = None
        self.acpi_timeouts = 0
        self.acpi_access = None
        self.ec_dialog = None
        self.device_dialog = None
        self.energy_saver = None
        self.performance_pending = False
        self.next_perf = 0
        self.previous_perf = None
        self.power_source = None
        self.cpu_pl1_test = None
        self.previous_scheme = ""
        self.tray = None
        self.tray_hint_shown = False
        self.notification = None
        self.touchpad_target = None
        self.camera_pending = False
        self.model = qdeck_hardware.system_model_name() or "机型未知"
        self.device_profile = qdeck_hardware.device_profile()
        self.keyboard = qdeck_windows.KeyBlocker()
        self.hotkeys = qdeck_windows.GlobalHotkeys(self.hotkey.emit, qdeck_windows.QT_HOTKEY_ACTIONS)
        self.compact_geometry = None
        self.restoring_compact = False
        self.activation.connect(self.reveal)
        self.hotkey.connect(self.on_hotkey, Qt.ConnectionType.QueuedConnection)
        title = f"QDeck {APP_VERSION}"
        self.setWindowTitle(f"{title} · PL1 测试版" if qdeck_cpu_pl1_test.enabled() else title)
        self.setWindowIcon(self.app_icon())
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, False)
        self.set_compact_size()
        self.set_theme(self.cfg.get("ui", "color_mode", default="system"), persist=False)
        self.build()
        self.energy_saver_changed.connect(self.set_energy_saver, Qt.ConnectionType.QueuedConnection)
        self.energy_notifications = EnergySaverNotifications(self.energy_saver_changed.emit)
        if not options.sim and not options.benchmark:
            self.build_tray()
            self.register_hotkeys()
            self.watch_pinned_icons()
            if cfg.get("keys", "block_on_start"):
                self.keyboard.set_options(cfg.data["keys"])
            self.ec_events = QProcess(self)
            self.ec_events.finished.connect(self.ec_events_finished)
            self.ec_events.errorOccurred.connect(self.ec_process_error)
            self.ec_check = QTimer(self, interval=60_000)
            self.ec_check.timeout.connect(self.poll_ec_events)
            self.ec_check.start()
            QTimer.singleShot(0, self, self.poll_ec_events)
        elif options.benchmark:
            self.build_tray()
        self.clock = QTimer(self, interval=300)
        self.clock.timeout.connect(self.tick)
        self.clock.start()
        self.run_io(self.start_monitor, self.monitor_ready)

    def set_compact_size(self, area=None):
        if area is None:
            area = self.screen().availableGeometry()
        self.setFixedSize(min(1090, area.width() - 16), min(680, area.height() - 48))

    def toggle_fullscreen(self):
        if self.restoring_compact:
            return
        if self.isFullScreen():
            self.restoring_compact = True
            self.showNormal()
            QTimer.singleShot(0, self, self.restore_compact_geometry)
        else:
            self.compact_geometry = QRect(self.geometry())
            self.setMinimumSize(0, 0)
            self.setMaximumSize(16777215, 16777215)
            self.showFullScreen()
        self.update_window_button()

    def restore_compact_geometry(self):
        self.restoring_compact = False
        geometry = self.compact_geometry or self.geometry()
        screen = QApplication.screenAt(geometry.center()) or self.screen()
        area = screen.availableGeometry()
        self.set_compact_size(area)
        handle = self.windowHandle()
        margins = handle.frameMargins()
        x = max(area.left() + margins.left(),
                min(geometry.x(), area.x() + area.width() - self.width() - margins.right()))
        y = max(area.top() + margins.top(),
                min(geometry.y(), area.y() + area.height() - self.height() - margins.bottom()))
        self.setGeometry(x, y, self.width(), self.height())

    def leave_fullscreen(self):
        if self.isFullScreen():
            self.toggle_fullscreen()

    def icon_path(self):
        legacy = "" if self.cfg.get("ui", "qt_default_icon") else os.path.join(qdeck_data.icons_dir(), "icon.ico")
        for path in (qdeck_data.custom_icon_path(), legacy,
                     qdeck_data.find_asset("qdeck-shell.ico", "fancontrol.ico")):
            if path and os.path.isfile(path):
                return path
        return ""

    def app_icon(self):
        return QIcon(self.icon_path())

    def watch_pinned_icons(self):
        self.pin_refresh = QTimer(self, interval=450, singleShot=True)
        self.pin_refresh.timeout.connect(self.sync_icon_shortcuts)
        self.pin_watcher = QFileSystemWatcher(self)
        self.pin_watcher.directoryChanged.connect(lambda _path: self.pin_refresh.start())
        self.pin_watcher.addPaths([p for p in qdeck_windows.pinned_shortcut_dirs() if os.path.isdir(p)])
        self.pin_refresh.start()

    def sync_icon_shortcuts(self):
        if self.quitting or not getattr(sys, "frozen", False):
            return
        icon = self.icon_path()
        if icon:
            self.run_io(lambda: qdeck_windows.sync_pinned_shortcuts(icon, sys.executable), lambda _paths: None)

    def start_monitor(self):
        qdeck_data.Log.write(f"[ec] QDeck {APP_VERSION} 启动 · {self.model} · {qdeck_ec.ec_timing_text(self.cfg)}")
        try:
            ec = qdeck_ec.ECController(self.cfg, simulated=self.options.sim)
            worker = qdeck_ec.ControlWorker(self.cfg, ec, self.history, self.options.sim)
            worker.start()
            return ec, worker
        except Exception:
            qdeck_data.Log.exception("启动硬件监控")
            return None

    def monitor_ready(self, result):
        self.monitor_starting = False
        if result is None:
            self.status.setText("监控启动失败，见运行日志")
        else:
            self.ec, self.worker = result
            if self.device_dialog is not None:
                self.device_dialog.set_firmware_identity(self.ec.native)
            self.update_status()
        if self.exit_requested:
            self.shutdown()
        elif result is not None and not (self.options.sim or self.options.benchmark):
            QTimer.singleShot(15_000, self, self.auto_trim_memory)

    def run_io(self, action, done):
        self.jobs.append((self.executor.submit(action), done))

    def build(self):
        QApplication.instance().setProperty("qdeckMotion", self.cfg.get("ui", "animations", default=True))
        root = QVBoxLayout(self)
        root.setContentsMargins(19, 14, 19, 12)
        root.setSpacing(11)
        toolbar = QFrame()
        toolbar.setProperty("card", True)
        toolbar.setProperty("surface", "toolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 7, 8, 7)
        bar.setSpacing(6)
        bar.addWidget(label("QDeck", "section"))
        bar.addSpacing(12)
        self.nav = QButtonGroup(self)
        self.navigation = Navigation()
        for index, (caption, icon) in enumerate(zip(
                ("概览", "风扇", "外设", "历史", "设置", "说明"), ICONS)):
            tab = button(caption, lambda checked=False, index=index: self.goto(index), icon=icon)
            tab.setProperty("nav", True)
            tab.setCheckable(True)
            tab.toggled.connect(lambda checked, w=tab: self.update_nav_icon(w))
            self.nav.addButton(tab, index)
            self.navigation.buttons.addWidget(tab)
        bar.addWidget(self.navigation)
        bar.addStretch()
        self.theme_button = button("", self.toggle_theme)
        bar.addWidget(self.theme_button)
        self.window_button = button("全屏", self.toggle_fullscreen)
        self.window_button.setToolTip("F11 切换全屏 · Esc 返回小窗")
        bar.addWidget(self.window_button)
        QShortcut(QKeySequence("F11"), self, self.toggle_fullscreen).setAutoRepeat(False)
        QShortcut(QKeySequence("Escape"), self, self.leave_fullscreen).setAutoRepeat(False)
        root.addWidget(toolbar)
        self.stack = QStackedWidget()
        self.builders = (self.overview_page, self.fan_page, self.peripherals_page, self.history_page,
                         self.settings_page, self.help_page)
        self.pages = {}
        root.addWidget(self.stack, 1)
        status_row = QHBoxLayout()
        self.status = label("正在启动监控…", "muted")
        self.timestamp = label("", "muted")
        self.feedback = label("", "muted")
        self.ec_notice = button("", self.show_ec_diagnostics)
        self.ec_notice.setProperty("ecNotice", True)
        self.ec_notice.hide()
        status_row.addWidget(self.status)
        status_row.addWidget(self.ec_notice)
        status_row.addWidget(self.feedback)
        status_row.addStretch()
        status_row.addWidget(self.timestamp)
        root.addLayout(status_row)
        self.update_theme_button()
        self.update_window_button()
        self.goto(OVERVIEW)
        for tab in self.nav.buttons():
            self.update_nav_icon(tab)

    def goto(self, index):
        if self.pages.get(index) is self.stack.currentWidget() and index in self.pages:
            return
        if index not in self.pages:
            self.pages[index] = self.builders[index]()
            self.stack.addWidget(self.pages[index])
        page = self.pages[index]
        with crossfade(self.stack):
            self.stack.setCurrentWidget(page)
            tab = self.nav.button(index)
            tab.setChecked(True)
            self.navigation.select(tab)
            self.active_page = index
            self.last_chart = None
            self.refresh_view()

    def palette_colors(self):
        return self.theme_colors

    def unit(self):
        return self.cfg.get("ui", "temp_unit", default="C")

    def temp(self, value):
        return "—" if value is None else qdeck_windows.fmt_temp(value, self.unit(), with_unit=True)

    def set_theme(self, mode, *, persist=True):
        chosen = mode if mode in dict(THEMES) else "system"
        effective = system_theme() if chosen in ("system", "custom") else chosen
        palette = colors(effective)
        if chosen == "custom":
            custom = self.cfg.get("ui", "colors", default={}) or {}
            for name, key in (("bg", "bg"), ("card", "card"), ("text", "text"),
                              ("muted", "muted"), ("line", "line"), ("accent", "accent"),
                              ("on_accent", "on_accent"), ("cpu", "cpu_color"),
                              ("gpu", "gpu_color"), ("soft", "card2")):
                value = QColor(str(custom.get(key, "")))
                if value.isValid():
                    palette[name] = value.name()
        self.theme_choice, self.effective_theme, self.theme_colors = chosen, effective, palette
        app = QApplication.instance()
        q = QPalette()
        for role, key in ((QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.WindowText, "text"),
                          (QPalette.ColorRole.Base, "card"), (QPalette.ColorRole.Text, "text"),
                          (QPalette.ColorRole.Button, "card"), (QPalette.ColorRole.ButtonText, "text"),
                          (QPalette.ColorRole.Mid, "muted"),
                          (QPalette.ColorRole.Highlight, "accent"),
                          (QPalette.ColorRole.HighlightedText, "on_accent")):
            q.setColor(role, QColor(palette[key]))
        app.setPalette(q)
        QPixmapCache.clear()
        self.refresh_style()
        if persist:
            self.cfg.set(chosen, "ui", "color_mode")
            self.update_theme_button()
            self.update_window_button()
            for tab in self.nav.buttons():
                self.update_nav_icon(tab)
            for plot in self.findChildren(Plot):
                plot.update()
            for icon in self.findChildren(OverviewIcon):
                icon.update()
            self.details_button.setIcon(glyph_icon("model", self.theme_colors["accent"]))
            self.ec_button.setIcon(glyph_icon("ec", self.theme_colors["accent"]))
            if hasattr(self, "editor_button"):
                self.update_editor_arrow()

    def refresh_style(self):
        family = self.cfg.get("ui", "font_family", default="")
        scale = self.cfg.get("ui", "font_scale", default=1)
        QApplication.instance().setStyleSheet(stylesheet(self.theme_colors, family, scale))

    def update_theme_button(self):
        self.theme_button.setText("浅色" if self.effective_theme == "dark" else "深色")
        icon = "sun" if self.effective_theme == "dark" else "moon"
        self.theme_button.setIcon(themed_icon(icon, self.theme_colors["accent"]))

    def update_window_button(self):
        fullscreen = self.isFullScreen()
        self.window_button.setText("小窗" if fullscreen else "全屏")
        self.window_button.setIcon(glyph_icon("compact" if fullscreen else "fullscreen",
                                              self.theme_colors["accent"]))

    def update_nav_icon(self, tab):
        rgb = self.theme_colors["on_accent" if tab.isChecked() else "muted"]
        tab.setIcon(themed_icon(tab.property("glyph"), rgb))

    def toggle_theme(self):
        self.set_theme("light" if self.effective_theme == "dark" else "dark")
        if hasattr(self, "theme_group"):
            self.theme_group.buttons()[0 if self.theme_choice == "light" else 1].setChecked(True)

    def overview_page(self):
        page, main = scroll_page()
        title = QHBoxLayout()
        title.addWidget(label("温控概览", "title"))
        title.addStretch()
        self.details_button = button("设备详情", self.show_device_details)
        self.details_button.setIcon(glyph_icon("model", self.theme_colors["accent"]))
        title.addWidget(self.details_button)
        self.ec_button = button("EC 诊断", self.show_ec_diagnostics)
        self.ec_button.setIcon(glyph_icon("ec", self.theme_colors["accent"]))
        title.addWidget(self.ec_button)
        main.addLayout(title)

        summary, summary_box = card()
        summary.setProperty("surface", "summary")
        cells = QHBoxLayout()
        self.device_values = {}
        for key, caption in (("disk", "系统盘"), ("battery", "电池"), ("model", "机型")):
            cell = QHBoxLayout()
            cell.setSpacing(9)
            icon = OverviewIcon(key, self.palette_colors, large=True)
            cell.addWidget(icon)
            col = QVBoxLayout()
            col.setSpacing(3)
            col.addWidget(label(caption, "muted"))
            value = label(self.model if key == "model" else "—", "section")
            value.setWordWrap(True)
            col.addWidget(value)
            cell.addLayout(col, 1)
            cells.addLayout(cell, 1)
            self.device_values[key] = value
            if key == "battery":
                self.battery_icon = icon
        summary_box.addLayout(cells)
        main.addWidget(summary)

        readings = QHBoxLayout()
        self.chip_values = {}
        for chip in ("CPU", "GPU"):
            item, box = self.overview_card(chip, chip.lower())
            value, detail = label("—", "metric"), label("", "muted")
            secondary = label("", "muted")
            value.setProperty("chip", chip)
            box.addWidget(value)
            box.addWidget(detail)
            box.addWidget(secondary)
            self.chip_values[chip] = value, detail, secondary
            readings.addWidget(item, 1)
        item, box = self.overview_card("内存与显存", "memory")
        self.memory_usage = self.usage_meter(box, "系统内存")
        self.video_usage = self.usage_meter(box, "专用显存", vram=True)
        self.system_fan = label("", "muted")
        self.system_fan.hide()
        box.addWidget(self.system_fan)
        readings.addWidget(item, 1)
        main.addLayout(readings)
        performance, box = self.overview_card("性能模式", "performance")
        modes = QHBoxLayout()
        box.addLayout(modes)
        self.performance_buttons = {}
        for key, name, *_ in qdeck_windows.PERF_MODES:
            choice = button(name, lambda checked=False, key=key: self.apply_performance(key))
            choice.setCheckable(True)
            modes.addWidget(choice, 1)
            self.performance_buttons[key] = choice
        self.performance_text = label("", "muted")
        box.addWidget(self.performance_text)
        if qdeck_cpu_pl1_test.enabled():
            from qdeck_cpu_pl1_panel import CpuPl1TestPanel

            self.cpu_pl1_test = CpuPl1TestPanel(self, read_only=self.options.dry_run or self.options.sim)
            box.addWidget(self.cpu_pl1_test)
        main.addWidget(performance)
        self.show_performance(self.current_performance())
        main.addStretch()
        return page

    def overview_card(self, caption, icon):
        frame, box = card()
        row(box, OverviewIcon(icon, self.palette_colors), label(caption, "section"))
        return frame, box

    def usage_meter(self, parent, name, *, vram=False):
        heading = QHBoxLayout()
        heading.addWidget(label(name, "muted"))
        heading.addStretch()
        reading = label("—")
        reading.setAccessibleName(name)
        heading.addWidget(reading)
        meter = QProgressBar(textVisible=False, maximum=100)
        meter.setFixedHeight(6)
        meter.setAccessibleName(name + "占用")
        if vram:
            meter.setProperty("vram", True)
        group = QVBoxLayout()
        group.setSpacing(4)
        group.addLayout(heading)
        group.addWidget(meter)
        parent.addLayout(group)
        return reading, meter

    @staticmethod
    def update_usage(widgets, used, total):
        reading, meter = widgets
        if used is None or total is None or total <= 0:
            reading.setText("—")
            meter.setValue(0)
            return
        percent = min(100, max(0, round(100 * used / total)))
        reading.setText(f"{qdeck_hardware.fmt_bytes(used)} / {qdeck_hardware.fmt_bytes(total)}  ·  {percent}%")
        meter.setValue(percent)

    def show_device_details(self):
        if self.ec_dialog is not None:
            self.ec_dialog.reject()
        if self.device_dialog is None:
            from qdeck_details import DeviceDetails
            self.device_dialog = DeviceDetails(self)
            self.device_dialog.set_firmware_identity(self.ec.native if self.ec else None)
        if not self.device_dialog.isVisible():
            self.run_io(lambda: (qdeck_hardware.smbios_bios_ec(), qdeck_hardware.disk_list()), self.device_dialog.set_details)
        self.device_dialog.show()
        self.device_dialog.raise_()
        self.device_dialog.activateWindow()

    def fan_page(self):
        page, main = scroll_page()
        main.addWidget(label("风扇控制", "title"))
        frame, box = card("风扇模式")
        modes = QHBoxLayout()
        self.mode_group = segmented(modes, [(name, name) for name in qdeck_config.MODE_ORDER],
                                    self.mode(), self.select_mode)
        box.addLayout(modes)
        main.addWidget(frame)
        actions = QHBoxLayout()
        actions.addWidget(label("温度与转速曲线", "section"))
        actions.addStretch()
        self.profile_button = button("方案", self.show_profiles)
        self.profile_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        actions.addWidget(self.profile_button)
        self.editor_button = button("精调", self.toggle_editor)
        self.editor_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        actions.addWidget(self.editor_button)
        actions.addWidget(button("CPU → GPU", self.copy_curve))
        actions.addWidget(button("恢复默认", self.reset_curves))
        actions.addWidget(button("立即应用", self.apply_now, primary=True))
        main.addLayout(actions)
        curves = QHBoxLayout()
        self.curves = {}
        for chip in ("cpu", "gpu"):
            frame, box = card(chip.upper())
            plot = CurvePlot(self.palette_colors, self.unit, chip)
            plot.edited.connect(lambda points, chip=chip: self.save_curve(chip, points))
            box.addWidget(plot, 1)
            curves.addWidget(frame, 1)
            self.curves[chip] = plot
        main.addLayout(curves, 1)
        self.editor, editor = card("曲线精调")
        self.build_editor(editor)
        self.editor.hide()
        main.addWidget(self.editor)
        self.fan_scroll = page
        self.load_curves()
        return page

    def mode(self):
        return self.cfg.get("current_mode", default="办公模式")

    def select_mode(self, name):
        if name == self.mode():
            return
        with crossfade(self.fan_scroll.viewport()):
            self.cfg.set(name, "current_mode")
            self.load_curves()

    def load_curves(self):
        mode = self.mode()
        for chip, plot in self.curves.items():
            plot.load(self.cfg.mode_curve(mode, chip), mode == "自定义模式")
        for btn in self.mode_group.buttons():
            btn.setChecked(btn.text() == mode)
        if mode != "自定义模式":
            self.editor.hide()
        self.update_editor_arrow()
        self.refresh_points()

    def save_curve(self, chip, points):
        if self.mode() != "自定义模式":
            return
        clean = qdeck_config.clean_curve(points, qdeck_config.MODE_DEFAULTS["自定义模式"][chip])
        self.cfg.set(clean, "mode_curves", "自定义模式", chip)
        self.curves[chip].load(clean, True)
        self.refresh_points()

    def copy_curve(self):
        if self.mode() == "自定义模式":
            self.save_curve("gpu", self.cfg.mode_curve(self.mode(), "cpu"))
        else:
            self.explain_preset_curve()

    def explain_preset_curve(self):
        MessageDialog.information(self, "预设曲线", "预设曲线为只读。请先选择「自定义模式」。")

    def reset_curves(self):
        if MessageDialog.question(self, "恢复曲线", "恢复当前模式的默认曲线？") == MessageDialog.StandardButton.Yes:
            self.cfg.set({k: [list(p) for p in v] for k, v in
                          qdeck_config.MODE_DEFAULTS[self.mode()].items()}, "mode_curves", self.mode())
            self.load_curves()

    def toggle_editor(self):
        if self.mode() != "自定义模式":
            self.explain_preset_curve()
            return
        with crossfade(self.fan_scroll.viewport()):
            self.editor.setHidden(not self.editor.isHidden())
            self.update_editor_arrow()
            if not self.editor.isHidden():
                self.editor.parentWidget().layout().activate()
                self.fan_scroll.ensureWidgetVisible(self.editor)

    def update_editor_arrow(self):
        pixmap = QPixmap(14, 14)
        pixmap.fill(Qt.GlobalColor.transparent)
        opened = not self.editor.isHidden()
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(self.theme_colors["text"]), 1.5,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            y, tip = (9, 5) if opened else (5, 9)
            painter.drawLine(QPointF(3, y), QPointF(7, tip))
            painter.drawLine(QPointF(7, tip), QPointF(11, y))
        self.editor_button.setIcon(QIcon(pixmap))
        self.profile_button.setIcon(glyph_icon("disclosure", self.theme_colors["text"]))

    def build_editor(self, box):
        self.point_chip = ComboBox()
        self.point_chip.addItems(["CPU", "GPU"])
        self.point_chip.currentIndexChanged.connect(lambda _i: self.refresh_points())
        self.points = ComboBox()
        self.points.currentIndexChanged.connect(self.load_point)
        self.point_temp = QSpinBox(minimum=20, maximum=230)
        self.point_pct = QSpinBox(minimum=0, maximum=100, suffix="%")
        for field in (self.point_temp, self.point_pct):
            field.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        row(box, self.point_chip, self.points, self.point_temp, self.point_pct,
            button("修改", lambda: self.edit_point("change")),
            button("添加", lambda: self.edit_point("add")),
            button("删除点", lambda: self.edit_point("delete")))

    def refresh_points(self):
        if not hasattr(self, "points"):
            return
        chip = self.point_chip.currentText().lower()
        self.points.blockSignals(True)
        self.points.clear()
        for temp, pct in self.cfg.mode_curve(self.mode(), chip):
            self.points.addItem(f"{self.temp(temp)} · {pct}%", (temp, pct))
        self.points.blockSignals(False)
        self.point_temp.setRange(round(qdeck_windows.c_to_display(20, self.unit())),
                                 round(qdeck_windows.c_to_display(110, self.unit())))
        self.point_temp.setSuffix(" " + qdeck_windows.TEMP_UNIT_LABEL[self.unit()])
        self.load_point(self.points.currentIndex())

    def load_point(self, index):
        if index >= 0:
            temp, pct = self.points.itemData(index)
            self.point_temp.setValue(round(qdeck_windows.c_to_display(temp, self.unit())))
            self.point_pct.setValue(round(pct))

    def edit_point(self, action):
        if self.mode() != "自定义模式":
            self.explain_preset_curve()
            return
        chip = self.point_chip.currentText().lower()
        points = [list(point) for point in self.cfg.mode_curve(self.mode(), chip)]
        index = self.points.currentIndex()
        if action in ("delete", "change") and index < 0:
            return
        if action == "delete":
            if len(points) > 2:
                points.pop(index)
        else:
            point = [round(qdeck_windows.display_to_c(self.point_temp.value(), self.unit())),
                     self.point_pct.value()]
            if action == "change":
                points.pop(index)
            if any(abs(temp - point[0]) < 2 for temp, _ in points):
                distance = "2 °C" if self.unit() == "C" else "3.6 °F"
                MessageDialog.warning(self, "温度点过近", f"温度点至少相隔 {distance}。")
                return
            if len(points) >= 32:
                return
            points.append(point)
        self.save_curve(chip, points)

    def show_profiles(self):
        if self.mode() != "自定义模式":
            self.explain_preset_curve()
            return
        menu = AnimatedMenu(self.profile_button)
        profiles = self.cfg.get("profiles")
        for index, profile in enumerate(profiles):
            action = menu.addAction(profile["name"].replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(all(profile[chip] == self.cfg.mode_curve(self.mode(), chip)
                                  for chip in ("cpu", "gpu")))
            action.triggered.connect(lambda _checked=False, index=index: self.apply_profile(index))
        if not profiles:
            menu.addAction("暂无已保存方案").setEnabled(False)
        menu.addSeparator()
        menu.addAction("管理方案…", self.manage_profiles)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.profile_button.mapToGlobal(QPoint(0, self.profile_button.height())))

    def manage_profiles(self):
        if self.mode() != "自定义模式":
            return
        dialog = PanelDialog(self, "风扇方案")
        dialog.setMinimumWidth(400)
        box = dialog.body
        listing = QListWidget()
        box.addWidget(listing)
        listing.addItems([profile["name"] for profile in self.cfg.get("profiles")])
        listing.setCurrentRow(0)

        def load():
            index = listing.currentRow()
            if index >= 0:
                self.apply_profile(index)
                dialog.accept()

        listing.itemDoubleClicked.connect(lambda _item: load())
        controls = row(box, button("新建", lambda: self.edit_profile("new", listing)))
        actions = [button(text, lambda checked=False, action=action: self.edit_profile(action, listing))
                   for action, text in (("copy", "复制"), ("rename", "改名"), ("delete", "删除"))]
        actions.append(button("加载", load, primary=True))
        for widget in actions:
            controls.insertWidget(controls.count() - 1, widget)
            widget.setEnabled(listing.currentRow() >= 0)
            listing.currentRowChanged.connect(lambda index, w=widget: w.setEnabled(index >= 0))
        dialog.exec()
        dialog.deleteLater()

    def edit_profile(self, action, listing):
        if self.mode() != "自定义模式":
            return
        profiles = [dict(profile) for profile in self.cfg.get("profiles")]
        index = listing.currentRow()
        if action != "new" and index < 0:
            return
        if action == "delete":
            if MessageDialog.question(listing.window(), "删除方案", profiles[index]["name"]) != MessageDialog.StandardButton.Yes:
                return
            profiles.pop(index)
        else:
            name = dialog_text(listing.window(), "方案名称", "名称")
            if not name or not name.strip():
                return
            name = name.strip()
            if action == "rename":
                profiles[index]["name"] = name
            elif action == "copy":
                profiles.append({**profiles[index], "name": name})
                index = len(profiles) - 1
            else:
                profiles.append({"name": name, **{
                    chip: self.cfg.mode_curve(self.mode(), chip) for chip in ("cpu", "gpu")}})
                index = len(profiles) - 1
        self.cfg.set(profiles, "profiles")
        listing.clear()
        listing.addItems([profile["name"] for profile in profiles])
        listing.setCurrentRow(min(index, len(profiles) - 1))

    def apply_profile(self, index):
        profiles = self.cfg.get("profiles")
        if self.mode() != "自定义模式" or not 0 <= index < len(profiles):
            return
        profile = profiles[index]
        self.cfg.set({chip: profile[chip] for chip in ("cpu", "gpu")},
                     "mode_curves", "自定义模式", save=False)
        self.select_mode("自定义模式")

    def apply_now(self):
        if not self.device_profile.has_fan_control:
            self.curve_notice("跟随曲线不可用", FAN_CONTROL_UNAVAILABLE, warning=False)
            return
        if not self.worker or not self.worker.running:
            self.curve_notice("应用曲线", "监控尚未就绪，请稍后重试。")
            return
        if self.ec.dry_run:
            self.curve_notice("只读监控", "当前由本机调度。切到「跟随曲线」后可以应用。", warning=False)
            return
        if not self.ec.can_control:
            self.curve_notice("应用曲线", "EC 通道当前不可用。")
            return
        if self.ec.native and not getattr(self.worker.sensors, "firmware_temperatures_ready", False):
            self.curve_notice("应用曲线", "固件温度尚未就绪。")
            return
        sample = self.worker.latest
        age = (datetime.now() - sample["time"]).total_seconds() if sample.get("time") else float("inf")
        if not sample.get("ok") or age > max(5, 2 * self.cfg.get("control", "poll_ms") / 1000):
            self.curve_notice("应用曲线", "尚未取得有效的 CPU 和 GPU 温度，请稍后重试。")
            return
        points = self.worker.curves()
        speeds = [qdeck_config.curve_speed(curve, sample[chip]) for curve, chip in zip(points, ("cpu", "gpu"))]
        def completed(ok):
            if ok:
                self.feedback.setText("曲线已应用")
                if not self.isVisible():
                    self.show_toast("风扇曲线已应用。")
            else:
                self.curve_notice("应用曲线", "下发失败。请在「数据与诊断」里查看运行日志。")

        self.run_io(lambda: self.ec.apply(*speeds, force=True, source="manual"), completed)

    def curve_notice(self, title, text, *, warning=True):
        if self.isVisible():
            message = MessageDialog.warning if warning else MessageDialog.information
            message(self, title, text)
        else:
            self.show_toast(text)

    def history_page(self):
        page, main = scroll_page()
        header = QHBoxLayout()
        header.addWidget(label("历史监控", "title"))
        header.addStretch()
        header.addWidget(button("清空", self.clear_history))
        header.addWidget(button("导出 CSV", self.export_csv, primary=True))
        main.addLayout(header)
        frame, box = card()
        controls = QHBoxLayout()
        box.addLayout(controls)
        minutes = self.cfg.get("ui", "chart_minutes", default=10)
        segmented(controls, [(i, f"{i} 分钟") for i in sorted({2, 5, 10, 30, 60, minutes})],
                  minutes, self.history_range)
        controls.addStretch()
        self.history_text = label("", "muted")
        box.addWidget(self.history_text)
        main.addWidget(frame)
        self.history_plot = self.history_panel(main, "温度")
        self.history_fans = self.history_panel(main, "风扇转速", percent=True)
        return page

    def history_panel(self, main, title, *, percent=False):
        frame, box = card()
        header = QHBoxLayout()
        header.addWidget(label(title, "section"))
        header.addStretch()
        for chip in ("CPU", "GPU"):
            legend = label(f"● {chip}")
            legend.setProperty("legend", chip.lower())
            header.addWidget(legend)
        box.addLayout(header)
        plot = Plot(self.palette_colors, self.unit, percent=percent)
        plot.setMinimumHeight(130)
        box.addWidget(plot, 1)
        main.addWidget(frame, 1)
        return plot

    def clear_history(self):
        if MessageDialog.question(self, "清空历史", "清空本次运行的采样记录？") == MessageDialog.StandardButton.Yes:
            self.history.clear()
            self.last_chart = None
            self.refresh_view()

    def export_csv(self):
        path = dialog_file(self, "导出 CSV", "QDeck-history.csv", "CSV (*.csv)", save=True)
        if path:
            self.run_io(lambda: self.history.export_csv(path, spreadsheet=True),
                        lambda count: self.feedback.setText(f"已导出 {count} 条样本"))

    def history_range(self, minutes):
        if minutes != self.cfg.get("ui", "chart_minutes", default=10):
            with crossfade(self.pages[HISTORY].viewport()):
                self.cfg.set(minutes, "ui", "chart_minutes")
                self.last_chart = None
                self.refresh_view()

    def charts(self, minutes):
        samples, version = self.history.snapshot()
        revision = (version, minutes, self.unit(), int(time.monotonic() // 30))
        if self.last_chart == revision:
            return
        self.last_chart = revision
        now = datetime.now()
        span = timedelta(minutes=minutes)
        rows = [(1 - (now - record[0]) / span, record)
                for record in samples if record[0] >= now - span]
        cpu = [r[1] for _, r in rows if r[1] is not None]
        gpu = [r[2] for _, r in rows if r[2] is not None]
        temperatures = [("cpu", [(x, r[1]) for x, r in rows]),
                        ("gpu", [(x, r[2]) for x, r in rows])]
        self.history_plot.set_series(temperatures, minutes)
        self.history_fans.set_series([("cpu", [(x, r[3]) for x, r in rows]),
                                      ("gpu", [(x, r[4]) for x, r in rows])], minutes)
        self.history_text.setText(f"{len(rows)} 条样本    "
                                  f"CPU 峰值 {self.temp(max(cpu, default=None))}    "
                                  f"GPU 峰值 {self.temp(max(gpu, default=None))}")

    def refresh_view(self):
        if not self.isVisible() and getattr(self, "shown_once", False):
            return
        self.refresh_peripherals()
        if self.active_page == HISTORY:
            self.charts(self.cfg.get("ui", "chart_minutes", default=10))
        if self.active_page != OVERVIEW:
            return
        latest = self.worker.latest if self.worker else {}
        if latest is not self.last_sample:
            for name, rpm, clock in (("CPU", "fan_rpm1", "cpu_mhz"),
                                     ("GPU", "fan_rpm2", "gpu_core_mhz")):
                value, detail, secondary = self.chip_values[name]
                value.setText(self.temp(latest.get(name.lower())))
                speed = latest.get(rpm)
                frequency = latest.get(clock)
                power = latest.get(f"{name.lower()}_power")
                detail.setText(f"风扇 {speed:.0f} RPM" if speed is not None else "风扇 —")
                telemetry = [f"{frequency:.0f} MHz" if frequency is not None else "",
                             f"{power:.1f} W" if power is not None else ""]
                secondary.setText("  ·  ".join(filter(None, telemetry)))
            self.update_usage(self.video_usage, latest.get("gpu_mem_used"), latest.get("gpu_mem_total"))
            show_system_fan = bool(self.ec and self.ec.native and self.ec.native.native_verified
                                   and self.device_profile.fan_count == 3)
            self.system_fan.setVisible(show_system_fan)
            if show_system_fan:
                rpm = latest.get("fan_rpm3")
                self.system_fan.setText(f"系统风扇 {rpm:.0f} RPM" if rpm is not None else "系统风扇 —")
            vram_clock = latest.get("gpu_mem_mhz")
            self.video_usage[0].setToolTip(f"显存频率 {vram_clock:.0f} MHz" if vram_clock is not None else "")
            self.last_sample = latest
        now = time.monotonic()
        if now >= self.last_details:
            self.last_details = now + 5
            self.refresh_battery()
            drive = os.environ.get("SystemDrive", "C:")
            try:
                disk = shutil.disk_usage(drive + os.sep)
                self.device_values["disk"].setText(
                    f"{drive}  剩余 {qdeck_hardware.fmt_bytes(disk.free)} / {qdeck_hardware.fmt_bytes(disk.total)}")
            except OSError:
                self.device_values["disk"].setText("—")
            mem = qdeck_hardware.mem_status() or {}
            self.update_usage(self.memory_usage, mem.get("phys_used"), mem.get("phys_total"))

    def set_energy_saver(self, enabled):
        self.energy_saver = enabled
        self.refresh_battery()

    def refresh_battery(self):
        battery = qdeck_power.battery_status() or {}
        if self.energy_saver is not None:
            battery["saver_on"] = self.energy_saver
        self.update_battery(battery)

    def update_battery(self, battery):
        self.battery_icon.set_battery(battery)
        if battery.get("no_battery"):
            self.device_values["battery"].setText("无电池")
            return
        percent = battery.get("percent")
        parts = [f"{percent}%"] if percent is not None else []
        if battery.get("charging"):
            parts.append("充电中")
        elif battery.get("ac") is True:
            parts.append("已插电")
        elif battery.get("ac") is False:
            parts.append("电池供电")
        if battery.get("saver_on"):
            parts.append("省电模式")
        self.device_values["battery"].setText(" · ".join(parts) or "—")

    def update_status(self):
        if self.worker and not self.quitting:
            self.update_device_controls()
            status = "只读监控" if self.ec.dry_run else "跟随曲线"
            if not self.ec.dry_run and not self.ec.can_control:
                status = "EC 暂不可用"
            detail = self.ec.probe_msg if self.ec.native and self.ec.last_probe_failure else self.worker.status
            latest = self.worker.latest
            if latest and not latest.get("ok"):
                missing = [chip for chip in ("CPU", "GPU") if latest.get(chip.lower()) is None]
                if missing:
                    detail = f"{'、'.join(missing)} 温度暂无读数"
            self.status.setText(f"{status}  ·  {detail}")
            timestamp = self.worker.latest.get("time")
            self.timestamp.setText(f"最近采样  {timestamp:%H:%M:%S}" if timestamp else "")

    def poll_ec_events(self):
        if self.quitting or self.ec_events.state() != QProcess.ProcessState.NotRunning:
            return
        limit = 1 if self.acpi_record_id is None else 256
        program, *args = qdeck_diagnostics.acpi_event_command(timeouts_only=True, minutes=None, limit=limit)
        self.ec_events.start(program, args)
        QTimer.singleShot(8000, self, self.cancel_ec_poll)

    def cancel_ec_poll(self):
        if self.ec_events.state() == QProcess.ProcessState.Running:
            self.ec_events.kill()

    def ec_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.mark_ec_log_unavailable(self.ec_events.errorString())

    def mark_ec_log_unavailable(self, detail):
        if self.acpi_access is not False:
            qdeck_data.Log.write(f"[ec] Windows ACPI 事件查询失败: {detail}")
        self.acpi_access = False
        self.update_ec_notice()

    def ec_events_finished(self, code, status):
        if self.quitting:
            return
        output = bytes(self.ec_events.readAllStandardOutput())
        errors = bytes(self.ec_events.readAllStandardError())
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            detail = " ".join(errors.decode("utf-16-le", errors="replace").lstrip("\ufeff").split())
            self.mark_ec_log_unavailable(detail or f"wevtutil 退出码 {code}")
            return
        self.acpi_access = True
        events = [(record, stamp) for stamp, record, number in qdeck_diagnostics.parse_acpi_events(output) if number == 13]
        previous_id = self.acpi_record_id
        self.acpi_record_id = max((record for record, _ in events), default=0)
        # The first scan establishes a baseline. Record IDs follow log order across clock changes.
        fresh = sorted((record, stamp) for record, stamp in events
                       if previous_id is not None and record > previous_id)
        if fresh:
            first = not self.acpi_timeouts
            self.acpi_last_timeout_at = fresh[-1][1]
            self.acpi_timeouts += len(fresh)
            for record, stamp in fresh:
                qdeck_data.Log.write(f"[ec] Windows ACPI 13 · {datetime.fromtimestamp(stamp):%Y-%m-%d %H:%M:%S}"
                               f" · 记录 {record}")
                for operation in qdeck_ec_trace.ec_activity.near(stamp)[-3:]:
                    qdeck_data.Log.write(f"[ec] ACPI 13 记录 {record} · QDeck 同期操作 · {operation}")
            if first:
                self.show_toast("Windows 记录了 EC 响应超时（ACPI 13）。详情见「EC 诊断」。", duration=6500)
        self.update_ec_notice()

    def update_ec_notice(self):
        failure = self.ec.last_probe_failure if self.ec else None
        fused = getattr(self.worker, "ec_fused", False)
        result = getattr(self.worker, "ec_fuse_result", None)
        message = ""
        if fused:
            message = ("EC 保护 · 自动调度未确认" if result is False else "EC 保护已触发")
            if hasattr(self, "control_group"):
                self.control_group.buttons()[0].setChecked(True)
            if result is not None and not self.fuse_warned:
                self.fuse_warned = True
                text = ("QDeck 已停止写入，已确认恢复本机自动调度。" if result else
                        "QDeck 已停止写入，恢复本机自动调度未确认。请查看「EC 诊断」。")
                if self.isVisible():
                    alert = MessageDialog(self, "EC 保护已触发", text)
                    alert.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                    alert.open()
                else:
                    self.show_toast(text, duration=8000)
        elif self.acpi_timeouts:
            message = f"Windows EC 超时 · {self.acpi_timeouts} 次"
        elif failure:
            message = f"EC {failure[1]}异常"
        if failure and not self.probe_warned:
            self.probe_warned = True
            if not fused and not self.acpi_timeouts:
                self.show_toast(f"EC {failure[1]}失败。详情见「EC 诊断」。", duration=6500)
        if self.ec_notice.text() != message:
            self.ec_notice.setText(message)
            self.ec_notice.setVisible(bool(message))
        self.refresh_ec_summary()

    def show_ec_diagnostics(self):
        if self.device_dialog is not None:
            self.device_dialog.reject()
        if self.ec_dialog is None:
            from qdeck_details import ECDiagnostics
            self.ec_dialog = ECDiagnostics(self)
        if not self.ec_dialog.isVisible():
            self.ec_dialog.reload()
        self.ec_dialog.show()
        self.ec_dialog.raise_()
        self.ec_dialog.activateWindow()
        self.refresh_ec_summary()

    def tick(self):
        for future, done in self.jobs[:]:
            if not future.done():
                continue
            self.jobs.remove((future, done))
            try:
                done(future.result())
            except Exception:
                qdeck_data.Log.exception("Qt 后台任务")
                self.feedback.setText("操作失败，见运行日志")
        if self.quitting:
            return
        self.update_ec_notice()
        if self.isVisible():
            self.shown_once = True
            self.update_status()
            self.refresh_view()
            if self.theme_choice == "system" and system_theme() != self.effective_theme:
                self.set_theme("system")
        self.update_performance()

    def build_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.app_icon(), self)
        self.tray.setToolTip("QDeck")
        menu = AnimatedMenu(self)
        menu.addAction("显示 QDeck", self.reveal)
        menu.addAction("EC 诊断", self.show_ec_diagnostics)
        apply = menu.addAction("立即应用风扇曲线", self.apply_now)
        menu.addAction("切换按键屏蔽", self.toggle_keyblock)
        menu.addSeparator()
        touchpad = menu.addAction("触摸板", self.toggle_touchpad)
        camera = menu.addAction("内置摄像头", self.toggle_camera)
        menu.addSeparator()
        menu.addAction("退出", self.shutdown)

        def refresh_actions():
            apply.setEnabled(bool(self.ec and self.ec.ready and self.worker.running))
            if self.options.sim or self.options.benchmark:
                touchpad.setEnabled(False)
                camera.setEnabled(False)
                return
            pad = qdeck_windows.touchpad_enabled()
            cam = built_in_camera()
            for action, title, state, busy in ((touchpad, "触摸板", pad, self.touchpad_target is not None),
                                               (camera, "内置摄像头", cam.enabled, self.camera_pending)):
                verb = "正在切换" if busy else "状态不可用" if state is None else "已开启" if state else "已关闭"
                action.setText(f"{title} · {verb}")
                action.setEnabled(state is not None and not busy and (action is touchpad or not self.options.dry_run))

        menu.aboutToShow.connect(refresh_actions)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda why: self.reveal() if why ==
                                    QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def show_toast(self, message, *, duration=3200, icon=None):
        if self.notification:
            self.notification.close()
        toast = QFrame(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                      | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        toast.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        toast.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        toast.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        toast.setProperty("translucent", True)
        outer = QVBoxLayout(toast)
        outer.setContentsMargins(0, 0, 0, 0)
        surface = QFrame()
        surface.setProperty("toastSurface", True)
        outer.addWidget(surface)
        content = QHBoxLayout(surface)
        content.setContentsMargins(14, 13, 14, 13)
        if icon:
            content.addWidget(OverviewIcon(icon, self.palette_colors))
        text = label(message, "section")
        text.setWordWrap(True)
        content.addWidget(text)
        toast.setFixedWidth(320)
        toast.adjustSize()
        area = self.screen().availableGeometry()
        end = QPoint(area.right() - toast.width() - 15, area.bottom() - toast.height() - 15)
        toast.move(end)
        self.notification = toast
        toast.destroyed.connect(lambda: self.clear_toast(toast))
        motion = motion_enabled()
        if motion:
            toast.setWindowOpacity(0.0)
            toast.move(end + QPoint(0, 14))
        toast.show()
        if motion:
            animation = QParallelAnimationGroup(toast)
            for prop, value in ((b"pos", end), (b"windowOpacity", 1.0)):
                transition = QPropertyAnimation(toast, prop)
                transition.setDuration(190)
                transition.setEndValue(value)
                transition.setEasingCurve(QEasingCurve.Type.OutCubic)
                animation.addAnimation(transition)
            animation.start()
        def dismiss():
            if motion_enabled():
                fade_window(toast, 0.0, 140, toast.close)
            else:
                toast.close()

        QTimer.singleShot(duration, toast, dismiss)

    def clear_toast(self, toast):
        if self.notification is toast:
            self.notification = None

    def minimize_to_tray(self):
        if not self.tray or self.quitting:
            return
        self.hide()
        if not self.tray_hint_shown:
            self.tray_hint_shown = True
            self.show_toast("QDeck 已收进托盘。点击托盘图标可打开。")

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and self.tray:
            QTimer.singleShot(0, self, lambda: self.isMinimized() and self.minimize_to_tray())

    def reveal(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def on_hotkey(self, name):
        if name == "toggle_window":
            self.minimize_to_tray() if self.isVisible() and self.tray else self.reveal()
        elif name == "toggle_fullscreen":
            if not self.isVisible() or self.isMinimized():
                self.reveal()
            self.toggle_fullscreen()
        elif name == "apply_now":
            self.apply_now()
        elif name == "toggle_keyblock":
            self.toggle_keyblock()

    def closeEvent(self, event):
        if self.exit_allowed:
            event.accept()
            return
        event.ignore()
        if self.tray and not self.quitting:
            self.minimize_to_tray()
        else:
            self.shutdown()

    def shutdown(self):
        if self.quitting:
            return
        if self.cpu_pl1_test is not None:
            self.cpu_pl1_test.cancel()
        if self.monitor_starting:
            self.exit_requested = True
            return
        self.quitting = True
        if self.worker is None:
            self.finish_shutdown(True)
            return
        self.status.setText("正在交还风扇控制权…")
        self.ec.stop_writes()
        self.run_io(self.worker.stop, self.finish_shutdown)

    def finish_shutdown(self, restored):
        if not restored and self.ec.restore_required:
            if self.update_installer is not None:
                self.update_installer = None
                self.quitting = False
                MessageDialog.warning(self, "更新已暂停", "风扇控制权尚未交还固件。请退出并重新打开 QDeck 后重试更新。")
                return
            self.reveal()
            answer = MessageDialog.question(self, "风扇恢复未确认", "仍要退出 QDeck 吗？",
                                          defaultButton=MessageDialog.StandardButton.No)
            if answer != MessageDialog.StandardButton.Yes:
                self.quitting = False
                if self.data_destination is not None:
                    self.data_destination = None
                    self.setEnabled(True)
                self.status.setText("监控已停止 · 再次退出可重试交还")
                return
        self.keyboard.stop()
        self.hotkeys.stop()
        self.energy_notifications.close()
        if hasattr(self, "ec_events"):
            self.ec_check.stop()
            if self.ec_events.state() != QProcess.ProcessState.NotRunning:
                self.ec_events.kill()
                self.ec_events.waitForFinished(100)
        self.cfg.flush()
        if self.update_installer is not None:
            started, _pid = QProcess.startDetached(str(self.update_installer), ["--update-pid", str(os.getpid())])
            if not started:
                MessageDialog.warning(self, "更新", "安装包已下载，但无法启动安装。请从 GitHub 发布页打开安装包。")
        if self.data_destination is not None:
            self.status.setText("正在复制数据…")

            def move_data():
                try:
                    qdeck_data.relocate_app_data(self.data_destination, self.cfg)
                except OSError as error:
                    return str(error)
                return ""

            self.run_io(move_data, self.finish_data_move)
            return
        self.close_application()

    def finish_data_move(self, error):
        if error:
            MessageDialog.warning(self, "搬家未完成", error)
        else:
            MessageDialog.information(self, "数据已搬家", "重新打开 QDeck 后将使用新目录。")
        self.close_application()

    def close_application(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
        if self.tray:
            self.tray.hide()
        if self.notification:
            self.notification.close()
        self.exit_allowed = True
        QApplication.instance().quit()

    def settings_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(13)
        side, sidebar = card("设置")
        side.setProperty("surface", "rail")
        rail = QScrollArea()
        rail.setFixedWidth(202)
        rail.setWidgetResizable(True)
        rail.setWidget(side)
        navigation = Navigation(vertical=True, subtle=True)
        sidebar.addWidget(navigation, 1)
        nav = QButtonGroup(navigation)
        scroll, main = scroll_page()
        self.setting_title = label("", "title")
        main.addWidget(self.setting_title)
        self.setting_content = QVBoxLayout()
        main.addLayout(self.setting_content)
        main.addStretch()
        self.setting_pages = {}
        self.setting_panel = None
        sections = (
            ("外观", (
                ("显示与文字", self.display_settings),
                ("主题与配色", self.theme_settings),
                ("应用图标", self.icon_settings),
            )),
            ("风扇与电源", (
                ("控制模式", self.control_settings),
                ("性能联动", self.performance_settings),
                ("采样与保护", self.timing_settings),
            )),
            ("快捷键", (("全局快捷键", self.hotkey_settings),)),
            ("系统", (
                ("开机自启", self.startup_settings),
                ("数据与诊断", self.data_settings),
                ("内存占用", self.memory_settings),
                ("关于 QDeck", self.about_settings),
            )),
        )
        self.setting_builders = []
        for group, pages in sections:
            navigation.buttons.addWidget(label(group, "settingGroup"))
            for name, build_page in pages:
                index = len(self.setting_builders)
                self.setting_builders.append(build_page)
                tab = button(name, lambda checked=False, i=index: self.select_setting(i))
                tab.setProperty("side", True)
                tab.setCheckable(True)
                nav.addButton(tab, index)
                navigation.buttons.addWidget(tab)
                tab.toggled.connect(lambda checked, item=tab: navigation.select(item) if checked else None)
        navigation.buttons.addStretch()
        layout.addWidget(rail)
        layout.addWidget(scroll, 1)
        self.setting_nav = nav
        self.setting_scroll = scroll
        self.select_setting(0)
        return page

    def select_setting(self, index):
        previous = self.setting_panel
        if previous is not None and previous is self.setting_pages.get(index):
            return
        tab = self.setting_nav.button(index)
        tab.setChecked(True)
        with crossfade(self.setting_scroll.viewport()):
            self.setting_title.setText(tab.text())
            if previous is not None:
                previous.hide()
            if index not in self.setting_pages:
                page = self.setting_builders[index]()
                self.setting_content.addWidget(page)
                self.setting_pages[index] = page
            self.setting_panel = self.setting_pages[index]
            self.setting_panel.show()
            self.setting_scroll.verticalScrollBar().setValue(0)

    def display_settings(self):
        from qdeck_screen_panel import display_settings
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        frame, box = card("文字与温度")
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        units = ComboBox()
        units.addItem("摄氏度 °C", "C")
        units.addItem("华氏度 °F", "F")
        units.setCurrentIndex(units.findData(self.unit()))
        units.currentIndexChanged.connect(lambda: self.change_unit(units.currentData()))
        form.addRow("温度单位", units)
        zoom = ComboBox()
        zoom.setAccessibleName("文字大小")
        zoom.setMinimumContentsLength(8)
        current = round(100 * self.cfg.get("ui", "font_scale", default=1))
        for size in sorted({*TEXT_SIZES, current}):
            zoom.addItem(f"{size}%", size)
        zoom.setCurrentIndex(zoom.findData(current))
        zoom.currentIndexChanged.connect(
            lambda _index: self.set_appearance("font_scale", zoom.currentData() / 100))
        form.addRow("文字大小", zoom)
        font = FontChoices(self.cfg.get("ui", "font_family", default=""))
        font.setAccessibleName("界面字体")
        font.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        font.setMinimumContentsLength(22)
        font.currentIndexChanged.connect(
            lambda _index: self.set_appearance("font_family", font.currentData()))
        font.currentTextChanged.connect(font.setToolTip)
        font.setToolTip(font.currentText())
        font_row = QHBoxLayout()
        font_row.setSpacing(8)
        font_row.addWidget(font)
        font_row.addWidget(button("导入字体…", lambda: self.import_font(font)))
        font_row.addStretch()
        form.addRow("界面字体", font_row)
        form.addRow("预览", label("QDeck · 温控概览 · 27 °C", "muted"))
        box.addLayout(form)
        layout.addWidget(frame)
        layout.addWidget(display_settings(self))
        if not (self.options.sim or self.options.benchmark):
            console = qdeck_windows.find_official_cc_exe()
            if console:
                frame, box = card("显卡模式")
                setting_row(box, "独显直连 / 混合模式",
                            button("打开官方控制台…", lambda: self.open_display_console(console)), last=True)
                layout.addWidget(frame)
        return page

    def open_display_console(self, path):
        try:
            os.startfile(path, cwd=os.path.dirname(path))
        except OSError:
            qdeck_data.Log.exception("打开官方控制台")
            self.curve_notice("显卡模式", "无法打开官方控制台，请检查厂商控制台是否仍已安装。")

    def import_font(self, field):
        source = dialog_file(self, "导入字体", "", "字体 (*.ttf *.otf *.ttc)")
        if not source:
            return
        try:
            destination = Path(qdeck_data.active_fonts_dir(self.cfg.get("font_dir")), Path(source).name)
            if not destination.exists():
                shutil.copy2(source, destination)
            families = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(destination)))
        except OSError:
            families = []
            qdeck_data.Log.exception("导入字体")
        if not families:
            MessageDialog.warning(self, "导入字体", "无法加载该字体文件。")
            return
        self.cfg.set(destination.name, "ui", "font_file", save=False)
        for family in families:
            if field.findData(family) < 0:
                field.addItem(family, family)
        index = field.findData(families[0])
        if field.currentIndex() == index:
            self.cfg.save()
        else:
            field.setCurrentIndex(index)

    def set_appearance(self, key, value):
        self.cfg.set(value, "ui", key)
        self.refresh_style()

    def change_unit(self, unit):
        self.cfg.set(unit, "ui", "temp_unit")
        self.last_sample = self.last_chart = None
        if hasattr(self, "curves"):
            self.refresh_points()
            for view in self.curves.values():
                view.update()

    def theme_settings(self):
        frame, box = card("界面主题")
        modes = QWidget()
        modes.setObjectName("themeModes")
        modes.setStyleSheet("#themeModes { background: transparent; }")
        choices = QHBoxLayout(modes)
        choices.setContentsMargins(0, 0, 0, 0)
        self.theme_group = segmented(choices, THEMES, self.theme_choice, self.set_theme)
        setting_row(box, "颜色模式", modes)
        motion = Switch()
        motion.setAccessibleName("界面动效")
        motion.setChecked(motion_enabled())
        motion.toggled.connect(self.set_motion)
        setting_row(box, "界面动效", motion)
        setting_row(box, "自定义配色", button("强调色", lambda: self.edit_color("accent", "accent")),
                    button("页面底色", lambda: self.edit_color("bg", "bg")),
                    button("卡片底色", lambda: self.edit_color("card", "card")), last=True)
        return frame

    def set_motion(self, enabled):
        QApplication.instance().setProperty("qdeckMotion", enabled)
        self.cfg.set(enabled, "ui", "animations")

    def edit_color(self, key, token):
        selected = dialog_color(self, QColor(self.theme_colors[token]))
        if selected.isValid():
            self.cfg.set(selected.name(), "ui", "colors", key, save=False)
            self.set_theme("custom")
            self.theme_group.buttons()[-1].setChecked(True)

    def icon_settings(self):
        frame, box = card("应用图标")
        self.icon_preview = QLabel()
        self.icon_preview.setPixmap(self.app_icon().pixmap(48, 48))
        row(box, self.icon_preview, button("更换图标…", self.choose_icon),
            button("恢复默认", self.reset_icon))
        return frame

    def choose_icon(self):
        source = dialog_file(self, "更换图标", "", "图片 (*.png *.jpg *.jpeg *.ico)")
        if not source:
            return
        if qdeck_windows.make_icon_from_image(source, qdeck_data.custom_icon_path()):
            self.refresh_icon()
        else:
            self.feedback.setText("图标无法打开")

    def reset_icon(self):
        Path(qdeck_data.custom_icon_path()).unlink(missing_ok=True)
        self.cfg.set(True, "ui", "qt_default_icon")
        self.refresh_icon()

    def refresh_icon(self):
        icon = self.app_icon()
        self.setWindowIcon(icon)
        self.icon_preview.setPixmap(icon.pixmap(48, 48))
        if self.tray:
            self.tray.setIcon(icon)
        if hasattr(self, "pin_refresh"):
            self.pin_refresh.start()

    def control_settings(self):
        frame, box = card("风扇调度")
        supported = self.device_profile.has_fan_control
        native = self.device_profile.uses_native_fan_control
        requires_checks = self.device_profile.requires_session_arm
        follow_text = "测试风扇曲线" if native else "跟随曲线"
        if not supported:
            follow_text = "跟随曲线不可用"
        self.control_group = segmented(box, ((True, "只读监控"), (False, follow_text)),
                                       requires_checks or not supported or self.cfg.get("control", "dry_run"),
                                       self.change_mode)
        follow = self.control_group.buttons()[1]
        if not supported:
            follow.setEnabled(False)
            follow.setToolTip(FAN_CONTROL_UNAVAILABLE)
            reason = label(FAN_CONTROL_UNAVAILABLE, "muted")
            reason.setWordWrap(True)
            box.addWidget(reason)
        else:
            follow.setEnabled(False)
            self.control_readiness = label("正在检查风扇控制通道…", "muted")
            self.control_readiness.setWordWrap(True)
            box.addWidget(self.control_readiness)
        self.update_device_controls()
        return frame

    def update_device_controls(self):
        if self.light_panel is not None:
            ready = bool(self.ec and self.ec.can_change_lights and not self.options.dry_run)
            self.light_apply.setVisible(ready)
            self.light_apply.setEnabled(ready and not self.light_write_pending)
            self.light_status.setText("亮度、灯效和恢复默认用于预览" if ready else "灯光预览")
        if self.ec and self.device_profile.has_fan_control and hasattr(self, "control_group"):
            read_only, follow = self.control_group.buttons()
            ready = self.ec.can_control and not self.options.dry_run
            follow.setEnabled(read_only.isEnabled() and ready)
            if self.options.dry_run:
                text = "当前会话仅监控。"
            elif ready and self.device_profile.requires_session_arm:
                text = "通道已就绪。每次启动后均可手动启用跟随曲线。"
            else:
                text = self.ec.probe_msg
            self.control_readiness.setText(text)
            if not ready or self.ec.dry_run:
                read_only.setChecked(True)

    def light_settings(self):
        frame, box = card("灯光")
        zones = self.device_profile.light_zones
        if not zones:
            box.addWidget(label("本机未开放软件灯光控制。", "muted"))
            return frame

        self.light_panel = frame
        self.light_status = label("", "muted")
        box.addWidget(self.light_status)
        preview = LightingPreview({zone for zone, _ in zones}, self.palette_colors, self.device_profile.board)
        box.addWidget(preview)

        hex_color = QLineEdit()
        hex_color.setAccessibleName("灯区十六进制颜色")
        hex_color.setValidator(QRegularExpressionValidator(QRegularExpression("#?[0-9a-fA-F]{6}"), hex_color))
        hex_color.setMaximumWidth(130)
        effect = ComboBox()
        effect.setAccessibleName("灯效")
        brightness = QSlider(Qt.Orientation.Horizontal)
        brightness.setAccessibleName("亮度")
        brightness.setRange(0, 100)
        brightness.setMinimumWidth(110)
        brightness_value = label("", "muted")

        def select_zone(zone):
            with crossfade(preview):
                preview.select_zone(zone)
            hex_color.setText(preview.zone_colors[zone].name().upper())
            with QSignalBlocker(effect), QSignalBlocker(brightness):
                effect.clear()
                for text, key in (("常亮", "static"), ("呼吸", "breathing"), ("多彩循环", "cycle")):
                    effect.addItem(text, key)
                if zone in {3, 4, 5}:
                    effect.addItem("流光", "wave")
                effect.setCurrentIndex(effect.findData(preview.effects[zone]))
                brightness.setValue(preview.brightness[zone])
            brightness_value.setText(f"{brightness.value()}%")

        def change_color(text):
            if hex_color.hasAcceptableInput():
                preview.set_zone_color(preview.active_zone, QColor("#" + text.removeprefix("#")))

        def finish_color():
            hex_color.setText(preview.zone_colors[preview.active_zone].name().upper())

        def choose_swatch(color):
            hex_color.setText(color)
            change_color(color)

        def change_effect():
            preview.set_zone_lighting(preview.active_zone, brightness.value(), effect.currentData())
            brightness_value.setText(f"{brightness.value()}%")

        def reset():
            preview.reset_zone(preview.active_zone)
            select_zone(preview.active_zone)

        zone_row = QHBoxLayout()
        box.addLayout(zone_row)
        segmented(zone_row, zones, preview.active_zone, select_zone)
        for index in range(zone_row.count()):
            zone_row.setStretch(index, 1)
        swatches = []
        for color in ("#FFFFFF", "#FC6E68", "#FFA778", "#FFCF72", "#5AE1AD", "#64E4E9", "#78A7FF", "#BA92FF"):
            swatch = button("", lambda checked=False, color=color: choose_swatch(color))
            swatch.setAccessibleName(color)
            swatch.setToolTip(color)
            swatch.setFixedSize(28, 28)
            swatch.setStyleSheet(f"QPushButton {{ background: {color}; padding: 0; }}")
            swatches.append(swatch)
        reset_button = button("恢复默认", reset)
        reset_button.setToolTip("恢复当前灯区的预览默认值")
        captions = dict(zones)
        self.light_write_pending = False
        self.light_apply = button("写入颜色", lambda: self.apply_light_color(
            preview.active_zone, captions[preview.active_zone], preview.zone_colors[preview.active_zone]))
        row(box, label("颜色"), hex_color, *swatches, self.light_apply)
        row(box, label("灯效"), effect, label("亮度"), brightness, brightness_value, reset_button)
        hex_color.textEdited.connect(change_color)
        hex_color.editingFinished.connect(finish_color)
        effect.currentIndexChanged.connect(change_effect)
        brightness.valueChanged.connect(change_effect)
        select_zone(preview.active_zone)
        self.update_device_controls()
        return frame

    def apply_light_color(self, zone, caption, color):
        ec = self.ec
        if self.quitting or self.light_write_pending or self.options.dry_run or not (ec and ec.can_change_lights):
            return
        rgb = color.red(), color.green(), color.blue()
        self.light_write_pending = True
        self.update_device_controls()

        def completed(ok):
            self.light_write_pending = False
            self.update_device_controls()
            if not ok:
                self.curve_notice(caption, ec.last_error or "固件灯光命令未获得确认。")

        self.run_io(lambda: ec.change_light_color(zone, rgb), completed)

    def change_mode(self, dry):
        if not self.device_profile.has_fan_control:
            self.control_group.buttons()[0].setChecked(True)
            return
        previous = self.ec.dry_run if self.ec else True
        if self.options.sim or self.options.dry_run or not self.ec or not self.worker or not self.worker.running:
            self.control_group.buttons()[0 if previous else 1].setChecked(True)
            MessageDialog.information(self, "只读监控", "当前会话只能监控。")
            return
        if not dry:
            if not self.ec.can_control:
                self.control_group.buttons()[0].setChecked(True)
                MessageDialog.warning(self, "风扇调度", self.ec.probe_msg)
                return
            title = "测试风扇接管" if self.device_profile.requires_session_arm else "接管风扇"
            if MessageDialog.question(self, title, "允许 QDeck 按曲线控制风扇？",
                                    defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
                self.control_group.buttons()[0].setChecked(True)
                return
        if not self.ec.set_session_follow(not dry) and not dry:
            self.control_group.buttons()[0].setChecked(True)
            MessageDialog.warning(self, "风扇调度", self.ec.probe_msg)
            return
        if not dry:
            self.cfg.set(True, "control", "write_enabled", save=False)
        self.cfg.set(dry, "control", "dry_run")
        if dry:
            for choice in self.control_group.buttons():
                choice.setEnabled(False)
            # restore_auto 等待当前写入结束，再确认是否需要交还。
            self.run_io(self.ec.restore_auto, self.report_restore)
        self.update_status()

    def report_restore(self, ok):
        for choice in self.control_group.buttons():
            choice.setEnabled(True)
        self.control_group.buttons()[1].setEnabled(ok and self.ec.can_control)
        if ok:
            self.feedback.setText("已交还风扇控制权")
        else:
            MessageDialog.warning(self, "风扇恢复未确认", "请查看运行日志，确认本机是否已恢复自动调度。")

    def performance_settings(self):
        frame, box = card("性能联动")
        for key, text in (("enabled", "监测电源方案"), ("auto_fan", "随电源方案切换风扇曲线"),
                          ("auto_ac", "拔电切办公，插电恢复"),
                          ("ec_switch", "固件功耗联动（手动确认）")):
            checked = Switch()
            checked.setAccessibleName(text)
            available = key != "ec_switch" or qdeck_hardware.GmWmiSensors.CODE_MODE in self.device_profile.firmware_writes
            checked.setEnabled(available)
            checked.setChecked(available and self.cfg.get("perf_mode", key))
            if not available:
                checked.setToolTip(self.device_profile.status)
            checked.toggled.connect(lambda value, key=key: self.cfg.set(value, "perf_mode", key))
            setting_row(box, text, checked, last=key == "ec_switch")
        return frame

    def current_performance(self):
        if self.options.sim or self.options.benchmark:
            return ""
        return qdeck_windows.perf_mode_of_scheme(qdeck_windows.active_power_scheme())

    def show_performance(self, key):
        for value, choice in self.performance_buttons.items():
            choice.setChecked(value == key)
        info = qdeck_windows.PERF_MODE_INFO.get(key)
        self.performance_text.setText(
            f"当前电源方案 · {info[0]}" if info else "当前使用其他电源方案")

    def firmware_backend(self):
        if (qdeck_hardware.GmWmiSensors.CODE_MODE not in self.device_profile.firmware_writes
                or self.options.dry_run or self.quitting
                or getattr(self.worker, "ec_fused", False)
                or not self.cfg.get("perf_mode", "ec_switch", default=False)):
            return None
        source = getattr(getattr(self.worker, "sensors", None), "primary", None)
        return source if isinstance(source, qdeck_hardware.GmWmiSensors) and source.can_set_power_mode else None

    def apply_performance(self, key, *, manual=True):
        current = self.current_performance()
        self.show_performance(current)
        if self.quitting or self.performance_pending:
            return
        if self.options.sim or self.options.benchmark:
            MessageDialog.information(self, "性能模式", "当前会话无法切换系统性能模式。")
            return
        source = self.firmware_backend() if manual else None
        if source is None and key == current:
            return
        name = qdeck_windows.PERF_MODE_INFO[key][0]
        if key in qdeck_windows.BATTERY_BLOCKED_MODES and qdeck_windows.on_battery():
            if manual:
                MessageDialog.warning(self, "性能模式", f"「{name}」需要连接电源。")
            return
        if source is not None and MessageDialog.question(
                self, "切换性能模式", f"切换到「{name}」并写入固件功耗档位？",
                defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
            return
        if self.cpu_pl1_test is not None:
            self.cpu_pl1_test.cancel()
        self.performance_pending = True
        self.run_io(lambda: self.switch_performance(key, source),
                    lambda result: self.performance_finished(result, name, manual, source is not None))

    def switch_performance(self, key, source):
        needs_ac = key in qdeck_windows.BATTERY_BLOCKED_MODES
        if needs_ac and qdeck_windows.on_battery():
            return False, "切换前已断开电源。"
        if key != self.current_performance() and not qdeck_windows.set_active_power_scheme(qdeck_windows.PERF_MODE_INFO[key][1]):
            return False, "系统未能切换电源方案。请确认已安装 ControlCenter 的电源方案。"
        if source is None:
            return True, ""
        cancelled = "电源方案已切换。运行状态已变化，固件功耗联动已取消。"
        if self.firmware_backend() is not source:
            return True, cancelled
        if (source.support_new_power_mode() or 0) < 262:
            return True, "电源方案已切换。当前固件不支持 EC 功耗联动。"
        if self.firmware_backend() is not source or (needs_ac and qdeck_windows.on_battery()):
            return True, cancelled
        number = qdeck_windows.PERF_EC_MODE[key]
        ok, detail = source.set_power_mode(number)
        if not ok:
            return True, f"电源方案已切换。EC 功耗联动失败。\n{detail}"
        if not qdeck_windows.set_control_center_mode(number, allow_fallback=not source.profile.probe_firmware_identity):
            return True, "已读回固件功耗档位。ControlCenter 未能保存该档位，可能恢复原设置。"
        return True, ""

    def performance_finished(self, result, name, manual, firmware):
        self.performance_pending = False
        ok, message = result
        self.show_performance(self.current_performance())
        self.next_perf = 0
        if message and manual:
            MessageDialog.warning(self, "性能模式", message)
        elif ok:
            label = "固件功耗档位" if firmware else "电源方案"
            self.feedback.setText(f"{label}已切换到「{name}」")

    def update_performance(self):
        if self.options.sim or self.options.benchmark or self.performance_pending:
            return
        now = time.monotonic()
        if now < self.next_perf:
            return
        self.next_perf = now + 3
        cfg = self.cfg.data["perf_mode"]
        scheme = self.current_performance()
        self.show_performance(scheme)
        ac = qdeck_power.ac_line_status() if cfg.get("auto_ac") else None
        if ac in (0, 1) and ac != self.power_source:
            self.power_source = ac
            if ac == 0 and scheme in qdeck_windows.BATTERY_BLOCKED_MODES:
                self.previous_scheme = scheme
                self.apply_performance("PowerSaving", manual=False)
            elif ac == 1 and self.previous_scheme:
                target, self.previous_scheme = self.previous_scheme, ""
                self.apply_performance(target, manual=False)
        before, self.previous_perf = self.previous_perf, scheme
        info = qdeck_windows.PERF_MODE_INFO.get(scheme)
        if before is not None and scheme != before and info and cfg.get("enabled") and cfg.get("auto_fan"):
            mode = cfg.get("map", {}).get(scheme, info[2])
            if mode in qdeck_config.MODE_ORDER:
                self.select_mode(mode)

    def timing_settings(self):
        frame = QWidget()
        box = QVBoxLayout(frame)
        box.setContentsMargins(0, 0, 0, 0)
        sampling, sampling_rows = card("采样与写入")
        protection, protection_rows = card("EC 保护")
        for name, text, low, high, step in (
            ("poll_ms", "采样间隔（毫秒）", 500, 10000, 250),
            ("hysteresis_pct", "写入死区（%）", 0, 20, 1),
            ("ec_fuse_count", "熔断事件阈值", 1, 30, 1),
            ("ec_fuse_window_min", "熔断窗口（分钟）", 1, 1440, 1),
        ):
            control = QSpinBox(minimum=low, maximum=high, singleStep=step)
            control.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            control.setMinimumWidth(90)
            control.setValue(self.cfg.get("control", name))
            control.editingFinished.connect(lambda name=name, widget=control:
                                            self.change_ec_setting(name, widget.value()))
            if name == "poll_ms":
                reset = button("机型默认", lambda checked=False, widget=control: self.use_default_sampling(widget))
                reset.setToolTip(f"应用 {self.device_profile.default_poll_ms} 毫秒采样间隔")
                setting_row(sampling_rows, text, control, reset)
            else:
                setting_row(protection_rows if name.startswith("ec_fuse") else sampling_rows, text, control)
        gap = QDoubleSpinBox(minimum=0.5, maximum=60, singleStep=0.5, decimals=1)
        gap.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        gap.setMinimumWidth(90)
        gap.setValue(self.cfg.get("control", "ec_write_min_gap_s"))
        gap.editingFinished.connect(lambda: self.change_ec_setting("ec_write_min_gap_s", gap.value()))
        setting_row(sampling_rows, "最小写入间隔（秒）", gap, last=True)
        fuse = Switch()
        fuse.setChecked(self.cfg.get("control", "ec_fuse_enabled"))
        fuse.toggled.connect(lambda on: self.change_ec_setting("ec_fuse_enabled", on))
        setting_row(protection_rows, "启用 EC 故障保护", fuse, last=True)
        box.addWidget(sampling)
        box.addWidget(protection)
        return frame

    def use_default_sampling(self, control):
        interval = self.device_profile.default_poll_ms
        control.setValue(interval)
        self.change_ec_setting("poll_ms", interval)

    def change_ec_setting(self, key, value):
        previous = self.cfg.get("control", key)
        if previous != value:
            self.cfg.set(value, "control", key)
            qdeck_data.Log.write(f"[ec] 设置 {key}: {previous} → {value} · {qdeck_ec.ec_timing_text(self.cfg)}")

    def peripherals_page(self):
        page, layout = scroll_page()
        layout.addWidget(label("外设", "title"))
        frame = QFrame()
        frame.setProperty("card", True)
        frame.setMaximumWidth(720)
        strip = QHBoxLayout(frame)
        strip.setContentsMargins(5, 5, 5, 5)
        strip.setSpacing(2)
        self.peripheral_controls = {}
        self.next_peripheral_check = 0.0
        for key, title, change, settings in (("touchpad", "触摸板", self.toggle_touchpad, "devices-touchpad"),
                                              ("camera", "内置摄像头", self.toggle_camera, "camera")):
            self.add_peripheral_controls(strip, key, title, change, settings)
        controls = QHBoxLayout()
        controls.addStretch(1)
        controls.addWidget(frame, 4)
        controls.addStretch(1)
        layout.addLayout(controls)
        layout.addWidget(self.light_settings())
        layout.addWidget(self.key_settings())
        layout.addStretch()
        return page

    def key_settings(self):
        frame, box = card("按键屏蔽")
        for key, caption, _ in qdeck_windows.KEY_BLOCK_ITEMS:
            check = Switch(caption)
            check.setChecked(self.cfg.get("keys", key))
            check.toggled.connect(lambda value, key=key: self.cfg.set(value, "keys", key))
            box.addWidget(check)
        startup = Switch("启动时启用")
        startup.setChecked(self.cfg.get("keys", "block_on_start"))
        startup.toggled.connect(lambda value: self.cfg.set(value, "keys", "block_on_start"))
        box.addWidget(startup)
        row(box, button("启用 / 停用", self.toggle_keyblock))
        return frame

    def add_peripheral_controls(self, strip, key, title, change, settings_page):
        simulated = self.options.sim or self.options.benchmark
        toggle = PeripheralControl(key, f"{title}开关")
        toggle.clicked.connect(change)
        toggle.setEnabled(False)
        toggle.set_state(None, False, "模拟运行" if simulated else "正在检测…")

        def open_settings():
            try:
                os.startfile(f"ms-settings:{settings_page}")
            except OSError:
                self.show_toast(f"无法打开 Windows {title}设置")

        settings = PeripheralControl(key, f"打开 Windows {title}设置", settings=True)
        settings.clicked.connect(open_settings)
        settings.setEnabled(not simulated)
        for control in (toggle, settings):
            if strip.count():
                line = QFrame()
                line.setProperty("peripheralDivider", True)
                line.setFixedWidth(1)
                strip.addWidget(line)
            strip.addWidget(control, 1)
        self.peripheral_controls[key] = toggle

    def refresh_peripherals(self, *, force=False):
        if not hasattr(self, "peripheral_controls") or self.options.sim or self.options.benchmark:
            return
        now = time.monotonic()
        if not force and now < self.next_peripheral_check:
            return
        self.next_peripheral_check = now + 1
        for key, toggle in self.peripheral_controls.items():
            if not toggle.isVisible():
                continue
            if key == "camera":
                camera = built_in_camera()
                enabled, message = camera.enabled, camera.message
                pending, allowed = self.camera_pending, not self.options.dry_run
            else:
                enabled, message = qdeck_windows.touchpad_enabled(), "状态不可用"
                pending, allowed = self.touchpad_target is not None, True
            caption = message if enabled is None else "已开启" if enabled else "已关闭"
            toggle.set_state(enabled, pending, "正在切换…" if pending else caption)
            toggle.setEnabled(enabled is not None and not pending and allowed)

    def toggle_touchpad(self):
        if self.quitting or self.options.sim or self.options.benchmark or self.touchpad_target is not None:
            return
        current = qdeck_windows.touchpad_enabled()
        if current is None or not qdeck_windows.send_touchpad_shortcut():
            self.show_toast("无法切换触摸板", icon="touchpad")
            return
        self.touchpad_target = not current
        self.refresh_peripherals(force=True)
        deadline = time.monotonic() + 1.5

        def check():
            if self.quitting:
                return
            target = self.touchpad_target
            confirmed = qdeck_windows.touchpad_enabled() is target
            if not confirmed and time.monotonic() < deadline:
                QTimer.singleShot(90, self, check)
                return
            self.touchpad_target = None
            self.refresh_peripherals(force=True)
            state = "开启" if target else "关闭"
            self.show_toast(f"触摸板已{state}" if confirmed else "Windows 未确认触摸板状态已切换",
                            icon="touchpad")

        QTimer.singleShot(90, self, check)

    def toggle_camera(self):
        if (self.quitting or self.options.sim or self.options.benchmark or self.options.dry_run
                or self.camera_pending):
            return
        current = built_in_camera()
        if current.enabled is None:
            self.show_toast(current.message, icon="camera")
            return
        target = not current.enabled
        self.camera_pending = True
        self.refresh_peripherals(force=True)

        def change():
            try:
                return set_camera_enabled(current.instance, target)[1]
            except Exception:
                qdeck_data.Log.exception("camera/toggle")
                return "切换摄像头失败，见运行日志"

        def complete(error):
            self.camera_pending = False
            if not self.quitting:
                self.refresh_peripherals(force=True)
                state = "开启" if target else "关闭"
                self.show_toast(error or f"摄像头已{state}", icon="camera")

        self.run_io(change, complete)

    def toggle_keyblock(self):
        if self.options.sim or self.options.benchmark:
            return
        options = {} if self.keyboard.active() else self.cfg.data["keys"]
        if options and not any(options.get(key) for key, _, _ in qdeck_windows.KEY_BLOCK_ITEMS):
            options = {qdeck_windows.KEY_BLOCK_MAIN: True}
        self.keyboard.set_options(options)
        message = ("已启用按键屏蔽" if self.keyboard.active() else
                   "按键屏蔽启用失败" if options else "按键屏蔽已停用")
        self.feedback.setText(message)
        self.show_toast(message)

    def hotkey_settings(self):
        frame, box = card("全局快捷键")
        form = QFormLayout()
        editors = {}
        bindings = self.hotkey_values()
        for action, caption, _ in qdeck_windows.QT_HOTKEY_ACTIONS:
            editor = QLineEdit(bindings.get(action, ""))
            editor.setReadOnly(True)
            editor.setAccessibleName(caption)
            editor.setPlaceholderText("未设置")
            fields = QHBoxLayout()
            fields.addWidget(editor, 1)
            fields.addWidget(button("录制", lambda checked=False, editor=editor, caption=caption:
                                    self.record_hotkey(editor, caption)))
            clear = button("清除", editor.clear)
            clear.setEnabled(bool(editor.text()))
            editor.textChanged.connect(lambda text, clear=clear: clear.setEnabled(bool(text)))
            fields.addWidget(clear)
            form.addRow(caption, fields)
            editors[action] = editor
        box.addLayout(form)
        enabled = Switch("启用快捷键")
        enabled.setChecked(self.cfg.get("hotkeys", "enabled"))
        box.addWidget(enabled)
        status = label("", "muted")
        box.addWidget(status)
        captions = {action: text for action, text, _ in qdeck_windows.QT_HOTKEY_ACTIONS}

        def report():
            count = len(self.hotkeys.active_binds())
            message = f"已注册 {count} 个快捷键" if count else "当前没有已注册的快捷键"
            if self.hotkeys.errors:
                message += f" · {len(self.hotkeys.errors)} 个注册失败"
            status.setText(message)

        def apply():
            values = {key: edit.text().strip() for key, edit in editors.items()}
            seen = {}
            for key, value in values.items():
                if not value:
                    continue
                shortcut = qdeck_windows.parse_hotkey(value)
                if not shortcut[1]:
                    MessageDialog.warning(self, "全局快捷键", f"「{captions[key]}」的组合键格式无效。")
                    return
                if shortcut in seen:
                    MessageDialog.warning(self, "全局快捷键",
                                        f"「{captions[key]}」和「{captions[seen[shortcut]]}」使用了同一组合键。")
                    return
                seen[shortcut] = key
            values["enabled"] = enabled.isChecked()
            self.cfg.set({**self.hotkey_values(), **values}, "hotkeys")
            if not self.options.sim and not self.options.benchmark:
                failures = self.register_hotkeys()
                report()
                if failures:
                    detail = "\n".join(f"{captions[key]}  {text}  {reason}" for key, text, reason in failures)
                    MessageDialog.warning(self, "快捷键注册失败", detail)
                elif self.hotkeys.active_binds():
                    self.show_toast("全局快捷键已应用。")

        report()
        row(box, button("应用快捷键", apply, primary=True))
        return frame

    def hotkey_values(self):
        values = dict(self.cfg.get("hotkeys", default={}))
        if "toggle_fullscreen" not in values and not values.get("toggle_window"):
            values["toggle_window"] = values.get("minimize_tray", "")
        return values

    def register_hotkeys(self):
        values = self.hotkey_values()
        return self.hotkeys.apply(values, values.get("enabled", True))

    def record_hotkey(self, editor, caption):
        dialog = HotkeyRecorder(self, caption)
        restore = bool(self.hotkeys.active_binds())
        if restore:
            self.hotkeys.stop()
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                editor.setText(dialog.value)
        finally:
            if restore:
                self.register_hotkeys()
            dialog.deleteLater()

    def startup_settings(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        frame, box = card("QDeck 开机自启")
        layout.addWidget(frame)
        self.startup_state = label("正在读取…", "muted")
        self.startup_state.setWordWrap(True)
        box.addWidget(self.startup_state)
        self.startup_enable = button("启用", lambda: self.configure_startup(True))
        self.startup_disable = button("停用", lambda: self.configure_startup(False))
        row(box, self.startup_enable, self.startup_disable,
            button("任务计划程序", lambda: os.startfile("taskschd.msc")))
        if self.options.sim or self.options.benchmark:
            self.startup_state.setText("当前会话为只读")
            self.startup_enable.setEnabled(False)
            self.startup_disable.setEnabled(False)
        else:
            self.startup_job("query")
            if qdeck_windows.official_cc_driver():
                layout.addWidget(self.official_startup_settings())
        return page

    def official_startup_settings(self):
        frame, box = card("官方 ControlCenter")
        self.official_startup_state = label("", "muted")
        box.addWidget(self.official_startup_state)
        self.official_disable = button("关闭开机自启", lambda: self.configure_official_startup(False))
        self.official_restore = button("恢复开机自启", lambda: self.configure_official_startup(True))
        row(box, self.official_disable, self.official_restore)
        self.refresh_official_startup()
        return frame

    def refresh_official_startup(self):
        self.official_disable.setEnabled(False)
        self.official_restore.setEnabled(False)
        self.official_startup_state.setText("正在读取官方登录任务…")

        def completed(result):
            enabled, detail = result
            if enabled is None:
                self.official_startup_state.setText(detail)
            else:
                state = "已启用" if enabled else "已停用"
                self.official_startup_state.setText(f"官方登录任务 · {state}")
            self.official_disable.setEnabled(not self.options.dry_run and enabled is True)
            self.official_restore.setEnabled(not self.options.dry_run and enabled is False)

        self.run_io(qdeck_windows.official_cc_startup_state, completed)

    def configure_official_startup(self, automatic):
        if self.options.dry_run or self.quitting:
            return
        if not automatic and MessageDialog.question(
                self, "关闭官方控制台自启",
                "停用官方 ControlCenter 的登录和解锁启动任务？已打开的托盘将在退出或注销时关闭。",
                defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
            return
        self.official_disable.setEnabled(False)
        self.official_restore.setEnabled(False)
        self.official_startup_state.setText("正在修改官方登录任务…")

        def completed(result):
            ok, detail = result
            self.refresh_official_startup()
            if not ok:
                self.curve_notice("官方控制台自启", detail)

        self.run_io(lambda: qdeck_windows.set_official_cc_startup(automatic), completed)

    def configure_startup(self, enabled):
        if not (self.options.sim or self.options.benchmark or self.quitting):
            self.startup_job("enable" if enabled else "disable")

    def startup_job(self, operation):
        program = Path(sys.executable)
        args = ["--tray"]
        if not getattr(sys, "frozen", False):
            args.insert(0, str(Path(__file__).resolve()))
            if program.with_name("pythonw.exe").is_file():
                program = program.with_name("pythonw.exe")
        command_args = subprocess.list2cmdline(args)
        self.startup_enable.setEnabled(False)
        self.startup_disable.setEnabled(False)
        self.startup_state.setText("正在读取登录任务…" if operation == "query" else "正在更新登录任务…")

        def completed(result):
            state, detail = result
            captions = {
                "enabled": "已启用 · 登录后启动到托盘",
                "disabled": "已停用",
                "missing": "未启用",
                "outdated": "自启仍指向旧版或旧位置，点击「启用」可更新",
                "stale": "自启目标文件已找不到。可停用，或点击「启用」更新到当前版本。",
            }
            self.startup_state.setText(captions.get(state, detail))
            self.startup_enable.setEnabled(state not in {"enabled", "conflict"})
            self.startup_disable.setEnabled(state not in {"missing", "disabled", "conflict"})
            if state == "error" and operation != "query":
                self.curve_notice("QDeck 开机自启", detail)

        self.run_io(lambda: qdeck_windows.qdeck_startup(str(program), command_args, operation), completed)

    def data_settings(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        frame, box = card("数据文件夹")
        layout.addWidget(frame)
        config_path = Path(self.cfg.path).absolute()
        path = label(str(config_path), "muted")
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        box.addWidget(path)
        row(box, button("打开配置文件夹", lambda: self.open_config_folder(config_path.parent)),
            button("打开数据目录", lambda: self.open_config_folder(Path(qdeck_data.app_data_dir()))))
        move = button("搬家…", self.choose_data_folder)
        reset = button("恢复默认目录", lambda: self.confirm_data_move(Path(qdeck_data.default_data_dir())))
        move.setEnabled(self.options.config is None)
        reset.setEnabled(self.options.config is None and bool(qdeck_data.get_custom_data_dir())
                         and Path(qdeck_data.app_data_dir()).resolve() != Path(qdeck_data.default_data_dir()).resolve())
        row(box, move, reset)

        frame, box = card("日志与诊断")
        layout.addWidget(frame)
        self.ec_summary = label("", "muted")
        self.ec_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ec_summary.setWordWrap(True)
        box.addWidget(self.ec_summary)
        self.refresh_ec_summary()
        row(box, button("EC 诊断", self.show_ec_diagnostics),
            button("打开日志", self.open_log),
            button("导出诊断报告…", self.export_diagnostics),
            button("清理日志…", self.clear_data_logs))
        return page

    def open_config_folder(self, folder):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as error:
            MessageDialog.warning(self, "无法打开配置文件夹", str(error))

    def choose_data_folder(self):
        folder = dialog_file(self, "选择 QDeck 数据目录", qdeck_data.app_data_dir(), folder=True)
        if folder:
            self.confirm_data_move(Path(folder))

    def confirm_data_move(self, folder):
        if self.quitting or self.data_destination is not None:
            return
        try:
            folder = folder.resolve()
            if folder == Path(qdeck_data.app_data_dir()).resolve():
                return
        except OSError as error:
            MessageDialog.warning(self, "无法读取目录", str(error))
            return
        answer = MessageDialog.question(
            self, "搬家并退出 QDeck",
            f"将配置、日志、字体、图标和备份复制到\n{folder}\n\n"
            "同名文件会使用当前目录的版本，原目录会保留。完成后 QDeck 会退出。",
            defaultButton=MessageDialog.StandardButton.No)
        if answer == MessageDialog.StandardButton.Yes:
            self.data_destination = folder
            self.setEnabled(False)
            self.shutdown()

    def clear_data_logs(self):
        answer = MessageDialog.question(
            self, "清理日志", "删除当前和历史运行日志？",
            defaultButton=MessageDialog.StandardButton.No)
        if answer == MessageDialog.StandardButton.Yes:
            self.run_io(qdeck_data.Log.clear_files, self.show_log_cleanup_result)

    def show_log_cleanup_result(self, result):
        removed, failed = result
        if failed:
            MessageDialog.warning(self, "部分日志清理失败", f"已清理 {removed} 个日志，{failed} 个文件无法删除。")
        else:
            self.feedback.setText(f"已清理 {removed} 个日志" if removed else "没有可清理的日志")

    def memory_settings(self):
        frame, box = card("QDeck 进程占用")
        self.process_memory = label("", "muted")
        box.addWidget(self.process_memory)
        self.refresh_process_memory()
        row(box, button("刷新", self.refresh_process_memory),
            button("整理工作集", self.trim_memory_now))
        startup = Switch("启动后整理一次")
        startup.setChecked(self.cfg.get("mem", "trim_on_start", default=False))
        startup.toggled.connect(lambda checked: self.cfg.set(checked, "mem", "trim_on_start"))
        box.addWidget(startup)
        hint = label("整理后，程序需要的内存页会按需重新载入。", "muted")
        hint.setWordWrap(True)
        box.addWidget(hint)
        return frame

    def refresh_process_memory(self):
        working_set, private_commit = qdeck_diagnostics.process_memory_mb()
        self.process_memory.setText(f"工作集  {working_set:.1f} MiB\n私有提交  {private_commit:.1f} MiB"
                                    if working_set else "暂时无法读取进程占用")

    def trim_memory_now(self):
        def completed(result):
            before, after = result
            self.refresh_process_memory()
            if after:
                self.feedback.setText(f"工作集 {before:.1f} → {after:.1f} MiB")
            else:
                MessageDialog.warning(self, "整理失败", "Windows 未能整理 QDeck 工作集。")

        self.run_io(qdeck_diagnostics.trim_working_set, completed)

    def auto_trim_memory(self):
        if not self.quitting and self.cfg.get("mem", "trim_on_start", default=False):
            self.run_io(qdeck_diagnostics.trim_working_set,
                        lambda _result: self.refresh_process_memory() if hasattr(self, "process_memory") else None)

    def refresh_ec_summary(self):
        summaries = [getattr(self, "ec_summary", None)]
        if self.ec_dialog is not None and self.ec_dialog.isVisible():
            summaries.append(self.ec_dialog.status)
        if not any(summaries):
            return
        if self.options.sim or self.options.benchmark:
            os_status = "Windows 事件日志 · 模拟运行"
        elif self.acpi_access is False:
            os_status = "Windows 事件日志读取失败"
        elif self.acpi_access is None:
            os_status = "等待检查 Windows 事件日志"
        else:
            os_status = f"ACPI 13 超时 · 本次监测 {self.acpi_timeouts} 次"
        if self.acpi_last_timeout_at is not None:
            recent = datetime.fromtimestamp(self.acpi_last_timeout_at)
            os_status += f" · 最近 {recent:%Y-%m-%d %H:%M:%S}"
        lines = [os_status]
        if self.ec:
            lines.append(f"EC 工具 · 读取失败 {self.ec.read_fail_count} 次，写入失败 {self.ec.fail_count} 次")
            if self.ec.last_probe_failure:
                stamp, operation, reg, source, detail = self.ec.last_probe_failure
                lines.append(f"{stamp:%m-%d %H:%M:%S}  {operation} {reg} · {source} · {detail}")
        if getattr(self.worker, "ec_fused", False):
            result = getattr(self.worker, "ec_fuse_result", None)
            state = "恢复未确认" if result is False else "已恢复自动调度" if result else "正在交还控制权"
            lines.append(f"EC 保护 · {state}")
        text = "\n".join(lines)
        for summary in summaries:
            if summary is not None and summary.text() != text:
                summary.setText(text)

    def open_log(self):
        path = qdeck_data.log_path()
        if os.path.isfile(path):
            os.startfile(path)
        else:
            self.feedback.setText("暂无运行日志")

    def export_diagnostics(self):
        path = dialog_file(self, "导出诊断报告", "QDeck-diagnostics.txt", "文本 (*.txt)", save=True)
        if not path:
            return
        if self.options.sim or self.options.benchmark:
            Path(path).write_text(f"QDeck {APP_VERSION} · 模拟诊断\n", encoding="utf-8")
            return
        self.run_io(lambda: Path(path).write_text(qdeck_diagnostics.build_diagnostic_report(
            self, version=APP_VERSION, probe_buffer=False), encoding="utf-8"),
                    lambda _result: self.feedback.setText("诊断报告已导出"))

    def export_adaptation(self):
        path = dialog_file(self.device_dialog or self, "导出机型适配包", "QDeck-adaptation.json", "JSON (*.json)", save=True)
        if not path:
            return

        def save():
            report = qdeck_diagnostics.build_adaptation_report(self, version=APP_VERSION)
            Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        self.run_io(save, lambda _result: self.feedback.setText("机型适配包已导出"))

    def about_settings(self):
        from PySide6.QtNetwork import (
            QNetworkAccessManager, QNetworkProxyFactory, QNetworkProxyQuery, QNetworkReply,
            QNetworkRequest,
        )
        from qdeck_contact import CONTACT_EMAIL, ContactDialog
        from qdeck_updates import LATEST_RELEASE_API, RELEASES_URL, SETUP_NAME, installed_build, newer_release, release_setup

        frame, box = card(f"QDeck {APP_VERSION}")
        box.addWidget(label("广达第三方控制台", "muted"))
        status = label("", "muted")
        status.setWordWrap(True)
        network = QNetworkAccessManager(frame)
        asset = None

        def contact():
            ContactDialog(self, version=APP_VERSION, model=self.model, board=self.device_profile.board).exec()

        def open_release():
            tag = release.property("tag")
            page = f"{RELEASES_URL}/tag/{tag}" if tag else RELEASES_URL
            if not QDesktopServices.openUrl(QUrl(page)):
                status.setText("无法打开浏览器。")

        def finished(reply):
            nonlocal asset
            code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            error = reply.error()
            rate_limited = code == 429 or (code == 403 and reply.rawHeader("X-RateLimit-Remaining") == b"0")
            body = bytes(reply.readAll())
            reply.deleteLater()
            check.setEnabled(True)
            if error != QNetworkReply.NetworkError.NoError:
                qdeck_data.Log.write(f"[update] GitHub HTTP {code or '—'} · {error.name}")
                if code == 404:
                    status.setText("GitHub 暂无可读取的公开发布。")
                elif rate_limited:
                    status.setText("GitHub 请求次数已达上限，可打开发布页查看版本。")
                elif code:
                    status.setText(f"GitHub 返回 HTTP {code}，可打开发布页查看版本。")
                elif error in (QNetworkReply.NetworkError.TimeoutError,
                               QNetworkReply.NetworkError.OperationCanceledError):
                    status.setText("连接 GitHub 超时，可打开发布页查看版本。")
                elif error == QNetworkReply.NetworkError.SslHandshakeFailedError:
                    status.setText("GitHub 安全连接建立失败，可打开发布页查看版本。")
                else:
                    status.setText("无法连接 GitHub，可打开发布页查看版本。")
                return
            try:
                tag = newer_release(body, APP_VERSION)
                asset = release_setup(body, tag) if tag else None
            except ValueError:
                status.setText("无法识别 GitHub 返回的版本信息。")
                return
            status.setText(f"发现新版 {tag.removeprefix('v')}" if tag else "当前已是最新正式版。")
            if tag:
                release.setProperty("tag", tag)
                release.setText("查看新版")
                install.setVisible(bool(asset and installed_build() and not (self.options.sim or self.options.benchmark)))

        def request_for(url):
            proxies = QNetworkProxyFactory.systemProxyForQuery(QNetworkProxyQuery(url))
            if proxies:
                network.setProxy(proxies[0])
            request = QNetworkRequest(url)
            request.setRawHeader(b"User-Agent", b"QDeck")
            return request

        def check_for_updates():
            check.setEnabled(False)
            release.setProperty("tag", None)
            release.setText("打开发布页")
            install.hide()
            status.setText("正在检查 GitHub 发布…")
            request = request_for(QUrl(LATEST_RELEASE_API))
            request.setRawHeader(b"Accept", b"application/vnd.github+json")
            request.setTransferTimeout(15000)
            request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                 QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
            reply = network.get(request)
            reply.finished.connect(lambda: finished(reply))

        def install_update():
            if not asset or self.quitting or self.update_installer is not None or not installed_build():
                return
            directory = Path(os.environ.get("LOCALAPPDATA") or qdeck_data.app_data_dir()) / "QDeck" / "updates"
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError:
                status.setText("无法创建更新目录。可从发布页下载安装包。")
                return
            destination = directory / SETUP_NAME
            output = QSaveFile(str(destination), frame)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                output.deleteLater()
                status.setText("无法写入更新目录。可从发布页下载安装包。")
                return
            check.setEnabled(False)
            install.setEnabled(False)
            status.setText("正在下载更新…")
            candidate = asset
            digest = hashlib.sha256()
            received = 0
            valid = True
            request = request_for(QUrl(candidate.url))
            request.setTransferTimeout(30_000)
            request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                 QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
            reply = network.get(request)
            reply.setReadBufferSize(256 * 1024)

            def read_chunk():
                nonlocal received, valid
                if not valid:
                    return
                chunk = reply.readAll()
                received += chunk.size()
                if received > candidate.size or output.write(chunk) != chunk.size():
                    valid = False
                    reply.abort()
                    return
                digest.update(bytes(chunk))
                status.setText(f"正在下载更新… {received * 100 // candidate.size}%")

            def complete_download():
                read_chunk()
                success = (valid and reply.error() == QNetworkReply.NetworkError.NoError
                           and received == candidate.size and digest.hexdigest() == candidate.sha256
                           and output.commit())
                if not success:
                    output.cancelWriting()
                    qdeck_data.Log.write(f"[update] {received}/{candidate.size} B · {reply.error().name} · 校验或下载未完成")
                reply.deleteLater()
                output.deleteLater()
                check.setEnabled(True)
                install.setEnabled(True)
                if success and not self.quitting and self.data_destination is None:
                    status.setText("下载并校验完成，正在退出以安装更新…")
                    self.update_installer = destination
                    self.shutdown()
                elif not success:
                    status.setText("下载或校验失败。可以重试，或打开发布页。")

            reply.readyRead.connect(read_chunk)
            reply.finished.connect(complete_download)

        check = button("检查更新", check_for_updates)
        release = button("打开发布页", open_release)
        install = button("立即更新", install_update)
        install.setToolTip("下载并核验安装包后，QDeck 会退出并原地升级。")
        email = button("联系作者", contact)
        email.setToolTip(CONTACT_EMAIL)
        row(box, check, install, release, email)
        install.hide()
        box.addWidget(status)
        return frame

    def help_page(self):
        page, main = scroll_page()
        main.addWidget(label("使用说明", "title"))
        for title, description in (
            ("风扇调度", "只读监控保留本机调度。跟随曲线按当前模式调节风扇。"),
            ("编辑曲线", "切到自定义模式后，拖动控制点。点击空白处加点，右键删除。"),
            ("历史监控", "点击时间范围查看曲线。导出的 CSV 包含本次运行采样。"),
            ("EC 故障", "控制失败时，到设置的「数据与诊断」查看日志或导出报告。"),
        ):
            frame, box = card(title)
            box.addWidget(label(description, "muted"))
            main.addWidget(frame)
        main.addStretch()
        return page


def benchmark(window, report):
    began = time.monotonic()
    app = QApplication.instance()
    results = {"window": {}, "tray": {}}
    state = "window"
    visited = False
    timer = QTimer(window, interval=250)

    def sample():
        nonlocal state, visited
        elapsed = time.monotonic() - began
        for key, value in qdeck_diagnostics.process_memory_counts().items():
            results[state][key] = max(results[state].get(key, 0), value)
        if elapsed >= 8 and not visited:
            visited = True
            for page in range(len(window.builders)):
                window.goto(page)
                app.processEvents()
            window.goto(SETTINGS)
            for page in range(len(window.setting_builders)):
                window.select_setting(page)
                app.processEvents()
            window.select_setting(1)
            window.toggle_theme()
            window.goto(OVERVIEW)
        if elapsed >= 14 and state == "window":
            state = "tray"
            window.hide()
        if elapsed < 24:
            return
        timer.stop()
        payload = {"version": APP_VERSION, "limit_bytes": 100_000_000, "peaks_bytes": results,
                   "tray_available": window.tray is not None,
                   "sample_ok": bool(window.worker and window.worker.latest.get("ok")),
                   "sensor": window.worker.status if window.worker else "未初始化"}
        payload["under_limit"] = all(
            phase.get("working_set", float("inf")) <= payload["limit_bytes"] for phase in results.values())
        report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        window.shutdown()

    timer.timeout.connect(sample)
    timer.start()


def arguments(argv):
    parser = argparse.ArgumentParser(description=f"QDeck {APP_VERSION}")
    parser.add_argument("--sim", action="store_true")
    parser.add_argument("--dry-run", "--dryrun", action="store_true")
    parser.add_argument("--no-elevate", action="store_true")
    parser.add_argument("--tray", "--startup", action="store_true")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--memory-report", type=Path)
    parser.add_argument("--cpu-pl1-worker", nargs=3, help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv=None):
    options = arguments(argv)
    if options.cpu_pl1_worker:
        watts, seconds, directory = options.cpu_pl1_worker
        if not qdeck_cpu_pl1_test.enabled() or not (watts.isdecimal() and seconds.isdecimal()):
            return 2
        return qdeck_cpu_pl1_test.run_worker(int(watts), int(seconds), Path(directory))
    if options.benchmark and options.config is None:
        raise SystemExit("--benchmark requires --config")
    if options.memory_report and not options.benchmark:
        raise SystemExit("--memory-report requires --benchmark")
    options.dry_run |= options.sim or options.no_elevate or options.benchmark
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if not options.dry_run and not qdeck_windows.is_admin():
        qdeck_windows.elevate_and_exit()
        options.dry_run = True
    app = QApplication([sys.argv[0]])
    app.setStyle("Fusion")
    QPixmapCache.setCacheLimit(128)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("QDeck")
    app.setApplicationVersion(APP_VERSION)
    if not options.benchmark and not options.sim and not qdeck_windows.acquire_single_instance():
        qdeck_windows.signal_existing_instance()
        return 0
    profile = qdeck_hardware.device_profile()
    cfg = qdeck_config.ConfigStore(str(options.config) if options.config else qdeck_data.config_path(),
                                 default_poll_ms=profile.default_poll_ms,
                                 reset_legacy_follow=profile.register_firmware_identity is not None)
    if options.dry_run:
        cfg.data["control"]["dry_run"] = True
        cfg.data["control"]["read_ec_in_readonly"] = False
    imported = cfg.get("ui", "font_file", default="")
    if imported and Path(imported).name == imported:
        directory = qdeck_data.active_fonts_dir(cfg.get("font_dir"), create=False)
        QFontDatabase.addApplicationFont(str(Path(directory, imported)))
    window = Window(cfg, options)
    stopped = threading.Event()
    if not options.benchmark and not options.sim:
        threading.Thread(target=qdeck_windows.wait_show_requests, args=(window.activation.emit, stopped.is_set),
                         daemon=True, name="instance-notifier").start()
    if not options.tray or not window.tray:
        window.show()
    else:
        window.minimize_to_tray()
    if options.memory_report:
        benchmark(window, options.memory_report)
    app.aboutToQuit.connect(stopped.set)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
