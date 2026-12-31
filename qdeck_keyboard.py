"""Keyboard controls in the Qt peripherals page. Device changes belong to the guard."""
import ctypes
import math
from queue import Empty, Full, Queue
import os
import re
from pathlib import Path
import subprocess
import sys
import threading
import time

import qdeck_i18n as lang
from PySide6.QtCore import QEvent, QObject, QProcess, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QInputDialog

from qdeck_widgets import ComboBox, Switch, button, label


_ticks = ctypes.windll.kernel32.GetTickCount64
_ticks.restype = ctypes.c_ulonglong


class _GuardCancel(threading.Event):
    # Fixed reason tokens only. The sender still closes the pipe on every exit.
    reason = None

    def note(self, reason):
        if self.reason is None:
            self.reason = reason


def _send_pulses(pipe, pulses, cancel, filter_child=None):
    last = time.monotonic()
    try:
        with pipe:
            while not cancel.is_set():
                try:
                    stamp = pulses.get(timeout=0.1)
                except Empty:
                    if filter_child is not None and time.monotonic() - last >= 1.5:
                        cancel.note("pulse_timeout")
                        cancel.set()
                        break
                    continue
                last = time.monotonic()
                if cancel.is_set():
                    break
                pipe.write(f"{stamp}\n".encode("ascii"))
                pipe.flush()
            if filter_child is not None and cancel.reason:
                pipe.write(f"stop:{cancel.reason}\n".encode("ascii"))
                pipe.flush()
    except (OSError, ValueError):
        cancel.set()
    finally:
        if filter_child is not None:
            _finish_filter(filter_child)


def _finish_filter(child):
    # Closing the pulse pipe requests orderly mask clearing first. Only
    # terminate this session's own helper if it cannot respond to shutdown.
    try:
        child.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            child.terminate()
        except OSError:
            pass


def _filter_messages(child, cancel):
    # An Interception process can remain in kernel teardown with an open pipe
    # after its final report. Never depend on EOF, even on abnormal shutdown.
    import msvcrt
    from ctypes import wintypes
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    peek.restype = wintypes.BOOL
    fd = child.stdout.fileno()
    pipe = msvcrt.get_osfhandle(fd)
    pending = bytearray()
    available = wintypes.DWORD()
    deadline = time.monotonic() + 25
    stopping = None
    while True:
        now = time.monotonic()
        if cancel.is_set() and stopping is None:
            stopping = now + 3
        if now >= deadline or (stopping is not None and now >= stopping):
            if isinstance(cancel, _GuardCancel) and not cancel.is_set():
                cancel.note("report_timeout")
            return
        if not peek(pipe, None, 0, None, ctypes.byref(available), None):
            return
        if not available.value:
            time.sleep(0.04)
            continue
        data = os.read(fd, min(available.value, 1024))
        if not data:
            return
        pending.extend(data)
        while b"\n" in pending:
            line, _, pending = pending.partition(b"\n")
            if line.strip() in (b"locked", b"renewed", b"standby", b"pending"):
                deadline = now + 4
            yield bytes(line)
        if len(pending) > 256:
            return


def guard_path():
    root = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        return root / "data/QDeck.Keyboard.exe"
    from native.build import build_keyboard_guard
    return build_keyboard_guard(root / "build/keyboard")


class KeyboardPanel(QObject):
    RECEIVER = "SIM-RF-03"
    RADIO_TIMEOUT_MS = 5000
    HEARTBEAT_MODES = ("filter", "qdeck", "auto", "oem")
    ACK_TIMEOUT_MS = 1500
    progress = Signal(str)
    RESULTS = {
        "device_changed": "外接键盘连接已变化，请重新验证。",
        "compared": "来源测试结束，未屏蔽任何键盘。",
        "verified": "外接 F8 验证通过，未屏蔽任何键盘。",
        "cancelled": "已取消外接键盘验证",
        "oem_failed": "原厂键盘状态或备用连接未通过检查，已停止本次操作。",
        "filter_open": "无法打开 Interception，未启用屏蔽。",
        "filter_busy": "已有其他键盘过滤，请先关闭冲突软件。",
        "external_missing": "驱动无法唯一识别外接键盘，未启用屏蔽。请保留内置输入。",
        "filter_map": "无法唯一匹配内置打字接口，未启用屏蔽。",
        "filter_verify": "驱动未确认屏蔽，已请求解除。请检查内置键盘。",
        "filter_stopped": "已请求解除屏蔽，请确认内置键盘可以输入。",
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
        self.check = getattr(owner.options, "keyboard_check", False) is True
        self.sim = (owner.options.sim or owner.options.benchmark) and not self.check
        self.preview = self.sim and getattr(sys, "_qdeck_ps2_preview", False)
        self.drill = None
        self.drill_status = ""
        self.kinds = {}
        self.verified = None
        self.alias = ""
        self.saved = None
        self.cfg = getattr(owner, "cfg", None)
        self.profile_key = "keyboard_demo_link" if self.sim else "keyboard_link"
        self.catalog = {
            "SIM-USB-01": "USB · Studio 87",
            "SIM-BT-02": "Bluetooth · Studio 87",
            self.RECEIVER: "2.4G · Studio 87",
        } if self.sim else {}
        self.devices = (1, len(self.catalog), True) if self.sim else None
        self.radio_power = True
        self.radio_until = 0
        self.radio_timer = QTimer(self, interval=500)
        self.radio_timer.timeout.connect(self.radio_tick)
        self.connected = dict(self.catalog)
        self.selected = None
        if self.cfg:
            profile = self.cfg.get(self.profile_key, default={})
            if isinstance(profile, dict):
                token = profile.get("token")
                if isinstance(token, str) and (token in self.catalog if self.sim else re.fullmatch("[A-F0-9]{64}", token)):
                    self.saved = self.selected = token
                    self.alias = self.clean_alias(profile.get("alias"))
                    self.catalog.setdefault(token, "HID")
        self.managing = False
        self.guard_target = None
        self.auto_locked = False
        self.phase = ""
        self.guard_mode = "guard"
        self.oem_session = False
        self.restoring_auto = False
        self.last_ack = None
        self.guard_stalled = False
        self.trial = False
        self.verify_until = None
        self.deadline = 0
        self.notice = ""
        self.process = None
        self.cancel = _GuardCancel()
        self.heartbeat = QTimer(self, interval=250)
        self._pulse_deferred = False
        self.heartbeat.timeout.connect(self.pulse)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.render)
        self.progress.connect(self.on_progress)
        line = QHBoxLayout()
        self.summary = label()
        self.summary.setWordWrap(True)
        self.countdown = label("", "metric", numeric=True)
        self.countdown.setObjectName("keyboardCountdown")
        self.lock = button("禁用内置键盘", self.toggle_lock, primary=True)
        from qdeck_art import Art
        line.addWidget(Art("keyboard",58))
        line.addWidget(self.summary, 1)
        line.addWidget(self.countdown)
        self.driver = button("键盘驱动", self.manage_driver)
        self.driver.setVisible(not (self.sim or self.check or self.owner.options.dry_run))
        line.addWidget(self.driver)
        if self.preview:
            self.crash = button("模拟进程崩溃", lambda: self.end_drill("crash"))
            line.addWidget(self.crash)
        line.addWidget(self.lock)
        box.addLayout(line)
        pairing = QHBoxLayout()
        self.target = ComboBox()
        self.target._literal = True
        self.target.setObjectName("keyboardTarget")
        self.target.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(8)
        pairing.addWidget(label("关联键盘"))
        pairing.addWidget(self.target, 1)
        self.plug = button("模拟断开", self.simulate_connection)
        self.plug.setVisible(self.sim)
        pairing.addWidget(self.plug)
        self.identify = button("模拟 F8" if self.sim else "识别外接键盘", self.identify_keyboard)
        self.rename = button("重命名", self.rename_keyboard)
        pairing.addWidget(self.identify)
        pairing.addWidget(self.rename)
        box.addLayout(pairing)
        self.collections = label("", "muted")
        self.collections.setWordWrap(True)
        self.collections.setVisible(False)
        box.addWidget(self.collections)
        self.details = label("", "muted")
        self.details.setWordWrap(True)
        box.addWidget(self.details)
        radio = QHBoxLayout()
        self.power = button("模拟关机", self.toggle_power)
        self.battery = button("模拟没电", self.lose_power)
        self.radio_status = label("", "muted")
        radio.addWidget(self.radio_status, 1)
        radio.addWidget(self.power)
        radio.addWidget(self.battery)
        box.addLayout(radio)
        self.auto = Switch("连接时自动屏蔽内置键盘" if self.sim else "关联键盘输入时自动屏蔽内置键盘")
        self.auto.setObjectName("keyboardAuto")
        self.auto.installEventFilter(self)
        self.lock.installEventFilter(self)
        auto_line = QHBoxLayout()
        auto_line.addWidget(self.auto)
        if self.check:
            self.compare = button("双键盘对照", self.compare_f8)
            self.compare_result = label("", "muted")
            self.compare_result.setWordWrap(True)
            self.compare_result.hide()
            auto_line.addWidget(self.compare)
        auto_line.addStretch()
        offline = Path(__file__).resolve().parent / "offline"
        if (self.sim or self.check) and (offline / "PolicyTest.dll").is_file() and (offline / "GuardFixture.exe").is_file():
            self.test_button = button("离线恢复测试", self.run_offline)
            self.test_result = label("", "muted")
            auto_line.addWidget(self.test_result)
            auto_line.addWidget(self.test_button)
        box.addLayout(auto_line)
        if self.check:
            box.addWidget(self.compare_result)
        self.target.currentIndexChanged.connect(self.choose)
        self.auto.toggled.connect(self.auto_changed)
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        self.populate()
        if self.check:
            self.polling = False
            self.poll = QTimer(self, interval=4000)
            self.poll.timeout.connect(self.refresh_check)
            self.poll.start()
            QTimer.singleShot(0, self.refresh_check)
        if self.sim and self.selected:
            self.reset_radio()
        elif self.sim and getattr(owner.options, "keyboard_demo", False) is True:
            self.target.setCurrentIndex(self.target.findData(self.RECEIVER))
        self.render()
        if self.can_auto() and self.cfg and self.cfg.get("keyboard_auto", default="") in (self.saved, "oem:" + self.saved):
            QTimer.singleShot(0, self, self.restore_auto)

    def eventFilter(self, watched, event):
        # These controls retain focus while the user tests the external keyboard.
        # Suppress Qt's Space-to-click on both edges, including auto-repeat.
        if (event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)
                and event.key() == Qt.Key.Key_Space):
            event.accept()
            return True
        return super().eventFilter(watched, event)

    @staticmethod
    def offline_test():
        from driver.QDeckKeyboard.guard_fault_test import run
        folder = Path(__file__).resolve().parent / "offline"
        run(ctypes.CDLL(str(folder / "PolicyTest.dll")), [str(folder / "GuardFixture.exe")])
        return True

    def run_offline(self):
        self.test_button.setEnabled(False)
        self.test_result.setText("…")
        def done(passed):
            if not self.owner.quitting:
                self.test_result.setText("✓ 4 / 4" if passed else "✗")
                self.test_button.setEnabled(True)
        self.owner.run_io(self.offline_test, done, failure_result=False)

    @staticmethod
    def scan_check():
        from qdeck_sampling import parse_keyboards
        scan = subprocess.run([str(guard_path()), "--inspect"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
                              check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        roles, devices = scan.stdout.decode("ascii").splitlines()
        return parse_keyboards(devices), KeyboardPanel.collection_summary(roles)

    @staticmethod
    def collection_summary(line):
        names = {"typing": "常规输入", "special": "保留专用键", "unknown": "未识别"}
        fields = line.split()
        if not fields or fields[0] != "roles":
            return ""
        groups = {k: [] for k in names}
        for item in fields[1:]:
            role, _, col = item.partition(":")
            if role not in groups or not re.fullmatch(r"COL[0-9A-F]{2}|HID", col):
                return ""
            groups[role].append(col)
        return "   ·   ".join(lang.tr(names[k]) + " " + ", ".join(sorted(cols))
                              for k, cols in groups.items() if cols)

    def refresh_check(self):
        if self.polling or self.owner.quitting or not self.target.isVisible() or self.owner.isMinimized():
            return
        self.polling = True
        def finish(result):
            self.polling = False
            if not self.owner.quitting:
                devices, summary = result or (None, "")
                self.collections.setText(summary)
                self.collections.setVisible(bool(summary and devices))
                self.update_devices(devices)
        self.owner.run_io(self.scan_check, finish, failure_result=None)

    @staticmethod
    def clean_alias(value):
        return " ".join(value.split())[:32] if isinstance(value, str) else ""

    def save_link(self, token, alias=""):
        self.saved = token
        self.alias = self.clean_alias(alias)
        if self.cfg:
            self.cfg.set({"token": token, "alias": self.alias} if token else {}, self.profile_key)
        self.populate()
        self.render()

    def rename_keyboard(self):
        token = self.selected
        if not token or token != self.saved or self.phase:
            return
        value, accepted = QInputDialog.getText(self.owner, lang.tr("重命名"), lang.tr("关联键盘"), text=self.alias)
        if accepted and self.selected == self.saved == token:
            self.save_link(token, value)

    def confirm_keyboard(self, token):
        if token not in self.connected:
            return
        self.target.setCurrentIndex(self.target.findData(token))
        self.verified = token
        self.save_link(token, self.alias if self.saved == token else "")

    def compare_f8(self):
        if self.check and not self.phase and self.selected in self.connected:
            self.compare_result.hide()
            self.start_guard("compare")
            self.render()

    def identify_keyboard(self):
        if self.phase or self.auto.isChecked():
            return
        if self.sim:
            if self.selected_mode():
                self.confirm_keyboard(self.selected)
        elif self.connected and (self.selected is None or self.selected in self.connected):
            self.start_guard("verify")
            self.render()

    def populate(self):
        self.target.blockSignals(True)
        try:
            self.target.clear()
            self.target.addItem(lang.tr("选择外接键盘"), None)
            for token, name in self.catalog.items():
                kind = {"mixed": lang.tr("键鼠复合"), "bt": "Bluetooth", "hid": "HID"}.get(self.kinds.get(token))
                if self.sim:
                    name = lang.tr("模拟") + " · " + name
                caption = f"{name}  ·  {token[-6:]}"
                if kind:
                    caption = kind + " · " + caption
                if token == self.saved and self.alias:
                    caption = self.alias + " · " + caption
                if token not in self.connected:
                    caption += "  ·  " + lang.tr("已断开")
                self.target.addItem(caption, token)
            self.target.setCurrentIndex(max(0, self.target.findData(self.selected)))
            self.target.setToolTip(self.target.currentText())
        finally:
            self.target.blockSignals(False)

    def choose(self, index):
        if self.auto.isChecked():
            self.auto.setChecked(False)
        self.selected = self.target.itemData(index)
        if self.check:
            self.compare_result.hide()
        if self.selected is None:
            self.verified = None
            self.save_link(None)
        self.reset_radio()
        self.target.setToolTip(self.target.currentText())
        self.render()

    def has_receiver(self):
        return self.sim and self.selected == self.RECEIVER and self.selected in self.connected

    def reset_radio(self):
        self.radio_timer.stop()
        self.radio_until = 0
        if self.has_receiver() and self.radio_power:
            # Only the simulated keyboard can supply a fresh positive response.
            self.radio_until = _ticks() + self.RADIO_TIMEOUT_MS
            self.radio_timer.start()

    def toggle_power(self):
        if self.has_receiver():
            self.radio_power = not self.radio_power
            self.reset_radio()
            self.reconcile()

    def lose_power(self):
        if self.has_receiver():
            # Silent loss: the receiver remains enumerated and reports no disconnect.
            self.radio_power = False
            self.reconcile()

    def radio_tick(self):
        now = _ticks()
        if not self.has_receiver() or now >= self.radio_until:
            # A late timer after suspend must not extend a stale session.
            self.radio_timer.stop()
            self.radio_until = 0
            self.radio_power = False
            self.reconcile()
        elif self.radio_power:
            self.radio_until = now + self.RADIO_TIMEOUT_MS
        else:
            self.reconcile()

    def simulate_connection(self):
        if not self.sim or not self.selected:
            return
        names = dict(self.connected)
        if self.selected in names:
            del names[self.selected]
        else:
            names[self.selected] = self.catalog[self.selected]
        self.update_devices((1, len(names), True, names))

    def update_devices(self, devices):
        self.devices = devices[:3] if devices else None
        names = dict(devices[3]) if devices and len(devices) == 4 else {}
        kinds = getattr(devices[3], "kinds", {}) if devices and len(devices) == 4 else {}
        if self.verified not in names:
            self.verified = None
        if names != self.connected or kinds != self.kinds:
            self.kinds = kinds
            changed = (self.RECEIVER in names) != (self.RECEIVER in self.connected)
            self.connected = names
            if self.sim and changed:
                self.reset_radio()
            if not self.sim:
                previous = self.catalog
                self.catalog = dict(names)
                for token in (self.selected, self.saved):
                    if token:
                        self.catalog.setdefault(token, previous.get(token, "HID"))
            self.populate()
        self.reconcile()

    def manage_driver(self):
        if self.managing or self.phase or self.auto.isChecked() or self.check or self.sim or self.owner.options.dry_run:
            return
        self.managing = True
        self.render()

        def run():
            if getattr(sys, "frozen", False):
                helper = guard_path().with_name("QDeck.KeyboardSetup.exe")
            else:
                from native.build import build_keyboard_setup
                helper = build_keyboard_setup(guard_path().parent)
            return subprocess.run([str(helper), "--manage"], creationflags=subprocess.CREATE_NO_WINDOW).returncode

        def done(result):
            self.managing = False
            self.owner.options.keyboard_recovery = result
            self.notice = self.RESULTS["failed"] if result not in (0, 3010) else ""
            self.devices = None
            self.render()
            self.owner.refresh_peripherals(force=True)

        self.owner.run_io(run, done, failure_result=1)

    def can_auto(self):
        return bool(not self.check and not self.sim and not self.owner.options.dry_run
                    and self.saved and self.selected == self.saved)

    def restore_auto(self):
        if (not self.owner.quitting and self.can_auto() and not self.phase and self.cfg
                and self.cfg.get("keyboard_auto", default="") in (self.saved, "oem:" + self.saved)):
            self.restoring_auto = True
            try:
                self.auto.setChecked(True)
            finally:
                self.restoring_auto = False

    def auto_changed(self, checked):
        if self.sim:
            self.reconcile()
            return
        if checked and (self.phase or not self.can_auto()):
            self.auto.setChecked(False)
            return
        if checked:
            saved = self.cfg.get("keyboard_auto", default="") if self.cfg else ""
            # A saved opt-in belongs to one backend. A startup inventory refresh
            # must never silently move a legacy Interception session to the OEM.
            self.oem_session = (saved == "oem:" + self.saved if self.restoring_auto
                                else self.selected_mode() == "oem")
        value = ("oem:" if self.oem_session else "") + self.saved if checked else ""
        if self.cfg and self.cfg.get("keyboard_auto", default="") != value:
            self.cfg.set(value, "keyboard_auto")
        if checked:
            self.start_guard("auto")
        elif self.guard_mode == "auto" and self.phase:
            self.stop_guard("auto_off")
        self.render()

    def reconcile(self):
        if self.sim and self.selected == self.RECEIVER and (
                not self.has_receiver() or _ticks() >= self.radio_until
                or (not self.radio_power and self.phase != "locked")
                or self.devices != (1, len(self.connected), True)):
            if self.phase == "locked":
                self.phase = ""
                self.auto_locked = False
            self.render()
            return
        if self.sim and self.auto.isChecked():
            eligible = (self.devices and self.devices[0] == 1 and self.devices[2]
                        and self.selected in self.connected and self.devices[1] == len(self.connected))
            if self.phase == "" and eligible:
                self.auto_locked = True
                self.guard_mode = "qdeck"
                self.phase = "locked"
            elif self.auto_locked and not eligible:
                self.phase = ""
                self.auto_locked = False
        elif self.auto_locked:
            self.phase = ""
            self.auto_locked = False
        self.render()

    def selected_mode(self):
        if not self.devices or not self.devices[1]:
            return None
        if self.selected and self.selected not in self.connected:
            return None
        if self.has_receiver() and (not self.radio_power or _ticks() >= self.radio_until
                                    or self.devices != (1, len(self.connected), True)):
            return None
        if self.check or (self.owner.options.dry_run and not self.sim):
            return "verify"
        if not self.sim and self.devices[2] is True:
            return "verify"
        return {True: "guard", "filter": "filter", "oem": "oem", "setup": "verify", "qdeck": "qdeck"}.get(self.devices[2])

    def begin_drill(self):
        if not self.preview or self.drill is not None or self.phase:
            return
        helper = Path(__file__).resolve().parent / "offline/QDeck.Ps2Trial.exe"
        proc = self.drill = QProcess(self)
        self.drill_status = "正在验证备用连接…"
        result = []

        def read():
            while proc.canReadLine():
                line = bytes(proc.readLine()).decode("ascii", "replace").strip()
                if line in ("active 1", "active 2", "active 3") and self.drill is proc:
                    self.drill_status = f"模拟屏蔽中  ·  {line[-1]} 秒后自动恢复"
                    self.render()
                elif line.startswith("restored "):
                    result.append(line)

        def done(code):
            if self.drill is not proc:
                return
            read()
            self.drill = None
            messages = {"restored timeout": "演练完成，已自动恢复",
                        "restored manual": "演练完成，已手动恢复",
                        "restored crash": "模拟工作进程已终止，守护进程已恢复输入",
                        "restored lost": "模拟连接中断，守护进程已恢复输入"}
            self.drill_status = messages.get(result[0] if code == 0 and len(result) == 1 else "",
                                             "未确认演练结果，真实键盘不受影响")
            proc.deleteLater()
            if not self.owner.quitting:
                self.render()

        proc.readyReadStandardOutput.connect(read)
        proc.finished.connect(lambda code, status: done(code))
        proc.errorOccurred.connect(lambda error: done(-1) if error == QProcess.ProcessError.FailedToStart else None)
        proc.start(str(helper), ["--simulate"])
        self.render()

    def end_drill(self, command="restore"):
        if self.drill is not None:
            args = ["--simulate-crash", str(self.drill.processId())] if command == "crash" else ["--restore"]
            try:
                self.drill_signal = subprocess.Popen([self.drill.program(), *args], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError:
                self.drill.closeWriteChannel()
            self.drill_status = "正在确认模拟键盘恢复…"
            self.render()

    def render(self):
        inside, outside, ready = self.devices or (0, 0, False)
        text = f"内置 {inside} 组   ·   外接候选 {outside} 组" if self.devices else "键盘状态不可用"
        if self.auto_locked:
            text = lang.tr("内置已屏蔽") + "  ·  " + self.connected[self.selected]
        elif self.phase == "waiting":
            text = {"compare": "双键盘对照", "verify": "测试外接 F8", "guard": "禁用内置键盘"}.get(
                self.guard_mode, "屏蔽内置键盘（实验）")
        elif self.phase == "locked":
            text = "内置已屏蔽   ·   外接已验证" if self.guard_mode in ("filter", "qdeck", "oem") else "内置已禁用   ·   外接已验证"
        if not self.sim and not self.check and (ready == "oem" or (self.phase and self.oem_session)):
            text += "  ·  Ps2Kb2Hid"
        lang.put(self.summary, ("模拟  ·  " if self.sim else "") + text)
        mode = self.selected_mode()
        self.driver.setVisible(not (self.sim or self.check or self.owner.options.dry_run or ready == "oem"
                                    or (self.phase and self.oem_session)))
        self.driver.setEnabled(not self.managing and not self.phase and not self.auto.isChecked())
        self.identify.setVisible(not self.phase)
        self.identify.setEnabled(not self.phase and not self.auto.isChecked() and
                                 (bool(mode and self.selected) if self.sim else bool(self.connected)
                                  and (not self.selected or self.selected in self.connected)))
        self.rename.setEnabled(not self.phase and bool(self.saved) and self.selected == self.saved)
        self.details.setVisible(bool(self.selected) or self.check)
        status = "已通过 F8 验证" if self.selected and self.selected == self.verified else (
            "已保存关联" if self.selected and self.selected == self.saved else "待验证")
        detail = [lang.tr(status)]
        if self.sim:
            detail.insert(0, lang.tr("模拟"))
        elif self.selected in self.connected:
            detail.extend([lang.tr("接口已连接"), lang.tr("在线状态和电量未知")])
        elif self.selected:
            detail.append(lang.tr("已断开") if self.devices else lang.tr("键盘状态不可用"))
        if self.check:
            detail.insert(0, lang.tr("只读识别"))
            self.compare.setEnabled(not self.phase and self.selected in self.connected and bool(inside))
        self.details.setText("  ·  ".join(detail))
        self.lock.setVisible(bool(self.phase) or not self.check)
        self.auto.setVisible(self.sim or (not self.check and not self.owner.options.dry_run))
        self.target.setEnabled(not self.phase or self.auto_locked)
        self.plug.setEnabled(bool(self.selected) and (not self.phase or self.auto_locked))
        lang.put(self.plug, "模拟连接" if self.selected and self.selected not in self.connected else "模拟断开")
        wireless = self.sim and self.selected == self.RECEIVER
        for widget in (self.power, self.battery, self.radio_status):
            widget.setVisible(wireless)
        left = 0
        if wireless:
            available = self.has_receiver()
            self.power.setEnabled(available)
            self.battery.setEnabled(available and self.radio_power)
            lang.put(self.power, "模拟关机" if self.radio_power else "模拟开机")
            left = max(0, math.ceil((self.radio_until - _ticks()) / 1000))
            state = "已断开"
            if self.has_receiver():
                state = ("接收器已连接 · 键盘在线" if self.radio_power and left else
                         "接收器已连接 · 键盘无响应" if left else "接收器已连接 · 键盘离线")
            lang.put(self.radio_status, state)
        if self.sim:
            self.auto.setEnabled(bool(self.selected) and (not self.phase or self.auto_locked))
        else:
            self.auto.setEnabled(self.auto.isChecked() or (not self.phase and self.can_auto() and mode in ("filter", "oem")))
        pending = wireless and not self.radio_power and left > 0 and self.phase == "locked"
        self.countdown.setVisible(self.phase == "waiting" or pending)
        if pending:
            self.countdown.setText(f"{left} s")
        if self.phase == "waiting":
            self.countdown.setText(f"{max(0, math.ceil(self.deadline - time.monotonic()))} s")
        action = "禁用内置键盘"
        lang.put(self.lock, {"standby": "停止自动屏蔽", "pending": "恢复内置键盘", "locked": "恢复内置键盘", "starting": "取消", "waiting": "取消验证",
                           "stopping": "取消" if self.guard_mode in ("verify", "compare") else "正在恢复…"}.get(self.phase, action))
        self.lock.setEnabled((not self.phase and mode not in (None, "verify") and not self.auto.isChecked())
                             or self.phase in ("starting", "waiting", "locked", "standby", "pending"))
        if self.phase == "standby":
            hint = "等待关联键盘输入。首次按键后屏蔽，拔出接收器后恢复。"
        elif self.phase == "pending":
            hint = "已请求屏蔽，等待首次内置按键确认。无需再按 F8。"
        elif self.phase == "locked" and self.guard_mode == "auto":
            hint = "自动屏蔽中。断开后恢复，重新连接并输入后再次屏蔽。无线键盘没电时可拔出接收器。"
        elif self.phase == "waiting" and self.trial:
            hint = "外接 F8 已通过。请在内置键盘上轻按 A 确认屏蔽，超时自动取消。"
        elif self.phase == "waiting" and self.guard_mode == "compare":
            hint = "20 秒内在两把键盘上交替轻按 F8。切出窗口即结束，不拦截输入。"
        elif self.phase == "waiting" and self.guard_mode == "verify":
            hint = "点击识别后在外接键盘按 F8。选择首项可清除关联。"
        elif self.phase == "waiting":
            hint = "保持窗口在前台，松开其他按键，20 秒内在同一把外接键盘上轻按并松开 F8。"
        elif pending:
            hint = "键盘无响应，倒计时结束后自动恢复。"
        elif wireless and self.has_receiver() and not left:
            hint = "无线键盘离线，内置键盘未屏蔽。"
        elif self.auto_locked:
            hint = "模拟屏蔽中，断开关联键盘后自动恢复。"
        elif self.phase == "locked" and self.guard_mode == "oem":
            hint = "原厂屏蔽中。点击「恢复内置键盘」、使用快捷键或拔出接收器即可恢复。"
        elif self.phase == "locked":
            hint = "拔出已验证的外接键盘或接收器后自动恢复。无线键盘关机可能仍保持连接。"
        elif self.guard_stalled:
            hint = self.RESULTS["unconfirmed"]
        elif self.phase == "stopping" and self.guard_mode in ("verify", "compare"):
            hint = "取消验证"
        elif self.phase:
            hint = "正在准备键盘验证…" if self.phase == "starting" else "正在确认内置键盘恢复…"
        elif self.notice:
            hint = self.notice
        elif getattr(self.owner.options, "keyboard_recovery", 0) in (10, 3010):
            hint = "请重启 Windows，再打开 QDeck 检查键盘驱动。"

        elif self.selected and self.selected not in self.connected:
            hint = "关联键盘已断开，内置键盘未屏蔽。"
        elif self.check and self.selected in self.connected:
            hint = "此版本仅识别来源，内置键盘仍可输入。点击双键盘对照测试免驱判断。"
        elif self.check:
            hint = "点击识别后在外接键盘按 F8。选择首项可清除关联。"
        elif ready == "setup" or (not self.sim and ready is True):
            hint = "缺少可用的键盘过滤驱动。F8 只能识别外接键盘。"
        elif self.owner.options.dry_run and not self.sim:
            hint = "只读会话无法禁用设备。"
        elif ready == "oem":
            hint = ("原厂键盘控制可用。屏蔽不设时限，无线键盘关机时可用鼠标恢复。"
                    if self.saved and self.saved == self.selected else
                    "原厂键盘控制可用。先点「识别外接键盘」并轻按 F8，即可开启自动屏蔽。")
        elif ready == "qdeck":
            hint = "QDeck 键盘驱动已就绪。请用外接键盘按 F8 验证。"
        elif ready == "filter" and not self.saved and not self.sim:
            hint = "先用 F8 识别外接键盘，再开启自动屏蔽。"
        elif ready == "filter":
            hint = "Interception 已就绪。点击「禁用内置键盘」，再用外接键盘轻按并松开 F8。"
        elif ready is None:
            hint = "Windows 未允许单独禁用本机内置键盘。"
        elif ready and self.sim:
            hint = "模拟操作不影响实际键盘。"
        else:
            hint = "单独禁用需要可识别的内置和外接键盘。"
        if self.managing:
            for item in (self.lock, self.auto, self.identify, self.target, self.rename):
                item.setEnabled(False)
        if self.preview:
            running = self.drill is not None
            self.crash.setVisible(running)
            self.crash.setEnabled(self.drill_status.startswith("模拟屏蔽中"))
            if running:
                for item in (self.auto, self.target, self.plug, self.identify, self.rename, self.power, self.battery):
                    item.setEnabled(False)
            if not self.auto.isChecked():
                lang.put(self.lock, "立即恢复" if running else "模拟屏蔽 3 秒")
                self.lock.setEnabled(running or (bool(mode) and not self.phase))
                self.summary.setText("原厂键盘演练  ·  " + (self.drill_status or "不影响实际输入"))
                if mode:
                    hint = "仅模拟原厂驱动。可手动恢复或模拟工作进程崩溃，最迟 3 秒后请求自动恢复。"
        lang.put(self.hint, hint)

    def pulse(self):
        if self.cancel.is_set():
            self.heartbeat.stop()
            return
        try:
            now = _ticks()
            if (self.guard_mode in self.HEARTBEAT_MODES and self.last_ack is not None
                    and now - self.last_ack >= self.ACK_TIMEOUT_MS):
                self.guard_stalled = True
                self.stop_guard("ack_timeout")
                return
            self.pulses.put_nowait(now)
            self._pulse_deferred = False
        except Full:
            # A single delayed sender tick need not end a verified OEM session.
            # Keep the original timestamp. The guard still enforces 750 ms on
            # both the pending pulse and the previous one, even after a stall.
            if self.oem_session and self.phase == "locked" and not self._pulse_deferred:
                self._pulse_deferred = True
                return
            self.stop_guard("queue_full")

    def start_guard(self, mode):
        if self.managing:
            return
        self.notice = ""
        self.verify_until = None
        if mode == "auto":
            if not self.can_auto() or not self.auto.isChecked():
                return
        elif mode not in ("verify", "compare") and (mode not in self.HEARTBEAT_MODES or mode != self.selected_mode() or self.sim):
            return
        self.last_ack = None
        self.guard_stalled = False
        self.trial = False
        self.guard_target = self.selected
        if mode != "auto":
            self.oem_session = mode == "oem"
        self.guard_mode = mode
        self.phase = "starting"
        self.cancel = _GuardCancel()
        if mode in self.HEARTBEAT_MODES:
            self.pulses = Queue(maxsize=1)
            self._pulse_deferred = False
        threading.Thread(target=self.guard, name="keyboard-guard", daemon=True).start()

    def toggle_lock(self):
        if self.preview and not self.auto.isChecked():
            if self.drill is not None:
                self.end_drill()
            elif self.selected_mode():
                self.begin_drill()
            return
        if self.phase in ("starting", "waiting", "locked", "standby", "pending"):
            self.stop_guard()
        elif not self.phase and (mode := self.selected_mode()) and mode != "verify":
            if self.sim:
                self.phase = "locked"
            else:
                self.start_guard(mode)
            self.render()

    def guard(self):
        child = None
        result = "failed"
        try:
            path = guard_path()
            if not self.cancel.is_set():
                mode = "--oem-auto" if self.guard_mode == "auto" and self.oem_session else "--" + self.guard_mode
                command = [str(path), mode, str(os.getpid())]
                if self.guard_target:
                    command.append(self.guard_target)
                filtering = self.guard_mode in ("filter", "auto", "oem")
                child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                self.process = child
                if self.guard_mode in self.HEARTBEAT_MODES:
                    threading.Thread(target=_send_pulses, args=(child.stdin, self.pulses, self.cancel,
                                                               child if filtering else None),
                                     name="keyboard-heartbeat", daemon=True).start()
                elif self.cancel.is_set():
                    child.stdin.close()
                messages = _filter_messages(child, self.cancel) if filtering else child.stdout
                for line in messages:
                    status = line.decode("ascii").strip()
                    if self.guard_mode in self.HEARTBEAT_MODES and status in ("arming", "locked", "renewed", "standby", "pending"):
                        self.last_ack = _ticks()
                        if status in ("arming", "renewed"):
                            continue
                    if status == "waiting":
                        self.verify_until = time.monotonic() + 20
                    if status == "trial" and filtering:
                        self.verify_until = time.monotonic() + 6
                    if self.guard_mode not in ("verify", "compare") and status in ("waiting", "locked", "retry", "standby", "pending"):
                        result = "unconfirmed"
                    # The guard emits its final status only after releasing its
                    # filter. Process teardown can outlast the entire session.
                    if status in self.RESULTS:
                        result = status
                        break
                    self.progress.emit(status)
            else:
                result = "cancelled"
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        finally:
            if self.guard_mode in self.HEARTBEAT_MODES:
                self.cancel.set()
            if child is not None:
                if self.guard_mode not in self.HEARTBEAT_MODES:
                    child.stdin.close()
                child.stdout.close()
                if self.guard_mode not in ("filter", "auto", "oem"):
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
            self.process = None
            self.progress.emit(result)

    def on_progress(self, status):
        if self.owner.quitting:
            return
        if status.startswith("stats:"):
            if self.check and self.guard_mode == "compare" and re.fullmatch(r"stats(:[0-9]{1,7}){5}", status):
                counts = status.split(":")[1:]
                captions = lang.tr("内置 / 外接 / 猜对 / 猜错 / 无法判断").split(" / ")
                self.compare_result.setText("   ·   ".join(f"{name} {n}" for name, n in zip(captions, counts)))
                self.compare_result.show()
            return
        if status.startswith("keyboard:"):
            token = status.partition(":")[2]
            if (self.guard_mode in ("verify", "filter", "oem") and not self.cancel.is_set() and token in self.connected
                    and self.guard_target in (None, token)):
                self.confirm_keyboard(token)
            return
        if status in self.RESULTS:
            if self.guard_mode == "auto" and self.auto.isChecked():
                self.auto.blockSignals(True)
                self.auto.setChecked(False)
                self.auto.blockSignals(False)
                if self.cfg:
                    self.cfg.set("", "keyboard_auto")
            self.last_ack = None
            self.guard_stalled = False
            self.timer.stop()
            self.notice = self.RESULTS[status] if status.startswith("filter_") or status in (
                "unconfirmed", "device_changed", "oem_failed", "failed", "unsupported", "external_missing") else ""
            self.heartbeat.stop()
            self.phase = ""
            if not self.check:
                self.devices = None
            self.owner.show_toast(self.RESULTS[status], duration=6000)
            if self.check:
                self.refresh_check()
            else:
                self.owner.refresh_peripherals(force=True)
        elif self.guard_mode == "auto" and status in ("standby", "pending") and not self.cancel.is_set():
            self.phase = status
            if not self.heartbeat.isActive():
                self.pulse()
                self.heartbeat.start()
        elif status == "trial" and self.guard_mode == "filter" and self.phase == "waiting" and not self.cancel.is_set():
            self.trial = True
            self.deadline = self.verify_until or time.monotonic() + 6
        elif status == "retry":
            self.phase = "stopping"
        elif not self.cancel.is_set() and status in ("waiting", "locked"):
            self.phase = status
            if status == "waiting":
                self.deadline = self.verify_until or time.monotonic() + 20
                self.timer.start()
            else:
                self.timer.stop()
            if status == "waiting" and self.guard_mode in self.HEARTBEAT_MODES:
                self.pulse()
                self.heartbeat.start()
        self.render()

    def stop_guard(self, reason="button"):
        self.cancel.note(reason)
        if self.auto.isChecked():
            self.auto.setChecked(False)
            if not self.sim:
                return
        self.timer.stop()
        self.heartbeat.stop()
        self.cancel.set()
        self.phase = "" if self.sim else "stopping"
        child = self.process
        if child is not None and self.guard_mode not in self.HEARTBEAT_MODES:
            try:
                child.stdin.close()
            except OSError:
                pass
        self.render()

    def shutdown(self):
        if self.drill is not None:
            self.end_drill()
            self.drill.closeWriteChannel()
            self.drill.waitForFinished(1200)
        if self.check:
            self.poll.stop()
        self.radio_timer.stop()
        if not self.sim:
            self.auto.blockSignals(True)
        self.auto.setChecked(False)
        self.auto.blockSignals(False)
        if self.phase:
            self.stop_guard("shutdown")
