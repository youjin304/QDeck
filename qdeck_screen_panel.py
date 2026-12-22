"""Display settings backed by Windows display and color management."""

import os
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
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
        state_text.setText(f"SKU 0x{state.sku:02X} · DDS {state.dds} · {branch}流程 · 当前{modes[state.current]}")
        if state.pending is not None:
            decision_text += f" 模拟重启后切到{modes[state.pending]}。"
        result.setText(decision_text.strip())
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
    dialog.button(buttons.Yes).setText("立即重启")
    dialog.button(buttons.No).setText("稍后重启")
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
        connect.setText("重新检测")
        connect.setEnabled(True)
        detect.setEnabled(page.status not in {"pending", "restart", "uncertain", "recovery"})
        for key, item in choices.items():
            item.setEnabled(key in page.modes)
            item.setToolTip("需重启" if key in page.restart else "")
        mark_active(page.current if page.status == "ready" else target if page.status == "verified" else "")
        if page.status == "ready":
            note = {"hdmi": "请拔下 HDMI 后再切换核显。",
                    "hybrid_first": "请先切换到混合模式并重启，再选择核显。"}.get(page.reason, "")
            info.setText(f"当前为{MODES[page.current]}。{note}")
            return
        name = MODES.get(target, "")
        info.setText({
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
            info.setText("只读启动时不可访问显卡固件。")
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
            info.setText("请先切回只读监控，等待风扇、灯光和性能操作完成。")
            return
        token = page.token if target else ""
        page = OemPage("busy")
        state = MuxState("unavailable")
        modes.hide()
        apply.hide()
        status.setText("使用 Windows 内屏切换前请重新检测。")
        window.graphics_pending = True
        connect.setEnabled(False)
        detect.setEnabled(False)
        for item in choices.values():
            item.setEnabled(False)
        info.setText("正在切换，请勿退出或重启…" if target else "正在读取固件状态…")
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
        status.setText(message)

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
            info.setText("使用原厂切换前请重新检测。")
            for item in choices.values():
                item.setEnabled(False)
        detect.setEnabled(False)
        apply.setEnabled(False)
        modes.setEnabled(False)
        status.setText("正在请求 Windows 切换内屏输出…" if destination else "正在检测内屏切换设备…")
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


def display_settings(window):
    frame, box = card("屏幕与颜色配置")
    form = QFormLayout()
    form.setHorizontalSpacing(SECTION_GAP)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    box.addLayout(form)
    screens, rates, profiles = ComboBox(), ComboBox(), ComboBox()
    available = label("—", "muted", numeric=True)
    colors = label("—", "muted")
    colors.setWordWrap(True)
    for widget in (screens, rates, profiles):
        widget.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    screens.setMinimumContentsLength(19)
    rates.setMinimumContentsLength(9)
    profiles.setMinimumContentsLength(16)
    profiles.currentTextChanged.connect(profiles.setToolTip)
    profiles.view().setTextElideMode(Qt.TextElideMode.ElideRight)

    refresh = ActionButton("重新检测")
    apply_rate = ActionButton("应用")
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
    form.addRow("当前刷新率", available)
    form.addRow("可用刷新率", field_actions(rates, apply_rate))
    form.addRow("当前颜色配置", colors)
    form.addRow("颜色配置文件", field_actions(profiles, apply_color, fill=True))
    row(box, add, settings)

    def update_device():
        device = screens.currentData()
        rates.clear()
        profiles.clear()
        if not device:
            available.setText("未检测到显示器")
            colors.setText("—")
            colors.setToolTip("")
            apply_rate.setEnabled(False)
            apply_color.setEnabled(False)
            add.setEnabled(False)
            return
        mode = qdeck_windows.display_mode(device)
        hz = mode.dmDisplayFrequency if mode is not None else 0
        available.setText(f"{hz} Hz  ·  {mode.dmPelsWidth} × {mode.dmPelsHeight}" if hz else "无法读取")
        supported = qdeck_windows.list_refresh_rates(device, current_mode=mode) if mode is not None else ()
        for rate in supported:
            rates.addItem(f"{rate} Hz", rate)
        rates.setCurrentIndex(rates.findData(hz))
        apply_rate.setEnabled(bool(hz) and rates.count() > 1)
        try:
            names, selected = display.profiles(device)
        except OSError as error:
            colors.setText("请在 Windows 显示设置中查看")
            colors.setToolTip(str(error))
            apply_color.setEnabled(False)
            add.setEnabled(False)
        else:
            colors.setText(Path(selected).stem if selected else "Windows 默认")
            colors.setToolTip(selected or "")
            for name in names:
                profiles.addItem(Path(name).stem, name)
                profiles.setItemData(profiles.count() - 1, Path(name).name, Qt.ItemDataRole.ToolTipRole)
            profiles.setCurrentIndex(profiles.findData(selected))
            apply_color.setEnabled(bool(names))
            add.setEnabled(True)

    def detect():
        previous = screens.currentData() or window.screen().name()
        with QSignalBlocker(screens):
            screens.clear()
            for number, screen in enumerate(QApplication.screens(), 1):
                device = screen.name()
                panel = qdeck_windows.screen_model_text(device, include_refresh=False) or screen.model()
                screens.addItem(f"{number} · {panel or '显示器'}", device)
            screens.setCurrentIndex(max(0, screens.findData(previous)))
        update_device()

    def change_rate():
        device, rate = screens.currentData(), rates.currentData()
        old = qdeck_windows.current_refresh_rate(device)
        if rate is None or old is None or rate == old:
            return
        ok, message = qdeck_windows.set_refresh_rate(rate, device, persist=False)
        if not ok:
            MessageDialog.warning(window, "刷新率", message)
            update_device()
            return
        dialog = MessageDialog(window, "保留刷新率", "",
                               MessageDialog.StandardButton.Yes | MessageDialog.StandardButton.No)
        dialog.button(MessageDialog.StandardButton.Yes).setText("保留")
        dialog.button(MessageDialog.StandardButton.No).setText("恢复")
        timer = QTimer(dialog, interval=1000)
        left = 15

        def countdown():
            nonlocal left
            if left <= 0:
                dialog.reject()
                return
            dialog.setText(f"保留 {rate} Hz？\n{left} 秒后恢复到 {old} Hz。")
            left -= 1

        timer.timeout.connect(countdown)
        countdown()
        timer.start()
        keep = dialog.exec() == MessageDialog.StandardButton.Yes
        timer.stop()
        ok, message = qdeck_windows.set_refresh_rate(rate if keep else old, device, persist=keep)
        if not ok:
            if keep:
                qdeck_windows.set_refresh_rate(old, device, persist=False)
            MessageDialog.warning(window, "刷新率", message)
        update_device()

    def change_profile():
        device, name = screens.currentData(), profiles.currentData()
        if not device or not name:
            return
        try:
            display.set_profile(device, name)
        except OSError as error:
            MessageDialog.warning(window, "颜色配置", str(error))
        update_device()

    def import_profile():
        device = screens.currentData()
        path = dialog_file(window, "添加颜色配置", "", "ICC / ICM (*.icc *.icm)")
        if not path:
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
    refresh.clicked.connect(detect)
    apply_rate.clicked.connect(change_rate)
    apply_color.clicked.connect(change_profile)
    add.clicked.connect(import_profile)
    settings.clicked.connect(lambda: os.startfile("ms-settings:display"))
    detect()
    return frame
