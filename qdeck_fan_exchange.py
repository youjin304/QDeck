"""Line protocol for a single, already started fan exchange host.

Only an explicit session selection starts the PawnIO host. No automatic
restart or fallback is allowed after a request may have reached the EC.
"""
from __future__ import annotations

import math
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
from typing import NamedTuple


class FanReply(NamedTuple):
    status: str
    value: int | None = None
    may_have_written: bool = False
    detail: str = ""

    @property
    def diagnostic(self):
        return f"{self.status} · {self.detail}" if self.detail else self.status


_ERRORS = frozenset({"Unavailable", "Busy", "Cancelled", "Timeout", "IoError",
                     "Unresolved", "UnexpectedOutput", "InvalidData"})

_READ_PHASE = {"Start": "等待发送读命令", "Input": "等待发送寄存器地址", "Receive": "等待 EC 返回数据"}
_WRITE_PHASE = {"Start": "等待发送写命令", "Input": "等待发送寄存器地址",
                "Target": "等待发送目标值", "Finish": "等待 EC 处理目标值"}


def _timeout_reply(status, writing, sent):
    prefix = "Timeout:Write:" if writing else "Timeout:"
    if not status.startswith(prefix) or (sent and not writing):
        raise ValueError("Inconsistent timeout direction")
    payload = status[len(prefix):]
    outcome = (" · 目标值可能已发出" if sent else " · 目标值未发出") if writing else ""
    if payload == "Exception":
        return FanReply("Timeout", may_have_written=sent, detail="底层调用抛出超时异常" + outcome)
    match = re.fullmatch(r"([A-Za-z]+):([1-9][0-9]{0,9}):([0-7])(?::([013457]{32}):([0-9]{1,16}))?", payload)
    if not match:
        raise ValueError("Invalid timeout")
    phase, polls, last, trace, gap = match.groups()
    phases = _WRITE_PHASE if writing else _READ_PHASE
    if phase not in phases or sent != (phase == "Finish") or int(polls) > 2**31 - 1:
        raise ValueError("Inconsistent timeout phase")
    # Normalized LinkStatus flags, not the raw EC port byte.
    flags = int(last)
    # A ready state, pending system event at Start, or stale output would have
    # returned immediately. Reject inconsistent metadata as a protocol error.
    if phase == "Receive":
        if flags & 3 == 2:
            raise ValueError("Receive was already ready")
    elif flags not in (1, 5) or (phase == "Start" and flags != 1):
        raise ValueError("Invalid busy state")
    state = f"输入忙={flags & 1} 输出就绪={(flags >> 1) & 1} 系统待处理={(flags >> 2) & 1}"
    if trace is not None:
        if phase != "Receive" or polls != "32" or trace[-1] != last:
            raise ValueError("Inconsistent receive trace")
        ready = sum(int(sample) & 2 != 0 for sample in trace)
        state += (f" · 观察到输出就绪 {ready} 次 · 最大轮询间隔 {int(gap) / 1000:.3f} ms"
                  f" · 状态序列 {trace}")
    return FanReply("Timeout", may_have_written=sent,
                    detail=f"{phases[phase]}{outcome} · {polls} 次轮询 · 末次 {state}")


def _valid_value(value):
    return type(value) is int and (0 <= value <= 100 or value == 255)


def _decode(fields, channel, writing):
    echoed, status, raw, flag = fields
    if echoed != channel or flag not in ("0", "1"):
        raise ValueError("Invalid reply header")
    sent = flag == "1"
    if status == "Read" and not writing and not sent:
        value = int(raw)
        if _valid_value(value) and str(value) == raw:
            return FanReply(status, value)
    elif raw == "-":
        if status.startswith("Timeout:"):
            return _timeout_reply(status, writing, sent)
        if writing and status in ("Sent", "StatusReadFailed") and sent:
            return FanReply(status, may_have_written=True)
        if status in _ERRORS and (not sent or writing and status in ("IoError", "Timeout", "UnexpectedOutput")):
            return FanReply(status, may_have_written=sent)
    raise ValueError("Inconsistent fan exchange reply")


_WAKE = object()


class FanExchangeClient:
    """Serialize requests. Sequence numbers are scoped to this process and its pipes."""

    def __init__(self, process, *, diagnostic_only=False):
        self.process = process
        self.diagnostic_only = diagnostic_only
        self._lock = threading.Lock()
        self._responses = queue.SimpleQueue()
        self._sequence = 0
        self._failed = False
        self._paused = threading.Event()
        self._closing = threading.Event()
        self._closed = False
        self.late_replies = 0
        self.last_answered = 0
        self.last_unresolved = 0
        self._reader = threading.Thread(target=self._read, daemon=True, name="fan-replies")
        self._reader.start()

    def _read(self):
        try:
            while line := self.process.stdout.readline(128):
                self._responses.put(line)
                if not line.endswith(b"\n"):
                    break
        except (OSError, ValueError):
            pass
        finally:
            self._responses.put(None)

    @property
    def connected(self):
        return not self._closing.is_set() and not self._failed and self.process.poll() is None

    @classmethod
    def open_pawnio(cls):
        root = Path(__file__).resolve().parent
        if getattr(sys, "frozen", False):
            folder = root / "data"
            exe = folder / "QDeck.Fans.exe"
        else:
            folder = root / "build_setup" / "pawnio"
            if not (folder / "LpcACPIEC.bin").is_file():
                raise OSError("源码构建缺少 PawnIO 模块，请先运行 tools/prepare_pawnio.py")
            from native.build import build_fan_host
            exe = build_fan_host(folder)
        if not exe.is_file() or not (folder / "LpcACPIEC.bin").is_file():
            raise OSError("当前安装包没有 PawnIO 组件")
        process = subprocess.Popen([str(exe), "--diagnostic"], cwd=folder,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        client = cls(process, diagnostic_only=True)
        try:
            reply = client._responses.get(timeout=6)
            if reply not in (b"ready diagnostic-1\r\n", b"ready diagnostic-1\n"):
                detail = (reply or b"").decode("ascii", "replace").strip()
                if detail == "library":
                    raise OSError("未找到官方 PawnIO 运行库，请检查驱动安装")
                if detail == "unsupported":
                    raise OSError("通信进程未能核对机型与 BIOS")
                raise OSError("PawnIO 初始化失败 " + detail)
            return client
        except queue.Empty:
            client.close()
            raise TimeoutError("PawnIO 初始化超时") from None
        except Exception:
            client.close()
            raise

    def pulse(self):
        """Sampling-thread heartbeat. No status or EC access is requested."""
        if self.diagnostic_only:
            return False
        with self._lock:
            if not self.connected:
                return False
            try:
                self.process.stdin.write(b"pulse\n")
                self.process.stdin.flush()
                return True
            except OSError:
                self._failed = True
                return False

    def pause(self):
        # Do not take the request lock: the thread we need to wake owns it.
        if not self._paused.is_set():
            self._paused.set()
            self._responses.put(_WAKE)

    def resume(self):
        # A quick re-arm must not revoke cancellation for an older waiter.
        if self._paused.is_set():
            self._paused = threading.Event()

    def exchange(self, channel, target=None, *, timeout, cancel_on_pause=False):
        writing = target is not None
        if channel not in ("cpu", "gpu") or (writing and not _valid_value(target)):
            raise ValueError("Invalid fan request")
        if not math.isfinite(timeout) or not 0 < timeout <= threading.TIMEOUT_MAX:
            raise ValueError("Invalid fan response timeout")
        # Ordinary writes are always interruptible. Recovery reads and explicit
        # automatic-mode writes still need their own correlated replies.
        interruptible = cancel_on_pause or (writing and target != 255)
        paused = self._paused
        with self._lock:
            if self.diagnostic_only and (writing or channel != "cpu" or self._sequence):
                return FanReply("Unavailable")
            if not self.connected:
                return FanReply("Disconnected")
            if interruptible and paused.is_set():
                return FanReply("WaitCancelled")
            self._sequence += 1
            request_id = self._sequence
            command = f"{request_id} {channel} {target if writing else '-'}\n"
            deadline = time.monotonic() + timeout
            try:
                self.process.stdin.write(command.encode("ascii"))
                self.process.stdin.flush()
                while True:
                    if self._closing.is_set():
                        return FanReply("Disconnected", may_have_written=writing)
                    if interruptible and paused.is_set():
                        return FanReply("WaitCancelled", may_have_written=writing)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise queue.Empty
                    line = self._responses.get(timeout=remaining)
                    if line is _WAKE:
                        continue
                    if line is None:
                        raise BrokenPipeError
                    if not line.endswith(b"\n"):
                        raise ValueError("Truncated response")
                    seq, *fields = line.decode("ascii").rstrip("\r\n").split(" ")
                    number = int(seq)
                    if number < 1 or number > request_id or str(number) != seq:
                        raise ValueError("Invalid sequence")
                    if number < request_id:
                        self.late_replies += 1
                        continue
                    reply = _decode(fields, channel, writing)
                    if reply.status == "Unresolved":
                        self.last_unresolved = number
                    self.last_answered = number
                    return reply
            except queue.Empty:
                # No retry. A recovery command may still use this live session.
                return FanReply("ReplyTimeout", may_have_written=writing)
            except OSError:
                self._failed = True
                return FanReply("Disconnected", may_have_written=writing)
            except ValueError:
                self._failed = True
                return FanReply("ProtocolError", may_have_written=writing)

    def close(self):
        # End the wait first. Closing the pipes while exchange holds the lock
        # would otherwise race a write or wait for the entire response timeout.
        if self._closed:
            return
        self._closing.set()
        self._responses.put(_WAKE)
        # A blocked stdin.flush() cannot consume the wake-up. On final teardown,
        # terminating this child closes the other end of its private pipe.
        if not self._lock.acquire(timeout=1):
            self.process.kill()
            self._lock.acquire()
        try:
            if self._closed:
                return
            self._failed = True
            try:
                self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self._reader.join(timeout=1)
            self.process.stdout.close()
            self._closed = True
        finally:
            self._lock.release()
