"""Overview controls for the separately packaged CPU PL1 test."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QSpinBox, QVBoxLayout, QWidget

import qdeck_cpu_pl1_test as pl1
from qdeck_widgets import ComboBox, button, label


class CpuPl1TestPanel(QWidget):
    def __init__(self, parent, *, read_only=False):
        super().__init__(parent)
        self.process = None
        self.directory = None
        self.last_state = ""
        self.timer = QTimer(self, interval=200)
        self.timer.timeout.connect(self.poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        if not pl1.supported_device():
            self.status.setText("CPU PL1 测试目前适用于已验证的 911X（NLXB／TP122）")
            layout.addWidget(self.status)
            return
        if read_only:
            self.status.setText("当前会话为只读，CPU PL1 测试不可用")
            layout.addWidget(self.status)
            return

        controls = QHBoxLayout()
        controls.addWidget(label("CPU 长时功耗 PL1", "muted"))
        self.watts = QSpinBox(minimum=pl1.MIN_WATTS, maximum=pl1.MAX_WATTS, value=pl1.DEFAULT_WATTS,
                              suffix=" W", keyboardTracking=False)
        self.watts.setAccessibleName("测试 CPU 长时功耗 PL1")
        controls.addWidget(self.watts)
        self.duration = ComboBox()
        for seconds, caption in zip(pl1.TEST_DURATIONS, ("30 秒", "1 分钟", "3 分钟")):
            self.duration.addItem(caption, seconds)
        self.duration.setCurrentIndex(self.duration.findData(pl1.DEFAULT_DURATION))
        self.duration.setAccessibleName("PL1 测试时长")
        controls.addWidget(self.duration)
        self.apply_button = button("开始测试", self.start)
        self.restore_button = button("立即恢复", self.cancel)
        self.restore_button.setEnabled(False)
        controls.addWidget(self.apply_button)
        controls.addWidget(self.restore_button)
        controls.addStretch(1)
        layout.addLayout(controls)
        layout.addWidget(self.status)

    def start(self):
        if self.process is not None:
            return
        self.last_state = ""
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).with_name("qdeck_520.py")))
        try:
            self.directory = Path(tempfile.mkdtemp(prefix="qdeck-pl1-"))
            command.extend(("--cpu-pl1-worker", str(self.watts.value()), str(self.duration.currentData()),
                            str(self.directory)))
            # The separate process can restore the register even if the main window is closed.
            self.process = subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as error:
            self.status.setText(f"无法启动 PL1 测试 · {error}")
            self.clean_directory()
            return
        self.status.setText("正在读取原始 PL1／PL2…")
        self.watts.setEnabled(False)
        self.duration.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.restore_button.setEnabled(True)
        self.timer.start()

    def cancel(self):
        if self.process is not None and self.process.poll() is None:
            try:
                (self.directory / "cancel").touch()
            except OSError:
                self.status.setText("无法提前发出恢复请求，测试到时会自动恢复")
            else:
                self.status.setText("正在恢复原始 PL1…")
            self.restore_button.setEnabled(False)

    def poll(self):
        exited = self.process.poll() is not None
        try:
            status = json.loads((self.directory / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = {}
        state = status.get("state")
        if state and state != self.last_state:
            self.last_state = state
            self.status.setText(status["message"])
        if exited:
            if state not in {"done", "error"}:
                self.status.setText("测试进程已退出，未收到恢复结果")
            self.timer.stop()
            self.process = None
            self.clean_directory()
            self.watts.setEnabled(True)
            self.duration.setEnabled(True)
            self.apply_button.setEnabled(True)
            self.restore_button.setEnabled(False)

    def clean_directory(self):
        if self.directory is None:
            return
        try:
            for name in ("status.json", "status.tmp", "cancel"):
                (self.directory / name).unlink(missing_ok=True)
            self.directory.rmdir()
        except OSError:
            pass
        self.directory = None
