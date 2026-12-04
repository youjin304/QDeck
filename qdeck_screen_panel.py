"""Display settings backed by Windows display and color management."""

import os
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QFormLayout, QHBoxLayout, QPushButton

from qdeck_dialogs import MessageDialog, dialog_file

import qdeck_windows
import qdeck_display as display
from qdeck_widgets import ComboBox, card, label


def display_settings(window):
    frame, box = card("屏幕与颜色配置")
    form = QFormLayout()
    form.setHorizontalSpacing(16)
    box.addLayout(form)
    screens, rates, profiles = ComboBox(), ComboBox(), ComboBox()
    available = label("—", "muted")
    colors = label("—", "muted")
    colors.setWordWrap(True)
    for widget in (screens, rates, profiles):
        widget.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    screens.setMinimumContentsLength(19)
    rates.setMinimumContentsLength(9)
    profiles.setMinimumContentsLength(16)
    profiles.currentTextChanged.connect(profiles.setToolTip)
    profiles.view().setTextElideMode(Qt.TextElideMode.ElideRight)

    refresh = QPushButton("重新检测")
    apply_rate = QPushButton("应用")
    apply_rate.setAccessibleName("应用刷新率")
    apply_color = QPushButton("应用")
    apply_color.setAccessibleName("应用颜色配置")
    add = QPushButton("添加 ICC / ICM…")
    settings = QPushButton("Windows 显示设置")
    def field_actions(field, *actions, fill=False):
        line = QHBoxLayout()
        line.setSpacing(8)
        line.addWidget(field, int(fill))
        for action in actions:
            line.addWidget(action)
        if not fill:
            line.addStretch()
        return line

    form.addRow("显示器", field_actions(screens, refresh, settings))
    form.addRow("当前刷新率", available)
    form.addRow("可用刷新率", field_actions(rates, apply_rate))
    form.addRow("当前颜色配置", colors)
    form.addRow("颜色配置文件", field_actions(profiles, apply_color, add, fill=True))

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
        hz = qdeck_windows.current_refresh_rate(device)
        available.setText(f"{hz} Hz  ·  {mode.dmPelsWidth} × {mode.dmPelsHeight}" if mode and hz else "无法读取")
        for rate in qdeck_windows.list_refresh_rates(device):
            rates.addItem(f"{rate} Hz", rate)
        rates.setCurrentIndex(rates.findData(hz))
        apply_rate.setEnabled(hz is not None and rates.count() > 1)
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
        screens.blockSignals(True)
        screens.clear()
        for number, screen in enumerate(QApplication.screens(), 1):
            device = screen.name()
            hz = qdeck_windows.current_refresh_rate(device)
            panel = qdeck_windows.screen_model_text(device).removesuffix(f" {hz}Hz") or screen.model()
            screens.addItem(f"{number} · {panel or '显示器'}", device)
        screens.setCurrentIndex(max(0, screens.findData(previous)))
        screens.blockSignals(False)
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
