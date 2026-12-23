"""Keyboard controls in the Qt peripherals page. Device changes belong to the guard."""
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import qdeck_i18n as lang
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout

from qdeck_widgets import button, label


def guard_path():
    root = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        return root / "data/QDeck.Keyboard.exe"
    from native.build import build_keyboard_guard
    return build_keyboard_guard(root / "build/keyboard")


class KeyboardPanel(QObject):
    progress = Signal(str)
    RESULTS = {
        "cancelled": "已取消外接键盘验证",
        "restored": "内置键盘已恢复",
        "removed": "已断开验证过的外接键盘，内置键盘已恢复",
        "timeout": "未收到外接键盘的 F8，已取消",
        "unsupported": "设备不支持单独禁用，已撤销本次操作",
        "failed": "键盘管理启动失败或设备状态变化",
        "unconfirmed": "未能确认恢复，请在设备管理器启用键盘或重启电脑",
    }

    def __init__(self, owner, box):
        super().__init__(owner)
        self.owner = owner
        self.sim = owner.options.sim or owner.options.benchmark
        self.devices = (1, 1, True) if self.sim else None
        self.phase = ""
        self.filter_mode = False
        self.deadline = 0
        self.process = None
        self.cancel = threading.Event()
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.render)
        self.progress.connect(self.on_progress)
        line = QHBoxLayout()
        self.summary = label()
        self.lock = button("禁用内置键盘", self.toggle_lock)
        self.clean = button("清洁 60 秒", self.toggle_clean)
        self.clean.setToolTip("暂停所有键盘的普通输入，鼠标可随时结束")
        from qdeck_art import Art
        line.addWidget(Art("keyboard",58))
        line.addWidget(self.summary, 1)
        line.addWidget(self.lock)
        line.addWidget(self.clean)
        box.addLayout(line)
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        self.render()

    def update_devices(self, devices):
        self.devices = devices
        self.render()

    def render(self):
        inside, outside, ready = self.devices or (0, 0, False)
        text = f"内置 {inside} 组   ·   外接候选 {outside} 组" if self.devices else "键盘状态不可用"
        if self.phase == "locked":
            text = "内置已屏蔽   ·   外接已验证" if self.filter_mode else "内置已禁用   ·   外接已验证"
        lang.put(self.summary, ("模拟  ·  " if self.sim else "") + text)
        lang.put(self.lock, {"locked": "恢复内置键盘", "starting": "取消", "waiting": "取消验证",
                           "stopping": "正在恢复…"}.get(self.phase, "屏蔽内置键盘（实验）" if ready == "filter" else "禁用内置键盘"))
        self.lock.setEnabled((not self.phase and ready and (self.sim or not self.owner.options.dry_run))
                             or self.phase in ("starting", "waiting", "locked"))
        self.clean.setEnabled(self.phase in ("", "clean"))
        if self.phase != "clean":
            lang.put(self.clean, "清洁 60 秒")
        if self.phase == "clean":
            left = math.ceil(self.deadline - time.monotonic())
            if left <= 0:
                self.end_clean()
                return
            caption = f"结束清洁  {left} 秒"
            if self.clean.text() != caption:
                lang.put(self.clean, caption)
            hint = "所有键盘普通输入已暂停，点击「结束清洁」立即恢复。" if not self.sim else "模拟倒计时，实际键盘输入不受影响。"
        elif self.phase == "waiting":
            hint = "请保持此窗口在前台，20 秒内在外接键盘上按 F8 验证。"
        elif self.phase == "locked":
            hint = "拔出已验证的外接键盘或接收器后自动恢复。无线键盘关机可能仍保持连接。"
        elif self.phase:
            hint = "正在准备键盘验证…" if self.phase == "starting" else "正在确认内置键盘恢复…"
        elif self.owner.options.dry_run and not self.sim:
            hint = "只读会话无法禁用设备。清洁模式仅暂时屏蔽普通按键。"
        elif ready == "filter":
            hint = "使用已安装的 Interception 仅屏蔽内置键盘。点击后用外接键盘按 F8 验证。"
        elif ready is None:
            hint = "Windows 未允许单独禁用本机内置键盘。清洁模式仍可使用。"
        elif ready:
            hint = ("模拟操作不影响实际键盘。" if self.sim else
                    "点击禁用后，用外接键盘按 F8 验证。清洁模式会暂停所有键盘的普通输入。")
        else:
            hint = "单独禁用需要可识别的内置和外接键盘。清洁模式可独立使用。"
        lang.put(self.hint, hint)

    def toggle_clean(self):
        if self.phase == "clean":
            self.end_clean()
        elif not self.phase:
            self.deadline = time.monotonic() + 60
            if not self.sim and not self.owner.keyboard.start_cleaning(self.deadline):
                self.owner.show_toast("无法启动键盘清洁模式")
                return
            self.phase = "clean"
            self.timer.start()
            self.render()

    def end_clean(self):
        self.timer.stop()
        if not self.sim:
            self.owner.keyboard.end_cleaning()
        self.phase = ""
        self.render()

    def toggle_lock(self):
        if self.phase in ("starting", "waiting", "locked"):
            self.stop_guard()
        elif not self.phase and self.devices and self.devices[2]:
            if self.sim:
                self.phase = "locked"
            elif not self.owner.options.dry_run:
                self.filter_mode = self.devices[2] == "filter"
                self.phase = "starting"
                self.cancel.clear()
                threading.Thread(target=self.guard, name="keyboard-guard", daemon=True).start()
            self.render()

    def guard(self):
        result = "failed"
        try:
            path = guard_path()
            if not self.cancel.is_set():
                with subprocess.Popen([str(path), "--filter" if self.filter_mode else "--guard", str(os.getpid())], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=subprocess.CREATE_NO_WINDOW) as child:
                    self.process = child
                    if self.cancel.is_set():
                        child.stdin.close()
                    for line in child.stdout:
                        status = line.decode("ascii").strip()
                        if status in ("waiting", "locked", "retry"):
                            result = "unconfirmed"
                        if status in self.RESULTS:
                            result = status
                        else:
                            self.progress.emit(status)
                    child.wait()
            else:
                result = "cancelled"
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        finally:
            self.process = None
            self.progress.emit(result)

    def on_progress(self, status):
        if self.owner.quitting:
            return
        if status in self.RESULTS:
            self.phase = ""
            self.devices = None
            self.owner.show_toast(self.RESULTS[status], duration=6000)
            self.owner.refresh_peripherals(force=True)
        elif status == "retry":
            self.phase = "stopping"
        elif not self.cancel.is_set() and status in ("waiting", "locked"):
            self.phase = status
        self.render()

    def stop_guard(self):
        self.cancel.set()
        self.phase = "" if self.sim else "stopping"
        child = self.process
        if child is not None:
            try:
                child.stdin.close()
            except OSError:
                pass
        self.render()

    def shutdown(self):
        if self.phase == "clean":
            self.end_clean()
        elif self.phase:
            self.stop_guard()
