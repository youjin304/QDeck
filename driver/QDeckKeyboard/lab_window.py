"""Standalone test window for an isolated signed-driver test system only."""
import ctypes
from pathlib import Path
import os
import sys
import subprocess
import threading
from queue import Queue, Empty, Full

from PySide6.QtCore import Signal, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

ticks = ctypes.windll.kernel32.GetTickCount64
ticks.restype = ctypes.c_ulonglong


class LabWindow(QWidget):
    message = Signal(str)
    ended = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("QDeck · Keyboard Lab")
        box = QVBoxLayout(self)
        self.info = QLabel("仅供隔离测试环境使用。先接好外接键盘。")
        self.action = QPushButton("开始外接 F8 验证")
        box.addWidget(self.info)
        box.addWidget(self.action)
        self.guard = None
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.beat)
        self.action.clicked.connect(self.toggle)
        self.message.connect(self.read)
        self.ended.connect(self.reset)
        self.terminal = False

    def toggle(self):
        if self.guard is not None:
            self.stop()
            return
        self.terminal = False
        self.action.setEnabled(False)
        path = Path(__file__).resolve().parent / "build/QDeck.Keyboard.Lab.exe"
        try:
            self.guard = subprocess.Popen([str(path), "--lab", str(os.getpid())],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError:
            self.reset()
            return
        self.pulses = Queue(maxsize=1)
        self.cancel = threading.Event()
        threading.Thread(target=self.write_pulses, args=(self.guard.stdin, self.pulses, self.cancel),
                         daemon=True).start()
        threading.Thread(target=self.watch, args=(self.guard, self.cancel), daemon=True).start()
        self.begin()

    @staticmethod
    def write_pulses(pipe, pulses, cancel):
        try:
            with pipe:
                while not cancel.is_set():
                    try:
                        stamp = pulses.get(timeout=0.1)
                    except Empty:
                        continue
                    if cancel.is_set():
                        break
                    pipe.write(f"{stamp}\n".encode("ascii"))
                    pipe.flush()
        except (OSError, ValueError):
            cancel.set()

    def watch(self, child, cancel):
        try:
            with child.stdout:
                for line in child.stdout:
                    self.message.emit(line.decode("ascii", errors="replace").strip())
        finally:
            cancel.set()
            child.wait()
            self.ended.emit()

    def begin(self):
        self.action.setText("取消验证")
        self.action.setEnabled(True)
        self.beat()
        self.timer.start()

    def beat(self):
        try:
            if self.cancel.is_set():
                self.stop()
                return
            self.pulses.put_nowait(ticks())
        except Full:
            self.stop()

    def read(self, state):
        if state == "waiting":
            self.info.setText("请保持前台，20 秒内用外接键盘按 F8。")
        elif state == "locked":
            self.info.setText("已屏蔽内置键盘。请保持外接键盘连接。")
            self.action.setText("恢复内置键盘")
        else:
            self.terminal = True
            self.info.setText({
                "device_changed": "外接键盘连接已变化或无法跟踪，已停止续期。请重新开始验证。",
                "restored": "已结束屏蔽，请确认内置键盘可用。",
                "unsupported": "未能确认全部内置键盘接口，已取消操作。",
                "timeout": "未收到外接键盘的 F8，验证已超时。",
                "failed": "验证或续期失败，已停止续期。请确认键盘输入恢复。",
            }.get(state, "会话结束 · " + state))
            self.stop()

    def stop(self):
        self.timer.stop()
        self.action.setEnabled(False)
        if self.guard:
            self.cancel.set()

    def reset(self):
        self.timer.stop()
        self.guard = None
        if not self.terminal:
            self.info.setText("守护程序退出。请确认输入已恢复。")
        self.action.setText("开始外接 F8 验证")
        self.action.setEnabled(True)

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = LabWindow()
    window.show()
    sys.exit(app.exec())
