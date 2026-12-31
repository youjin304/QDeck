"""QDeck desktop frontend."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

APP_VERSION = "5.37.2"


def arguments(argv):
    parser = argparse.ArgumentParser(description=f"QDeck {APP_VERSION}")
    parser.add_argument("--sim", action="store_true")
    keyboard = parser.add_mutually_exclusive_group()
    keyboard.add_argument("--keyboard", action="store_true", help="Open the keyboard controls")
    keyboard.add_argument("--keyboard-demo", action="store_true")
    keyboard.add_argument("--keyboard-check", action="store_true")
    parser.add_argument("--dry-run", "--dryrun", action="store_true")
    parser.add_argument("--no-elevate", action="store_true")
    parser.add_argument("--tray", "--startup", action="store_true")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--memory-report", type=Path)
    parser.add_argument("--cpu-pl1-worker", nargs=3, help=argparse.SUPPRESS)
    options = parser.parse_args(argv)
    if options.keyboard_demo or options.keyboard_check:
        options.sim = True
    return options


# Keep the Qt imports below the read-only tray entry point.
_startup = None
if __name__ == "__main__" and {"--tray", "--startup"}.intersection(sys.argv[1:]):
    from qdeck_tray import prepare
    _startup = prepare(arguments(None))

from PySide6.QtCore import (
    QByteArray, QEasingCurve, QEvent, QFileSystemWatcher, QParallelAnimationGroup, QPoint, QPointF, QProcess,
    QPropertyAnimation, QRect, QRegularExpression, QSignalBlocker, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontDatabase, QIcon, QKeySequence, QPainter, QPalette,
    QPen, QPixmap, QPixmapCache, QRegularExpressionValidator, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QButtonGroup, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QProgressBar, QSizePolicy,
    QScrollArea, QSlider, QSpinBox, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

import qdeck_art
import qdeck_config
import qdeck_cpu_pl1_test
import qdeck_data
import qdeck_diagnostics
import qdeck_ec
import qdeck_hardware
import qdeck_power
import qdeck_sampling
import qdeck_windows
import qdeck_tray
from qdeck_camera import built_in_camera, set_camera_enabled
from qdeck_dialogs import MessageDialog, PanelDialog, dialog_file, dialog_text
import qdeck_i18n as lang
from qdeck_desktop import DESKTOP
from qdeck_navigation import CommandPanel, Dock, Section, StatusLabel, ToolbarAction
from qdeck_power import EnergySaverNotifications
from qdeck_widgets import (
    GAP, GRID, PAGE_INSET, SECTION_GAP, UI_FONT, AnimatedMenu, BatteryIcon, ComboBox, CurvePlot,
    PerformanceButton, LightingPreview, TemperatureTrend, Navigation, OverviewIcon, PeripheralControl, Plot, Switch, TraceSwatch,
    button, card, colors, custom_icon, fade_window, glyph_icon, label, motion_enabled,
    row, setting_row, style_card, stylesheet,
)


NO_FAILURE_RESULT = object()
UI_REFRESH_MS = 300
TRAY_REFRESH_MS = 3000
TEXT_SIZES = (80, 90, 100, 110, 125, 140)
FAN_CONTROL_UNAVAILABLE = "风扇由固件调速。当前机型的写入通道尚未验证，无法启用跟随曲线。"
THEMES = (("light", "浅色"), ("dark", "深色"), ("system", "跟随系统"), ("custom", "自定义"))
OVERVIEW, FANS, PERIPHERALS, HISTORY, SETTINGS, HELP = range(6)
PAGE_IDS = dict(overview=OVERVIEW, fans=FANS, peripherals=PERIPHERALS,
                history=HISTORY, settings=SETTINGS, help=HELP)


def themed_icon(key, color):
    if key in ("keyboard","model","ec") or custom_icon(key):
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
        self.addItem(f"默认（{UI_FONT}）", "")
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


def segmented(layout, values, current, changed, *, faces=None):
    navigation = Navigation(subtle=True)
    layout.addWidget(navigation)
    group = QButtonGroup(navigation)
    for key, caption in values:
        if faces:
            widget = PerformanceButton(caption, faces[key])
            widget.setProperty("segmentFan", True)
            widget.clicked.connect(lambda checked=False, key=key: changed(key))
        else:
            widget = button(caption, lambda checked=False, key=key: changed(key))
        widget.setProperty("segment", True)
        widget.setProperty("modeKey", key)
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
    layout.setContentsMargins(0, GRID, 0, GAP)
    layout.setSpacing(SECTION_GAP)
    scroll.setWidget(body)
    scroll.viewport().setAutoFillBackground(False)
    body.setAutoFillBackground(False)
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
    sample_ready = Signal()

    def __init__(self, cfg, options, startup=None):
        super().__init__()
        self.cfg, self.options = cfg, options
        lang.load(cfg.get("ui", "language", default="system"))
        self.update_installer = None
        self.ec = self.worker = None
        self.monitor_starting = True
        self.light_panel = None
        existing = startup.worker if startup else None
        self.history = existing.history if existing else qdeck_ec.History(interval_s=cfg.get("control", "poll_ms") / 1000)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qdeck-io")
        self.jobs = []
        self.last_sample = None
        self.last_chart = None
        self.last_details = 0
        self.next_battery = 0
        self.quitting = False
        self.exit_allowed = False
        self.exit_requested = False
        self.data_destination = None
        self.fan_restore_pending = False
        self.fan_restore_confirmed = True
        self.fuse_warned = False
        self.probe_warned = False
        self.acpi_record_id = startup.record if existing else None
        self.acpi_last_timeout_at = None
        self.acpi_timeouts = 0
        self.acpi_unexpected = getattr(startup, "unexpected", 0) if existing else 0
        self.seen_timeouts = 0
        self.notices = {}
        self.acpi_access = None
        self.active_page = None
        self.ec_dialog = None
        self.device_dialog = None
        self.energy_saver = None
        self.performance_pending = False
        self.graphics_pending = False
        self.light_write_pending = False
        self.next_perf = 0
        self.previous_perf = None
        self.power_source = None
        self.cpu_pl1_test = None
        self.previous_scheme = ""
        self.restore_attempts = 0
        self.tray = None
        self.notification = None
        self.touchpad_target = None
        self.shortcut_pending = False
        self.camera_pending = False
        self.model = qdeck_hardware.system_model_name() or "机型未知"
        self.device_profile = qdeck_hardware.device_profile()
        self.keyboard = qdeck_windows.KeyBlocker()
        self.hotkeys = qdeck_windows.GlobalHotkeys(self.hotkey.emit, qdeck_windows.QT_HOTKEY_ACTIONS)
        self.compact_geometry = None
        self.restoring_compact = False
        self.window_geometry_timer = QTimer(self, interval=600, singleShot=True)
        self.window_geometry_timer.timeout.connect(self.save_window_geometry)
        self.activation.connect(self.reveal)
        self.hotkey.connect(self.on_hotkey, Qt.ConnectionType.QueuedConnection)
        self.sample_ready.connect(self.on_sample, Qt.ConnectionType.QueuedConnection)
        title = f"QDeck {APP_VERSION}"
        if getattr(sys, "_qdeck_ps2_preview", False):
            title += " · 原厂键盘预览（模拟）"
        self.setWindowTitle(f"{title} · PL1 测试版" if qdeck_cpu_pl1_test.enabled() else title)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, False)
        self.restore_window_layout()
        self.setWindowState(Qt.WindowState.WindowNoState)
        self.place_compact_window(self.geometry(), self.screen().availableGeometry())
        self.set_theme(self.cfg.get("ui", "color_mode", default="system"), persist=False)
        self.build()
        self.screen_fit = QTimer(self, singleShot=True, interval=80)
        self.screen_fit.timeout.connect(self.fit_work_area)
        app = QApplication.instance()
        for screen in app.screens():
            self.watch_screen(screen)
        app.screenAdded.connect(self.watch_screen)
        app.screenRemoved.connect(self.schedule_fit)
        lang.translate_tree(self)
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
        elif options.benchmark or options.tray:
            self.build_tray()
        self.clock = QTimer(self, interval=UI_REFRESH_MS)
        self.clock.timeout.connect(self.tick)
        self.clock.start()
        if existing:
            existing.on_sample = self.sample_ready.emit
            existing.history_only = False
            self.monitor_ready((existing.ec, existing))
            self.update_refresh_interval()
        else:
            self.run_io(self.start_monitor, self.monitor_ready, failure_result=None)

    def restore_window_layout(self):
        area = self.screen().availableGeometry()
        self.resize(min(1120, area.width() - 16), min(670, area.height() - 48))
        if self.options.sim or self.options.benchmark:
            return
        saved = self.cfg.get("window", "qt_geometry", default="")
        if isinstance(saved, str) and saved.isascii() and saved:
            if self.restoreGeometry(QByteArray.fromHex(saved.encode("ascii"))):
                return
        legacy = self.cfg.get("window", "geometry", default="")
        match = re.fullmatch(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", str(legacy))
        if match:
            width, height, x, y = (int(part.removeprefix("+")) for part in match.groups())
            screen = QApplication.screenAt(QPoint(x, y)) or self.screen()
            self.place_compact_window(QRect(x, y, width, height), screen.availableGeometry())

    def save_window_geometry(self):
        if (not self.options.sim and not self.options.benchmark and self.isVisible()
                and not self.isFullScreen() and not self.isMinimized() and not self.restoring_compact):
            self.cfg.set(bytes(self.saveGeometry().toHex()).decode("ascii"), "window", "qt_geometry")

    def moveEvent(self, event):
        super().moveEvent(event)
        self.window_geometry_timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.window_geometry_timer.start()
        if hasattr(self, "setting_rail"):
            self.fit_setting_rail()

    def fit_setting_rail(self):
        usable = self.width() - (self.rail.width() + 14 if not self.rail.isHidden() else 0)
        self.setting_rail.setFixedWidth(max(154, min(10 * PAGE_INSET, usable - 490)))

    def toggle_fullscreen(self):
        if self.restoring_compact:
            return
        if self.isFullScreen():
            self.restoring_compact = True
            self.showNormal()
            QTimer.singleShot(0, self, self.restore_compact_geometry)
        else:
            self.save_window_geometry()
            self.setMaximumSize(16777215, 16777215)
            self.compact_geometry = QRect(self.geometry())
            self.setMinimumSize(0, 0)
            self.showFullScreen()
        self.update_window_button()

    def watch_screen(self, screen):
        screen.availableGeometryChanged.connect(self.schedule_fit)
        screen.geometryChanged.connect(self.schedule_fit)
        screen.logicalDotsPerInchChanged.connect(self.schedule_fit)
        self.schedule_fit()

    def schedule_fit(self, *_):
        self.screen_fit.start()

    def fit_work_area(self):
        if self.isFullScreen() or self.isMinimized() or self.restoring_compact:
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            self.place_compact_window(self.geometry(), screen.availableGeometry())
        for dialog in (self.device_dialog, self.ec_dialog):
            if dialog is not None and dialog.isVisible():
                dialog.place_over_owner()

    def restore_compact_geometry(self):
        geometry = self.compact_geometry or self.geometry()
        screen = QApplication.screenAt(geometry.center()) or self.screen()
        self.place_compact_window(geometry, screen.availableGeometry())
        self.restoring_compact = False

    def place_compact_window(self, geometry, area):
        handle = self.windowHandle()
        if handle is None:
            left, top, right, bottom = 8, 40, 8, 8
        else:
            margins = handle.frameMargins()
            left, top, right, bottom = margins.left(), margins.top(), margins.right(), margins.bottom()
        width = min(1120, area.width() - max(16, left + right))
        height = min(670, area.height() - max(48, top + bottom))
        self.setFixedSize(width, height)
        x = max(area.left() + left, min(geometry.x(), area.x() + area.width() - width - right))
        y = max(area.top() + top, min(geometry.y(), area.y() + area.height() - height - bottom))
        self.setGeometry(x, y, width, height)

    def leave_fullscreen(self):
        if self.isFullScreen():
            self.toggle_fullscreen()

    def icon_path(self):
        return qdeck_tray.icon_path(self.cfg)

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
            worker = qdeck_ec.ControlWorker(self.cfg, ec, self.history, self.options.sim,
                                            on_sample=self.sample_ready.emit)
            worker.start()
            return ec, worker
        except Exception:
            qdeck_data.Log.exception("启动硬件监控")
            return None

    def monitor_ready(self, result):
        self.monitor_starting = False
        if result is None:
            lang.put(self.status, "监控启动失败，见运行日志")
        else:
            self.ec, self.worker = result
            self.worker.history_only = not self.isVisible()
            if self.device_dialog is not None:
                self.device_dialog.set_firmware_identity(self.ec.native)
            self.update_status()
        if self.exit_requested:
            self.shutdown()
        elif result is not None and not (self.options.sim or self.options.benchmark):
            QTimer.singleShot(15_000, self, self.auto_trim_memory)

    def run_io(self, action, done, *, failure_result=NO_FAILURE_RESULT):
        self.jobs.append((self.executor.submit(action), done, failure_result))
        self.update_refresh_interval()

    def update_refresh_interval(self):
        clock = getattr(self, "clock", None)
        if clock is None:
            return
        if self.jobs or (self.isVisible() and not self.isMinimized()):
            interval = UI_REFRESH_MS
        else:
            perf = self.cfg.data["perf_mode"]
            if self.options.sim or not (perf.get("auto_ac") or (perf.get("enabled") and perf.get("auto_fan"))):
                clock.stop()
                return
            interval = TRAY_REFRESH_MS
        if not clock.isActive() or clock.interval() != interval:
            clock.start(interval)

    def on_sample(self):
        # A completed sample wakes the tray only after the safety check.
        if not self.quitting and self.worker is not None and not self.isVisible():
            self.update_ec_notice()

    def build(self):
        QApplication.instance().setProperty("qdeckMotion", self.cfg.get("ui", "animations", default=True))
        # Leave the window bounded by the work area even when a page needs more space.
        viewport = QVBoxLayout(self)
        viewport.setContentsMargins(0, 0, 0, 0)
        self.shell, outside = scroll_page()
        self.shell.setFrameShape(QFrame.Shape.NoFrame)
        viewport.addWidget(self.shell)
        outside.setContentsMargins(12,10,14,9)
        work = QHBoxLayout()
        work.setSpacing(14)
        root = QVBoxLayout()
        self.rail = QWidget()
        self.rail.setFixedWidth(152)
        rail = QVBoxLayout(self.rail)
        rail.setContentsMargins(0,4,0,0)
        work.addWidget(self.rail)
        work.addLayout(root,1)
        root.setSpacing(8)
        toolbar = QFrame()
        toolbar.setProperty("surface", "heading")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(2, 0, 0, 0)
        bar.setSpacing(GAP)
        self.brand = label("QDeck", "section")
        self.collapse = button("☰", self.fold_rail)
        self.collapse.setAccessibleName("折叠或展开导航")
        self.collapse.setFixedWidth(46)
        bar.addWidget(self.collapse)
        bar.addWidget(self.brand)
        self.feedback = StatusLabel()
        bar.addWidget(self.feedback, 1)
        self.ec_notice = button("", self.show_ec_diagnostics)
        self.ec_notice.setProperty("ecNotice", True)
        self.ec_notice.hide()
        bar.addWidget(self.ec_notice)
        self.search = button("搜索功能                        Ctrl K", self.commands)
        self.search.setProperty("search", True)
        self.search.setIcon(glyph_icon("search", self.theme_colors["muted"]))
        bar.addWidget(self.search)
        bar.addStretch(1)
        QShortcut(QKeySequence("Ctrl+K"), self, self.commands).setAutoRepeat(False)
        self.nav = QButtonGroup(self)
        self.navigation = Dock(self.palette_colors,rail=True)
        self.navigation.set_effect(self.theme_style.get("motion", 0))
        self.navigation.zoom_enabled = self.cfg.get("ui", "dock_zoom", default=True)
        for entry in DESKTOP["pages"]:
            index = PAGE_IDS[entry["id"]]
            tab = self.navigation.add_tile(entry)
            tab.clicked.connect(lambda checked=False, index=index: self.goto(index))
            tab.toggled.connect(lambda checked, w=tab: self.update_nav_icon(w))
            self.nav.addButton(tab, index)
        self.theme_button = ToolbarAction("theme", self.toggle_theme)
        bar.addWidget(self.theme_button)
        self.window_button = ToolbarAction("window", self.toggle_fullscreen)
        self.window_button.setToolTip("F11 切换全屏 · Esc 返回小窗")
        bar.addWidget(self.window_button)
        QShortcut(QKeySequence("F11"), self, self.toggle_fullscreen).setAutoRepeat(False)
        QShortcut(QKeySequence("Escape"), self, self.leave_fullscreen).setAutoRepeat(False)
        outside.addWidget(toolbar)
        outside.addLayout(work,1)
        self.rail_layout = rail
        rail.addWidget(self.navigation)
        rail.addWidget(qdeck_art.Art("rail",142,True),1)
        rail.addStretch(1)
        rail.setStretch(1,4)
        self.rail_collapsed = self.width() < 1050
        qdeck_art.set_rail(self)
        self.stack = QStackedWidget()
        self.builders = (self.overview_page, self.fan_page, self.peripherals_page, self.history_page,
                         self.settings_page, self.help_page)
        self.pages = {}
        root.addWidget(self.stack, 1)
        status_row = QHBoxLayout()
        self.status = StatusLabel()
        lang.put(self.status, "正在启动监控…")
        self.timestamp = StatusLabel()
        self.timestamp.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self.status, 1)
        self.bottom_dock = QFrame()
        self.bottom_dock.setProperty("surface", "dock")
        self.bottom_layout = QHBoxLayout(self.bottom_dock)
        self.bottom_layout.setContentsMargins(6, 5, 6, 5)
        status_row.addWidget(self.bottom_dock)
        status_row.addWidget(self.timestamp, 1)
        root.addLayout(status_row)
        self.set_nav_position(self.cfg.get("ui", "nav_position", default="left"), persist=False)
        self.update_theme_button()
        self.update_window_button()
        if not self.options.tray:
            self.goto(OVERVIEW)
        if (not self.options.sim and not self.options.dry_run and
                bool(self.cfg.get("keyboard_auto", default=""))):
            self.pages[PERIPHERALS] = self.builders[PERIPHERALS]()
            self.stack.addWidget(self.pages[PERIPHERALS])
            lang.translate_tree(self.pages[PERIPHERALS])
        for tab in self.nav.buttons():
            self.update_nav_icon(tab)

    def paintEvent(self,event):
        with QPainter(self) as painter:
            painter.fillRect(event.rect(),QColor(self.theme_colors["bg"]))
            if self.wall is not None:
                painter.drawTiledPixmap(self.rect(),self.wall)

    def set_nav_position(self, position, *, persist=True):
        left = position != "bottom"
        dest = self.rail_layout if left else self.bottom_layout
        if self.navigation.rail != left or dest.indexOf(self.navigation) < 0:
            self.navigation.hide()
            self.navigation.animation.stop()
            self.rail_layout.removeWidget(self.navigation)
            self.bottom_layout.removeWidget(self.navigation)
            self.navigation.setParent(self.rail if left else self.bottom_dock)
            self.navigation.set_rail(left)
            if left:
                self.rail_layout.insertWidget(0, self.navigation)
            else:
                self.bottom_layout.addWidget(self.navigation)
            self.navigation.show()
        self.rail.setVisible(left)
        self.collapse.setVisible(left)
        self.bottom_dock.setVisible(not left)
        if hasattr(self, "setting_rail"):
            self.fit_setting_rail()
        self.navigation.show()
        self.navigation.buttons.activate()
        dest.activate()
        QTimer.singleShot(0, self.navigation, self.navigation._sync_indicator)
        for tab in self.nav.buttons():
            tab.setToolTip(tab.accessibleDescription() or (tab.text() if left and self.rail.width() < 76 else ""))
        if persist:
            self.cfg.set("left" if left else "bottom", "ui", "nav_position")

    def fold_rail(self):
        self.rail_collapsed = self.rail.width() > 76
        self.rail.setFixedWidth(56 if self.rail_collapsed else 152)
        if hasattr(self, "setting_rail"):
            self.fit_setting_rail()
        for tab in self.nav.buttons():
            tab.setToolTip(tab.text() if self.rail_collapsed else "")

    def commands(self):
        if self.quitting or QApplication.activeModalWidget():
            return
        previous = QApplication.focusWidget()
        panel = CommandPanel(self)
        panel.exec()
        route = panel.route
        panel.deleteLater()
        if self.quitting:
            return
        if previous and previous.isVisible():
            previous.setFocus()
        if route is None:
            return
        section, key = route
        if section == "pages":
            self.goto(PAGE_IDS[key])
        elif section == "settings":
            self.goto(SETTINGS)
            self.select_setting(self.setting_ids[key])
        elif key in ("graphics", "control"):
            index = OVERVIEW if key == "graphics" else FANS
            self.goto(index)
            scroll = self.pages[index]
            panel = self.graphics_panel if index == OVERVIEW else self.control_panel
            QTimer.singleShot(0, scroll, lambda: scroll.ensureWidgetVisible(panel))
        elif key == "devices":
            self.show_device_details()
        elif key == "diagnostics":
            self.show_ec_diagnostics()

    def set_notice(self, key, message):
        if message:
            self.notices[key] = message
        else:
            self.notices.pop(key, None)
        self.navigation.badge(self.nav.button(SETTINGS), "•" if self.notices else "",
                              " · ".join(self.notices.values()))

    def goto(self, index):
        if self.pages.get(index) is self.stack.currentWidget() and index in self.pages:
            return
        if index not in self.pages:
            self.pages[index] = self.builders[index]()
            self.stack.addWidget(self.pages[index])
            lang.translate_tree(self.pages[index])
        self.stack.setCurrentWidget(self.pages[index])
        if getattr(self, "active_page", None) == HISTORY:
            self.release_history_plot_data()
        tab = self.nav.button(index)
        tab.setChecked(True)
        self.navigation.select(tab)
        self.active_page = index
        lang.put(self.brand, "温控概览" if index == OVERVIEW else "QDeck")
        if index == OVERVIEW:
            self.next_battery = 0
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
        saved = self.selected_theme() if chosen == "custom" else None
        if chosen == "custom" and not saved:
            chosen = "system"
        self.theme_style = saved["style"] if saved else {}
        app = QApplication.instance()
        app.theme_icons = {}
        if saved and saved["icons"]:
            from qdeck_theme_pack import decode_icon
            app.theme_icons = {key: decode_icon(data) for key, data in saved["icons"].items()}
        if saved:
            variant = self.cfg.get("ui", "theme_variant")
            if variant in ("light", "dark"):
                effective = variant
        palette = saved[effective].copy() if saved else colors(effective)
        self.theme_choice, self.effective_theme, self.theme_colors = chosen, effective, palette
        q = QPalette()
        for role, key in ((QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.WindowText, "text"),
                          (QPalette.ColorRole.Base, "card"), (QPalette.ColorRole.Text, "text"),
                          (QPalette.ColorRole.Button, "card"), (QPalette.ColorRole.ButtonText, "text"),
                          (QPalette.ColorRole.Mid, "muted"),
                          (QPalette.ColorRole.Highlight, "accent"),
                          (QPalette.ColorRole.HighlightedText, "on_accent")):
            q.setColor(role, QColor(palette[key]))
        app.setPalette(q)
        qdeck_art.install(self,saved)
        QPixmapCache.clear()
        self.refresh_style()
        if self.isVisible():
            self.apply_caption_theme()
        if not persist:
            self.setWindowIcon(self.app_icon())
        if persist:
            self.navigation.set_effect(self.theme_style.get("motion", 0))
            self.search.setIcon(glyph_icon("search", palette["muted"]))
            self.cfg.set(chosen, "ui", "color_mode")
            self.update_theme_button()
            self.update_window_button()
            for tab in self.nav.buttons():
                self.update_nav_icon(tab)
            for plot in self.findChildren(Plot):
                plot.update()
            for kind in (OverviewIcon, BatteryIcon, PeripheralControl, TraceSwatch, TemperatureTrend):
                for icon in self.findChildren(kind):
                    icon.update()
            if OVERVIEW in self.pages:
                self.details_button.setIcon(glyph_icon("model", self.theme_colors["accent"]))
                self.ec_button.setIcon(glyph_icon("ec", self.theme_colors["accent"]))
            if hasattr(self, "editor_button"):
                self.profile_button.setIcon(glyph_icon("disclosure", self.theme_colors["text"]))
                self.update_editor_arrow()

    def refresh_style(self):
        family = self.cfg.get("ui", "font_family", default="")
        scale = self.cfg.get("ui", "font_scale", default=1)
        app = QApplication.instance()
        density = self.theme_style.get("density", 1)
        if app.property("cardDensity") != density:
            app.setProperty("cardDensity", density)
            for frame in self.findChildren(QFrame):
                if frame.property("card") and frame.layout():
                    style_card(frame.layout(), density)
        app.setStyleSheet(stylesheet(self.theme_colors, family, scale, self.theme_style)+qdeck_art.extra_style(self))
        for control in self.findChildren(QWidget):
            if control.property("settingGlyph"):
                control.setIcon(themed_icon(control.property("settingGlyph"), self.theme_colors["muted"]))

    def update_theme_button(self):
        icon = "sun" if self.effective_theme == "dark" else "moon"
        self.theme_button.display("浅色" if icon == "sun" else "深色", themed_icon(icon, self.theme_colors["accent"]))

    def update_window_button(self):
        fullscreen = self.isFullScreen()
        self.window_button.display("小窗" if fullscreen else "全屏",
                                   glyph_icon("compact" if fullscreen else "fullscreen", self.theme_colors["accent"]))

    def update_nav_icon(self, tab):
        rgb = self.theme_colors["accent" if tab.isChecked() else "muted"]
        tab.setIcon(themed_icon(tab.property("glyph"), rgb))

    def toggle_theme(self):
        variant = "light" if self.effective_theme == "dark" else "dark"
        if self.theme_choice == "custom" and self.selected_theme():
            self.cfg.set(variant, "ui", "theme_variant", save=False)
            self.set_theme("custom")
            return
        self.set_theme(variant)
        if hasattr(self, "theme_group"):
            self.theme_group.buttons()[0 if self.theme_choice == "light" else 1].setChecked(True)

    def overview_page(self):
        page, main = scroll_page()
        main.setSpacing(12)
        strip, strip_box = card()
        strip_box.setContentsMargins(14, 8, 10, 8)
        title = QHBoxLayout()
        title.setSpacing(GAP)
        strip_box.addLayout(title)
        self.device_values = {}
        for key, caption in (("model", "机型"), ("battery", "电池"), ("disk", "系统盘")):
            icon = BatteryIcon(self.palette_colors) if key == "battery" else OverviewIcon(key, self.palette_colors)
            title.addWidget(icon)
            value = label(self.model if key == "model" else "—", "section" if key == "model" else "")
            value.setAccessibleName(caption)
            value.setWordWrap(key == "model")
            title.addWidget(value)
            title.addSpacing(12)
            self.device_values[key] = value
            if key == "battery":
                self.battery_icon = icon
        title.addStretch()
        self.details_button = button("设备详情", self.show_device_details)
        self.details_button.setIcon(glyph_icon("model", self.theme_colors["accent"]))
        title.addWidget(self.details_button)
        self.ec_button = button("EC 诊断", self.show_ec_diagnostics)
        self.ec_button.setIcon(glyph_icon("ec", self.theme_colors["accent"]))
        title.addWidget(self.ec_button)
        self.dashboard_cards = {"device": strip}
        self.metric_headers = []
        self.trends = {}
        self.chip_values = {}
        for column, chip in enumerate(("CPU", "GPU")):
            item, box = card()
            value = label("—", "metric", numeric=True)
            detail = label("")
            secondary = label("", "muted", numeric=True)
            secondary.setWordWrap(True)
            line = QHBoxLayout()
            line.addWidget(value)
            line.addStretch()
            line.addWidget(detail)
            info=QVBoxLayout()
            row(info, *self.metric_header(chip.lower(), chip)).addWidget(secondary)
            info.addLayout(line)
            head=QHBoxLayout()
            head.addLayout(info,1)
            head.addWidget(qdeck_art.Art(chip.lower(),64),0)
            box.addLayout(head)
            trend = TemperatureTrend(chip, self.palette_colors, self.temp)
            self.trends[chip] = trend
            box.addWidget(trend, 1)
            self.chip_values[chip] = value, detail, secondary
            self.dashboard_cards[chip.lower()] = item
        item, box = self.overview_card("内存与显存", "memory")
        box.addStretch(1)
        self.memory_track = QHBoxLayout()
        self.memory_track.setSpacing(3)
        self.memory_usage = self.usage_meter(box, "物理内存", "ram", self.memory_track)
        self.pagefile_usage = self.usage_meter(box, "虚拟内存", "pagefile", self.memory_track)
        box.addLayout(self.memory_track)
        box.addStretch(1)
        self.video_usage = self.usage_meter(box, "专用显存", "gpu")
        box.addStretch(1)
        self.system_fan = label("", "section", numeric=True)
        self.system_fan.hide()
        box.addWidget(self.system_fan)
        self.dashboard_cards["memory"] = item
        performance, box = card()
        controls = QHBoxLayout()
        controls.setSpacing(GAP)
        controls.addWidget(OverviewIcon("performance", self.palette_colors))
        controls.addWidget(label("性能模式", "section"))
        self.performance_text = label("", "muted")
        controls.addWidget(self.performance_text, 2)
        box.addLayout(controls)
        self.performance_navigation = Navigation(subtle=True)
        self.performance_navigation.set_mode_track()
        controls.addWidget(self.performance_navigation, 3)
        self.performance_buttons = {}
        for key, name, *_ in qdeck_windows.PERF_MODES:
            choice = PerformanceButton(name, key)
            choice.clicked.connect(lambda checked=False, key=key: self.apply_performance(key))
            choice.setCheckable(True)
            choice.confirmed_only = True
            choice.setProperty("segment", True)
            self.performance_navigation.buttons.addWidget(choice, 1)
            self.performance_buttons[key] = choice
        if qdeck_cpu_pl1_test.enabled():
            from qdeck_cpu_pl1_panel import CpuPl1TestPanel

            self.cpu_pl1_test = CpuPl1TestPanel(self, read_only=self.options.dry_run or self.options.sim)
            box.addWidget(self.cpu_pl1_test)
        self.dashboard_cards["performance"] = performance
        self.graphics_panel = self.graphics_settings()
        self.dashboard_cards["graphics"] = self.graphics_panel
        self.dashboard_box = main
        qdeck_art.arrange(self)
        self.show_performance(self.current_performance())
        return page

    def metric_header(self, key, title):
        caption = label(title, "section")
        icon = OverviewIcon(key, self.palette_colors)
        icon.caption = caption
        icon.refresh_header()
        self.metric_headers.append(icon)
        return icon, caption

    def overview_card(self, caption, icon):
        frame, box = card()
        row(box, *self.metric_header(icon, caption)).addWidget(qdeck_art.Art(icon,53))
        return frame, box

    def usage_meter(self, parent, name, kind, track=None):
        heading = QHBoxLayout()
        heading.setSpacing(GAP)
        dot = label("●", "memoryKey")
        title = label(name, "muted")
        capacity = label("—", "muted", numeric=True)
        reading = label("—", "section", numeric=True)
        reading.setAccessibleName(name)
        capacity.setAccessibleName(name + "已用与总量")
        meter = QProgressBar(textVisible=False, maximum=1000)
        meter.setFixedHeight(9)
        meter.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        meter.setAccessibleName(name + "占用")
        for widget in (dot, reading, meter):
            widget.setProperty("resource", kind)
        heading.addWidget(dot)
        heading.addWidget(title)
        heading.addStretch()
        heading.addWidget(capacity)
        heading.addWidget(reading)
        parent.addLayout(heading)
        if track is None:
            parent.addWidget(meter)
        else:
            track.addWidget(meter, 1)
        return reading, meter, capacity, title, dot

    @staticmethod
    def update_usage(widgets, used, total, clock=None):
        reading, meter, capacity, title, dot = widgets
        kind = meter.property("resource")
        detail = {"ram": "系统物理内存，不含页面文件。",
                  "pagefile": "Windows 页面文件的实际占用，不计入物理内存。",
                  "gpu": "显卡专用内存，不含共享系统内存。"}[kind]
        if used is None or total is None or total <= 0:
            status = "未启用页面文件" if kind == "pagefile" and total == 0 else "暂无数据"
            lang.put(reading, "—")
            lang.put(capacity, status)
            meter.setValue(0)
        else:
            fmt = qdeck_hardware.fmt_bytes
            ratio = min(1, max(0, used / total))
            lang.put(reading, f"{ratio:.0%}")
            lang.put(capacity, f"{fmt(used)} / {fmt(total)}")
            meter.setValue(round(1000 * ratio))
            status = f"已用 {fmt(used)}（{ratio:.1%}）\n剩余 {fmt(max(0, total-used))}  ·  总量 {fmt(total)}"
        tip = f"{title.text()}\n{status}\n{detail}"
        if clock is not None:
            tip += f"\n显存频率 {clock:.0f} MHz"
        for widget in widgets:
            if widget.toolTip() != tip:
                widget.setToolTip(tip)
        meter.setAccessibleDescription(tip)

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
        heading = QHBoxLayout()
        heading.addWidget(label("风扇控制", "title"))
        heading.addWidget(qdeck_art.Art("fans",44))
        heading.addStretch()
        self.system_fan_reading = label("", "section", numeric=True)
        self.system_fan_reading.hide()
        heading.addWidget(self.system_fan_reading)
        main.addLayout(heading)
        frame, box = card("风扇模式")
        modes = QHBoxLayout()
        self.mode_group = segmented(modes, [(name, name) for name in qdeck_config.MODE_ORDER],
                                    self.mode(), self.select_mode,
                                    faces={"办公模式": "PowerSaving", "游戏模式": "Game",
                                           "狂暴模式": "HighPerformance", "自定义模式": "fan_custom"})
        self.mode_group.parent().set_mode_track()
        box.addLayout(modes)
        controls = QHBoxLayout()
        self.control_panel = self.control_settings()
        controls.addWidget(self.control_panel, 2)
        controls.addWidget(frame, 3)
        main.addLayout(controls)
        actions = QHBoxLayout()
        actions.addWidget(label("温度与转速曲线", "section"))
        actions.addStretch()
        self.profile_button = button("方案", self.show_profiles)
        self.profile_button.setIcon(glyph_icon("disclosure", self.theme_colors["text"]))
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
        self.fan_readings = {}
        for chip in ("cpu", "gpu"):
            frame, box = card()
            heading = QHBoxLayout()
            heading.addWidget(label(chip.upper() + " 风扇", "section"))
            heading.addStretch()
            reading = label("—", "section", numeric=True)
            reading.setAccessibleName(chip.upper() + " 风扇实时转速")
            heading.addWidget(reading)
            self.fan_readings[chip] = reading
            box.addLayout(heading)
            plot = CurvePlot(self.palette_colors, self.unit, chip)
            plot.edited.connect(lambda points, chip=chip: self.save_curve(chip, points))
            box.addWidget(plot, 1)
            curves.addWidget(frame, 1)
            self.curves[chip] = plot
        main.addLayout(curves, 1)
        self.editor = None
        self.editor_open = False
        self.editor_slide = QVariantAnimation(self.editor_button)
        self.editor_slide.setDuration(DESKTOP["motion"]["segmentMs"])
        self.editor_slide.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.editor_slide.valueChanged.connect(self.draw_editor)
        self.editor_slide.finished.connect(self.finish_editor)
        self.fan_layout = main
        self.fan_scroll = page
        self.load_curves()
        return page

    def mode(self):
        return self.cfg.get("current_mode", default="办公模式")

    def select_mode(self, name):
        if name == self.mode():
            return
        self.cfg.set(name, "current_mode")
        if hasattr(self, "curves"):
            self.load_curves()

    def load_curves(self):
        mode = self.mode()
        for chip, plot in self.curves.items():
            plot.load(self.cfg.mode_curve(mode, chip), mode == "自定义模式")
        for btn in self.mode_group.buttons():
            btn.setChecked(btn.property("modeKey") == mode)
        if self.editor_open and mode != "自定义模式":
            self.set_editor_open(False)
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
        if self.editor is None:
            self.editor, editor = card("曲线精调")
            self.build_editor(editor)
            self.refresh_points()
            self.fan_layout.addWidget(self.editor)
            self.editor.setMinimumHeight(0)
            self.editor.setMaximumHeight(0)
        self.set_editor_open(not self.editor_open)

    def set_editor_open(self, opened):
        self.editor_open = opened
        self.editor_slide.stop()
        self.editor.setEnabled(opened)
        self.editor.show()
        if not motion_enabled() or not self.fan_scroll.isVisible():
            self.finish_editor()
            return
        self.editor_slide.setStartValue(min(self.editor.maximumHeight(), self.editor.sizeHint().height()))
        self.editor_slide.setEndValue(self.editor.sizeHint().height() if opened else 0)
        self.editor_slide.start()

    def draw_editor(self, height):
        self.editor.setMaximumHeight(height)
        if self.editor_open:
            self.editor.parentWidget().layout().activate()
            self.fan_scroll.ensureWidgetVisible(self.editor, 0, 4)
        self.update_editor_arrow()

    def finish_editor(self):
        if self.editor_open:
            self.editor.setMaximumHeight(16777215)
            self.editor.parentWidget().layout().activate()
            self.fan_scroll.ensureWidgetVisible(self.editor, 0, 4)
        else:
            self.editor.hide()
            self.editor.setMaximumHeight(0)
        self.update_editor_arrow()

    def update_editor_arrow(self):
        pixmap = QPixmap(14, 14)
        pixmap.fill(Qt.GlobalColor.transparent)
        progress = min(1, self.editor.maximumHeight() / max(1, self.editor.sizeHint().height())) if self.editor else 0
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(self.theme_colors["text"]), 1.5,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.translate(7, 7)
            painter.rotate(180 * progress)
            painter.drawLine(QPointF(-4, -2), QPointF(0, 2))
            painter.drawLine(QPointF(0, 2), QPointF(4, -2))
        self.editor_button.setIcon(QIcon(pixmap))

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
            action._literal = True
            action.setCheckable(True)
            action.setChecked(all(profile[chip] == self.cfg.mode_curve(self.mode(), chip)
                                  for chip in ("cpu", "gpu")))
            action.triggered.connect(lambda _checked=False, index=index: self.apply_profile(index))
        if not profiles:
            menu.addAction("暂无已保存方案").setEnabled(False)
        menu.addSeparator()
        menu.addAction("管理方案…", self.manage_profiles)
        lang.refresh(menu)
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

    def pawnio_lock_notice(self):
        # Never offer a restart when an outstanding release needs attention.
        if (self.fan_restore_pending or not self.fan_restore_confirmed
                or getattr(self.ec, "pawnio_locked", False) is not True):
            return ""
        return f"{self.ec.probe_msg}。如需重试，请从托盘退出并重启 QDeck，再选择 PawnIO。"

    def apply_now(self):
        if not self.device_profile.has_fan_control:
            self.curve_notice("跟随曲线不可用", FAN_CONTROL_UNAVAILABLE, warning=False)
            return
        if not self.worker or not self.worker.running:
            self.curve_notice("应用曲线", "监控尚未就绪，请稍后重试。")
            return
        if self.ec.dry_run:
            locked = self.pawnio_lock_notice()
            if locked:
                self.curve_notice("跟随曲线已锁定", locked, warning=False)
            elif self.fan_restore_pending or not self.fan_restore_confirmed:
                self.curve_notice("只读监控", "请先确认风扇控制权已交还。", warning=False)
            else:
                self.curve_notice("只读监控", "当前由本机调度。切到「跟随曲线」后可以应用。", warning=False)
            return
        if not self.ec.can_control:
            self.curve_notice("应用曲线", "EC 通道当前不可用。")
            return
        worker = self.worker
        sample = worker.latest

        def firmware_ready():
            return not self.ec.native or (sample.get("firmware_ready") and
                                          getattr(worker.sensors, "firmware_temperatures_ready", False))

        def fresh():
            age = (datetime.now() - sample["time"]).total_seconds() if sample.get("time") else float("inf")
            return 0 <= age <= max(5, 2 * self.cfg.get("control", "poll_ms") / 1000)

        if not firmware_ready():
            self.curve_notice("应用曲线", "固件温度尚未就绪。")
            return
        if not sample.get("ok") or not fresh():
            self.curve_notice("应用曲线", "尚未取得有效的 CPU 和 GPU 温度，请稍后重试。")
            return
        curves = worker.curves()
        speeds = qdeck_config.fan_targets(curves, sample.get("cpu"), sample.get("gpu"), sample.get("computed"))
        if speeds is None:
            self.curve_notice("应用曲线", "温度或风扇曲线无效，未下发。")
            return

        def submit():
            if self.worker is not worker or not worker.running:
                return None
            if not worker.check_fan_safety():
                return qdeck_ec.FanApplyResult.FAILED
            # A pending manual job must not apply a stale target after a
            # sensor failure, worker restart or curve edit while waiting for I/O.
            if (self.worker is not worker or not worker.running or worker.latest is not sample
                    or not firmware_ready() or not fresh() or worker.curves() != curves):
                return None
            return self.ec.apply_result(*speeds, force=True, source="manual")

        def completed(result):
            if result is None:
                self.curve_notice("应用曲线", "采样或曲线已变化，请重新应用。", warning=False)
            elif result is qdeck_ec.FanApplyResult.APPLIED:
                lang.put(self.feedback, "曲线已应用")
                if not self.isVisible():
                    self.show_toast("风扇曲线已应用。")
            elif result is qdeck_ec.FanApplyResult.FAILED:
                detail = getattr(self.ec, "control_notice", "") or "下发失败。请在「数据与诊断」里查看运行日志。"
                self.curve_notice("应用曲线", detail)
            else:
                message = {
                    qdeck_ec.FanApplyResult.UNCHANGED: "目标转速已下发，无需重复应用。",
                    qdeck_ec.FanApplyResult.THROTTLED: "仍在风扇写入间隔内，请稍后再试。",
                    qdeck_ec.FanApplyResult.READ_ONLY: "已切到只读监控，由固件调速。",
                }[result]
                lang.put(self.feedback, message)
                if not self.isVisible():
                    self.show_toast(message)

        self.run_io(submit, completed, failure_result=qdeck_ec.FanApplyResult.FAILED)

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
        header.addWidget(qdeck_art.Art("history",44))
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
        self.history_text = label("", "muted", numeric=True)
        self.history_text.setWordWrap(True)
        box.addWidget(self.history_text)
        main.addWidget(frame)
        self.history_plot = self.history_panel(main, "温度")
        self.history_fans = self.history_panel(main, "风扇", fans=True)
        return page

    def history_panel(self, main, title, *, fans=False):
        frame, box = card()
        header = QHBoxLayout()
        header.addWidget(label(title, "section"))
        if fans:
            self.fan_history_units = segmented(header, [("rpm", "转速 RPM"), ("percent", "百分比")],
                                               "rpm", self.change_fan_unit)
            self.fan_history_units.buttons()[1].setEnabled(False)
        header.addStretch()
        header.setSpacing(GAP)
        for chip in ("CPU", "GPU"):
            header.addWidget(TraceSwatch(self.palette_colors, chip.lower()))
            header.addWidget(label(chip, "muted"))
        box.addLayout(header)
        plot = Plot(self.palette_colors, self.unit)
        plot.setMinimumHeight(130)
        box.addWidget(plot, 1)
        main.addWidget(frame, 1)
        return plot

    def change_fan_unit(self, _unit):
        self.last_chart = None
        self.refresh_view()

    def clear_history(self):
        if MessageDialog.question(self, "清空历史", "清空本次运行的采样记录？") == MessageDialog.StandardButton.Yes:
            self.history.clear()
            self.last_chart = None
            self.refresh_view()

    def export_csv(self):
        path = dialog_file(self, "导出 CSV", "QDeck-history.csv", "CSV (*.csv)", save=True)
        if path:
            def completed(counts):
                total, pch = counts
                message = f"已导出 {total} 条样本"
                if total:
                    message += f" · {pch} 条含南桥温度" if pch else " · 未取得南桥温度，该列留空"
                lang.put(self.feedback, message)
            self.run_io(lambda: self.history.export_csv_counts(path, spreadsheet=True), completed)

    def history_range(self, minutes):
        if minutes != self.cfg.get("ui", "chart_minutes", default=10):
            self.cfg.set(minutes, "ui", "chart_minutes")
            self.last_chart = None
            self.refresh_view()

    def release_history_plot_data(self):
        self.history_plot.set_series([], self.history_plot.window)
        self.history_fans.set_series([], self.history_fans.window)
        self.last_chart = None

    def charts(self, minutes):
        view = (minutes, self.unit(), int(time.monotonic() // 30))
        previous = self.last_chart[0] if self.last_chart and self.last_chart[1:] == view else None
        samples, version = self.history.snapshot(previous_version=previous)
        if samples is None:
            return
        self.last_chart = (version, *view)
        now = datetime.now()
        span = timedelta(minutes=minutes)
        oldest = now - span
        rpm_tab, percent_tab = self.fan_history_units.buttons()
        has_pct = has_rpm = False
        for stamp, _, _, cpu_pct, gpu_pct, cpu_rpm, gpu_rpm in reversed(samples):
            if stamp < oldest:
                continue
            has_pct |= cpu_pct is not None or gpu_pct is not None
            has_rpm |= cpu_rpm is not None or gpu_rpm is not None
            if has_pct and has_rpm:
                break
        percent_tab.setEnabled(has_pct)
        percent_tab.setToolTip("" if has_pct else "这段时间没有风扇百分比记录")
        rpm_tab.setEnabled(has_rpm or not has_pct)
        if not has_pct:
            rpm_tab.setChecked(True)
        elif not has_rpm:
            percent_tab.setChecked(True)
        rpm = rpm_tab.isChecked()
        index = 5 if rpm else 3
        cpu_temp, gpu_temp, cpu_fan, gpu_fan = [], [], [], []
        for sample in samples:
            stamp = sample[0]
            if stamp < oldest:
                continue
            x = 1 - (now - stamp) / span
            cpu_temp.append((x, sample[1]))
            gpu_temp.append((x, sample[2]))
            cpu_fan.append((x, sample[index]))
            gpu_fan.append((x, sample[index + 1]))
        cpu_low = min((v for _, v in cpu_temp if v is not None), default=None)
        gpu_low = min((v for _, v in gpu_temp if v is not None), default=None)
        cpu_peak = max((v for _, v in cpu_temp if v is not None), default=None)
        gpu_peak = max((v for _, v in gpu_temp if v is not None), default=None)
        lowest = min((v for v in (cpu_low, gpu_low) if v is not None), default=None)
        highest = max((v for v in (cpu_peak, gpu_peak) if v is not None), default=None)
        self.history_plot.set_series([("cpu", cpu_temp), ("gpu", gpu_temp)], minutes,
                                     temperature_range=(lowest, highest))
        self.history_fans.set_series([("cpu", cpu_fan), ("gpu", gpu_fan)], minutes,
                                     fan_unit="rpm" if rpm else "percent")

        def limits(low, high):
            if low == high:
                return self.temp(high)
            return f"{qdeck_windows.fmt_temp(low, self.unit())}–{self.temp(high)}"

        lang.put(self.history_text, f"{len(cpu_temp)} 条样本 · CPU {limits(cpu_low, cpu_peak)}"
                                  f" · GPU {limits(gpu_low, gpu_peak)}")

    @staticmethod
    def rpm_text(speed):
        return f"{speed:,.0f} RPM" if speed is not None else "—"

    def update_fan_readings(self, latest):
        for chip, key in (("cpu", "fan_rpm1"), ("gpu", "fan_rpm2")):
            lang.put(self.fan_readings[chip], self.rpm_text(latest.get(key)))
        self.update_system_fan(self.system_fan_reading, latest)

    def update_system_fan(self, reading, latest):
        visible = bool(self.ec and self.ec.native and self.ec.native.native_verified
                       and self.device_profile.fan_count == 3)
        reading.setVisible(visible)
        if visible:
            lang.put(reading, "系统风扇 " + self.rpm_text(latest.get("fan_rpm3")))

    def refresh_view(self):
        if not self.isVisible() and getattr(self, "shown_once", False):
            return
        self.refresh_peripherals()
        if self.active_page == HISTORY:
            self.charts(self.cfg.get("ui", "chart_minutes", default=10))
        elif self.active_page == FANS:
            self.update_fan_readings(self.worker.latest if self.worker else {})
        if self.active_page != OVERVIEW:
            return
        latest = self.worker.latest if self.worker else {}
        if latest is not self.last_sample:
            samples = self.history.recent(48)
            for name in ("CPU", "GPU"):
                self.trends[name].set_samples(samples)
            for name, rpm, clock in (("CPU", "fan_rpm1", "cpu_mhz"),
                                     ("GPU", "fan_rpm2", "gpu_core_mhz")):
                value, detail, secondary = self.chip_values[name]
                lang.put(value, self.temp(latest.get(name.lower())))
                speed = latest.get(rpm)
                frequency = latest.get(clock)
                power = latest.get(f"{name.lower()}_power")
                lang.put(detail, "风扇  " + self.rpm_text(speed))
                telemetry = [f"{frequency:.0f} MHz" if frequency is not None else "",
                             f"{power:.1f} W" if power is not None else ""]
                if name == "GPU" and latest.get("gpu_disabled"):
                    lang.put(secondary, "独显已禁用")
                elif name == "GPU" and latest.get("light_gpu"):
                    lang.put(secondary, "精简采样")
                else:
                    lang.put(secondary, "  ·  ".join(filter(None, telemetry)))
            self.update_usage(self.video_usage, latest.get("gpu_mem_used"), latest.get("gpu_mem_total"),
                              latest.get("gpu_mem_mhz"))
            self.update_system_fan(self.system_fan, latest)
            self.last_sample = latest
        now = time.monotonic()
        # Reuse the visible overview's clock. No polling while in the tray.
        if now >= self.next_battery:
            self.next_battery = now + 1
            self.refresh_battery()
        if now >= self.last_details:
            self.last_details = now + 5
            drive = os.environ.get("SystemDrive", "C:")
            try:
                disk = shutil.disk_usage(drive + os.sep)
                lang.put(self.device_values["disk"], f"{drive}  可用 {qdeck_hardware.fmt_bytes(disk.free)} / {qdeck_hardware.fmt_bytes(disk.total)}")
            except OSError:
                lang.put(self.device_values["disk"], "—")
            mem = qdeck_hardware.mem_status() or {}
            self.update_usage(self.memory_usage, mem.get("phys_used"), mem.get("phys_total"))
            pagefile = qdeck_hardware.pagefile_status() or {}
            self.update_usage(self.pagefile_usage, pagefile.get("pagefile_used"), pagefile.get("pagefile_total"))
            # Segment widths encode capacity, fills encode each pool's utilization.
            for index, total in enumerate((mem.get("phys_total"), pagefile.get("pagefile_total"))):
                self.memory_track.itemAt(index).widget().setVisible(bool(total))
                self.memory_track.setStretch(index, max(1, (total or 0) // 1048576))

    def set_energy_saver(self, enabled):
        self.energy_saver = enabled
        if self.active_page == OVERVIEW and self.isVisible():
            self.refresh_battery()
        else:
            self.next_battery = 0

    def refresh_battery(self):
        battery = qdeck_power.battery_status() or {}
        if self.energy_saver is not None:
            battery["saver_on"] = self.energy_saver
        self.update_battery(battery)

    def update_battery(self, battery):
        display = tuple(battery.get(key) for key in
                        ("percent", "charging", "ac", "saver_on", "no_battery", "low", "critical"))
        if display == getattr(self, "_last_battery_display", None):
            return
        self._last_battery_display = display
        self.battery_icon.set_battery(battery)
        if battery.get("no_battery"):
            lang.put(self.device_values["battery"], "无电池")
            return
        percent = battery.get("percent")
        parts = [f"{percent}%"] if percent is not None else ["电量未知"]
        if battery.get("charging"):
            parts.append("充电中")
        elif battery.get("ac") is True:
            parts.append("已插电")
        elif battery.get("ac") is False:
            parts.append("电池供电")
        if battery.get("saver_on"):
            parts.append("省电模式")
        lang.put(self.device_values["battery"], " · ".join(parts) or "—")

    def update_status(self):
        if self.worker and not self.quitting:
            available, following = self.fan_control_state()
            self.update_device_controls((available, following))
            status = "跟随曲线" if following else "只读监控"
            if self.fan_restore_pending:
                status = "正在交还风扇控制权"
            elif not self.fan_restore_confirmed:
                status = "风扇恢复未确认"
            elif not self.worker.running:
                status = "监控已停止"
            elif not self.ec.dry_run and not available:
                status = "EC 暂不可用"
            detail = self.ec.probe_msg if self.ec.native and self.ec.last_probe_failure else self.worker.status
            if getattr(self.ec, "control_notice", ""):
                detail = self.ec.control_notice
                if self.ec.restore_required and not self.fan_restore_pending:
                    status = "风扇恢复未确认"
            latest = self.worker.latest
            if latest and not latest.get("ok"):
                missing = [chip for chip in ("CPU", "GPU") if latest.get(chip.lower()) is None]
                if latest.get("gpu_disabled"):
                    detail = "独显已禁用" + ("，CPU 温度暂无读数" if "CPU" in missing else "")
                elif missing:
                    detail = f"{'、'.join(missing)} 温度暂无读数"
            if following and getattr(self.ec, "fan_backend", None):
                status += f"（{self.ec.fan_backend}）"
            lang.put(self.status, f"{status}  ·  {detail}")
            timestamp = self.worker.latest.get("time")
            lang.put(self.timestamp, f"最近采样  {timestamp:%H:%M:%S}" if timestamp else "")

    def poll_ec_events(self):
        if self.quitting or self.ec_events.state() != QProcess.ProcessState.NotRunning:
            return
        limit = 1 if self.acpi_record_id is None else 256
        program, *args = qdeck_diagnostics.acpi_event_command(minutes=None, limit=limit)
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
        self.acpi_record_id, fresh = qdeck_diagnostics.new_acpi_events(
            qdeck_diagnostics.parse_acpi_events(output), self.acpi_record_id)
        timeouts = [stamp for stamp, _, number in fresh if number == 13]
        self.acpi_unexpected += len(fresh) - len(timeouts)
        if timeouts:
            first = not self.acpi_timeouts
            self.acpi_last_timeout_at = timeouts[-1]
            self.acpi_timeouts += len(timeouts)
            if first:
                self.show_toast("Windows 记录了 EC 响应超时（ACPI 13）。详情见「EC 诊断」。", duration=6500)
        self.update_ec_notice()

    def update_ec_notice(self):
        if self.ec_dialog is not None and self.ec_dialog.isVisible():
            self.seen_timeouts = self.acpi_timeouts
        unread = self.acpi_timeouts - self.seen_timeouts
        self.navigation.badge(self.nav.button(OVERVIEW), ("99+" if unread > 99 else str(unread)) if unread else "",
                              f"{unread} 条新 EC 超时 · 打开 EC 诊断查看" if unread else "")
        failure = self.ec.last_probe_failure if self.ec else None
        fused = getattr(self.worker, "ec_fused", False)
        result = getattr(self.worker, "ec_fuse_result", None)
        message = ""
        if fused:
            message = ("EC 保护 · 自动调度未确认" if result is False else "EC 保护已触发")
            if result is not None and not self.fuse_warned:
                self.fuse_warned = True
                text = ("ACPI 13 已达到熔断阈值，已阻止曲线接管。" if getattr(self.worker, "ec_fuse_prevented", False) else
                        "QDeck 已停止写入，已确认恢复本机自动调度。" if result else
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
            lang.put(self.ec_notice, message)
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
        self.seen_timeouts = self.acpi_timeouts
        self.navigation.badge(self.nav.button(OVERVIEW), "", "")
        self.refresh_ec_summary()

    def tick(self):
        for job in self.jobs[:]:
            future, done, failure_result = job
            if not future.done():
                continue
            self.jobs.remove(job)
            try:
                result = future.result()
            except Exception:
                qdeck_data.Log.exception("Qt 后台任务")
                if failure_result is NO_FAILURE_RESULT:
                    lang.put(self.feedback, "操作失败，见运行日志")
                    continue
                result = failure_result
            try:
                done(result)
            except Exception:
                qdeck_data.Log.exception("Qt 后台任务完成回调")
                lang.put(self.feedback, "操作失败，见运行日志")
        if self.quitting:
            return
        self.update_refresh_interval()
        self.update_ec_notice()
        if self.isVisible() and not self.isMinimized():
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
        keyblock = menu.addAction("切换按键屏蔽", self.toggle_keyblock)
        keyblock.setEnabled(not self.options.sim)
        menu.addSeparator()
        touchpad = menu.addAction("触摸板", self.toggle_touchpad)
        camera = menu.addAction("内置摄像头", self.toggle_camera)
        menu.addSeparator()
        menu.addAction("退出", self.shutdown)
        lang.refresh(menu)

        def refresh_actions():
            apply.setEnabled(bool(not self.options.sim and self.ec and self.ec.ready and self.worker.running))
            if self.options.sim or self.options.benchmark:
                touchpad.setEnabled(False)
                camera.setEnabled(False)
                return
            pad = qdeck_windows.touchpad_enabled()
            cam = built_in_camera()
            for action, title, state, busy in ((touchpad, "触摸板", pad, self.touchpad_target is not None),
                                               (camera, "内置摄像头", cam.enabled, self.camera_pending)):
                verb = "正在切换" if busy else "状态不可用" if state is None else "已开启" if state else "已关闭"
                lang.put(action, f"{title} · {verb}")
                action.setEnabled(state is not None and not busy and (action is touchpad or not self.options.dry_run))

        menu.aboutToShow.connect(refresh_actions)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_activated)
        self.tray.show()

    def tray_activated(self, reason):
        if reason != QSystemTrayIcon.ActivationReason.Trigger or self.quitting:
            return
        modal = QApplication.activeModalWidget()
        if modal is not None:
            modal.raise_()
            modal.activateWindow()
            return
        self.toggle_window()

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
        content.setContentsMargins(SECTION_GAP, 3 * GRID, SECTION_GAP, 3 * GRID)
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
        if self.quitting:
            return
        self.save_window_geometry()
        if not self.tray:
            self.showMinimized()
            return
        self.hide()
        if self.active_page == HISTORY:
            self.release_history_plot_data()
        self.show_toast("QDeck 已收进托盘。点击托盘图标可打开。")

    def apply_caption_theme(self):
        if QApplication.platformName() == "windows":
            qdeck_windows.set_caption_colors(int(self.winId()), self.theme_colors["bg"],
                                             self.theme_colors["text"])

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_caption_theme()
        if not getattr(self, "_watching_handle", False) and self.windowHandle():
            self.windowHandle().screenChanged.connect(self.schedule_fit)
            self._watching_handle = True
        self.schedule_fit()
        if self.worker:
            self.worker.history_only = False
        if self.active_page is None:
            self.goto(OVERVIEW)
        self.next_perf = 0
        self.update_refresh_interval()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self.worker:
            self.worker.history_only = True
        self.update_refresh_interval()
        if self.tray and not self.quitting:
            QTimer.singleShot(2000, self, self.release_hidden_surface)

    def release_hidden_surface(self):
        # Drop the native backing store, keeping widgets, edits and the tray alive.
        if (self.quitting or not self.tray or self.isVisible() or not self.isHidden()
                or not self.windowHandle() or QApplication.activeModalWidget()
                or QApplication.activePopupWidget() or self.graphics_pending):
            return
        self.destroy()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.update_refresh_interval()
            if self.isMinimized() and self.tray:
                QTimer.singleShot(0, self, lambda: self.isMinimized() and self.minimize_to_tray())

    def reveal(self):
        if self.notification and not self.isVisible():
            self.notification.close()
        self.next_battery = 0
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized():
            self.minimize_to_tray()
        else:
            self.reveal()

    def on_hotkey(self, name):
        if name == "toggle_window":
            self.toggle_window()
        elif name == "minimize_tray":
            self.minimize_to_tray()
        elif name == "toggle_fullscreen":
            if not self.isVisible() or self.isMinimized():
                self.reveal()
            self.toggle_fullscreen()
        elif name == "apply_now":
            self.apply_now()
        elif name == "toggle_keyblock":
            self.toggle_keyblock()
        elif name == "toggle_camera":
            self.toggle_camera()
        elif name in ("toggle_touchpad", "identify_keyboard", "toggle_internal_keyboard"):
            self.peripheral_shortcut(name)

    def peripheral_shortcut(self, name):
        if self.quitting or self.options.sim or self.options.benchmark:
            return
        panel = getattr(self, "keyboard_panel", None)
        if name == "toggle_internal_keyboard" and panel and panel.guard_mode in ("qdeck", "filter", "auto", "oem") and panel.phase in (
                "starting", "waiting", "locked", "standby", "pending"):
            # Recovery must not depend on the sampler or a connected receiver.
            panel.stop_guard("shortcut")
            return
        if self.shortcut_pending:
            return
        binding = self.hotkeys.active_binds().get(name)
        _, key = qdeck_windows.parse_hotkey(binding)
        if not key:
            return
        self.shortcut_pending = True
        deadline = time.monotonic() + 2

        def complete(result):
            self.shortcut_pending = False
            if self.quitting or binding != self.hotkeys.active_binds().get(name):
                return
            if not result or time.monotonic() >= deadline:
                self.show_toast("快捷键未执行，请松开按键后重试")
                return
            command, devices = result
            if name == "toggle_touchpad":
                if command == "touchpad":
                    self.toggle_touchpad()
                else:
                    self.show_toast("无法切换触摸板", icon="touchpad")
                return
            self.reveal()
            self.goto(PERIPHERALS)
            panel = self.keyboard_panel
            self.pages[PERIPHERALS].ensureWidgetVisible(panel.target, 0, 120)
            if panel.phase or panel.auto.isChecked():
                return
            panel.notice = ""
            panel.update_devices(devices)
            if name == "identify_keyboard" and command == "verify" and panel.identify.isEnabled():
                panel.identify_keyboard()
            elif name == "toggle_internal_keyboard" and command == "arm" and panel.selected_mode() in ("qdeck", "filter", "oem"):
                panel.toggle_lock()
            else:
                self.show_toast(panel.hint.text())

        self.run_io(lambda: qdeck_sampling.prepare_peripheral_shortcut(name, key, deadline),
                    complete, failure_result=None)

    def closeEvent(self, event):
        if self.exit_allowed:
            event.accept()
            return
        event.ignore()
        self.shutdown()

    def shutdown(self):
        if self.quitting:
            return
        if self.graphics_pending:
            self.show_toast("显卡操作进行中，请完成后再退出")
            return
        self.save_window_geometry()
        if self.cpu_pl1_test is not None:
            self.cpu_pl1_test.cancel()
        if self.monitor_starting:
            self.exit_requested = True
            return
        self.quitting = True
        if self.worker is None:
            self.finish_shutdown(True)
            return
        lang.put(self.status, "正在交还风扇控制权…")
        self.ec.stop_writes()
        self.run_io(self.worker.stop, self.finish_shutdown, failure_result=False)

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
                lang.put(self.status, "监控已停止 · 再次退出可重试交还")
                return
        if hasattr(self, "keyboard_panel"):
            self.keyboard_panel.shutdown()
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
            lang.put(self.status, "正在复制数据…")

            def move_data():
                try:
                    qdeck_data.relocate_app_data(self.data_destination, self.cfg)
                except OSError as error:
                    return str(error)
                return ""

            self.run_io(move_data, self.finish_data_move, failure_result="复制数据失败，见运行日志。")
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
        layout.setSpacing(SECTION_GAP)
        side, sidebar = card()
        side.setProperty("surface", "rail")
        rail = QScrollArea()
        rail.setFixedWidth(10 * PAGE_INSET)
        rail.setWidgetResizable(True)
        rail.setWidget(side)
        nav = QButtonGroup(side)
        scroll, main = scroll_page()
        self.setting_title = label("", "title")
        main.addWidget(self.setting_title)
        self.setting_content = QVBoxLayout()
        self.setting_content.setSpacing(SECTION_GAP)
        main.addLayout(self.setting_content)
        main.addWidget(qdeck_art.Art("settings",190,True),1)
        main.addStretch(0)
        self.setting_pages = {}
        self.setting_panel = None
        builders = dict(display=self.display_settings, theme=self.theme_settings, icon=self.icon_settings,
                        power=self.performance_settings, sampling=self.timing_settings,
                        hotkeys=self.hotkey_settings, startup=self.startup_settings,
                        data=self.data_settings, memory=self.memory_settings, about=self.about_settings)
        self.sections = {}
        self.setting_ids = {}
        self.setting_builders = []
        for index, entry in enumerate(DESKTOP["settings"]):
            group = entry["group"]
            if group not in self.sections:
                section = self.sections[group] = Section(group, self.palette_colors)
                section.last = index
                section.header.clicked.connect(lambda checked, s=section:
                                               self.select_setting(s.last) if checked else s.expand(False))
                sidebar.addWidget(section)
            section = self.sections[group]
            self.setting_ids[entry["id"]] = index
            self.setting_builders.append(builders[entry["id"]])
            tab = button(entry["label"], lambda checked=False, i=index: self.select_setting(i))
            tab.setProperty("side", True)
            glyph = dict(display="model",theme="moon",icon="layout-dashboard",power="fan",
                         sampling="ec",hotkeys="keyboard",startup="sun",data="chart-no-axes-combined",
                         memory="settings",about="circle-question-mark").get(entry["id"],"settings")
            tab.setProperty("settingGlyph",glyph)
            tab.setIcon(themed_icon(glyph,self.theme_colors["muted"]))
            tab.setCheckable(True)
            nav.addButton(tab, index)
            section.items.buttons.addWidget(tab)
        sidebar.addStretch()
        layout.addWidget(rail)
        layout.addWidget(scroll, 1)
        self.setting_nav = nav
        self.setting_rail = rail
        self.fit_setting_rail()
        self.setting_scroll = scroll
        self.select_setting(0)
        return page

    def select_setting(self, index):
        target = self.sections[DESKTOP["settings"][index]["group"]]
        target.last = index
        for section in self.sections.values():
            section.expand(section is target)
        tab = self.setting_nav.button(index)
        tab.setChecked(True)
        target.items.select(tab)
        previous = self.setting_panel
        if previous is not None and previous is self.setting_pages.get(index):
            return
        lang.put(self.setting_title, DESKTOP["settings"][index]["label"])
        if previous is not None:
            previous.hide()
            # These panels persist edits immediately and own no background jobs.
            if self.setting_key in ("power", "sampling", "theme", "icon"):
                if self.setting_key == "theme":
                    del self.theme_group
                elif self.setting_key == "icon":
                    del self.icon_preview
                elif self.setting_key == "sampling":
                    self.pawnio_button = None
                    self.pawnio_read_button = None
                del self.setting_pages[self.setting_ids[self.setting_key]]
                self.setting_content.removeWidget(previous)
                previous.deleteLater()
        self.setting_key = DESKTOP["settings"][index]["id"]
        if index not in self.setting_pages:
            page = self.setting_builders[index]()
            self.setting_content.addWidget(page)
            lang.translate_tree(page)
            self.setting_pages[index] = page
        self.setting_panel = self.setting_pages[index]
        self.setting_panel.show()
        self.setting_scroll.verticalScrollBar().setValue(0)
        self.setting_scroll.horizontalScrollBar().setValue(0)
        QTimer.singleShot(0, tab, lambda: self.setting_rail.ensureWidgetVisible(tab, 0, 4))

    def display_settings(self):
        from qdeck_screen_panel import display_settings
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SECTION_GAP)
        frame, box = card("文字与温度")
        form = QFormLayout()
        form.setHorizontalSpacing(SECTION_GAP)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        language = lang.selector(ComboBox(), self.cfg.get("ui", "language", default="system"),
                                 lambda code: self.cfg.set(code, "ui", "language"), self)
        form.addRow("语言", language)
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
        font_row.setSpacing(GAP)
        font_row.addWidget(font)
        font_row.addWidget(button("导入字体…", lambda: self.import_font(font)))
        font_row.addStretch()
        form.addRow("界面字体", font_row)
        form.addRow("预览", label("QDeck · 温控概览 · 27 °C", "muted"))
        box.addLayout(form)
        layout.addWidget(frame)
        layout.addWidget(display_settings(self))
        return page

    def graphics_settings(self):
        from qdeck_screen_panel import demo_display_settings, graphics_settings
        if self.options.sim or self.options.benchmark:
            return demo_display_settings(lambda: self.goto(PERIPHERALS))
        return graphics_settings(self)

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
        position = QWidget()
        position_row = QHBoxLayout(position)
        position_row.setContentsMargins(0, 0, 0, 0)
        self.nav_position_group = segmented(position_row, (("left", "竖版 · 左侧"), ("bottom", "横版 · 底部")),
                                            "left" if self.navigation.rail else "bottom", self.set_nav_position)
        setting_row(box, "导航布局", position)
        zoom = Switch()
        zoom.setAccessibleName("悬浮导航放大")
        zoom.setChecked(self.navigation.zoom_enabled)
        zoom.setEnabled(motion_enabled())
        motion.toggled.connect(zoom.setEnabled)
        zoom.toggled.connect(self.set_zoom)
        setting_row(box, "悬浮导航放大", zoom)
        self.theme_library = ComboBox()
        self.theme_library._literal = True
        self.theme_library.setAccessibleName("我的主题")
        self.theme_library.setMaximumWidth(330)
        self.theme_library.currentTextChanged.connect(self.theme_library.setToolTip)
        self.delete_theme_button = button("删除", self.delete_theme)
        self.theme_library.activated.connect(self.choose_theme)
        setting_row(box, "我的主题", self.theme_library, self.delete_theme_button,
                    button("导入主题", self.import_theme, primary=True))
        # setVisible(True) on an unparented widget would show a separate window.
        self.refresh_themes()
        setting_row(box, "独立主题编辑器", button("前往 GitHub 下载", self.theme_download), last=True)
        return frame

    def set_motion(self, enabled):
        QApplication.instance().setProperty("qdeckMotion", enabled)
        self.cfg.set(enabled, "ui", "animations")
        for choice in self.findChildren(PerformanceButton):
            choice.refresh_face()
        self.navigation.set_effect(self.theme_style.get("motion", 0))
        if not enabled:
            self.navigation.reset_zoom()
            for nav in self.findChildren(Navigation):
                nav.animation.stop()
                nav._sync_indicator()
            if hasattr(self, "battery_icon"):
                self.battery_icon.settle()
            if hasattr(self, "editor_slide") and self.editor_slide.state() == QVariantAnimation.State.Running:
                self.editor_slide.stop()
                self.finish_editor()

    def set_zoom(self, enabled):
        self.navigation.zoom_enabled = enabled
        self.navigation.reset_zoom()
        self.cfg.set(enabled, "ui", "dock_zoom")

    def selected_theme(self):
        from qdeck_theme_pack import library
        name = self.cfg.get("ui", "active_theme")
        return library(self.cfg).get(name) if isinstance(name, str) else None

    def refresh_themes(self):
        from qdeck_theme_pack import library
        self.theme_library.clear()
        for name in library(self.cfg):
            self.theme_library.addItem(name, name)
        selected = self.selected_theme()
        self.theme_library.setCurrentIndex(self.theme_library.findData(selected["name"]) if selected else -1)
        self.theme_library.setVisible(bool(self.theme_library.count()))
        self.delete_theme_button.setVisible(bool(self.theme_library.count()))
        self.theme_group.buttons()[-1].setVisible(bool(selected))
        self.delete_theme_button.setEnabled(bool(selected))

    def choose_theme(self, index):
        if not 0 <= index < self.theme_library.count():
            return
        self.cfg.set(self.theme_library.itemData(index), "ui", "active_theme", save=False)
        self.set_theme("custom")
        self.theme_group.buttons()[-1].setChecked(True)
        self.refresh_themes()

    def delete_theme(self):
        from qdeck_theme_pack import library
        name = self.theme_library.currentData()
        if not name or MessageDialog.question(self, "删除主题", f"确定删除「{name}」？") != MessageDialog.StandardButton.Yes:
            return
        items = library(self.cfg)
        items.pop(name, None)
        self.cfg.set(list(items.values()), "ui", "themes", save=False)
        self.cfg.set("", "ui", "active_theme")
        if self.theme_choice == "custom":
            self.set_theme("system")
            self.theme_group.buttons()[2].setChecked(True)
        self.refresh_themes()

    def theme_download(self):
        url = "https://github.com/youjin304/QDeckThemeEditor/releases/latest/download/QDeckThemeEditor.exe"
        try:
            os.startfile(url)
        except OSError:
            MessageDialog.information(self, "主题编辑器下载", url)

    def import_theme(self):
        from qdeck_theme_pack import library, load_theme, low_contrast
        path = dialog_file(self, "导入主题", filters="QDeck 主题 (*.json)")
        if not path:
            return
        try:
            theme = load_theme(path)
        except (ValueError, RecursionError, OSError):
            MessageDialog.warning(self, "无法导入", "请选择有效的 QDeck 主题（v1 ≤ 256 KiB，v2/v3 ≤ 2 MiB）。")
            return
        items = library(self.cfg)
        name = theme["name"]
        warnings = []
        if name in items and items[name] != theme:
            warnings.append("将替换同名主题。")
        for mode, title in (("light", "浅色"), ("dark", "深色")):
            issue = low_contrast(theme[mode])
            if issue:
                warnings.append(title + "版" + issue + "。")
        if warnings and MessageDialog.question(self, "确认导入", "".join(warnings) + "继续导入？") != MessageDialog.StandardButton.Yes:
            return
        if name not in items and len(items)>=24:
            MessageDialog.warning(self,"主题库已满","最多保存 24 套主题，请先移除不使用的主题。")
            return
        items[name] = theme
        self.cfg.set(list(items.values()), "ui", "themes", save=False)
        self.cfg.set(name, "ui", "active_theme", save=False)
        self.cfg.set(self.effective_theme, "ui", "theme_variant", save=False)
        self.refresh_themes()
        self.choose_theme(self.theme_library.currentIndex())
        self.show_toast("已应用「" + name + "」")

    def icon_settings(self):
        frame, box = card("应用图标")
        self.icon_preview = QLabel()
        self.icon_preview.setPixmap(self.app_icon().pixmap(48, 48))
        row(box, self.icon_preview, button("更换图标…", self.choose_icon),
            button("经典图标", self.use_classic_icon),
            button("恢复默认", self.reset_icon))
        return frame

    def use_classic_icon(self):
        self.cfg.set(True, "ui", "classic_icon")
        self.refresh_icon()

    def choose_icon(self):
        source = dialog_file(self, "更换图标", "", "图片 (*.png *.jpg *.jpeg *.ico)")
        if not source:
            return
        if qdeck_windows.make_icon_from_image(source, qdeck_data.custom_icon_path()):
            self.cfg.set(False, "ui", "classic_icon")
            self.refresh_icon()
        else:
            lang.put(self.feedback, "图标无法打开")

    def reset_icon(self):
        Path(qdeck_data.custom_icon_path()).unlink(missing_ok=True)
        self.cfg.set(False, "ui", "classic_icon")
        self.refresh_icon()

    def refresh_icon(self):
        icon = self.app_icon()
        self.setWindowIcon(icon)
        if hasattr(self, "icon_preview"):
            self.icon_preview.setPixmap(icon.pixmap(48, 48))
        if getattr(self, "tray", None):
            self.tray.setIcon(icon)
        if hasattr(self, "pin_refresh"):
            self.pin_refresh.start()

    def control_settings(self):
        frame, box = card("风扇调度")
        supported = self.device_profile.has_fan_control
        native = self.device_profile.uses_native_fan_control
        follow_text = "测试风扇曲线" if native else "跟随曲线"
        if not supported:
            follow_text = "跟随曲线不可用"
        available, following = self.fan_control_state()
        self.control_group = segmented(box, ((True, "只读监控"), (False, follow_text)),
                                       not following, self.change_mode, faces={True: "fan_read", False: "fan_follow"})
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
        self.update_device_controls((available, following))
        return frame

    def fan_control_state(self):
        available = bool(self.ec and self.worker and self.worker.running and self.device_profile.has_fan_control
                         and not self.options.dry_run and not self.fan_restore_pending
                         and not getattr(self, "pawnio_pending", False)
                         and not self.worker.latest.get("gpu_disabled")
                         and self.fan_restore_confirmed and self.ec.can_control)
        return available, available and not self.ec.dry_run

    def update_device_controls(self, control_state=None):
        if getattr(self, "pawnio_read_button", None) is not None:
            self.pawnio_read_button.setEnabled(self.pawnio_read_available())
        if self.light_panel is not None:
            ready = bool(self.ec and self.ec.can_change_lights and not self.options.dry_run)
            self.light_apply.setVisible(ready)
            self.light_apply.setEnabled(ready and not self.light_write_pending)
            lang.put(self.light_status, "开关、亮度、灯效和恢复默认用于预览" if ready else "灯光预览")
        if self.device_profile.has_fan_control and hasattr(self, "control_group"):
            read_only, follow = self.control_group.buttons()
            available, following = self.fan_control_state() if control_state is None else control_state
            read_only.setEnabled(not self.fan_restore_pending)
            follow.setEnabled(available)
            # Toggling a PerformanceButton restores its caption and tooltip.
            (follow if following else read_only).setChecked(True)
            locked = self.pawnio_lock_notice()
            if bool(locked) != getattr(follow, "_showing_lock", False):
                follow.mode_name = "跟随曲线已锁定" if locked else "跟随曲线"
                follow.setAccessibleName(follow.mode_name)
                follow.refresh_face()
                follow._showing_lock = bool(locked)
            if locked:
                follow.setToolTip(locked)
            if self.fan_restore_pending:
                text = "正在交还风扇控制权…"
            elif not self.fan_restore_confirmed:
                text = "风扇恢复未确认。点击「只读监控」重试交还。"
            elif self.options.dry_run:
                text = "当前会话仅监控。"
            elif self.ec is None:
                text = "正在检查风扇控制通道…"
            elif locked:
                text = locked
            elif self.worker and self.worker.latest.get("gpu_disabled"):
                text = "独显已禁用，缺少独显温度，双风扇曲线已暂停。"
            elif getattr(self.ec, "pawnio", False) is True:
                text = "PawnIO · 实验通道 · 跟随曲线" if following else self.ec.probe_msg
            elif available and self.device_profile.requires_session_arm:
                text = "通道已就绪。每次启动后均可手动启用跟随曲线。"
            else:
                text = self.ec.probe_msg
            lang.put(self.control_readiness, text)

    def light_settings(self, *, preview_profile=None):
        simulation = preview_profile is not None
        if not simulation:
            frame, box = card("灯光")
        else:
            frame = QWidget()
            frame.setProperty("panel", True)
            box = QVBoxLayout(frame)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(SECTION_GAP)
        profile = preview_profile if simulation else self.device_profile
        zones = profile.light_zones
        if not zones:
            box.addWidget(label("该机型未开放软件灯光控制。" if preview_profile else
                                "本机未开放软件灯光控制。", "muted"))
            return frame

        order = (3, 4, 5, 8, 7)
        zones = tuple(sorted(zones, key=lambda entry: order.index(entry[0])))
        if not simulation:
            self.light_panel = frame
            self.light_status = label("", "muted")
            box.addWidget(self.light_status)
        preview = LightingPreview({zone for zone, _ in zones}, self.palette_colors, profile.board)
        columns = QHBoxLayout()
        columns.setSpacing(SECTION_GAP)
        visual = QVBoxLayout()
        visual.setSpacing(GAP)
        visual.addWidget(preview)
        columns.addLayout(visual, 2)
        box.addLayout(columns)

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
        brightness_value = label("", "muted", numeric=True)
        effect_caption, brightness_caption = label("灯效"), label("亮度")
        light_toggle = Switch()
        selection_title = label("", "section")
        captions = dict(zones)

        def select_zone(zone):
            preview.select_zone(zone)
            zone_buttons[zone].setChecked(True)
            keyboard = zone in preview.KEYBOARD_ZONES
            lang.put(selection_title, captions[zone])
            lang.put(light_toggle, "键盘灯光" if keyboard else "灯光")
            light_toggle.setChecked(preview.lights_on[zone])
            lang.put(effect_caption, "键盘灯效" if keyboard else "灯效")
            lang.put(brightness_caption, "键盘亮度" if keyboard else "亮度")
            lang.put(hex_color, preview.zone_colors[zone].name().upper())
            with QSignalBlocker(effect), QSignalBlocker(brightness):
                effect.clear()
                for text, key in (("常亮", "static"), ("呼吸", "breathing"), ("多彩循环", "cycle")):
                    effect.addItem(text, key)
                if zone in {3, 4, 5}:
                    effect.addItem("流光", "wave")
                effect.setCurrentIndex(effect.findData(preview.effects[zone]))
                brightness.setValue(preview.brightness[zone])
            lang.put(brightness_value, f"{brightness.value()}%")

        def change_color(text):
            if hex_color.hasAcceptableInput():
                preview.set_zone_color(preview.active_zone, QColor("#" + text.removeprefix("#")))

        def finish_color():
            lang.put(hex_color, preview.zone_colors[preview.active_zone].name().upper())

        def choose_swatch(color):
            lang.put(hex_color, color)
            change_color(color)

        def change_effect():
            preview.set_zone_lighting(preview.active_zone, brightness.value(), effect.currentData())
            lang.put(brightness_value, f"{brightness.value()}%")

        def reset():
            preview.reset_zone(preview.active_zone)
            select_zone(preview.active_zone)

        zone_row = QHBoxLayout()
        visual.addLayout(zone_row)
        group = segmented(zone_row, zones, preview.active_zone, select_zone)
        zone_buttons = {zone: tab for (zone, _), tab in zip(zones, group.buttons(), strict=True)}
        preview.zone_clicked.connect(select_zone)
        zone_row.setStretch(0, 1)
        swatches = []
        for color in ("#FFFFFF", "#FC6E68", "#FFA778", "#FFCF72", "#5AE1AD", "#64E4E9", "#78A7FF", "#BA92FF"):
            swatch = button("", lambda checked=False, color=color: choose_swatch(color))
            swatch.setAccessibleName(color)
            swatch.setToolTip(color)
            swatch.setFixedSize(28, 28)
            swatch.setStyleSheet(f"QPushButton {{ background: {color}; padding: 0; }}")
            swatches.append(swatch)
        reset_button = button("恢复默认", reset)
        reset_button.setToolTip("恢复当前颜色与灯组设置")
        light_toggle.clicked.connect(lambda enabled: preview.set_lights_on(preview.active_zone, enabled))
        controls = QFrame()
        controls.setProperty("surface", "lightingControls")
        controls.setMinimumWidth(270)
        controls.setMaximumWidth(390)
        fields = QGridLayout(controls)
        fields.setContentsMargins(SECTION_GAP, SECTION_GAP, SECTION_GAP, SECTION_GAP)
        fields.setHorizontalSpacing(GAP)
        fields.setVerticalSpacing(SECTION_GAP)
        fields.setColumnStretch(1, 1)
        fields.setRowStretch(6, 1)
        fields.addWidget(selection_title, 0, 0, 1, 3)
        fields.addWidget(light_toggle, 1, 0, 1, 3, Qt.AlignmentFlag.AlignLeft)
        fields.addWidget(label("颜色"), 2, 0)
        fields.addWidget(hex_color, 2, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        palette = QHBoxLayout()
        palette.setSpacing(GRID)
        for swatch in swatches:
            swatch.setFixedSize(24, 24)
            palette.addWidget(swatch)
        palette.addStretch()
        fields.addLayout(palette, 3, 0, 1, 3)
        fields.addWidget(effect_caption, 4, 0)
        fields.addWidget(effect, 4, 1, 1, 2)
        fields.addWidget(brightness_caption, 5, 0)
        fields.addWidget(brightness, 5, 1)
        fields.addWidget(brightness_value, 5, 2, Qt.AlignmentFlag.AlignRight)
        actions = QHBoxLayout()
        actions.setSpacing(GAP)
        actions.addWidget(reset_button)
        if not simulation:
            self.light_apply = button("写入颜色", lambda: self.apply_light_color(
                preview.active_zone, captions[preview.active_zone], preview.zone_colors[preview.active_zone]))
            actions.addWidget(self.light_apply)
        actions.addStretch()
        fields.addLayout(actions, 7, 0, 1, 3)
        columns.addWidget(controls, 1)
        hex_color.textEdited.connect(change_color)
        hex_color.editingFinished.connect(finish_color)
        effect.currentIndexChanged.connect(change_effect)
        brightness.valueChanged.connect(change_effect)
        select_zone(preview.active_zone)
        if not simulation:
            self.update_device_controls()
        return frame

    def light_preview_settings(self):
        profiles = (
            ("雷神 911X", "NLXB", 0x30, 0x010D),
            ("雷神 ZERO", "NLZD", 0x32, 0x0200),
            ("雷神猎刃 16", "NL5", 0x34, 0x0200),
        )
        frame, layout = card()
        picker = ComboBox()
        picker.setAccessibleName("灯光预览机型")
        for caption, board, sku, protocol in profiles:
            base = qdeck_hardware.DeviceProfile(caption, board)
            picker.addItem(caption, qdeck_hardware.firmware_profile(base, sku, protocol, "other"))
        header = QHBoxLayout()
        header.setSpacing(GAP)
        header.addWidget(label("灯光预览", "section"))
        header.addStretch()
        header.addWidget(picker)
        layout.addLayout(header)
        remembered = next((index for index, (_, board, _, _) in enumerate(profiles)
                           if board == self.device_profile.board), 0)
        picker.setCurrentIndex(remembered)
        panel = self.light_settings(preview_profile=picker.currentData())
        layout.addWidget(panel)

        def select_model():
            nonlocal panel
            layout.removeWidget(panel)
            panel.hide()
            panel.setParent(None)
            panel.deleteLater()
            panel = self.light_settings(preview_profile=picker.currentData())
            layout.addWidget(panel)

        picker.currentIndexChanged.connect(select_model)
        return frame

    def apply_light_color(self, zone, caption, color):
        ec = self.ec
        if (self.quitting or self.light_write_pending or self.graphics_pending or self.options.dry_run
                or not (ec and ec.can_change_lights)):
            return
        rgb = color.red(), color.green(), color.blue()
        self.light_write_pending = True
        self.update_device_controls()

        def completed(ok):
            self.light_write_pending = False
            self.update_device_controls()
            if not ok:
                self.curve_notice(caption, ec.last_error or "固件灯光命令未获得确认。")

        self.run_io(lambda: ec.change_light_color(zone, rgb), completed, failure_result=False)

    def change_mode(self, dry):
        if not self.device_profile.has_fan_control:
            self.control_group.buttons()[0].setChecked(True)
            return
        available, following = self.fan_control_state()
        self.update_device_controls((available, following))
        if self.fan_restore_pending or (following and not dry) or (self.graphics_pending and not dry):
            return
        if self.options.sim or self.options.dry_run or not self.ec or not self.worker or not self.worker.running:
            MessageDialog.information(self, "只读监控", "当前会话只能监控。")
            return
        if dry and self.ec.dry_run and not self.ec.restore_required and self.fan_restore_confirmed:
            return
        if not dry:
            if not available:
                MessageDialog.warning(self, "风扇调度", self.ec.probe_msg)
                return
            title = "测试风扇接管" if self.device_profile.requires_session_arm else "接管风扇"
            prompt = "允许 QDeck 按曲线控制风扇？"
            if getattr(self.ec, "pawnio", False) is True:
                title = "测试 PawnIO 风扇调度"
                prompt = ("本次通过 PawnIO 直接访问 EC，仍可能遇到 ACPI 超时。请保持接电并关闭其他风扇工具。"
                          "仅在双路均为自动档时接管，目标下限 30%。通信中断时可能无法恢复自动调速。"
                          "是否仅本次跟随曲线？")
            elif getattr(self.device_profile, "trial_registers", False):
                prompt = ("此机型依据第三方资料适配，尚未通过 QDeck 实机验证。曲线限制的是风扇上限，"
                          "设得过低可能影响散热。仅在接电并确认双路自动调度后尝试接管。"
                          "是否仅本次启用？")
            if MessageDialog.question(self, title, prompt,
                                    defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
                return
        if not self.ec.set_session_follow(not dry) and not dry:
            self.update_device_controls()
            MessageDialog.warning(self, "风扇调度", self.ec.probe_msg)
            return
        if not dry:
            self.cfg.set(True, "control", "write_enabled", save=False)
        # Experimental consent lives in the controller, never in saved startup settings.
        self.cfg.set(dry or getattr(self.ec, "pawnio", False) is True, "control", "dry_run")
        if dry:
            self.fan_restore_pending = True

            # restore_auto 等待当前写入结束，再确认是否需要交还。
            def restore():
                try:
                    return self.ec.restore_auto()
                except Exception:
                    qdeck_data.Log.exception("交还风扇控制权")
                    return False

            self.run_io(restore, self.report_restore, failure_result=False)
        self.update_status()

    def report_restore(self, ok):
        self.fan_restore_pending = False
        self.fan_restore_confirmed = bool(ok)
        self.update_status()
        if ok:
            lang.put(self.feedback, "已交还风扇控制权")
        else:
            MessageDialog.warning(self, "风扇恢复未确认", "请查看运行日志，确认本机是否已恢复自动调度。")

    def config_switch(self, section, key, caption="", *, available=True):
        control = Switch(caption)
        control.setEnabled(available)
        control.setChecked(available and bool(self.cfg.get(section, key)))
        control.toggled.connect(lambda value: self.cfg.set(value, section, key))
        return control

    def performance_settings(self):
        frame, box = card("性能联动")
        for key, text in (("enabled", "监测电源方案"), ("auto_fan", "随电源方案切换风扇曲线"),
                          ("auto_ac", "拔电切办公，插电恢复"),
                          ("ec_switch", "固件功耗联动（手动确认）")):
            available = key != "ec_switch" or qdeck_hardware.GmWmiSensors.CODE_MODE in self.device_profile.firmware_writes
            checked = self.config_switch("perf_mode", key, available=available)
            checked.setAccessibleName(text)
            if not available:
                checked.setToolTip(self.device_profile.status)
            setting_row(box, text, checked, last=key == "ec_switch")
        return frame

    def current_performance(self):
        if self.options.sim or self.options.benchmark:
            return getattr(self, "sim_performance", "PowerSaving")
        guid = qdeck_windows.active_power_scheme().lower().strip("{}")
        self.standalone_power = guid in qdeck_windows.QDECK_POWER_GUIDS.values()
        return qdeck_windows.perf_mode_of_scheme(guid)

    def show_performance(self, key):
        if not hasattr(self, "performance_buttons"):
            return
        for value, choice in self.performance_buttons.items():
            choice.setChecked(value == key)
        self.performance_navigation.select(self.performance_buttons.get(key))
        info = qdeck_windows.PERF_MODE_INFO.get(key)
        origin = "QDeck 电源方案" if getattr(self, "standalone_power", False) else "当前电源方案"
        if self.options.sim or self.options.benchmark:
            origin = "模拟档位"
        lang.put(self.performance_text, f"{origin} · {info[0]}" if info else "当前使用其他电源方案")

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
        if self.quitting or self.performance_pending or self.graphics_pending:
            return
        if manual and getattr(self, "power_source", None) == 1:
            self.previous_scheme = ""
        if self.options.sim or self.options.benchmark:
            if key in qdeck_windows.PERF_MODE_INFO:
                self.sim_performance = key
                self.show_performance(key)
            return
        name = qdeck_windows.PERF_MODE_INFO[key][0]
        if key == current:
            if manual:
                self.show_toast(f"已经在「{name}」了")
            return
        if key in qdeck_windows.BATTERY_BLOCKED_MODES and qdeck_windows.on_battery():
            if manual:
                MessageDialog.warning(self, "性能模式", f"「{name}」需要连接电源。")
            return
        source = self.firmware_backend() if manual else None
        if source is not None and MessageDialog.question(
                self, "切换性能模式", f"切换到「{name}」并写入固件功耗档位？",
                defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
            return
        if self.cpu_pl1_test is not None:
            self.cpu_pl1_test.cancel()
        self.performance_pending = True
        self.run_io(lambda: self.switch_performance(key, source),
                    lambda result: self.performance_finished(result, name, manual, source is not None),
                    failure_result=(False, "切换性能模式失败，见运行日志。"))

    def switch_performance(self, key, source):
        if key == self.current_performance():
            return None, ""
        needs_ac = key in qdeck_windows.BATTERY_BLOCKED_MODES
        ok, detail = qdeck_windows.activate_performance(key)
        if not ok:
            return False, detail
        qdeck_data.Log.write(f"[perfmode] Windows={key} firmware_requested={source is not None}")
        if source is None:
            return True, ""
        cancelled = "电源方案已切换。运行状态已变化，固件功耗联动已取消。"
        if self.firmware_backend() is not source:
            return True, cancelled
        if (source.support_new_power_mode() or 0) < 262:
            return True, "电源方案已切换。当前固件不支持 EC 功耗联动。"
        if self.current_performance() != key:
            return True, "电源方案已被更改，已取消固件功耗联动。"
        if self.firmware_backend() is not source or (needs_ac and qdeck_windows.on_battery()):
            return True, cancelled
        number = qdeck_windows.PERF_EC_MODE[key]
        ok, detail = source.set_power_mode(number)
        if not ok:
            return True, f"电源方案已切换。EC 功耗联动失败。\n{detail}"
        if self.current_performance() != key:
            return True, "固件已读回，但电源方案再次变化，未更新原厂恢复档位。"
        if not qdeck_windows.set_control_center_mode(number):
            return True, "固件档位已读回。原厂恢复档位同步失败，重新插电后可能回到原设置。"
        return True, ""

    def performance_finished(self, result, name, manual, firmware):
        self.performance_pending = False
        ok, message = result
        self.show_performance(self.current_performance())
        self.next_perf = 0
        if ok is None and manual:
            self.show_toast(f"已经在「{name}」了")
        elif message and manual:
            MessageDialog.warning(self, "性能模式", message)
        elif message:
            lang.put(self.feedback, message)
        elif ok:
            label = "固件功耗档位" if firmware else "电源方案"
            lang.put(self.feedback, f"{label}已切换到「{name}」")

    def update_performance(self):
        if self.options.sim or self.options.benchmark or self.performance_pending:
            return
        now = time.monotonic()
        if now < self.next_perf:
            return
        self.next_perf = now + 3 if self.isVisible() else now
        cfg = self.cfg.data["perf_mode"]
        scheme = self.current_performance()
        self.show_performance(scheme)
        ac = qdeck_power.ac_line_status() if cfg.get("auto_ac") else None
        if not cfg.get("auto_ac"):
            self.power_source = None
            self.previous_scheme = ""
        elif ac in (0, 1) and not self.graphics_pending:
            changed = ac != self.power_source
            self.power_source = ac
            if changed:
                self.restore_attempts = 0
            if changed and ac == 0 and scheme in qdeck_windows.BATTERY_BLOCKED_MODES:
                self.previous_scheme = scheme
                self.apply_performance("PowerSaving", manual=False)
            elif ac == 1 and self.previous_scheme:
                # A queued switch can fail during resume. Confirm via Windows
                # on the next poll and never override a different active plan.
                if scheme == self.previous_scheme or (scheme and scheme != "PowerSaving"):
                    self.previous_scheme = ""
                elif scheme == "PowerSaving" and self.restore_attempts < 3:
                    self.restore_attempts += 1
                    self.apply_performance(self.previous_scheme, manual=False)
                elif self.restore_attempts >= 3:
                    qdeck_data.Log.write("[perfmode] 插电恢复未确认，停止重试")
                    self.previous_scheme = ""
        before, self.previous_perf = self.previous_perf, scheme
        if before is not None and before != scheme:
            qdeck_data.Log.write(f"[perfmode] Windows {before} -> {scheme} AC={ac}")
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

        def bind(name, control):
            control.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            control.setMinimumWidth(90)
            control.setValue(self.cfg.get("control", name))
            control.editingFinished.connect(lambda: self.change_ec_setting(name, control.value()))
            return control

        floor = self.device_profile.minimum_poll_ms
        interval = bind("poll_ms", QSpinBox(minimum=floor, maximum=10000, singleStep=250))
        reset = button("机型默认", lambda: self.use_default_sampling(interval))
        reset.setToolTip(f"应用 {self.device_profile.default_poll_ms} 毫秒采样间隔")
        setting_row(sampling_rows, "采样间隔（毫秒）", interval, reset)
        setting_row(sampling_rows, "写入死区（%）", bind("hysteresis_pct", QSpinBox(minimum=0, maximum=20)))
        gap = QDoubleSpinBox(minimum=qdeck_config.MIN_WRITE_GAP_S, maximum=60, singleStep=0.5, decimals=1)
        setting_row(sampling_rows, "最小写入间隔（秒）", bind("ec_write_min_gap_s", gap), last=True)
        setting_row(protection_rows, "熔断事件阈值", bind("ec_fuse_count", QSpinBox(minimum=1, maximum=30)))
        setting_row(protection_rows, "熔断窗口（分钟）", bind("ec_fuse_window_min", QSpinBox(minimum=1, maximum=1440)))
        fuse = Switch()
        fuse.setChecked(self.cfg.get("control", "ec_fuse_enabled"))
        fuse.toggled.connect(lambda on: self.change_ec_setting("ec_fuse_enabled", on))
        setting_row(protection_rows, "启用 EC 故障保护", fuse, last=True)
        box.addWidget(sampling)
        box.addWidget(protection)
        if getattr(self.device_profile, "pawnio_eligible", False) is True:
            backend, rows = card("风扇通信")
            self.pawnio_button = button("本次使用 PawnIO", self.choose_pawnio)
            self.pawnio_button.setEnabled(not self.options.sim and not self.options.dry_run
                                          and not getattr(self, "pawnio_pending", False)
                                          and getattr(self.ec, "pawnio", False) is not True)
            setting_row(rows, "实验通道", self.pawnio_button)
            self.pawnio_read_button = button("仅测试 CPU 读回", self.check_pawnio_read)
            self.pawnio_read_button.setEnabled(self.pawnio_read_available())
            setting_row(rows, "接管前诊断", self.pawnio_read_button, last=True)
            hint = label("默认使用 ec-probe。仅在启动后尚未接管时可切换，需单独安装官方 PawnIO 驱动。"
                         "重启后恢复默认通道。选择 PawnIO 后可单次测试 CPU 风扇读回，不会接管风扇。", "muted")
            hint.setWordWrap(True)
            rows.addWidget(hint)
            box.addWidget(backend)
        return frame

    def pawnio_read_available(self):
        return (not self.quitting and not self.options.sim and not self.options.dry_run
                and not self.fan_restore_pending and self.fan_restore_confirmed
                and not getattr(self, "pawnio_pending", False) and not self.graphics_pending
                and bool(self.worker and self.worker.running)
                and getattr(self.ec, "can_test_pawnio_read", False) is True)

    def check_pawnio_read(self):
        if not self.pawnio_read_available():
            return
        if MessageDialog.question(self, "仅测试 CPU 读回",
                                  "将直接访问 EC 一次，读取 CPU 风扇 0x2C，不下发转速。"
                                  "仍可能出现 ACPI 异常。请保持接电并关闭其他风扇工具。是否继续？",
                                  defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
            return
        if not self.pawnio_read_available():
            return
        self.pawnio_pending = True
        self.update_device_controls()

        def done(result):
            self.pawnio_pending = False
            self.update_device_controls()
            ok, message = result
            self.curve_notice("PawnIO 单次读回", message, warning=not ok)

        self.run_io(self.ec.test_pawnio_read, done, failure_result=(False, "CPU 读回测试中断"))

    def choose_pawnio(self):
        if (self.quitting or self.options.dry_run or self.options.sim or self.fan_restore_pending
                or getattr(self, "pawnio_pending", False) or not self.ec or not self.worker
                or not self.worker.running or self.graphics_pending):
            return
        if not self.ec.dry_run or self.ec.restore_required or self.ec.write_count:
            self.curve_notice("PawnIO", "请在新启动、尚未接管的只读会话中选择。")
            return
        if MessageDialog.question(self, "本次使用 PawnIO",
                                  "将加载已安装的官方驱动和 EC 模块，保持只读监控。"
                                  "本次不再使用 ec-probe。是否继续？",
                                  defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
            return
        self.pawnio_pending = True
        self.pawnio_button.setEnabled(False)
        self.update_device_controls()

        def done(result):
            self.pawnio_pending = False
            ok, message = result
            # The settings page may have been discarded or rebuilt during startup.
            if self.pawnio_button is not None:
                self.pawnio_button.setEnabled(not ok)
            self.update_device_controls()
            self.curve_notice("PawnIO", message, warning=not ok)

        self.run_io(self.ec.select_pawnio, done, failure_result=(False, "无法启动 PawnIO 通信进程"))

    def use_default_sampling(self, control):
        interval = self.device_profile.default_poll_ms
        control.setValue(interval)
        self.change_ec_setting("poll_ms", interval)

    def change_ec_setting(self, key, value):
        previous = self.cfg.get("control", key)
        if previous != value:
            if key == "poll_ms":
                self.history.set_interval(value / 1000)
            self.cfg.set(value, "control", key)
            qdeck_data.Log.write(f"[ec] 设置 {key}: {previous} → {value} · {qdeck_ec.ec_timing_text(self.cfg)}")

    def peripherals_page(self):
        page, layout = scroll_page()
        layout.setSpacing(12)
        def open_shortcuts():
            self.goto(SETTINGS)
            self.select_setting(self.setting_ids["hotkeys"])

        heading = QHBoxLayout()
        heading.addWidget(label("外设", "title"), 1)
        if not getattr(self.options, "keyboard_check", False):
            heading.addWidget(button("全局快捷键", open_shortcuts))
        layout.addLayout(heading)
        preview_lighting = self.options.sim and not self.options.benchmark and not getattr(self.options, "keyboard_demo", False) and not getattr(self.options, "keyboard_check", False)
        if preview_lighting:
            layout.addWidget(self.light_preview_settings())
        frame, devices = card("输入与摄像头")
        grid = QGridLayout()
        grid.setHorizontalSpacing(GAP)
        grid.setVerticalSpacing(GAP)
        devices.addLayout(grid)
        self.peripheral_controls = {}
        self.next_peripheral_check = 0.0
        self.peripheral_check_pending = False
        self.peripheral_revision = 0
        self.peripheral_states = {}
        for index, (key, title, change, settings) in enumerate((
                ("touchpad", "触摸板", self.toggle_touchpad, "devices-touchpad"),
                ("camera", "内置摄像头", self.toggle_camera, "camera"))):
            self.add_peripheral_controls(grid, index, key, title, change, settings)
        for separator in (1, 3, 5):
            line = QFrame()
            line.setProperty("peripheralDivider", True)
            line.setFixedWidth(1)
            grid.addWidget(line, 1, separator)
        layout.addWidget(frame)
        if not preview_lighting:
            layout.addWidget(self.light_settings())
        layout.addWidget(self.key_settings())
        layout.addStretch()
        return page

    def key_settings(self):
        from qdeck_keyboard import KeyboardPanel
        frame, box = card("键盘管理")
        self.keyboard_panel = KeyboardPanel(self, box)
        if self.keyboard_panel.check:
            return frame
        fields = QGridLayout()
        fields.setHorizontalSpacing(SECTION_GAP)
        fields.setVerticalSpacing(GAP)
        fields.setColumnStretch(0, 1)
        fields.setColumnStretch(1, 1)
        options = [(key, caption) for key, caption, _ in qdeck_windows.KEY_BLOCK_ITEMS]
        options.append(("block_on_start", "启动时启用按键屏蔽"))
        for index, (key, caption) in enumerate(options):
            fields.addWidget(self.config_switch("keys", key, caption), index // 2, index % 2)
        box.addLayout(fields)
        row(box, button("启用 / 停用按键屏蔽", self.toggle_keyblock))
        return frame

    def add_peripheral_controls(self, grid, index, key, title, change, settings_page):
        simulated = self.options.sim or self.options.benchmark
        toggle = PeripheralControl(key, f"{title}开关")
        toggle.clicked.connect(change)
        toggle.setEnabled(False)
        if simulated:
            toggle.set_state(key == "camera", False, "模拟 · 已开启" if key == "camera" else "模拟 · 已关闭")
        else:
            toggle.set_state(None, False, "正在检测…")

        def open_settings():
            try:
                os.startfile(f"ms-settings:{settings_page}")
            except OSError:
                self.show_toast(f"无法打开 Windows {title}设置")

        settings = PeripheralControl(key, f"打开 Windows {title}设置", settings=True)
        settings.clicked.connect(open_settings)
        settings.setEnabled(not simulated)
        column = index * 4
        grid.addWidget(label(title), 0, column, 1, 3, Qt.AlignmentFlag.AlignCenter)
        grid.addWidget(toggle, 1, column)
        grid.addWidget(settings, 1, column + 2)
        grid.setColumnStretch(column, 1)
        grid.setColumnStretch(column + 2, 1)
        self.peripheral_controls[key] = toggle

    @staticmethod
    def read_peripherals():
        touchpad = qdeck_sampling.touchpad_state(qdeck_windows.touchpad_enabled)
        try:
            camera = built_in_camera()
            camera_state = camera.enabled, camera.message
        except OSError:
            camera_state = None, "摄像头状态不可用"
        return {"touchpad": (touchpad, "状态不可用"), "camera": camera_state,
                "keyboards": qdeck_sampling.keyboard_groups()}

    def refresh_peripherals(self, *, force=False):
        if not hasattr(self, "peripheral_controls") or self.options.sim or self.options.benchmark or self.quitting:
            return
        if force:
            # A toggle supersedes any snapshot taken before the action.
            self.peripheral_revision += 1
            self.next_peripheral_check = 0
            self.show_peripheral_states()
        now = time.monotonic()
        if (self.peripheral_check_pending or self.camera_pending or self.touchpad_target is not None
                or now < self.next_peripheral_check
                or not any(toggle.isVisible() for toggle in self.peripheral_controls.values())):
            return
        self.next_peripheral_check = now + 1
        self.peripheral_check_pending = True
        revision = self.peripheral_revision

        def complete(states):
            self.peripheral_check_pending = False
            if self.quitting or revision != self.peripheral_revision:
                return
            self.peripheral_states = states
            if hasattr(self, "keyboard_panel"):
                self.keyboard_panel.update_devices(states.get("keyboards"))
            self.show_peripheral_states()

        self.run_io(self.read_peripherals, complete, failure_result={})

    def show_peripheral_states(self):
        for key, toggle in self.peripheral_controls.items():
            enabled, message = self.peripheral_states.get(key, (None, "状态不可用"))
            if key == "camera":
                pending, allowed = self.camera_pending, not self.options.dry_run
            else:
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
            if hasattr(self, "peripheral_states"):
                self.peripheral_states["touchpad"] = (target if confirmed else None, "正在检测…")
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
            if hasattr(self, "peripheral_states"):
                self.peripheral_states["camera"] = (None if error else target, "正在检测…")
            if not self.quitting:
                self.refresh_peripherals(force=True)
                state = "开启" if target else "关闭"
                self.show_toast(error or f"摄像头已{state}", icon="camera")

        self.run_io(change, complete, failure_result="切换摄像头失败，见运行日志")

    def toggle_keyblock(self):
        if self.options.sim or self.options.benchmark:
            return
        options = {} if self.keyboard.active() else self.cfg.data["keys"]
        if options and not any(options.get(key) for key, _, _ in qdeck_windows.KEY_BLOCK_ITEMS):
            options = {qdeck_windows.KEY_BLOCK_MAIN: True}
        self.keyboard.set_options(options)
        message = ("已启用按键屏蔽" if self.keyboard.active() else
                   "按键屏蔽启用失败" if options else "按键屏蔽已停用")
        lang.put(self.feedback, message)
        self.show_toast(message)

    def hotkey_settings(self):
        frame, box = card("全局快捷键")
        form = QFormLayout()
        editors = {}
        bindings = self.hotkey_values()
        for action, caption, hint in qdeck_windows.QT_HOTKEY_ACTIONS:
            editor = QLineEdit(bindings.get(action, ""))
            if hint:
                editor.setToolTip(lang.tr(hint))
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
            lang.put(status, message)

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
        toggle = values.get("toggle_window", "")
        if toggle and qdeck_windows.parse_hotkey(toggle) == qdeck_windows.parse_hotkey(values.get("minimize_tray", "")):
            values["minimize_tray"] = ""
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
        layout.setSpacing(SECTION_GAP)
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
            lang.put(self.startup_state, "当前会话为只读")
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
        lang.put(self.official_startup_state, "正在读取官方登录任务…")

        def completed(result):
            enabled, detail = result
            if enabled is None:
                lang.put(self.official_startup_state, detail)
            else:
                state = "已启用" if enabled else "已停用"
                lang.put(self.official_startup_state, f"官方登录任务 · {state}")
            self.official_disable.setEnabled(not self.options.dry_run and enabled is True)
            self.official_restore.setEnabled(not self.options.dry_run and enabled is False)

        self.run_io(qdeck_windows.official_cc_startup_state, completed,
                    failure_result=(None, "读取官方登录任务失败，见运行日志。"))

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
        lang.put(self.official_startup_state, "正在修改官方登录任务…")

        def completed(result):
            ok, detail = result
            self.refresh_official_startup()
            if not ok:
                self.curve_notice("官方控制台自启", detail)

        self.run_io(lambda: qdeck_windows.set_official_cc_startup(automatic), completed,
                    failure_result=(False, "修改官方登录任务失败，见运行日志。"))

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
        lang.put(self.startup_state, "正在读取登录任务…" if operation == "query" else "正在更新登录任务…")

        def completed(result):
            state, detail = result
            captions = {
                "enabled": "已启用 · 登录后启动到托盘",
                "disabled": "已停用",
                "missing": "未启用",
                "outdated": "自启仍指向旧版或旧位置，点击「启用」可更新",
                "stale": "自启目标文件已找不到。可停用，或点击「启用」更新到当前版本。",
            }
            lang.put(self.startup_state, captions.get(state, detail))
            self.startup_enable.setEnabled(state not in {"enabled", "conflict"})
            self.startup_disable.setEnabled(state not in {"missing", "disabled", "conflict"})
            if state == "error" and operation != "query":
                self.curve_notice("QDeck 开机自启", detail)

        self.run_io(lambda: qdeck_windows.qdeck_startup(str(program), command_args, operation), completed,
                    failure_result=("error", "访问 QDeck 登录任务失败，见运行日志。"))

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
            lang.put(self.feedback, f"已清理 {removed} 个日志" if removed else "没有可清理的日志")

    def memory_settings(self):
        frame, box = card("QDeck 常驻进程合计")
        self.process_memory = label("", "muted")
        self.process_memory.setWordWrap(True)
        box.addWidget(self.process_memory)
        self.refresh_process_memory()
        row(box, button("刷新", self.refresh_process_memory),
            button("整理工作集", self.trim_memory_now))
        box.addWidget(self.config_switch("mem", "trim_on_start", "启动后整理一次"))
        hint = label("整理后，程序需要的内存页会按需重新载入。", "muted")
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addWidget(self.config_switch("mem", "keep_sampler_pages", "保留采样进程启动时的工作集（重启生效）"))
        box.addWidget(self.config_switch("mem", "light_gpu", "精简独显采样"))
        note = label("保留温度和风扇转速，暂停独显频率、功耗、利用率和显存采集。"
                     "下次采样生效。若已加载 NVIDIA 监控库，退出并重新打开 QDeck 后可释放更多内存。", "muted")
        note.setWordWrap(True)
        box.addWidget(note)
        return frame

    def refresh_process_memory(self):
        try:
            main, worker, fans = qdeck_diagnostics.working_sets_mb(getattr(self.ec, "fan_process", None))
        except OSError:
            lang.put(self.process_memory, "暂时无法读取进程占用")
            return
        extra = f"  ·  PawnIO 通信进程  {fans:.1f} MiB" if fans else ""
        lang.put(self.process_memory, f"物理工作集  {main + worker + fans:.1f} MiB\n"
                                    f"主进程  {main:.1f} MiB  ·  采样进程  {worker:.1f} MiB{extra}\n"
                                    "不含短时工具和换出页。进程间共享页可能重复计数。")

    def trim_memory_now(self):
        def completed(result):
            before, after = result
            self.refresh_process_memory()
            if after:
                lang.put(self.feedback, f"工作集 {before:.1f} → {after:.1f} MiB")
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
            os_status = (f"本次监测 · ACPI 13 超时 {self.acpi_timeouts} 次"
                         f" · ACPI 15 非预期数据 {self.acpi_unexpected} 次")
        if self.acpi_last_timeout_at is not None:
            recent = datetime.fromtimestamp(self.acpi_last_timeout_at)
            os_status += f" · 最近超时 {recent:%Y-%m-%d %H:%M:%S}"
        lines = [os_status]
        if self.ec:
            backend = getattr(self.ec, "fan_backend", "EC 工具")
            lines.append(f"{backend} · 读取失败 {self.ec.read_fail_count} 次，写入失败 {self.ec.fail_count} 次，"
                         f"读回确认异常 {self.ec.confirm_fail_count} 次")
            if self.ec.last_fan_check and self.ec.last_fan_check not in self.ec.probe_msg:
                lines.append(self.ec.last_fan_check)
            if self.ec.last_probe_failure:
                stamp, operation, reg, source, detail = self.ec.last_probe_failure
                if detail in self.ec.probe_msg:
                    detail = self.ec.probe_msg
                elif self.ec.last_fan_check and self.ec.last_fan_check in self.ec.probe_msg:
                    lines.append(self.ec.probe_msg)
                lines.append(f"{stamp:%m-%d %H:%M:%S}  {operation} {reg} · {source} · {detail}")
            if getattr(self.ec, "last_release_issue", ""):
                for title, value in qdeck_diagnostics.fan_failure_details(self.ec):
                    lines.append(f"{title} · {value}")
        if getattr(self.worker, "ec_fused", False):
            state = qdeck_diagnostics.ec_fuse_state(self.worker)
            lines.append(f"EC 保护 · {state}")
        text = "\n".join(lines)
        for summary in summaries:
            if summary is not None and summary.text() != text:
                lang.put(summary, text)

    def open_log(self):
        path = qdeck_data.log_path()
        if os.path.isfile(path):
            os.startfile(path)
        else:
            lang.put(self.feedback, "暂无运行日志")

    def export_diagnostics(self):
        path = dialog_file(self, "导出诊断报告", "QDeck-diagnostics.txt", "文本 (*.txt)", save=True)
        if not path:
            return
        if self.options.sim or self.options.benchmark:
            Path(path).write_text(f"QDeck {APP_VERSION} · 模拟诊断\n", encoding="utf-8")
            return
        self.run_io(lambda: Path(path).write_text(qdeck_diagnostics.build_diagnostic_report(
            self, version=APP_VERSION, probe_buffer=False), encoding="utf-8"),
                    lambda _result: lang.put(self.feedback, "诊断报告已导出"))

    def export_adaptation(self):
        path = dialog_file(self.device_dialog or self, "导出机型适配包", "QDeck-adaptation.json", "JSON (*.json)", save=True)
        if not path:
            return

        def save():
            report = qdeck_diagnostics.build_adaptation_report(self, version=APP_VERSION)
            Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        self.run_io(save, lambda _result: lang.put(self.feedback, "机型适配包已导出"))

    def about_settings(self):
        from qdeck_update_panel import about_panel

        def can_install():
            return not self.quitting and self.update_installer is None and self.data_destination is None

        def install_downloaded(destination):
            self.update_installer = destination
            self.shutdown()

        return about_panel(self, APP_VERSION, can_install=can_install, install_downloaded=install_downloaded)

    def help_page(self):
        page, main = scroll_page()
        row(main,label("使用说明", "title"),qdeck_art.Art("help",58))
        for title, description in (
            ("风扇调度", "「风扇 → 风扇调度」可切换只读监控和跟随曲线。支持情况以设备详情为准。"),
            ("曲线编辑", "在「风扇 → 自定义模式」拖动控制点。单击空白处添加，右键删除。"),
            ("历史采样", "「历史」显示温度与风扇转速，有百分比记录时可切换查看。CSV 导出本次运行保留的样本。南桥（PCH）温度仅在传感器明确标识时记录，缺失时留空。"),
            ("EC 事件", "「概览 → EC 诊断 → 温控回放」可查看 ACPI 事件前后各 15 秒内的采样。"),
        ):
            frame, box = card(title)
            paragraph = label(description, "muted")
            paragraph.setWordWrap(True)
            box.addWidget(paragraph)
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
        fan_process = getattr(window.ec, "fan_process", None)
        for key, value in qdeck_diagnostics.process_memory_counts(fan_process).items():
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
                   "light_gpu": bool(window.worker and window.worker.latest.get("light_gpu")),
                   "tray_available": window.tray is not None,
                   "sample_ok": bool(window.worker and window.worker.latest.get("ok")),
                   "sensor": window.worker.status if window.worker else "未初始化"}
        payload["under_limit"] = all(
            phase.get("working_set", float("inf")) <= payload["limit_bytes"] for phase in results.values())
        report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        window.shutdown()

    timer.timeout.connect(sample)
    timer.start()


def main(argv=None, startup=None):
    options = arguments(argv)
    if options.cpu_pl1_worker:
        watts, seconds, directory = options.cpu_pl1_worker
        if not qdeck_cpu_pl1_test.enabled() or not (watts.isdecimal() and seconds.isdecimal()):
            return 2
        return qdeck_cpu_pl1_test.run_worker(int(watts), int(seconds), Path(directory))
    if options.benchmark and options.config is None:
        raise SystemExit("--benchmark requires --config")
    if options.benchmark:
        options.sim = True
    if options.memory_report and not options.benchmark:
        raise SystemExit("--memory-report requires --benchmark")
    options.dry_run |= options.sim or options.no_elevate or options.benchmark
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if not options.dry_run and not qdeck_windows.is_admin():
        # Success exits this process. A declined or failed launch must not
        # create a read-only window or signal an existing tray instance.
        result = qdeck_windows.elevate_and_exit()
        return 0 if result == 5 else 1
    # Avoid DirectWrite scanning the installed CJK fallback fonts for mixed
    # Chinese and monospace labels. Respect custom Qt platform selections.
    qt_args = [sys.argv[0]]
    if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM", "windows") == "windows":
        qt_args.extend(["-platform", "windows:fontengine=gdi"])
    app = QApplication(qt_args)
    app.setFont(QFont(UI_FONT, 9))
    app.setStyle("Fusion")
    QPixmapCache.setCacheLimit(128)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("QDeck")
    app.setApplicationVersion(APP_VERSION)
    if startup is None and not options.sim and not qdeck_windows.acquire_single_instance():
        qdeck_windows.signal_existing_instance()
        return 0
    if startup is None and not options.sim:
        qdeck_windows.recover_keyboard_driver(options)
        qdeck_hardware.identify_machine()
    cfg = startup.cfg if startup else qdeck_tray.load_config(options)[0]
    imported = cfg.get("ui", "font_file", default="")
    if imported and Path(imported).name == imported:
        directory = qdeck_data.active_fonts_dir(cfg.get("font_dir"), create=False)
        QFontDatabase.addApplicationFont(str(Path(directory, imported)))
    window = Window(cfg, options, startup)
    stopped = threading.Event()
    if not options.benchmark and not options.sim:
        threading.Thread(target=qdeck_windows.wait_show_requests, args=(window.activation.emit, stopped.is_set),
                         daemon=True, name="instance-notifier").start()
    action = startup.action if startup and startup.worker else None
    if not options.tray or not window.tray or action == "show":
        window.show()
    else:
        window.minimize_to_tray()
        if action == "menu":
            QTimer.singleShot(0, window, lambda: window.tray.contextMenu().popup(QCursor.pos()))
    if options.keyboard or options.keyboard_demo or options.keyboard_check:
        window.goto(PERIPHERALS)
        def show_keyboard():
            widget = window.keyboard_panel.target
            while widget and not isinstance(widget, QScrollArea):
                widget = widget.parentWidget()
            if widget:
                widget.ensureWidgetVisible(window.keyboard_panel.auto if options.keyboard_demo else window.keyboard_panel.target, 0, 155)
        QTimer.singleShot(400, window, show_keyboard)
    if options.memory_report:
        benchmark(window, options.memory_report)
    app.aboutToQuit.connect(stopped.set)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main(startup=_startup))
