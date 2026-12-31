"""On-demand device information and EC diagnostics."""

from ctypes.wintypes import MSG
from datetime import datetime

from PySide6.QtCore import QEvent, QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QGridLayout, QHeaderView, QHBoxLayout,
    QPlainTextEdit, QScrollArea, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

import qdeck_diagnostics
import qdeck_ec_trace
import qdeck_hardware
from qdeck_dialogs import PanelDialog
from qdeck_widgets import GAP, ActionButton, GRID, SECTION_GAP, ComboBox, Navigation, data_font, label


NUMERIC_ALIGNMENT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


class AnchoredDialog(PanelDialog):
    def __init__(self, owner, title, width, height):
        super().__init__(owner, title)
        self.preferred_size = (width, height)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        content = QWidget()
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(content)
        self.scroll.viewport().setAutoFillBackground(False)
        content.setAutoFillBackground(False)
        self.body.addWidget(self.scroll)
        owner.installEventFilter(self)

    def showEvent(self, event):
        super().showEvent(event)
        self.place_over_owner()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and self.isVisible():
            if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
                self.place_over_owner()
            elif event.type() == QEvent.Type.Hide:
                self.hide()
        return super().eventFilter(watched, event)

    def nativeEvent(self, event_type, message):
        msg = MSG.from_address(int(message))
        # WM_SYSCOMMAND / SC_MOVE covers title-bar dragging and the system menu.
        if msg.message == 0x0112 and msg.wParam & 0xFFF0 == 0xF010:
            return True, 0
        return super().nativeEvent(event_type, message)

    def place_over_owner(self):
        owner = self.parentWidget()
        center = owner.frameGeometry().center()
        screen = QApplication.screenAt(center) or owner.screen()
        area = screen.availableGeometry()
        margins = self.windowHandle().frameMargins()
        preferred_width, preferred_height = self.preferred_size
        minimum = self.minimumSizeHint()
        content = self.scroll.widget().sizeHint()
        width = min(max(preferred_width, minimum.width(), content.width() + 50), area.width() - margins.left() - margins.right())
        height = min(max(preferred_height, minimum.height(), self.sizeHint().height(), content.height() + 100),
                     area.height() - margins.top() - margins.bottom())
        self.setFixedSize(width, height)
        frame = self.frameGeometry()
        x = max(area.left(), min(center.x() - frame.width() // 2, area.right() - frame.width() + 1))
        y = max(area.top(), min(center.y() - frame.height() // 2, area.bottom() - frame.height() + 1))
        self.move(x, y)


class DiskTable(QTreeWidget):
    def sizeHint(self):
        size = super().sizeHint()
        rows = min(self.topLevelItemCount(), 4)
        if rows:
            size.setHeight(self.header().sizeHint().height() + rows * self.sizeHintForRow(0)
                           + 2 * self.frameWidth() + 2)
        return size


class DeviceDetails(AnchoredDialog):
    def __init__(self, window):
        super().__init__(window, "设备详情", 680, 480)
        self.device_profile = window.device_profile
        self.manufacturer = qdeck_hardware.system_identity()[0]
        layout = self.content_layout
        hardware, info = window.overview_card("系统与固件", "model")
        fields = QGridLayout()
        fields.setHorizontalSpacing(SECTION_GAP)
        fields.setVerticalSpacing(GRID)
        self.firmware = {}
        for column, (key, title, value) in enumerate((
            ("model", "机型", window.model), ("board", "主板型号", window.device_profile.board or "—"),
            ("version", "BIOS 版本", "—"), ("ec", "EC 版本", "—"),
        )):
            fields.setColumnStretch(column, 1)
            fields.addWidget(label(title, "muted"), 0, column)
            self.firmware[key] = label(value, "section", numeric=True)
            self.firmware[key].setWordWrap(True)
            fields.addWidget(self.firmware[key], 1, column)
        info.addLayout(fields)
        self.profile = label(f"{window.device_profile.name} · {window.device_profile.status}", "muted")
        self.profile.setWordWrap(True)
        info.addWidget(self.profile)
        self.chassis = label("", "muted")
        info.addWidget(self.chassis)
        self.match_reason = label("", "muted")
        self.match_reason.setWordWrap(True)
        info.addWidget(self.match_reason)
        self.identity = label("", "muted")
        self.identity.setWordWrap(True)
        self.identity.hide()
        info.addWidget(self.identity)
        layout.addWidget(hardware)

        storage, box = window.overview_card("存储空间", "disk")
        self.disks = DiskTable()
        self.disks.setProperty("deviceTable", True)
        self.disks.setAccessibleName("磁盘容量")
        self.disks.setRootIsDecorated(False)
        self.disks.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.disks.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.disks.setUniformRowHeights(True)
        self.disks.setAlternatingRowColors(True)
        self.disks.setHeaderLabels(("盘符", "卷标 / 类型", "可用空间", "总容量"))
        header = self.disks.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (2, 3):
            self.disks.headerItem().setTextAlignment(column, NUMERIC_ALIGNMENT)
        box.addWidget(self.disks)
        self.disk_status = label("正在读取磁盘…", "muted")
        box.addWidget(self.disk_status)
        self.disks.hide()
        layout.addWidget(storage, 1)

        actions = QHBoxLayout()
        actions.setSpacing(GAP)
        actions.addStretch()
        export = ActionButton("导出适配包…")
        export.clicked.connect(window.export_adaptation)
        actions.addWidget(export)
        self.copy_machine_button = ActionButton("复制机型信息")
        self.copy_machine_button.clicked.connect(self.copy_machine)
        self.copy_machine_button.setEnabled(False)
        actions.addWidget(self.copy_machine_button)
        self.copy_button = ActionButton("复制详情")
        self.copy_button.clicked.connect(self.copy_details)
        self.copy_button.setEnabled(False)
        actions.addWidget(self.copy_button)
        layout.addLayout(actions)
        self.disk_info = []

    def set_firmware_identity(self, native):
        family, reason = self.device_profile.chassis_match(
            self.firmware["model"].text(), native, manufacturer=self.manufacturer)
        self.chassis.setText(f"模具家族 · {family or '待确认'}")
        self.match_reason.setText(f"识别依据 · {reason}")
        fields = []
        if native is not None:
            sku, protocol = qdeck_hardware.firmware_identity_text(native)
            fields.extend((f"固件 SKU {sku or '—'}", f"协议 {protocol or '—'}"))
            fields.append("固件监控" if native.native_verified else "系统监控")
            if qdeck_hardware.demo_display_flow(native):
                fields.append("匹配 Demo 新款显卡流程")
        self.identity.setText(" · ".join(fields))
        self.identity.setVisible(bool(fields))
        if self.isVisible():
            self.place_over_owner()

    def set_details(self, result):
        firmware, self.disk_info = result
        for key in ("version", "ec"):
            self.firmware[key].setText(firmware.get(key) or "—")
        self.disks.clear()
        numbers = data_font(self.disks.font())
        for disk in self.disk_info:
            name, kind = disk.get("label"), qdeck_hardware.disk_kind(disk)
            volume = f"{name} · {kind}" if name else kind
            total = disk.get("total")
            free_text = qdeck_hardware.fmt_bytes(disk["free"]) if total else "—"
            size_text = qdeck_hardware.fmt_bytes(total) if total else "—"
            item = QTreeWidgetItem((disk["root"].rstrip("\\"), volume, free_text, size_text))
            item.setToolTip(1, volume)
            for column in (2, 3):
                item.setFont(column, numbers)
                item.setTextAlignment(column, NUMERIC_ALIGNMENT)
            self.disks.addTopLevelItem(item)
        self.disk_status.setText("未检测到磁盘" if not self.disk_info else "")
        self.disk_status.setVisible(not self.disk_info)
        self.disks.setVisible(bool(self.disk_info))
        self.disks.updateGeometry()
        self.disks.scrollToTop()
        self.copy_machine_button.setEnabled(True)
        self.copy_button.setEnabled(True)
        if self.isVisible():
            self.place_over_owner()

    def machine_lines(self):
        model, board, bios, ec = [self.firmware[key].text() for key in ("model", "board", "version", "ec")]
        return [f"{self.manufacturer or '—'} · {model}", f"主板 {board} · BIOS {bios} · EC {ec}", self.chassis.text(),
                self.match_reason.text(), self.identity.text() or "固件 SKU / 协议 · 未取得"]

    def copy_machine(self):
        QApplication.clipboard().setText("\n".join(self.machine_lines()))

    def copy_details(self):
        lines = self.machine_lines() + [self.profile.text()]
        lines.extend(qdeck_hardware.fmt_disk_line(disk) for disk in self.disk_info)
        QApplication.clipboard().setText("\n".join(lines))


class ECDiagnostics(AnchoredDialog):
    tab_titles = ("Windows 事件 · 24 小时", "QDeck 异常", "本次 EC 操作", "温控回放")
    replay_tab = len(tab_titles) - 1

    def __init__(self, window):
        super().__init__(window, "EC 诊断", 690, 440)
        self.window_owner = window
        layout = self.content_layout
        status, overview = window.overview_card("EC 状态", "ec")
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        overview.addWidget(self.status)
        layout.addWidget(status)

        navigation = Navigation(subtle=True)
        self.tabs = QButtonGroup(navigation)
        for index, title in enumerate(self.tab_titles):
            tab = ActionButton(title)
            tab.setCheckable(True)
            tab.setProperty("segment", True)
            self.tabs.addButton(tab, index)
            navigation.buttons.addWidget(tab)
            tab.toggled.connect(lambda checked, item=tab: navigation.select(item) if checked else None)
            tab.setChecked(index == 0)
        navigation.buttons.addStretch()
        layout.addWidget(navigation)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.stack.addWidget(self.view)
        self.replay = self.build_replay()
        self.stack.addWidget(self.replay)
        self.records = ("正在读取…",) * self.replay_tab
        self.tabs.idToggled.connect(lambda _index, checked: self.show_records() if checked else None)

        actions = QHBoxLayout()
        actions.setSpacing(GAP)
        self.reload_button = ActionButton("刷新")
        self.reload_button.clicked.connect(self.reload)
        export = ActionButton("导出诊断报告…")
        export.clicked.connect(window.export_diagnostics)
        actions.addStretch()
        actions.addWidget(self.reload_button)
        actions.addWidget(export)
        layout.addLayout(actions)

    def build_replay(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(GAP)
        self.replay_event = ComboBox()
        self.replay_event.setAccessibleName("要回放的 Windows EC 事件")
        self.replay_event.setPlaceholderText("暂无可选事件")
        layout.addWidget(self.replay_event)
        self.replay_summary = label("正在读取事件…", "muted")
        self.replay_summary.setWordWrap(True)
        layout.addWidget(self.replay_summary)
        self.replay_samples = QTreeWidget()
        self.replay_samples.setProperty("deviceTable", True)
        self.replay_samples.setProperty("thermalReplay", True)
        self.replay_samples.setRootIsDecorated(False)
        self.replay_samples.setUniformRowHeights(True)
        self.replay_samples.setAccessibleName("事件前后的采样")
        self.replay_samples.setHeaderLabels(("距事件", "CPU 温度", "GPU 温度", "CPU 风扇", "GPU 风扇", "调度记录"))
        for column in range(5):
            self.replay_samples.headerItem().setTextAlignment(column, NUMERIC_ALIGNMENT)
        self.replay_samples.headerItem().setTextAlignment(5, Qt.AlignmentFlag.AlignCenter)
        self.replay_samples.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.replay_samples, 2)
        self.replay_operations = QPlainTextEdit()
        self.replay_operations.setReadOnly(True)
        self.replay_operations.setAccessibleName("同期 QDeck EC 操作")
        layout.addWidget(self.replay_operations, 1)
        self.replay_event.currentIndexChanged.connect(self.show_replay)
        return page

    def reload(self):
        if not self.reload_button.isEnabled() or self.window_owner.quitting:
            return
        self.reload_button.setEnabled(False)
        self.records = ("正在读取…",) * self.replay_tab
        self.show_records()
        self.window_owner.run_io(self.read_records, self.set_records, failure_result=(
            ("读取失败，见运行日志。",) * self.replay_tab, (),
        ))

    @staticmethod
    def event_caption(stamp, record, number):
        event_time = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M:%S")
        detail = "EC 响应超时" if number == 13 else "EC 返回未请求的数据"
        return f"{event_time}  ·  ACPI {number}  ·  {detail}  ·  记录 {record}"

    def read_records(self):
        records = ()
        if self.window_owner.options.sim or self.window_owner.options.benchmark:
            events = "模拟运行期间不读取 Windows 事件日志。"
        else:
            records = qdeck_diagnostics.recent_acpi_events(limit=80)
            if records is None:
                events = "Windows 事件日志读取失败。"
            else:
                lines = [self.event_caption(*event) for event in records]
                if len(records) == 80:
                    lines.append("此处显示最近 80 条，更多记录可通过诊断报告查看。")
                events = "\n".join(lines) or "最近 24 小时没有 ACPI 13 或 15 事件。"
        try:
            errors = "\n".join(reversed(qdeck_diagnostics.recent_ec_log(errors_only=True))) or "暂无 QDeck EC 异常记录。"
        except OSError as exc:
            errors = f"QDeck 日志读取失败。\n{exc}"
        operations = "\n".join(reversed(qdeck_ec_trace.ec_activity.tail(40))) or "本次运行暂无 EC 操作记录。"
        return (events, errors, operations), records or ()

    def set_records(self, result):
        self.records, events = result
        selected = self.replay_event.currentData()
        with QSignalBlocker(self.replay_event):
            self.replay_event.clear()
            for event in events:
                self.replay_event.addItem(self.event_caption(*event), event)
            if events:
                index = self.replay_event.findData(selected) if selected is not None else -1
                self.replay_event.setCurrentIndex(max(0, index))
        self.show_records()
        self.reload_button.setEnabled(True)

    def show_records(self):
        index = self.tabs.checkedId()
        if index == self.replay_tab:
            self.show_replay()
            self.stack.setCurrentWidget(self.replay)
            return
        if self.view.toPlainText() != self.records[index]:
            self.view.setPlainText(self.records[index])
        self.stack.setCurrentWidget(self.view)

    def show_replay(self):
        event = self.replay_event.currentData()
        self.replay_samples.clear()
        if event is None:
            self.replay_summary.setText(self.records[0])
            self.replay_operations.clear()
            return

        samples, operations = qdeck_diagnostics.temperature_replay(self.window_owner.history, event[0])
        if not operations:
            operations = qdeck_ec_trace.ec_activity.event_context(tuple(event))
        span = qdeck_diagnostics.EC_REPLAY_SECONDS
        summary = f"事件前后各 {span} 秒 · {len(samples)} 条样本" if samples else "本次运行没有保留该事件前后的采样。"
        self.replay_summary.setText(summary)

        def fan(rpm, percent):
            if rpm is not None:
                return f"{rpm:g} RPM"
            return f"{percent:g}%" if percent is not None else "—"

        temp = self.window_owner.temp
        numbers = data_font(self.replay_samples.font())
        for offset, sample, control in samples:
            _, cpu, gpu, cpu_pct, gpu_pct, cpu_rpm, gpu_rpm = sample
            item = QTreeWidgetItem((
                f"{offset:+.1f} 秒", temp(cpu), temp(gpu), fan(cpu_rpm, cpu_pct), fan(gpu_rpm, gpu_pct), control or "—",
            ))
            for column in range(5):
                item.setFont(column, numbers)
                item.setTextAlignment(column, NUMERIC_ALIGNMENT)
            item.setTextAlignment(5, Qt.AlignmentFlag.AlignCenter)
            self.replay_samples.addTopLevelItem(item)
        if samples:
            marker_index = next((i for i, (offset, _, _) in enumerate(samples) if offset >= 0), len(samples))
            event_time = datetime.fromtimestamp(event[0]).strftime("%H:%M:%S")
            marker = QTreeWidgetItem((f"事件发生 · {event_time} · ACPI {event[2]}",))
            marker.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = self.replay_samples.font()
            font.setBold(True)
            marker.setFont(0, font)
            palette = self.window_owner.palette_colors()
            marker.setForeground(0, QColor(palette["accent"]))
            marker.setBackground(0, QColor(palette["soft"]))
            self.replay_samples.insertTopLevelItem(marker_index, marker)
            marker.setFirstColumnSpanned(True)
        self.replay_operations.setPlainText("同期 QDeck EC 操作\n" + (
            "\n".join(operations) if operations else "没有保留同期操作记录。"
        ))
