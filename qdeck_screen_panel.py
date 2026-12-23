"""Display settings backed by Windows display and color management."""

import math
import os
import time
from pathlib import Path

import qdeck_i18n as lang
from PySide6.QtCore import QObject, QEvent, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import QApplication, QFormLayout, QHBoxLayout, QVBoxLayout, QWidget

from qdeck_dialogs import MessageDialog, dialog_file

from qdeck_demo_display import DemoDisplayState, DisplayMode
from qdeck_oem_display import MODES, OemPage, oem_display
import qdeck_windows
import qdeck_display as display
from qdeck_mux import MuxState, windows_mux
from qdeck_widgets import GAP, ActionButton, SECTION_GAP, ComboBox, Navigation, button, card, label, row


def demo_display_settings(open_lighting):
    frame, box = card("原厂显卡模式 · 模拟")
    modes = {DisplayMode.HYBRID: "混合模式", DisplayMode.DISCRETE: "独显直连", DisplayMode.INTEGRATED: "集显模式"}
    scenarios = (
        ("911X · 固件表", 0x30, 1),
        ("911X · DDS 2 对照", 0x30, 2),
        ("新款 · 手动切换", 0x35, 1),
    )
    notices = {
        "unknown_capability": "固件能力不完整。",
        "dynamic_display": "原厂启用动态显示切换，跳过手动模式页。",
        "unknown_mode": "模式回帧不完整。",
        "restart_pending": "有一项设置等待模拟重启。",
        "already_active": "已在所选模式。",
        "bitlocker": "原厂 BitLocker 检查阻止了切换。",
        "hdmi": "HDMI 连接时无法切到集显模式。",
        "hybrid_first": "从独显启动后，需先切回混合模式。",
    }
    profile = ComboBox()
    profile.setAccessibleName("原厂显卡模拟机型")
    for name, sku, dds in scenarios:
        profile.addItem(name, (sku, dds))
    state_text = label("", "muted")
    state_text.setWordWrap(True)
    result = label("", "muted")
    result.setWordWrap(True)
    target = ComboBox()
    target.setAccessibleName("原厂模拟目标模式")
    for mode, name in modes.items():
        target.addItem(name, mode.value)
    apply = ActionButton("模拟切换")
    restart = ActionButton("模拟重启")
    row(box, profile, target, apply, restart)
    box.addWidget(state_text)
    actions = QHBoxLayout()
    actions.setSpacing(GAP)
    actions.addWidget(result, 1)
    actions.addWidget(button("查看灯光预览", open_lighting))
    box.addLayout(actions)
    state = None

    def render(decision_text=""):
        branch = "新款" if state.generation == "new" else "旧款"
        lang.put(state_text, f"SKU 0x{state.sku:02X} · DDS {state.dds} · {branch}流程 · 当前{modes[state.current]}")
        if state.pending is not None:
            decision_text += f" 模拟重启后切到{modes[state.pending]}。"
        lang.put(result, decision_text.strip())
        open_page = state.can_use_demo_page and state.pending is None
        target.setEnabled(open_page)
        apply.setEnabled(open_page and target.currentData() != state.current)
        restart.setEnabled(state.pending is not None)

    def select_scenario():
        nonlocal state
        sku, dds = profile.currentData()
        state = DemoDisplayState(sku, dds, DisplayMode.HYBRID, DisplayMode.HYBRID)
        with QSignalBlocker(target):
            target.setCurrentIndex(target.findData(DisplayMode.DISCRETE.value))
        render("固件和驱动操作均在内存中模拟。" if state.can_use_demo_page else notices["dynamic_display"])

    def simulate_switch():
        nonlocal state
        selected = DisplayMode(target.currentData())
        state, decision = state.simulate(selected)
        if decision.status != "ready":
            render(notices[decision.status])
            return
        driver = {"enable": "模拟启用独显驱动。", "disable": "模拟停用独显驱动。"}
        render(driver.get(decision.gpu_action, "") + ("已模拟提交模式。" if decision.restart else "模拟切换完成。"))

    def simulate_restart():
        nonlocal state
        state = state.simulate_restart()
        render("模拟重启完成。")

    profile.currentIndexChanged.connect(select_scenario)
    target.currentIndexChanged.connect(lambda: render())
    apply.clicked.connect(simulate_switch)
    restart.clicked.connect(simulate_restart)
    select_scenario()
    return frame


def _control_busy(window):
    return (window.performance_pending or window.fan_restore_pending or window.light_write_pending
            or (window.ec and (not window.ec.dry_run or window.ec.restore_required)))


def _offer_restart(window, name):
    if (window.quitting or window.options.dry_run or not window.ec or window.ec.simulated
            or window.graphics_pending or _control_busy(window)):
        return
    buttons = MessageDialog.StandardButton
    message = f"已提交「{name}」。" if name else "显卡模式正在等待重启。"
    dialog = MessageDialog(window, "重启以应用显卡模式",
                           message + "请保存工作。重启后可重新检测显卡模式。",
                           buttons.Yes | buttons.No)
    lang.put(dialog.button(buttons.Yes), "立即重启")
    lang.put(dialog.button(buttons.No), "稍后重启")
    dialog.setDefaultButton(buttons.No)
    if dialog.exec() != buttons.Yes or window.quitting:
        return
    if window.graphics_pending or _control_busy(window):
        MessageDialog.warning(window, "重启已取消", "请先切回只读监控，等待控制操作完成。")
    elif not qdeck_windows.request_windows_restart():
        MessageDialog.warning(window, "重启未确认", "请保存工作后从 Windows 开始菜单重启。")


def graphics_settings(window):
    frame = QWidget()
    columns = QHBoxLayout(frame)
    columns.setContentsMargins(0, 0, 0, 0)
    columns.setSpacing(12)
    panel, box = card()
    columns.addWidget(panel, 3)
    box.addWidget(label("显卡模式 · 实验性", "section"))
    info = label("检测本机支持的显卡模式，切换后可能需要重启。", "muted")
    info.setWordWrap(True)
    box.addWidget(info)
    connect = ActionButton("检测显卡模式")
    choices = {key: ActionButton(name) for key, name in MODES.items()}
    track = Navigation(subtle=True)
    track.set_mode_track()
    for item in choices.values():
        item.setProperty("segment", True)
        item.setCheckable(True)
        item.confirmed_only = True
        track.buttons.addWidget(item, 1)
    row(box, connect, track)

    def mark_active(mode):
        for key, item in choices.items():
            item.setChecked(key == mode)
        track.select(choices.get(mode))

    page = OemPage("idle")

    def show_oem(result, target):
        nonlocal page
        page = result
        window.graphics_pending = False
        if page.status in {"restart", "pending", "ready"}:
            window.set_notice("restart", "" if page.status == "ready" else "显卡切换待重启")
        lang.put(connect, "重新检测")
        connect.setEnabled(True)
        detect.setEnabled(page.status not in {"pending", "restart", "uncertain", "recovery"})
        for key, item in choices.items():
            item.setEnabled(key in page.modes)
            item.setToolTip("需重启" if key in page.restart else "")
        mark_active(page.current if page.status == "ready" else target if page.status == "verified" else "")
        if page.status == "ready":
            note = {"hdmi": "请拔下 HDMI 后再切换核显。",
                    "hybrid_first": "请先切换到混合模式并重启，再选择核显。"}.get(page.reason, "")
            lang.put(info, f"当前为{MODES[page.current]}。{note}")
            return
        name = MODES.get(target, "")
        lang.put(info, {
            "verified": f"已读回{name}。",
            "restart": f"已提交{name}。等待重启，重启后请重新检测。",
            "pending": "有待重启的显卡设置。请重启后重新检测。",
            "changed": "检测结果已过期或硬件状态有变化，请重新检测。",
            "dynamic": "固件启用动态显示切换，请使用下方 Windows 内屏输出。",
            "unknown": "显卡状态不完整，未提交切换。",
            "same": "已经处于所选模式。",
            "busy": "请退出原厂控制台并等待其他控制操作完成。",
            "blocked": "需要管理员权限及已初始化的硬件监控。",
            "identity": "固件身份复核未通过，无法使用手动切换。",
            "encrypted": "系统盘启用了 BitLocker 或无法确认保护状态，已取消切换。",
            "driver": "无法确认独显设备、配套驱动或内屏输出，未修改设备。",
            "aborted": "已取消切换，固件模式未提交。",
            "uncertain": "未能确认切换结果，请先检查设备管理器和显卡状态，避免重复提交。",
            "recovery": "驱动恢复未确认。请在设备管理器检查 NVIDIA 显卡和平台控制器是否启用。",
        }.get(page.status, "无法读取固件显卡状态，请稍后重新检测。"))
        if page.status in {"restart", "pending"}:
            # Defer the modal dialog until the current batch of IO callbacks has finished.
            submitted = name if page.status == "restart" else ""
            QTimer.singleShot(0, lambda: _offer_restart(window, submitted))

    def request(target=""):
        nonlocal page, state
        if window.graphics_pending or window.quitting or (target and target not in page.modes):
            return
        if window.options.dry_run:
            lang.put(info, "只读启动时不可访问显卡固件。")
            return
        if target:
            effect = "提交后可选择立即或稍后重启。" if target in page.restart else "会立即更改独显驱动状态。"
            prompt = f"切换到「{MODES[target]}」？{effect}可能短暂黑屏，请先保存工作并关闭使用独显的程序。"
        else:
            prompt = "读取原厂显卡状态？部分固件在查询时也会更新 CMOS 或 EC。此操作不会提交新的显卡模式。"
        if MessageDialog.question(window, "显卡模式", prompt,
                                  defaultButton=MessageDialog.StandardButton.No) != MessageDialog.StandardButton.Yes:
            return
        if window.quitting or window.graphics_pending:
            return
        if _control_busy(window):
            lang.put(info, "请先切回只读监控，等待风扇、灯光和性能操作完成。")
            return
        token = page.token if target else ""
        page = OemPage("busy")
        state = MuxState("unavailable")
        modes.hide()
        apply.hide()
        lang.put(status, "使用 Windows 内屏切换前请重新检测。")
        window.graphics_pending = True
        connect.setEnabled(False)
        detect.setEnabled(False)
        for item in choices.values():
            item.setEnabled(False)
        lang.put(info, "正在切换，请勿退出或重启…" if target else "正在读取固件状态…")
        window.run_io(lambda: oem_display(window.ec, target, token), lambda result: show_oem(result, target),
                      failure_result=OemPage("uncertain" if target else "failed"))

    connect.clicked.connect(lambda: request())
    for key, item in choices.items():
        item.setEnabled(False)
        item.clicked.connect(lambda checked=False, mode=key: request(mode))

    panel, box = card()
    columns.addWidget(panel, 2)
    box.addWidget(label("Windows 内屏输出", "section"))
    status = label("检查内屏是否支持切换输出显卡。", "muted")
    status.setWordWrap(True)
    box.addWidget(status)
    state = MuxState("unavailable")
    modes = ComboBox()
    modes.setAccessibleName("内屏输出方式")
    modes.hide()
    apply = ActionButton("应用")
    apply.setAccessibleName("应用内屏输出方式")
    apply.hide()
    detect = ActionButton("检测显卡切换")
    row(box, detect, modes, apply)

    def update_apply():
        apply.setEnabled(not window.options.dry_run and bool(state.token)
                         and modes.currentData() not in (None, state.preferred))

    def show_state(result, destination=""):
        nonlocal state
        window.graphics_pending = False
        state = result
        detect.setEnabled(True)
        modes.setEnabled(True)
        with QSignalBlocker(modes):
            modes.clear()
            if state.status == "ready":
                names = {"8086": "Intel", "10DE": "NVIDIA", "1002": "AMD", "5143": "Qualcomm"}
                modes.addItem("自动选择", "auto")
                for index, pci in enumerate(state.targets):
                    vendor, device = pci.split(":", 1)
                    modes.addItem(f"{names.get(vendor, vendor)} · {device}", str(index))
                modes.setCurrentIndex(modes.findData(state.preferred))
        ready = state.status == "ready"
        modes.setVisible(ready)
        apply.setVisible(ready)
        update_apply()
        if ready:
            current = modes.itemText(modes.findData(str(state.current)))
            message = f"内屏当前由 {current} 输出。"
            if destination and state.preferred != destination:
                message += " Windows 未确认所选模式。"
            elif state.preferred not in ("auto", str(state.current)):
                message += f" 已设为 {modes.currentText()}，尚未生效。"
            if destination:
                message += " 再次变更前请重新检测。"
        else:
            messages = {
                "unsupported": "当前 Windows 版本没有可用的内屏切换接口。",
                "unavailable": "Windows 没有报告可用的内屏切换设备。",
                "ambiguous": "无法确认两个独立的内屏切换目标。",
                "changed": "显卡配置已变化，请重新检测。",
            }
            fallback = ("未能确认切换结果，请重新检测当前状态。" if destination else "无法读取内屏切换状态。")
            message = messages.get(state.status, fallback)
        lang.put(status, message)

    def run_detection(destination="", token=""):
        nonlocal page
        if window.quitting or window.graphics_pending or window.performance_pending:
            return
        if destination and window.options.dry_run:
            return
        window.graphics_pending = True
        if page.token:
            page = OemPage("idle")
            mark_active("")
            lang.put(info, "使用原厂切换前请重新检测。")
            for item in choices.values():
                item.setEnabled(False)
        detect.setEnabled(False)
        apply.setEnabled(False)
        modes.setEnabled(False)
        lang.put(status, "正在请求 Windows 切换内屏输出…" if destination else "正在检测内屏切换设备…")
        window.run_io(lambda: windows_mux(destination, token), lambda result: show_state(result, destination),
                      failure_result=MuxState("failed"))

    def change():
        destination, token = modes.currentData(), state.token
        if not token or destination in (None, state.preferred):
            return
        message = f"将内屏输出设为「{modes.currentText()}」？切换时屏幕可能会短暂熄灭。"
        if MessageDialog.question(window, "切换内屏输出", message) == MessageDialog.StandardButton.Yes:
            run_detection(destination, token)

    modes.currentIndexChanged.connect(update_apply)
    detect.clicked.connect(lambda: run_detection())
    apply.clicked.connect(change)
    return frame


class DisplayConfirmation(MessageDialog):
    """A screen-relative confirmation with a deadline independent of timer ticks."""
    def __init__(self, owner, device, old, new):
        super().__init__(owner, "保留显示设置", self.summary(new),
                         self.StandardButton.Yes | self.StandardButton.No)
        self.device = device
        self.previous = self.summary(old)
        self.seconds = label("", "metric")
        self.seconds.setObjectName("displayCountdown")
        self.seconds.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.insertWidget(2, self.seconds)
        self.body.insertWidget(3, label(lang.tr("恢复") + " → " + self.previous, "muted"))
        lang.put(self.button(self.StandardButton.Yes), "保留")
        lang.put(self.button(self.StandardButton.No), "恢复")
        self.clock = QTimer(self, interval=100)
        self.clock.timeout.connect(self.tick)
        self.deadline = time.monotonic() + 15
        self.last_second = None
        self.tick()

    @staticmethod
    def summary(mode):
        return f"{mode[0]} × {mode[1]} · {mode[2]} Hz"

    def recenter(self):
        screen = next((s for s in QApplication.screens() if s.name() == self.device),
                      self.parentWidget().screen()) or QApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.setMinimumWidth(min(365, area.width()))
            self.setMaximumWidth(min(500, area.width()))
            self.adjustSize()
            rect = self.geometry()
            rect.moveCenter(area.center())
            if self.geometry() != rect:
                self.setGeometry(rect)

    def showEvent(self, event):
        super().showEvent(event)
        self.recenter()
        self.clock.start()

    def tick(self):
        left = max(0, math.ceil(self.deadline - time.monotonic()))
        if left != self.last_second:
            self.seconds.setText(f"{left} s")
            self.last_second = left
        if not left:
            self.reject()
        elif self.isVisible():
            self.recenter()

    def done(self, result):
        self.clock.stop()
        if time.monotonic() >= self.deadline:
            result = self.StandardButton.No.value
        # Never delay rollback for a fade-out animation.
        self.finish_close(result)


def display_settings(window):
    frame, box = card("屏幕与颜色配置")
    form = QFormLayout()
    form.setHorizontalSpacing(SECTION_GAP)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    box.addLayout(form)
    screens, sizes, rates, profiles = ComboBox(), ComboBox(), ComboBox(), ComboBox()
    for field, name in zip((screens,sizes,rates,profiles), ("displayTarget","displaySize","displayHz","iccProfile")):
        field.setObjectName(name)
        field._literal = True
    available = label("—", "muted", numeric=True)
    colors = label("—", "muted")
    colors.setWordWrap(True)
    for widget in (screens, sizes, rates, profiles):
        widget.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    screens.setMinimumContentsLength(19)
    sizes.setMinimumContentsLength(15)
    rates.setMinimumContentsLength(9)
    profiles.setMinimumContentsLength(16)
    profiles.currentTextChanged.connect(profiles.setToolTip)
    profiles.view().setTextElideMode(Qt.TextElideMode.ElideRight)

    refresh = ActionButton("重新检测")
    apply_size = ActionButton("应用")
    apply_size.setObjectName("applyResolution")
    apply_size.setAccessibleName("应用分辨率")
    apply_rate = ActionButton("应用")
    apply_rate.setObjectName("applyRefreshRate")
    apply_rate.setAccessibleName("应用刷新率")
    apply_color = ActionButton("应用")
    apply_color.setAccessibleName("应用颜色配置")
    add = ActionButton("添加 ICC / ICM…")
    settings = ActionButton("Windows 显示设置")
    def field_actions(field, *actions, fill=False):
        line = QHBoxLayout()
        line.setSpacing(GAP)
        line.addWidget(field, int(fill))
        for action in actions:
            line.addWidget(action)
        if not fill:
            line.addStretch()
        return line

    form.addRow("显示器", field_actions(screens, refresh, fill=True))
    form.addRow("桌面模式", available)
    form.addRow("分辨率", field_actions(sizes, apply_size))
    form.addRow("可用刷新率", field_actions(rates, apply_rate))
    form.addRow("当前颜色配置", colors)
    form.addRow("颜色配置文件", field_actions(profiles, apply_color, fill=True))
    row(box, add, settings)

    entries = []
    supported = {}
    generation = 0
    applying = False

    def snapshot():
        try:
            groups = display.active_displays(physical=True)
        except OSError:
            return None
        found = []
        for device, targets in groups.items():
            mode = qdeck_windows.display_mode(device)
            desktop = (mode.dmPelsWidth, mode.dmPelsHeight, mode.dmDisplayFrequency) if mode else ()
            for target in targets:
                found.append((target, desktop, len(targets)>1))
        return sorted(found, key=lambda item: (item[0].device, item[0].identity))

    def enable_apply(*_):
        i = screens.currentIndex()
        old = entries[i][1] if 0 <= i < len(entries) else ()
        enabled = bool(old) and not window.options.dry_run and not applying
        apply_size.setEnabled(enabled and bool(sizes.currentData()) and sizes.currentData() != old[:2])
        apply_rate.setEnabled(enabled and bool(rates.currentData()) and rates.currentData() != old[2])

    def update_device(*_):
        nonlocal generation, supported
        generation += 1
        token = generation
        supported = {}
        for field in (rates, sizes, profiles):
            with QSignalBlocker(field):
                field.clear()
        for control in (apply_size, apply_rate, apply_color, add):
            control.setEnabled(False)
        lang.put(colors, "—")
        colors.setToolTip("")
        i = screens.currentIndex()
        if i < 0:
            lang.put(available, "未检测到显示器")
            return
        target, desktop, shared = entries[i]
        device = target.device
        if not desktop:
            lang.put(available, "无法读取")
            return
        width, height, hz = desktop
        suffix = "  ·  复制模式共享设置" if shared else ""
        lang.put(available, f"{width} × {height}  ·  {hz} Hz{suffix}")
        if shared:
            lang.put(colors, "请在 Windows 显示设置中查看")

        def query():
            mode = qdeck_windows.display_mode(device)
            modes = qdeck_windows.display_choices(device, mode) if mode else {}
            try:
                profile = None if shared else display.profiles(device)
            except OSError:
                profile = None
            return modes, profile

        def ready(result):
            nonlocal supported
            if token != generation or screens.currentData() != device:
                return
            if not result or not result[0]:
                lang.put(available, "无法读取")
                lang.put(colors, "请在 Windows 显示设置中查看")
                return
            supported, profile = result
            with QSignalBlocker(sizes):
                for size in sorted(supported,reverse=True):
                    sizes.addItem(f"{size[0]} × {size[1]}",size)
                sizes.setCurrentIndex(next((j for j in range(sizes.count())
                                            if sizes.itemData(j)==(width,height)), -1))
            with QSignalBlocker(rates):
                for rate in supported.get((width, height), ()):
                    rates.addItem(f"{rate} Hz", rate)
                rates.setCurrentIndex(rates.findData(hz))
            enable_apply()
            if profile is None:
                lang.put(colors, "请在 Windows 显示设置中查看")
                return
            names, selected = profile
            lang.put(colors, Path(selected).stem if selected else "Windows 默认")
            colors.setToolTip(selected or "")
            for name in names:
                profiles.addItem(Path(name).stem, name)
                profiles.setItemData(profiles.count()-1, Path(name).name, Qt.ItemDataRole.ToolTipRole)
            profiles.setCurrentIndex(profiles.findData(selected))
            apply_color.setEnabled(bool(names) and not window.options.dry_run)
            add.setEnabled(not window.options.dry_run)

        window.run_io(query, ready, failure_result=None)

    def detect(force=True):
        nonlocal entries
        if applying or window.quitting:
            return
        found = snapshot()
        if found is None:
            if entries:
                lang.put(available, "无法读取")
                apply_size.setEnabled(False)
                apply_rate.setEnabled(False)
                apply_color.setEnabled(False)
                add.setEnabled(False)
                retry.start(600)
                return
            found = []
        if found == entries and not force:
            return
        previous = entries[screens.currentIndex()][0].identity if screens.currentIndex()>=0 else None
        entries = found
        screen = window.screen()
        preferred = screen.name() if screen else ""
        selected = next((j for j,(t,_,_) in enumerate(entries) if t.device == preferred),0)
        with QSignalBlocker(screens):
            screens.clear()
            for number, (target, desktop, shared) in enumerate(entries, 1):
                signal = f"  ·  {target.signal:g} Hz" if target.signal else ""
                screens.addItem(f"{number} · {target.title or target.device}{signal}",target.device)
                if target.identity == previous:
                    selected = number-1
            screens.setCurrentIndex(selected if entries else -1)
        update_device()

    def apply_display(resize):
        nonlocal applying
        control = apply_size if resize else apply_rate
        if window.options.dry_run or applying or not control.isEnabled():
            return
        target, old, _ = entries[screens.currentIndex()]
        device = target.device
        if resize:
            size = sizes.currentData()
            options = supported.get(size, ())
            if not options:
                MessageDialog.warning(window, "分辨率", "驱动未提供此显示模式")
                return
            desired = (*size, min(options, key=lambda hz: abs(hz - old[2])))
        else:
            desired = (*old[:2], rates.currentData())

        def same_target():
            found = snapshot()
            return found is not None and any(t.device == device and t.identity == target.identity
                                             for t, _, _ in found)

        def apply(mode, persist):
            if resize:
                return qdeck_windows.set_resolution(mode[:2], device, persist=persist, hz=mode[2])
            return qdeck_windows.set_refresh_rate(mode[2], device, persist=persist)

        if not same_target() or qdeck_windows.desktop_mode(device) != old:
            detect()
            MessageDialog.warning(window, "显示设置", "显示设备或模式已变化，请重新选择。")
            return
        applying = True
        enable_apply()
        saved = False
        saving = False
        dialog = None
        errors = []
        try:
            ok, message = apply(desired, False)
            if not ok:
                errors.append(message)
            else:
                dialog = DisplayConfirmation(window, device, old, desired)
                if dialog.exec() == MessageDialog.StandardButton.Yes:
                    if same_target() and qdeck_windows.desktop_mode(device) == desired:
                        saving = True
                        saved, message = apply(desired, True)
                        if not saved:
                            errors.append(message)
                    else:
                        errors.append("显示设备或模式已变化，未保存。")
        except Exception as error:
            errors.append(str(error))
        finally:
            if dialog is not None:
                dialog.clock.stop()
                dialog.deleteLater()
            try:
                if not saved:
                    if not same_target():
                        errors.append("无法确认原显示设备，请在 Windows 显示设置中检查。")
                    elif saving or qdeck_windows.desktop_mode(device) != old:
                        restored, message = apply(old, saving)
                        if not restored:
                            errors.append(lang.tr("恢复") + " · " + message)
            finally:
                applying = False
                detect()
        if errors:
            MessageDialog.warning(window, "显示设置", "\n".join(errors))

    def change_profile():
        device, name = screens.currentData(), profiles.currentData()
        if not device or not name or window.options.dry_run or snapshot() != entries:
            detect()
            return
        try:
            display.set_profile(device, name)
        except OSError as error:
            MessageDialog.warning(window, "颜色配置", str(error))
        update_device()

    def import_profile():
        device = screens.currentData()
        path = dialog_file(window, "添加颜色配置", "", "ICC / ICM (*.icc *.icm)")
        if not path or window.options.dry_run or snapshot() != entries:
            return
        try:
            name = display.add_profile(device, path)
        except OSError as error:
            MessageDialog.warning(window, "颜色配置", str(error))
            return
        update_device()
        index = profiles.findData(name)
        if index >= 0:
            profiles.setCurrentIndex(index)

    screens.currentIndexChanged.connect(update_device)
    sizes.currentIndexChanged.connect(enable_apply)
    rates.currentIndexChanged.connect(enable_apply)
    refresh.clicked.connect(lambda: detect(True))
    apply_size.clicked.connect(lambda: apply_display(True))
    apply_rate.clicked.connect(lambda: apply_display(False))
    apply_color.clicked.connect(change_profile)
    add.clicked.connect(import_profile)
    settings.clicked.connect(lambda: os.startfile("ms-settings:display"))
    # Qt reports logical screens. A cloned output may appear without screenAdded.
    retry = QTimer(frame, singleShot=True)
    retry.timeout.connect(lambda: detect(True) if frame.isVisible() else None)
    poll = QTimer(frame, interval=1500)
    poll.timeout.connect(lambda: detect(False) if not window.isMinimized() else None)

    class Watch(QObject):
        def changed(self, *_):
            if frame.isVisible():
                retry.start(180)

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show:
                retry.start(0)
                poll.start()
            elif event.type() == QEvent.Type.Hide:
                retry.stop()
                poll.stop()
            return False

    frame.display_watch = Watch(frame)
    frame.installEventFilter(frame.display_watch)
    app = QApplication.instance()
    app.screenAdded.connect(frame.display_watch.changed)
    app.screenRemoved.connect(frame.display_watch.changed)
    app.primaryScreenChanged.connect(frame.display_watch.changed)
    for control in (apply_size, apply_rate, apply_color, add):
        control.setEnabled(False)
    return frame
