"""EC fan control, sampling, and history shared by the Qt and Tk interfaces."""
from __future__ import annotations

import csv
import datetime as _dt
import os
import re
import subprocess
import threading
import time
from collections import deque
from enum import Enum, auto

from qdeck_config import MIN_WRITE_GAP_S, ConfigStore, effective_write_gap, fan_targets
from qdeck_data import Log, app_data_dir, resource_dir, script_dir
from qdeck_diagnostics import recent_acpi_events
from qdeck_ec_trace import ec_activity
from qdeck_fan_exchange import FanExchangeClient, FanReply
from qdeck_hardware import (
    GmWmiSensors, build_sensors, device_profile,
)
from qdeck_sampling import close_sampler, sampler
from qdeck_power import SleepNotifications, ac_line_status
from qdeck_probe_files import PROBE_ASSEMBLIES
from qdeck_windows import OEM_CONTROL_CENTER_PROCESSES, _proc_paths, is_admin


class FanApplyResult(Enum):
    APPLIED = auto()
    UNCHANGED = auto()
    THROTTLED = auto()
    READ_ONLY = auto()
    FAILED = auto()


class _ApplyCancelled(Exception):
    """Only interrupts a normal target transaction, never its recovery."""


class ECController:
    #: 寄存器（沿用原版协议：0x2C = CPU 风扇，0x2D = GPU 风扇）
    REG_CPU = "0x2C"
    REG_GPU = "0x2D"
    REG_RESTORE = "0xFF"
    OEM_PROCESSES = OEM_CONTROL_CENTER_PROCESSES

    #: ★ 允许写入的寄存器白名单（大写）★
    #: EC 比 BIOS 更底层，写错别的地址可能造成不可预期的后果。
    #: 保留 Tk 自检使用的旧常量。实际写入只接受两路风扇寄存器。
    ALLOWED_WRITE_REGS = frozenset({"0X2C", "0X2D", "0XFF"})

    # NBFC 可能以退出码 0 报告缺少程序集，先校验同目录的依赖。
    REQUIRED_SIBLINGS = PROBE_ASSEMBLIES

    # NBFC 1.6.3 的 NbfcProbe 在进入读写回调之前输出这些错误，退出码仍可能为 0。
    _PROBE_BEFORE_IO = frozenset({
        "Could not acquire EC lock",
        "Could not load EC plugin. Try to run ec-probe with elevated privileges.",
        "EC initialization failed. Try to run ec-probe with elevated privileges.",
    })

    def __init__(self, cfg: ConfigStore, simulated: bool = False):
        self.cfg = cfg
        self.simulated = simulated
        self.profile = device_profile()
        self.exe = None
        # A selected host owns this session, including recovery. Never auto-switch.
        self.pawnio = False
        self.pawnio_read_test = ""
        self._pawnio_verified = False
        self._exchange: FanExchangeClient | None = None
        self.cwd = None
        self._io_lock = threading.RLock()
        self._control_lock = threading.Lock()
        self._stop_writes = threading.Event()
        self.power_hold = False
        self.native = None
        self.session_armed = False
        self.native_fan_supported = False
        self._startupinfo = None
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = subprocess.SW_HIDE
            self._startupinfo = si
        self.last_written = (None, None)
        self.write_count = 0
        self.fail_count = 0
        self.read_fail_count = 0
        self.confirm_fail_count = 0
        self.last_fan_check = ""
        self.control_notice = ""
        self.last_error = ""
        self.last_probe_failure = None
        # A failed handback must not overwrite the operation that prompted it.
        self.last_control_failure = ""
        self.last_release_issue = ""
        self.last_release_result = ""
        self._probe_log_last = {}
        self._warned_missing = False
        self.needs_admin = False
        self.probe_value = ""
        #: 本次运行是否真的往 EC 写过东西（决定退出时要不要恢复）
        self.wrote_anything = False
        self._write_attempted = False
        #: dry-run 下被拦下的写入次数（界面会显示，便于确认真的没写）
        self._blocked_writes = 0
        # 启动只验证固件身份和工具依赖。直接读寄存器留到实际接管前。
        if simulated:
            self.probe_ok, self.probe_msg = False, "模拟模式：硬件通道已隔离"
        elif self.profile.uses_native_wmi:
            self.native = GmWmiSensors(self.profile, io_lock=self._io_lock)
            self.probe_ok, self.probe_msg = self.native.verify_native()
            if self.profile.fan_register_control:
                identity = self.native.native_sku, self.native.native_protocol
                if self.probe_ok and self.profile.register_firmware_identity in (None, identity):
                    self._pawnio_verified = (getattr(self.profile, "pawnio_eligible", False) is True and
                                             identity == (self.profile.oem.sku, self.profile.oem.protocol))
                    self._resolve_probe()
                    self.probe_ok, self.probe_msg = self._probe_requirements()
                elif self.probe_ok:
                    self.probe_ok, self.probe_msg = False, "固件身份与风扇寄存器档案不符，仅监控"
            elif self.probe_ok and self.profile.uses_native_fan_control:
                # 官方控制台用 513 的 a0 >= 512 决定是否开放自定义风扇。
                version = self.native.native_protocol
                self.native_fan_supported = version is not None and version >= 0x0200
                if not self.native_fan_supported:
                    self.probe_msg += " · 自定义风扇协议未确认"
            Log.write(f"[ec] {self.profile.name} · {self.probe_msg}")
        elif not self.profile.fan_register_control:
            self.probe_ok, self.probe_msg = False, "当前档案未开放风扇寄存器通道"
        else:
            self._resolve_probe()
            self.probe_ok, self.probe_msg = self._probe_requirements()
        self.startup_probe_msg = self.probe_msg

    # ------------------------------------------------------------------
    @staticmethod
    def _sibling_report(exe_path: str) -> list:
        """检查 exe 同目录缺哪些依赖，返回缺失清单。"""
        d = os.path.dirname(os.path.abspath(exe_path))
        try:
            with os.scandir(d) as entries:
                have = {entry.name.lower() for entry in entries if entry.is_file()}
        except OSError:
            return list(ECController.REQUIRED_SIBLINGS)
        missing = [n for n in ECController.REQUIRED_SIBLINGS if n.lower() not in have]
        plugins = os.path.join(d, "Plugins")
        if (os.path.isfile(os.path.join(plugins, "StagWare.Hardware.dll"))
                and not os.path.isfile(os.path.join(plugins, "OpenHardwareMonitorLib.dll"))):
            missing.append("Plugins/OpenHardwareMonitorLib.dll")
        return missing

    def _candidates(self) -> list[str]:
        """按优先级列出候选 ec-probe.exe。

        优先使用用户指定路径和随包副本，已安装的 NBFC 作为备用。
        选择工具前会检查同目录的运行依赖。
        """
        program = script_dir()
        overrides = (os.environ.get("FANCONTROL_EC_PROBE", ""), self.cfg.get("control", "ec_probe"))
        paths = [os.path.join(program, os.path.expandvars(value.strip().strip('"')))
                 for value in overrides if isinstance(value, str) and value.strip()]
        resource = resource_dir()
        paths.extend(os.path.join(folder, "ec-probe.exe") for folder in (
            os.path.join(resource, "data"), resource, os.path.join(program, "data"), program, app_data_dir(),
        ))
        for key in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432"):
            if folder := os.environ.get(key):
                paths.append(os.path.join(folder, "NoteBook FanControl", "ec-probe.exe"))
        return paths

    def _resolve_probe(self) -> None:
        """挑一个依赖齐全的 ec-probe；并单独记一个“能跑但缺依赖”的兜底。"""
        fallback = None
        seen = set()
        for cand in self._candidates():
            if not cand:
                continue
            cand = os.path.abspath(cand)
            key = os.path.normcase(cand)
            if key in seen or not os.path.isfile(cand):
                continue
            seen.add(key)
            missing = self._sibling_report(cand)
            if not missing:
                self.exe, self.cwd = cand, os.path.dirname(os.path.abspath(cand))
                Log.write(f"[ec] using ec-probe: {self.exe}")
                return
            Log.write(f"[ec] 跳过 {cand}：缺少运行依赖 {', '.join(missing)}")
            if fallback is None:
                fallback = (cand, missing)
        if fallback:
            # 全都缺依赖：仍记下来，好让界面能告诉用户到底缺什么
            self.exe = fallback[0]
            self.cwd = os.path.dirname(os.path.abspath(fallback[0]))
            Log.write(f"[ec] 警告：{self.exe} 缺少 {', '.join(fallback[1])}，"
                      f"风扇写入很可能失败")

    # ------------------------------------------------------------------
    def _probe_requirements(self):
        if self._exchange is not None:
            if not self._exchange.connected:
                return False, "风扇通信进程已断开"
        else:
            if not self.exe:
                return False, "未找到可用的 ec-probe.exe"
            missing = self._sibling_report(self.exe)
            if missing:
                return False, f"ec-probe 缺少运行依赖：{', '.join(missing)}"
        if not is_admin():
            self.needs_admin = True
            return False, "跟随曲线需要管理员权限"
        return True, "工具已就绪 · 接管前检查双风扇状态"

    def _check_registers(self, *, require_auto=False, cancel_on_pause=False) -> tuple:
        ok, reason = self._probe_requirements()
        if not ok:
            return False, reason
        for reg in (self.REG_CPU, self.REG_GPU):
            reading = self._read_fan(reg, "接管检查", cancel_on_pause=cancel_on_pause)
            if reading.status == "Timeout":
                phase = f"（{reading.detail.split(' · ')[0]}）" if reading.detail else ""
                return False, f"风扇 {reg} 接管前读取超时{phase}，仅监控"
            if reading.status == "AmbiguousZero":
                return False, f"风扇 {reg} 读回零，ec-probe 无法区分真实零值与通信失败，仅监控"
            if reading.status != "Read":
                return False, f"风扇寄存器 {reg} 读回未通过，仅监控"
            if require_auto and reading.value != 255:
                return False, f"未确认风扇 {reg} 处于自动调度，仅监控"
            if reg == self.REG_CPU:
                self.probe_value = str(reading.value)
        return True, "双风扇读回正常"

    # ------------------------------------------------------------------
    @property
    def dry_run(self) -> bool:
        d = self.cfg.data
        control = d["control"]
        monitor = not self.session_armed if self.pawnio else bool(control.get("dry_run"))
        return (self.simulated or self.power_hold or self.pawnio_diagnostic_only
                or not self.profile.has_fan_control or monitor
                or self._stop_writes.is_set()
                or (self.profile.requires_session_arm and not self.session_armed)
                or not bool(control.get("write_enabled", True)))

    @property
    def ready(self) -> bool:
        return not self.dry_run and self.can_control

    @property
    def can_control(self) -> bool:
        return not self.pawnio_diagnostic_only and self._channel_ready

    @property
    def pawnio_diagnostic_only(self) -> bool:
        return self.pawnio and getattr(self._exchange, "diagnostic_only", True) is not False

    @property
    def _channel_ready(self) -> bool:
        channel_ok = (self.native_fan_supported and is_admin() if self.profile.uses_native_fan_control
                      else self.profile.fan_register_control and self._register_ready)
        return (channel_ok and not self.power_hold and self.probe_ok and not self.needs_admin
                and not self._stop_writes.is_set())

    @property
    def pawnio_locked(self) -> bool:
        return self.pawnio and self._stop_writes.is_set() and not self.restore_required

    @property
    def _register_ready(self):
        return self._exchange.connected if self._exchange is not None else bool(self.exe)

    @property
    def fan_process(self):
        return self._exchange.process if self.pawnio else None

    @property
    def fan_backend(self):
        if self.simulated:
            return "模拟"
        if self.profile.uses_native_fan_control:
            return "原厂 WMI"
        if self.profile.fan_register_control:
            return "PawnIO" if self.pawnio else "ec-probe"
        return "仅监控"

    def select_pawnio(self):
        """Opt in once, before any takeover. Loading the module sends no EC commands."""
        with self._control_lock, self._io_lock:
            if (self.simulated or self.power_hold or not self._pawnio_verified or not is_admin() or self._exchange is not None
                    or not self.dry_run or self.session_armed or self.restore_required or self.write_count
                    or self._stop_writes.is_set() or not self.cfg.data["control"].get("dry_run")):
                return False, "仅支持已验证机型，请在新启动的只读会话中选择"
            if _proc_paths(self.OEM_PROCESSES):
                return False, "请先退出官方控制台"
            try:
                client = FanExchangeClient.open_pawnio()
            except Exception as exc:
                Log.write(f"[ec] PawnIO 初始化失败 · {exc}")
                return False, str(exc)
            if self._stop_writes.is_set() or self.power_hold or not self.dry_run:
                client.close()
                return False, "监控状态已变化，取消选择"
            self.exe = self.cwd = None
            self._exchange = client
            self.pawnio = self.probe_ok = True
            self.needs_admin = False
            self.control_notice = ""
            self.probe_msg = self.startup_probe_msg = (
                "PawnIO 仅供单次读回诊断。调速和接管已暂停。"
                if self.pawnio_diagnostic_only else "PawnIO 离线回放已就绪")
            Log.write("[ec] " + self.probe_msg)
            return True, self.probe_msg

    @property
    def can_test_pawnio_read(self):
        return (self.pawnio and not self.simulated and self._channel_ready and self.dry_run
                and not self.session_armed and not self.restore_required and not self.write_count
                and not self.pawnio_read_test and self._exchange is not None)

    def test_pawnio_read(self):
        """One explicit CPU read. Never arm, restore, or cache consent for a later takeover."""
        with self._control_lock, self._io_lock:
            if not self.can_test_pawnio_read or not is_admin():
                return False, "请在新启动的只读会话中选择 PawnIO，每次启动只能测试一次。"
            if (not self.cfg.get("control", "ec_fuse_enabled", default=True)
                    or ac_line_status() != 1 or _proc_paths(self.OEM_PROCESSES)):
                return False, "请连接交流电源、开启 EC 保护并退出官方控制台。"
            if not self.can_test_pawnio_read:
                return False, "监控状态已变化，已取消读取。"
            self.pawnio_read_test = "正在读取 CPU 风扇 0x2C"
            try:
                reply = self._read_fan(self.REG_CPU, "CPU 单次读回测试", cancel_on_pause=True)
                if reply.status == "Read":
                    value = "自动档 (0xFF)" if reply.value == 255 else f"{reply.value}%"
                    self.pawnio_read_test = f"CPU 风扇 0x2C 读回{value}，未接管，未测试 GPU。"
                    Log.write("[ec] " + self.pawnio_read_test)
                    return True, self.pawnio_read_test
                reason = reply.diagnostic
            except _ApplyCancelled:
                reason = "读取被中断"
            except Exception:
                Log.exception("PawnIO 单次读回测试")
                reason = "通信异常"
            self.stop_writes()
            self.pawnio_read_test = f"CPU 风扇 0x2C 单次读回失败 · {reason}"
            self.probe_msg = self.control_notice = "CPU 风扇 0x2C 单次读回失败，仅监控"
            return False, self.pawnio_read_test

    def pawnio_watch(self):
        if not self.pawnio or not self.restore_required or self.dry_run:
            return
        if not self.cfg.get("control", "ec_fuse_enabled", default=True) or not self._exchange.pulse():
            with self._control_lock:
                if self.restore_required and not self.dry_run:
                    self._fan_control_failure("采样保护", "PawnIO 通信或 EC 保护不可用", operation="读取")

    def set_session_follow(self, enabled):
        if enabled and self.pawnio_diagnostic_only:
            return False
        if enabled and self.pawnio and (self.restore_required or ac_line_status() != 1
                                      or not self.cfg.get("control", "ec_fuse_enabled", default=True)):
            self.probe_msg = "PawnIO 需要交流供电、EC 保护及已确认的自动调度"
            return False
        if enabled and self.profile.fan_register_control and _proc_paths(self.OEM_PROCESSES):
            self.probe_msg = "请先退出官方控制台再启用跟随曲线"
            return False
        self.session_armed = bool(enabled and self.can_control)
        if self._exchange is not None:
            if self.session_armed:
                self._exchange.resume()
            else:
                self._exchange.pause()
        if self.session_armed:
            self.control_notice = ""
        if self.session_armed and self.profile.fan_register_control and not self.restore_required:
            self.probe_msg = self.startup_probe_msg
        return self.session_armed

    @property
    def can_change_lights(self):
        return (bool(self.profile.light_zones) and self.native is not None
                and self.native.native_verified and is_admin() and not self._stop_writes.is_set())

    def change_light_color(self, zone, rgb):
        with self._control_lock:
            if not (self.can_change_lights and zone in dict(self.profile.light_zones)
                    and len(rgb) == 3
                    and all(isinstance(channel, int) and 0 <= channel <= 255 for channel in rgb)):
                return False
            if _proc_paths(self.OEM_PROCESSES):
                self.last_error = "官方控制台正在运行，未下发灯光命令"
                return False
            ok = self.native.set_light_color(zone, rgb)
            if not ok:
                self._record_probe_failure("写入", "WMI 灯区", self.profile.name, "固件灯光命令未获得响应")
            return ok

    @property
    def restore_required(self) -> bool:
        return self.wrote_anything or self._write_attempted

    def _run_probe(self, args: list, timeout: int = 6,
                   allow_in_dry: bool = False, source: str = "") -> tuple[bool, str]:
        """在 ec-probe 的依赖目录运行，校验操作、地址及只读状态。"""
        if not self.profile.fan_register_control:
            return False, "当前档案未开放风扇寄存器通道"
        if self.simulated or not self.exe:
            return False, self.probe_msg if self.simulated else "未找到 ec-probe.exe"
        args = [str(a) for a in args]
        verb = (args[0].lower() if args else "")
        if verb not in ("read", "write"):
            # 其它子命令（dump / monitor 等）本程序用不到，直接拒绝，缩小可控面
            Log.write(f"[ec] 拒绝非预期 ec-probe 子命令: {args!r}")
            return False, "拒绝：只允许 read/write"
        if verb == "write":
            reg = args[1].upper() if len(args) > 1 else ""
            if reg not in (self.REG_CPU.upper(), self.REG_GPU.upper()):
                self.last_error = f"拒绝写入未授权寄存器 {reg}"
                Log.write(f"[ec] {self.last_error}")
                return False, self.last_error
            if not self.probe_ok:
                return False, "风扇寄存器未通过自检"
            restoring = allow_in_dry and len(args) == 3 and args[2].lower() == "0xff"
            if self.dry_run and not restoring:
                # 只读监控：默认一个字节都不写
                self._blocked_writes += 1
                Log.write(f"[ec] ★ 拦截 ★ 当前状态拒绝写入 {reg} "
                          f"{args[2] if len(args) > 2 else ''}（第{self._blocked_writes}次）")
                return False, ""
        try:
            # QDeck 发起的 ec-probe 读写共用一把锁。
            target = " ".join(args)
            operation_name = f"ec-probe {target}" + (f" · {source}" if source else "")
            with self._io_lock, ec_activity.track(operation_name, backend="ec-probe", verb=verb) as operation:
                proc = subprocess.run(
                    [self.exe] + args,
                    cwd=self.cwd,                   # ← 关键：.NET 靠它找依赖 DLL
                    startupinfo=self._startupinfo,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=timeout,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                operation.result = f"退出码 {proc.returncode}"
                error = (proc.stderr or "").strip()
                if error in self._PROBE_BEFORE_IO and not (proc.stdout or "").strip():
                    operation.result += " · 未执行读写 · " + error
                    return False, error
                if verb == "write":
                    # 其余错误无法排除命令已执行，仍须交还。
                    self._write_attempted = True
                if error:
                    operation.result += " · 工具报错"
                    return False, error
                if verb == "read" and proc.returncode == 0 and (proc.stdout or "").strip():
                    raw = proc.stdout.strip().splitlines()[0]
                    # NBFC 1.6.3 may report 0 after exhausting all read attempts.
                    value = parse_ec_pct(raw)
                    if value == 0:
                        operation.result += " · 返回 0（无法区分零值与读取失败）"
                    elif value is not None:
                        operation.result += f" · 读回 {value}%"
                    elif ec_is_auto(raw):
                        operation.result += " · 读回自动档"
            out = proc.stdout or ""
            if proc.returncode != 0:
                return False, out.strip() or f"ec-probe exit={proc.returncode}"
            return True, out
        except subprocess.TimeoutExpired:
            if verb == "write":
                self._write_attempted = True
            return False, "ec-probe 超时"
        except Exception as exc:
            return False, str(exc) or type(exc).__name__

    def _write_reg(self, reg: str, value: int, source: str = "",
                   allow_in_dry: bool = False) -> bool:
        """写入单路目标。仅已发出或无法排除已发出的写入需要交还。"""
        if self._exchange is not None:
            reply = self._exchange_fan(reg, source, 6, value, allow_in_dry)
            if reply.status != "Sent":
                self._record_probe_failure("写入", reg, source, reply.diagnostic)
                # 仅交还时允许这条已发出的 FF 进入读回阶段，避免在已确认 FF
                # 后再次写入。普通目标仍立即停写。任何通道缺少读回都不能交还。
                return allow_in_dry and value == 255 and reply.status == "StatusReadFailed"
        elif not self.exe:
            if not self._warned_missing:
                self._warned_missing = True
                self.last_error = "未找到可用的 ec-probe.exe（缺依赖或路径不对）"
                Log.write(f"[ec] {self.last_error}")
            return False
        else:
            ok, out = self._run_probe(["write", reg, hex(int(value))], allow_in_dry=allow_in_dry, source=source)
            text = out.strip()
            if not ok or self._probe_error(text):
                self._record_probe_failure("写入", reg, f"{source} {value:#x}".strip(), text or "ec-probe 无输出")
                return False
            if text:
                Log.write(f"[ec] write {reg} {hex(int(value))} 输出: {text[:120]}")
        # 真的写出去了，记一笔（决定退出时是否需要恢复）
        self.wrote_anything = True
        self.write_count += 1
        Log.write(f"[ec] 写入 {reg}={hex(int(value))} "
                  f"({value if reg != self.REG_RESTORE else 'FF'})"
                  + (f" [{source}]" if source else ""))
        return True

    @staticmethod
    def _probe_error(text):
        text = text.lower()
        return any(word in text for word in (
            "exception", "timeout", "not found", "超时", "错误", "失败", "拒绝", "未能加载"))

    def _record_probe_failure(self, operation, reg, source, output):
        detail = " ".join(output.split())[:400]
        self.last_error = detail
        if operation == "读取":
            self.read_fail_count += 1
        elif operation == "读回确认":
            self.confirm_fail_count += 1
        else:
            self.fail_count += 1
        self.last_probe_failure = (_dt.datetime.now(), operation, reg, source, detail)
        key = operation, reg
        now = time.monotonic()
        previous, at = self._probe_log_last.get(key, (None, 0))
        message = f"{operation} {reg} 失败 [{source}] {detail} · {ec_timing_text(self.cfg)}"
        if previous != message or now - at >= 60:
            self._probe_log_last[key] = message, now
            Log.write(f"[ec] {message}")

    def apply(self, cpu_pct: float, gpu_pct: float, force: bool = False,
              source: str = "curve") -> bool:
        """写入风扇转速；只有变化超过死区（或 force）才真正起进程。

        只会碰 REG_CPU / REG_GPU 两个寄存器，多一个都不写。
        """
        return self.apply_result(cpu_pct, gpu_pct, force, source) is not FanApplyResult.FAILED

    def apply_result(self, cpu_pct: float, gpu_pct: float, force: bool = False,
                     source: str = "curve") -> FanApplyResult:
        with self._control_lock:
            if self._stop_writes.is_set():
                return FanApplyResult.FAILED
            try:
                return self._apply_locked(cpu_pct, gpu_pct, force, source)
            except _ApplyCancelled:
                return self._cancel_apply()

    def _apply_locked(self, cpu_pct: float, gpu_pct: float, force: bool,
                      source: str) -> FanApplyResult:
        pawnio = getattr(self, "pawnio", False) is True
        trial = pawnio or getattr(self.profile, "trial_registers", False)
        minimum = 30 if self.profile.uses_native_fan_control or trial else 0
        cpu_pct = max(minimum, min(100, int(round(cpu_pct))))
        gpu_pct = max(minimum, min(100, int(round(gpu_pct))))
        if self.dry_run:
            return FanApplyResult.READ_ONLY
        if not self.can_control:
            if not self.profile.uses_native_fan_control and self._exchange is not None and not self._exchange.connected:
                self._fan_control_failure(source, "风扇通信进程已断开", operation="读取")
                return FanApplyResult.FAILED
            self.last_error = self.probe_msg
            return FanApplyResult.FAILED
        if pawnio and not self.cfg.get("control", "ec_fuse_enabled", default=True):
            self._fan_control_failure(source, "PawnIO 要求启用 EC 保护", operation="接管检查")
            return FanApplyResult.FAILED
        if trial and ac_line_status() != 1:
            self._fan_control_failure(source, "未确认交流供电，停止试验接管", operation="供电检查")
            return FanApplyResult.FAILED

        # A steady target must not mask a new owner of the register interface.
        if not self.profile.uses_native_fan_control and self._register_conflict(source):
            return FanApplyResult.FAILED

        # 先校验整对目标。旧探针无法证明 0% 已经写入，不能先改另一侧。
        if not self.profile.uses_native_fan_control and self._exchange is None and 0 in (cpu_pct, gpu_pct):
            self._fan_control_failure(source, "ec-probe 无法确认 0% 目标，请调整曲线。",
                                      operation="曲线检查", allow_edit=True)
            return FanApplyResult.FAILED

        def _need_step(desired, last, dead, prev_dir):
            if last is None:
                return True
            d = desired - last
            if d == 0:
                return False
            # Manual apply bypasses the deadband only for changed channels.
            if force:
                return True
            same = (prev_dir == 0) or ((d > 0) == (prev_dir > 0))
            thr = max(1, dead if same else dead * 3)
            return abs(d) >= thr

        # 按各通道最后成功的值判定。相同目标无需额外访问固件。
        dead = int(self.cfg.get("control", "hysteresis_pct", default=3))
        _lc, _lg = self.last_written
        if (cpu_pct, gpu_pct) == (_lc, _lg):
            return FanApplyResult.UNCHANGED
        need_cpu = _need_step(cpu_pct, _lc, dead, getattr(self, "_dir_cpu", 0))
        need_gpu = _need_step(gpu_pct, _lg, dead, getattr(self, "_dir_gpu", 0))
        if not need_cpu and not need_gpu:
            return FanApplyResult.UNCHANGED
        gap = effective_write_gap(self.cfg.get("control", "ec_write_min_gap_s", default=MIN_WRITE_GAP_S))
        last_write = getattr(self, "_last_write_at", None)
        if last_write is not None and time.monotonic() - last_write < gap:
            return FanApplyResult.THROTTLED

        if self.profile.uses_native_fan_control:
            return self._apply_native(cpu_pct if need_cpu else _lc, gpu_pct if need_gpu else _lg, source)

        if not self.restore_required:
            ok, reason = self._check_registers(require_auto=trial, cancel_on_pause=True)
            if not ok:
                self._fan_control_failure(source, reason, operation="接管检查")
                return FanApplyResult.FAILED
            self.probe_msg = reason
            if self.dry_run:
                return FanApplyResult.READ_ONLY
            if (trial and ac_line_status() != 1) or _proc_paths(self.OEM_PROCESSES):
                self._fan_control_failure(source, "接管条件已变化，取消写入", operation="接管检查")
                return FanApplyResult.FAILED
        targets = ((need_cpu, self.REG_CPU, cpu_pct), (need_gpu, self.REG_GPU, gpu_pct))
        for needed, reg, speed in targets:
            if not needed:
                continue
            # 排队等待其他 I/O 时可能已切回监控。检查与提交共用可重入锁。
            with self._io_lock:
                if self.dry_run:
                    return self._cancel_apply()
                failures = self.fail_count
                written = self._write_reg(reg, speed, source)
            if not written:
                message = self.last_error or "风扇命令写入失败"
                if self._exchange is not None:
                    message = f"风扇 {reg} 目标 {speed}% · {message}"
                self._fan_control_failure(source, message,
                                          recorded=self.fail_count != failures)
                return FanApplyResult.FAILED
            if reg == self.REG_CPU and need_gpu:
                time.sleep(0.15)
        for needed, reg, speed in targets:
            if self.dry_run:
                return self._cancel_apply()
            if needed and not self._confirm_fan(reg, speed, source):
                return FanApplyResult.FAILED
        self._last_write_at = time.monotonic()
        if need_cpu and _lc is not None and cpu_pct != _lc:
            self._dir_cpu = 1 if cpu_pct > _lc else -1
        if need_gpu and _lg is not None and gpu_pct != _lg:
            self._dir_gpu = 1 if gpu_pct > _lg else -1
        self.last_written = (cpu_pct if need_cpu else _lc, gpu_pct if need_gpu else _lg)
        return FanApplyResult.APPLIED

    def _cancel_apply(self):
        # 用户取消不计入硬件失败。可能已经写了一路，必须先交还。
        if self.restore_required and not self._restore_auto_locked(False):
            self.stop_writes()
            self.control_notice = self.probe_msg = "已取消调速，自动调度未确认，请重试交还。"
            return FanApplyResult.FAILED
        return FanApplyResult.READ_ONLY

    def _apply_native(self, cpu_pct, gpu_pct, source):
        def fail(message):
            self._fan_control_failure(source, message)
            return FanApplyResult.FAILED

        if _proc_paths(self.OEM_PROCESSES):
            return fail("官方控制台正在运行")
        with self._io_lock:
            if self.dry_run:
                return self._cancel_apply()
            owner = self.native.fan_owner()
            if self.dry_run:
                return self._cancel_apply()
            if not self.restore_required:
                if owner != 0:
                    return fail("固件控制权无法确认，或已有其他软件接管")
                self._write_attempted = True
                if not self.native.set_fan_owner(1):
                    return fail("固件未确认接管")
                if self.dry_run:
                    return self._cancel_apply()
            elif owner != 1:
                return fail("固件控制权发生变化")
            system_pct = max(cpu_pct, gpu_pct) if self.profile.fan_count == 3 else 255
            if not self.native.write_native_fans(cpu_pct, gpu_pct, system_pct):
                return fail("风扇命令未获得响应")
        for key, previous, current in zip(("_dir_cpu", "_dir_gpu"), self.last_written, (cpu_pct, gpu_pct)):
            if previous is not None and previous != current:
                setattr(self, key, 1 if current > previous else -1)
        self.last_written = cpu_pct, gpu_pct
        self._last_write_at = time.monotonic()
        self.wrote_anything = True
        self.write_count += 1
        return FanApplyResult.APPLIED

    def _confirm_fan(self, reg, target, source):
        """Recheck a delayed duty once. A legacy zero never confirms a write."""
        started = time.monotonic()
        readings = []
        for attempt in range(2):
            if attempt and (self._stop_writes.wait(0.12) or self.dry_run):
                break
            read_started = time.monotonic()
            timeout = 8
            if attempt:
                # A fresh ec-probe process can take over a second to start.
                # Borrow unused time from the first read, never from recovery.
                timeout = 1 if self._exchange is not None else min(2.5, max(1, 9 - (read_started - started)))
            before = self.read_fail_count
            reply = self._read_fan(reg, "写入复核" if attempt else "写入确认",
                                   timeout=timeout, cancel_on_pause=True)
            read_finished = time.monotonic()
            actual = reply.value
            confirmed = reply.status == "Read" and actual == target
            if confirmed and not attempt:
                return True
            read_failed = self.read_fail_count != before
            if read_failed:
                value = f"读取失败 · {reply.diagnostic}" if reply.detail else "读取失败"
            elif reply.status == "AmbiguousZero":
                value = "零值（ec-probe 无法确认）"
            elif actual == 255:
                value = "自动档 (0xFF)"
            elif actual is None:
                value = "格式或范围异常"
            else:
                value = f"{actual}%"
            readings.append(f"{value} ({(read_finished - read_started)*1000:.0f} ms)")
            retryable = reply.status in ("Read", "AmbiguousZero") and actual != 255
            if confirmed or not retryable or (target == 0 and reply.status == "AmbiguousZero"):
                break
        detail = f"风扇 {reg} 目标 {target}% · 读回 " + " → ".join(readings)
        if len(readings) > 1:
            detail += f" · 合计 {(read_finished - started)*1000:.0f} ms"
        self.last_fan_check = ("延迟复核通过 · " if confirmed else "") + detail
        if confirmed:
            Log.write(f"[ec] 延迟复核通过 [{source}] {detail}")
            return True
        if read_failed:
            Log.write(f"[ec] 确认中断 [{source}] {detail}")
        return self._fan_control_failure(source, detail, "读回确认", recorded=read_failed)

    def _fan_control_failure(self, source, message, operation="写入", *, recorded=False, allow_edit=False):
        channel = "WMI 风扇控制" if self.profile.uses_native_fan_control else "寄存器风扇控制"
        precondition = operation in ("供电检查", "接管检查", "曲线检查")
        if precondition:
            Log.write(f"[ec] {operation} [{source}] {message}")
        elif not recorded:
            self._record_probe_failure(operation, channel, source, message)
        # 曲线不兼容可通过编辑修正。通信故障、无法保存保护状态或交还失败则锁定停写。
        if not allow_edit:
            self.stop_writes()
        if self.profile.fan_register_control:
            try:
                self.cfg.set(True, "control", "dry_run")
            except Exception:
                self.stop_writes()
                Log.exception("保存 EC 保护状态")
        required = self.restore_required
        restored = self._restore_auto_locked(False)
        if not restored:
            self.stop_writes()
        state = "已恢复自动调度" if restored else "自动调度未确认"
        self.probe_msg = f"{state if required else '已停止接管'} · {message}"
        self.control_notice = self.probe_msg
        if precondition or not restored:
            self.last_fan_check = self.probe_msg
        return False

    def _register_conflict(self, source):
        """Called under _control_lock. Only the existing recovery path may write on conflict."""
        if not _proc_paths(self.OEM_PROCESSES):
            return False
        message = "官方控制台正在运行，已停止跟随曲线"
        if self.restore_required:
            self._fan_control_failure(source, message, operation="接管检查")
        else:
            self.set_session_follow(False)
            self.probe_msg = self.control_notice = message
            self.cfg.set(True, "control", "dry_run")
        return True

    def watch_manual_control(self):
        if self.profile.fan_register_control and self.restore_required and not self.dry_run:
            with self._control_lock:
                if self.restore_required and not self.dry_run:
                    self._register_conflict("采样保护")

    def trial_power_lost(self):
        with self._control_lock:
            if (self.pawnio or self.profile.trial_registers) and self.restore_required and not self.dry_run:
                self._fan_control_failure("采样保护", "未确认交流供电，停止试验接管", operation="供电检查")

    def firmware_sample_failed(self):
        with self._control_lock:
            if self.restore_required and not self._stop_writes.is_set():
                self._fan_control_failure("采样保护", "CPU 或 GPU 温度读取失败", operation="读取")

    def pause_for_sleep(self):
        # Called from the system callback. Never wait for the I/O lock here.
        self.power_hold = True
        self.session_armed = False
        if self._exchange is not None:
            self._exchange.pause()

    def release_for_sleep(self):
        with self._control_lock:
            # A cancelled in-flight request may have already released both fans.
            self.session_armed = False
            try:
                self.cfg.set(True, "control", "dry_run")
            except Exception:
                self.stop_writes()
                Log.exception("保存休眠只读状态")
            return self._restore_auto_locked(False)

    def stop_writes(self) -> None:
        self._stop_writes.set()
        if self._exchange is not None:
            self._exchange.pause()

    def restore_auto(self, force: bool = False) -> bool:
        """恢复并读回两路风扇的自动调度。只有确认接管或显式恢复时写入。"""
        with self._control_lock:
            return self._restore_auto_locked(force)

    def close_fan_session(self):
        """Only final shutdown may retire the host. Keep an unresolved session for retry."""
        if self._exchange is None:
            return
        with self._control_lock:
            if self._stop_writes.is_set() and not self.restore_required:
                self._exchange.close()

    def _clear_ownership(self):
        self.control_notice = ""
        self.last_written = (None, None)
        self._dir_cpu = self._dir_gpu = 0
        self.wrote_anything = self._write_attempted = False

    def _restore_unresolved(self) -> bool:
        # 双路共用一次会话。下层无法重新同步时，保留交还责任供显式重试。
        self.last_error = "风扇通信未同步，双路自动调度未确认"
        self.last_release_result = self.last_error
        Log.write(f"[ec] {self.last_error}")
        return False

    def _restore_auto_locked(self, force: bool) -> bool:
        if self.simulated:
            return True
        if self.profile.uses_native_fan_control:
            if not self.restore_required:
                return True
            for _attempt in range(2):
                if _proc_paths(self.OEM_PROCESSES):
                    break
                if (self.native.set_fan_owner(0)
                        and self.native.write_native_fans(255, 255, 255)
                        and self.native.fan_owner() == 0):
                    self._clear_ownership()
                    self._last_write_at = None
                    Log.write("[ec] 原生 WMI 风扇控制已交回固件")
                    return True
            self.last_error = "原生 WMI 自动调度未确认"
            Log.write(f"[ec] {self.last_error}")
            return False
        if (not force or self.pawnio or getattr(self.profile, "trial_registers", False)) and not self.restore_required:
            Log.write("[ec] 本次未写过 EC，退出时无需恢复（不碰硬件）")
            return True
        if not self._register_ready:
            if self._exchange is not None:
                self.last_error = "风扇通信进程已断开，自动调度未确认"
                self.last_release_result = self.last_error
            return False
        if not self.restore_required:
            # 旧界面的显式强制恢复也必须通过双路检查。
            ok, reason = self._check_registers()
            if not ok:
                self.last_error = reason
                return False
        registers = (self.REG_CPU, self.REG_GPU)
        pending = set(registers)
        for attempt in range(3):
            answered = self._exchange.last_answered if self._exchange is not None else None
            # 只补写上轮未确认的通道。每轮重新读两路，防止拼接不同轮次的 FF。
            failed = set()
            for reg in registers:
                if reg in pending and not self._write_reg(reg, 0xFF, "restore", allow_in_dry=True):
                    failed.add(reg)
                    if self._exchange is not None and self._exchange.last_unresolved > answered:
                        return self._restore_unresolved()
            readings = {}
            for reg in registers:
                reply = self._read_fan(reg, "恢复确认", restoring=True)
                if reply.status == "Unresolved":
                    return self._restore_unresolved()
                readings[reg] = reply.value if reply.status == "Read" else None
            pending = {reg for reg, value in readings.items() if value != 255}
            if not self.pawnio:
                # The legacy process also requires a successful write acknowledgement.
                pending |= failed
            # PawnIoSession clears OwesRelease on a fresh CPU/GPU automatic pair.
            # Do not send another FF after that proof. A faulted host stays read-only.
            values = " · ".join(f"{reg}={value if value is not None else '未读到'}"
                                for reg, value in readings.items())
            state = "自动调度未确认" if pending else "已确认自动调度"
            self.last_release_result = f"{_dt.datetime.now():%H:%M:%S} · 第 {attempt + 1} 轮 · {values} · {state}"
            if not pending:
                self._clear_ownership()
                self.probe_msg = self.startup_probe_msg
                if self.pawnio and self.last_release_issue:
                    self.control_notice = self.probe_msg = "交还期间通信异常，双路已读回自动档，本次仅监控"
                Log.write(f"[ec] 已交回 EC 自动控制（第{attempt + 1}次，读回 {readings}，force={force}）")
                return True
            Log.write(f"[ec] 恢复自动控制第{attempt + 1}次未确认，"
                      f"写入失败={sorted(failed)} 读回={readings} 未确认={sorted(pending)}")
            if not self._register_ready:
                break
            if self._exchange is not None and self._exchange.last_answered == answered:
                # 整轮没有有效回复，再提交只会给卡住的进程堆积命令。
                Log.write("[ec] 交还期间通信进程无应答，保留交还责任")
                break
            if attempt < 2:
                time.sleep(0.4)
        self.last_error = "双风扇自动调度读回未确认"
        Log.write("[ec] 警告：恢复自动控制未能确认，风扇可能仍处于手动转速")
        return False

    def _exchange_fan(self, reg, source, timeout, target=None, restoring=False, *, cancel_on_pause=False):
        channel = {self.REG_CPU: "cpu", self.REG_GPU: "gpu"}.get(reg)
        with self._io_lock:
            if not channel or self.simulated or not self.profile.fan_register_control or not self.probe_ok:
                return FanReply("Unavailable")
            if target is not None and self.dry_run and not (restoring and target == 255):
                self._blocked_writes += 1
                return FanReply("Cancelled")
            verb = "read" if target is None else "write"
            backend = "PawnIO" if self.pawnio else "模拟通信"
            action = f"{backend} {verb} {channel}" + ("" if target is None else f" {target}")
            with ec_activity.track(f"{action} · {source}", backend=backend, verb=verb) as op:
                reply = self._exchange.exchange(channel, target, timeout=timeout, cancel_on_pause=cancel_on_pause)
                self._write_attempted |= reply.may_have_written
                op.result = reply.diagnostic
            if reply.status not in ("Read", "Sent", "WaitCancelled", "Cancelled"):
                event = f"{_dt.datetime.now():%H:%M:%S} · {action} ({reg}) · {source} · {reply.diagnostic}"
                if restoring:
                    if self.pawnio:
                        # A faulted native session can still release, never re-arm.
                        self.stop_writes()
                    if reply.status != "Unresolved" or not self.last_release_issue:
                        self.last_release_issue = event
                else:
                    self.last_control_failure = event
            if reply.status == "WaitCancelled":
                raise _ApplyCancelled
            return reply

    def _read_fan(self, reg, source="采样读回", *, timeout=8, cancel_on_pause=False, restoring=False):
        if self._exchange is not None:
            reply = self._exchange_fan(reg, source, timeout, cancel_on_pause=cancel_on_pause, restoring=restoring)
            if reply.status != "Read":
                self._record_probe_failure("读取", reg, source, reply.diagnostic)
            return reply
        raw = self._read_reg_verified(reg, source=source, timeout=timeout)
        if ec_is_auto(raw):
            return FanReply("Read", 255)
        value = parse_ec_pct(raw)
        if value == 0:
            return FanReply("AmbiguousZero")
        if value is None:
            return FanReply("InvalidData" if raw else "IoError")
        return FanReply("Read", value)

    def _read_reg_verified(self, reg: str, source="采样读回", *, timeout=8) -> str:
        """读寄存器，返回清洗后的字符串（失败返回空串）。"""
        ok, out = self._run_probe(["read", reg], timeout=timeout, source=source)
        text = out.strip()
        if not ok or not text or self._probe_error(text):
            if self.exe:
                self._record_probe_failure("读取", reg, source, text or "ec-probe 无输出")
            return ""
        return text.splitlines()[0].strip()


# 6. 控制线程：只采集 + 计算 + 写 EC，不碰任何 Tk 对象
def ec_is_auto(raw: str) -> bool:
    return bool(re.fullmatch(r"(?:255(?:\s*\(0xFF\))?|(?:0x)?FF)", raw.strip(), re.I))


def parse_ec_pct(raw: str):
    """把 ec-probe 读寄存器的输出解析成 0~100 的转速百分比。

    ec-probe 的输出形如 "45 (0x2D)"（十进制 + 十六进制）。
    0xFF(=255) 表示"交回 EC 自动控制"，没有具体百分比，返回 None。
    """
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    formatted = re.fullmatch(r"(\d{1,3})\s*\(0x([0-9a-f]{1,2})\)", text, re.I)
    if formatted:
        val = int(formatted[2], 16)
        if val != int(formatted[1]):
            return None
    elif re.fullmatch(r"0x[0-9a-f]{1,2}", text, re.I):
        val = int(text, 16)
    elif re.fullmatch(r"\d{1,3}", text):
        val = int(text)
    else:
        return None
    return val if 0 <= val <= 100 else None


def ec_timing_text(cfg):
    control = cfg.get("control", default={})
    return (f"采样={control.get('poll_ms', 5000)} ms · "
            f"最小写入间隔={effective_write_gap(control.get('ec_write_min_gap_s'))} s · "
            f"死区={control.get('hysteresis_pct', 3)}%")


class ControlWorker:
    def __init__(self, cfg: ConfigStore, ec: ECController, history: "History", use_sim: bool, *, on_sample=None):
        self.cfg = cfg
        self.ec = ec
        self.history = history
        self.use_sim = use_sim
        self.on_sample = on_sample
        self.history_only = False
        self.sensors = None
        self._sampler = None
        self._misses = 0
        self._acpi_query_failed = False
        self._ec_watch_lock = threading.Lock()
        self._power_lock = threading.Lock()
        self._power_epoch = 0
        self._suspended_at: float | None = None
        self._release_pending = False
        self._release_thread = None
        self._last_acpi_record = None
        self._stop_requested = threading.Event()
        self._stop_requested.set()
        self.thread: threading.Thread | None = None
        self.latest = {"cpu": None, "gpu": None, "cpu_fan": None, "gpu_fan": None,
                       "time": None, "ok": False}
        self.lock = threading.Lock()
        self.status = "启动中…"

    @property
    def running(self) -> bool:
        return bool(not self._stop_requested.is_set() and self.thread and self.thread.is_alive())

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        self._stop_requested.clear()
        self.thread = threading.Thread(target=self._run_monitor, name="fan-control", daemon=True)
        self.thread.start()

    def _run_monitor(self) -> None:
        notifications = None
        try:
            if not self.use_sim and isinstance(self.ec, ECController) and self.ec.profile.has_fan_control:
                notifications = SleepNotifications(self.power_changed)
                if not notifications.handle:
                    Log.write("[ec] 无法订阅休眠通知，保留采样超时保护")
            self._run()
        except Exception:
            self._stop_requested.set()
            self.status = "采样线程发生错误，见运行日志"
            Log.exception("硬件监控线程")
            if not self.use_sim:
                self.ec.firmware_sample_failed()
        finally:
            if notifications is not None:
                notifications.close()
            self._sampler = None
            if self.sensors is not None:
                try:
                    self.sensors.close()
                except Exception:
                    Log.exception("关闭传感器")

    @property
    def _sleeping(self):
        return self._suspended_at is not None

    def power_changed(self, sleeping, *, expected_epoch=None):
        """Revoke consent immediately. Device I/O stays off the Windows callback."""
        with self._power_lock:
            if self.use_sim or self._stop_requested.is_set():
                return
            # A watchdog decision can be overtaken by a real power notification.
            if expected_epoch is not None and expected_epoch != self._power_epoch:
                return
            missed_resume = expected_epoch is not None and self._sleeping
            self._suspended_at = time.monotonic() if sleeping else None
            self._power_epoch += 1
            self._ec_watch_at = None
            if missed_resume:
                # Expire only the sleep marker. Never issue a second release
                # or clear a failed one based solely on a clock reading.
                return
            if self.ec.dry_run and not self.ec.restore_required:
                return
            self.ec.pause_for_sleep()
            if self._release_pending:
                return
            self._release_pending = True
            self.ec.control_notice = "电源状态变化，正在交还风扇控制权"
            self._release_thread = threading.Thread(
                target=self._release_after_sleep, name="fan-power-release", daemon=True)
            self._release_thread.start()

    def _release_after_sleep(self):
        ok = False
        try:
            ok = self.ec.release_for_sleep()
        except Exception:
            Log.exception("休眠交还风扇控制权")
        finally:
            with self._power_lock:
                self._release_pending = False
                message = ("已暂停跟随曲线，等待唤醒后的有效采样" if ok else
                           "休眠交还未确认，请在「只读监控」重试交还")
                self.ec.control_notice = message
            Log.write(f"[ec] {message}")

    def _allow_frame(self, epoch, elapsed, auto):
        if not self.use_sim and epoch == self._power_epoch:
            suspended_at = self._suspended_at
            if suspended_at is not None:
                # If only the resume event was lost, time from suspend itself.
                # Discard this frame and let the next one pass the wake checks.
                if time.monotonic() - suspended_at >= 45:
                    self.power_changed(False, expected_epoch=epoch)
            elif elapsed >= 45 and not self.ec.dry_run:
                self.power_changed(False, expected_epoch=epoch)
        return auto and epoch == self._power_epoch and not self._sleeping

    def _accept_wake_sample(self, epoch, frame):
        if not self.ec.power_hold:
            return
        with self._power_lock:
            if (self._sleeping or self._release_pending or epoch != self._power_epoch
                    or self.ec.restore_required or not self.latest.get("ok")
                    or (self.ec.native and not frame.FirmwareReady)):
                return
            # Keep dry_run on. Only the user's next explicit action can resume.
            if self.cfg.data["control"].get("dry_run"):
                self.ec.power_hold = False
                self.ec.control_notice = "已恢复只读监控，跟随曲线需重新开启"

    def stop(self, restore: bool = True) -> bool:
        """停止采集线程；restore=True 时把风扇交回 EC，返回是否确认成功。"""
        self._stop_requested.set()
        restore = restore and not self.use_sim
        if restore:
            self.ec.stop_writes()
        sampler = self._sampler
        if sampler is not None:
            sampler.tick.set()
        if self.thread:
            self.thread.join(timeout=3.0)
        try:
            if not restore:
                return True
            if not self.ec.restore_auto():
                return False
            self.ec.close_fan_session()
            return True
        except Exception:
            Log.exception("worker.restore")
            return False
        finally:
            if not self.thread or not self.thread.is_alive():
                close_sampler()

    def curves(self):
        return self.cfg.fan_curve_snapshot()

    def _read_ec_fan(self, reg: str):
        """只读监控和旧版自检共用。自动档没有可显示的占空比。"""
        value = self.ec._read_fan(reg).value
        return value if value != 255 else None

    def _run(self) -> None:
        self.status = "正在加载传感器…"
        self.sensors = build_sensors(self.use_sim, native=self.ec.native)
        self.status = self.sensors.name if self.sensors.available else "传感器不可用"
        self._guarded = self.ec.native is not None or self.ec.profile.fan_register_control
        minimum = self.ec.profile.minimum_poll_ms if self._guarded else 500
        host = self._sampler = sampler(None if self.use_sim else self.ec.profile)
        last_frame = time.monotonic()
        while self.running:
            host.tick.clear()
            epoch = self._power_epoch
            # Query before taking the temperature sample. A slow event log must
            # not turn a fresh reading into a stale automatic fan command.
            auto = self.prepare_fan_cycle()
            if not self.running:
                break
            frame = self.sensors.read_frame(self.curves())
            if not self.running:
                break
            now = time.monotonic()
            allow_auto = self._allow_frame(epoch, now - last_frame, auto)
            last_frame = now
            self._control(frame, allow_auto=allow_auto)
            if not self.running:
                break
            # Optional NVML telemetry is independent of temperature and fan protection.
            light_gpu = self.cfg.get("mem", "light_gpu", default=False)
            self._current["light_gpu"] = light_gpu
            host.metrics(frame, history_only=self.history_only, skip_gpu_metrics=light_gpu,
                         keep_pages=self.cfg.get("mem", "keep_sampler_pages", default=False))
            if not self.running:
                break
            interval = max(minimum, self._publish(frame))
            if not self.use_sim:
                self._accept_wake_sample(epoch, frame)
            if self.on_sample is not None and self.running:
                self.on_sample()
            host.request(f"schedule {interval}")
            if self.running and not host.tick.wait(interval / 1000 + 3):
                raise TimeoutError("Sampling timer did not respond")
            if self.running and host.process.poll() is not None:
                raise BrokenPipeError("Sampling process exited")

    def prepare_fan_cycle(self):
        if self.use_sim or self.ec.dry_run:
            return False
        auto = self.cfg.get("control", "auto_apply", default=True)
        if not auto and not self.ec.restore_required:
            return False
        if not auto:
            self.ec.watch_manual_control()
        return self.check_fan_safety() and auto

    def check_fan_safety(self):
        # The GUI submits manual work on a different thread. Don't let one
        # caller use the sixty-second cache while the other is still querying.
        with self._ec_watch_lock:
            if (self.use_sim or self._sleeping or not self.running or self.ec.dry_run
                    or not (self.ec.restore_required or self.ec.can_control)):
                return False
            try:
                self._ec_safety_watch()
            except Exception:
                Log.exception("worker/ec_watch")
                return False
            return self.running and not self.ec.dry_run and not getattr(self, "ec_fused", False)

    def _control(self, frame, *, allow_auto=True):
        cpu, gpu = frame.Cpu, frame.Gpu
        computed = getattr(frame, "Computed", None)
        targets = fan_targets(self.curves(), cpu, gpu, computed) if cpu is not None and gpu is not None else None
        ready = targets is not None
        control_ready = ready and (not self.ec.native or frame.FirmwareReady)
        cpu_target = gpu_target = None
        if ready:
            self._misses = 0
            cpu_target, gpu_target = targets
            if (allow_auto and control_ready and self.running and not self.use_sim
                    and self.cfg.get("control", "auto_apply", default=True)):
                self.ec.apply(cpu_target, gpu_target, source="auto")
        elif frame.GpuDisabled and cpu is not None:
            self._misses = 0
        else:
            self._misses += 1
            if self._misses in (10, 60):
                Log.write(f"[worker] 温度读取失败 {self._misses} 次 (cpu={cpu}, gpu={gpu})")
        if self._guarded and not control_ready and not self.use_sim:
            self.ec.firmware_sample_failed()
        elif (not self.use_sim and (getattr(self.ec, "pawnio", False) is True or getattr(self.ec.profile, "trial_registers", False))
              and self.ec.restore_required and not self.ec.dry_run and ac_line_status() != 1):
            # Also release when auto_apply is disabled and no target is submitted.
            self.ec.trial_power_lost()

        if not self.use_sim and getattr(self.ec, "pawnio", False) is True:
            self.ec.pawnio_watch()
        dry_run = self.ec.dry_run
        read_ec = (not self.use_sim and ready and dry_run and self.ec.profile.fan_register_control
                   and getattr(self.ec, "pawnio", False) is not True
                   and not getattr(self.ec.profile, "trial_registers", False)
                   and self.ec.can_control and self.cfg.get("control", "read_ec_in_readonly", default=False))
        ec_cpu = ec_gpu = None
        ec_auto = False
        if read_ec:
            ec_cpu = self.ec._read_fan(self.ec.REG_CPU).value
            ec_gpu = self._read_ec_fan(self.ec.REG_GPU)
            ec_auto = ec_cpu == 255
            if ec_auto:
                ec_cpu = None
        disp_cpu, disp_gpu = (ec_cpu, ec_gpu) if dry_run else self.ec.last_written
        self._current = {
            "cpu": cpu, "gpu": gpu, "gpu_disabled": frame.GpuDisabled,
            "firmware_ready": frame.FirmwareReady,
            "ok": ready, "time": _dt.datetime.now(),
            "cpu_fan": disp_cpu, "gpu_fan": disp_gpu,
            "curve_cpu": cpu_target, "curve_gpu": gpu_target, "computed": computed,
            "ec_cpu": ec_cpu, "ec_gpu": ec_gpu, "ec_auto": ec_auto, "ec_read": read_ec,
            "fan_rpm1": frame.CpuFan, "fan_rpm2": frame.GpuFan, "fan_rpm3": frame.SystemFan,
        }

    def _publish(self, frame):
        sample = self._current
        sample.update(cpu_mhz=frame.CpuMhz, cpu_max_mhz=frame.CpuMaxMhz, cpu_power=frame.CpuPower,
                      gpu_core_mhz=frame.GpuCoreMhz, gpu_mem_mhz=frame.GpuMemoryMhz,
                      gpu_power=frame.GpuPower, gpu_util=frame.GpuUsage, gpu_mem_util=frame.GpuMemoryUsage,
                      gpu_mem_used=frame.GpuMemoryUsed, gpu_mem_total=frame.GpuMemoryTotal)
        with self.lock:
            self.latest = sample
        try:
            if any(sample[key] is not None for key in ("cpu", "gpu", "fan_rpm1", "fan_rpm2", "fan_rpm3")):
                cpu_fan, gpu_fan = sample["cpu_fan"], sample["gpu_fan"]
                # RPM is measured. A fixed reference speed cannot establish fan duty.
                self.history.add(frame.Cpu, frame.Gpu, cpu_fan, gpu_fan, frame.CpuFan, frame.GpuFan,
                                 (frame.CpuMhz, frame.CpuPower, frame.GpuCoreMhz, frame.GpuMemoryMhz,
                                  frame.GpuPower, frame.Battery, frame.Ac, "本机" if self.ec.dry_run else "软件",
                                  frame.Ssd, frame.Board, frame.Bridge, frame.Zone,
                                  frame.RamUsed, frame.RamTotal, frame.RamPercent, frame.SystemFan))
        except Exception:
            Log.exception("worker/history")
        return int(self.cfg.get("control", "poll_ms", default=5000))


    def _ec_safety_watch(self) -> None:
        """按时间窗口检查 EC 超时，达到阈值后恢复本机调度并保存只读模式。"""
        if self.use_sim or not self.running or self.ec.dry_run:
            return
        if getattr(self, "ec_fused", False) or not self.cfg.get("control", "ec_fuse_enabled", default=True):
            self._ec_watch_at = None
            return
        try:
            minutes = int(self.cfg.get("control", "ec_fuse_window_min", default=10) or 10)
            threshold = int(self.cfg.get("control", "ec_fuse_count", default=4) or 4)
        except (TypeError, ValueError, OverflowError):
            minutes, threshold = 10, 4
        now = time.monotonic()
        last_check = getattr(self, "_ec_watch_at", None)
        policy = (minutes, threshold)
        if last_check is not None and now - last_check < 60 and self._ec_watch_policy == policy:
            return
        events = recent_acpi_events(timeouts_only=True, minutes=minutes,
                                    log_error=not self._acpi_query_failed)
        if not self.running or self.ec.dry_run:
            self._ec_watch_at = None
            return
        self._ec_watch_at, self._ec_watch_policy = now, policy
        if events is None:
            self._acpi_query_failed = True
            return
        if self._acpi_query_failed:
            self._acpi_query_failed = False
            Log.write(f"[ec] ACPI 事件查询已恢复，最近 {minutes} 分钟事件 13 共 {len(events)} 次")
        if not events or not self.running or self.ec.dry_run:
            return
        count = len(events)
        if count < threshold:
            detail = (count, threshold, minutes)
            if getattr(self, "_fuse_note_key", None) != detail:
                self._fuse_note_key = detail
                Log.write(f"[ec] {minutes} 分钟内 ACPI 事件 13 共 {count} 次"
                          f"（熔断阈值 {threshold} 次），暂不熔断")
            self._log_timeout_context(events)
            return
        self.ec.stop_writes()
        self.ec_fused = True
        self.ec_fuse_prevented = not self.ec.restore_required
        self.status = "EC 保护已触发 · 正在停止曲线控制"
        Log.write(f"[ec] {minutes} 分钟内收到 {count} 次 ACPI 事件 13，停止曲线写入")
        try:
            self.cfg.set(True, "control", "dry_run")
            self.cfg.flush()
        except Exception:
            Log.exception("worker/ec_fuse/save")
        try:
            ok = self.ec.restore_auto()
        except Exception:
            ok = False
            Log.exception("worker/ec_fuse/restore")
        if not ok:
            self.ec_fuse_prevented = False
        self.status = ("EC 保护已触发 · 已阻止曲线接管" if self.ec_fuse_prevented
                       else "EC 保护已触发 · 已确认自动调度" if ok
                       else "EC 保护已触发 · 自动调度未确认")
        self.ec_fuse_result = ok
        self.ec.control_notice = self.status
        self._log_timeout_context(events)

    def _log_timeout_context(self, events):
        """Persist one bounded snapshot per new latest event, never poll hardware here."""
        stamp, record, _ = max(events, key=lambda event: event[0])
        if self._last_acpi_record == (stamp, record):
            return
        self._last_acpi_record = (stamp, record)
        nearby = ec_activity.near(stamp, tolerance=5.0)
        when = _dt.datetime.fromtimestamp(stamp).isoformat(timespec="milliseconds")
        detail = " | ".join(nearby[-8:]) or "无匹配记录"
        Log.write(f"[ec] ACPI 13 #{record} {when} · ±5 秒内已记录的 QDeck 操作"
                  f"（{len(nearby)} 条，最多展示最后 8 条）：{detail}")


class History:
    """Keep a rolling time window, including when the polling interval changes."""

    def __init__(self, minutes: int = 60, interval_s: float = 2.0):
        self._seconds = minutes * 60
        self.maxlen = self._capacity(interval_s)
        self._ticks = deque(maxlen=self.maxlen)
        self.samples: deque = deque(maxlen=self.maxlen)
        self.extra: deque = deque(maxlen=self.maxlen)
        self.lock = threading.Lock()
        self.version = 0

    def _capacity(self, interval_s):
        from math import ceil
        return max(60, ceil(self._seconds / max(0.5, interval_s)))

    def set_interval(self, interval_s):
        # Only grow the capacity. Slower polling must not discard recent faster samples.
        capacity = self._capacity(interval_s)
        with self.lock:
            if capacity > self.maxlen:
                self._ticks = deque(self._ticks, maxlen=capacity)
                self.samples = deque(self.samples, maxlen=capacity)
                self.extra = deque(self.extra, maxlen=capacity)
                self.maxlen = capacity

    def _expire(self, now):
        cutoff = now - self._seconds
        if self._ticks and self._ticks[0] <= cutoff:
            self.version += 1
            while self._ticks and self._ticks[0] <= cutoff:
                self._ticks.popleft()
                self.samples.popleft()
                self.extra.popleft()

    def add(self, cpu, gpu, cpu_fan, gpu_fan,
            cpu_rpm=None, gpu_rpm=None, extras=None) -> None:
        with self.lock:
            now = time.monotonic()
            self._expire(now)
            self._ticks.append(now)
            self.samples.append((_dt.datetime.now(), cpu, gpu,
                                 cpu_fan, gpu_fan, cpu_rpm, gpu_rpm))
            self.extra.append(tuple(extras) if extras else ())
            self.version += 1

    def clear(self) -> None:
        with self.lock:
            self._ticks.clear()
            self.samples.clear()
            self.extra.clear()
            self.version += 1

    def recent(self, count):
        from itertools import islice
        with self.lock:
            self._expire(time.monotonic())
            rows = list(islice(reversed(self.samples), count))
        rows.reverse()
        return rows

    def snapshot(self, *, previous_version=None):
        with self.lock:
            self._expire(time.monotonic())
            samples = None if self.version == previous_version else list(self.samples)
            return samples, self.version

    def snapshot_all(self):
        with self.lock:
            self._expire(time.monotonic())
            return list(self.samples), list(self.extra), self.version

    def export_csv(self, path: str, *, spreadsheet: bool = False) -> int:
        return self.export_csv_counts(path, spreadsheet=spreadsheet)[0]

    def export_csv_counts(self, path: str, *, spreadsheet: bool = False) -> tuple[int, int]:
        rows, extras, _ = self.snapshot_all()
        extras = [()] * (len(rows) - len(extras)) + extras
        chipset_count = 0

        def number(value, decimals=None):
            return None if value is None else round(float(value), decimals)

        if spreadsheet:
            header = ["日期", "时间",
                      "CPU\n温度 °C", "CPU\nMHz", "CPU\n功耗 W", "CPU\n风扇 %", "CPU\nRPM",
                      "GPU\n温度 °C", "GPU\nMHz", "显存\nMHz", "GPU\n功耗 W", "GPU\n风扇 %", "GPU\nRPM",
                      "硬盘\n°C", "主板\n°C", "南桥 PCH\n°C", "机身\n°C",
                      "内存\n已用 GB", "内存\n总量 GB", "内存\n占用 %", "电量\n%", "供电", "调度"]
        else:
            header = ["时间",
                      "CPU温度", "CPU频率MHz", "CPU功耗W", "CPU风扇百分比", "CPU风扇RPM",
                      "GPU温度", "GPU核心MHz", "GPU显存MHz", "GPU功耗W", "GPU风扇百分比", "GPU风扇RPM",
                      "硬盘温度", "主板温度", "南桥温度", "机身温度",
                      "内存已用GB", "内存总量GB", "内存占用%", "电池电量%", "是否插电", "调度"]

        has_system_fan = any(len(extra) > 15 and extra[15] is not None for extra in extras)
        if has_system_fan:
            header.append("系统风扇\nRPM" if spreadsheet else "系统风扇RPM")
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for row, extra in zip(rows, extras):
                stamp, cpu, gpu, cpu_fan, gpu_fan, cpu_rpm, gpu_rpm = (row + (None, None))[:7]
                (cpu_mhz, cpu_w, gpu_mhz, vram_mhz, gpu_w, battery, ac, control,
                 disk, board, bridge, chassis, memory_used, memory_total, memory_pct, system_rpm) = (
                    tuple(extra) + (None,) * 16)[:16]
                if bridge is not None:
                    chipset_count += 1
                if spreadsheet:
                    time_columns = [stamp.strftime("%y.%m.%d"), stamp.strftime("%H:%M:%S")]
                    power = {0: "用电池", 1: "已插电"}.get(ac)
                else:
                    time_columns = [stamp.strftime("%Y-%m-%d %H:%M:%S")]
                    power = number(ac, 0)
                fields = [
                    *time_columns,
                    number(cpu), number(cpu_mhz, 0), number(cpu_w, 1), number(cpu_fan), number(cpu_rpm),
                    number(gpu), number(gpu_mhz, 0), number(vram_mhz, 0), number(gpu_w, 1),
                    number(gpu_fan), number(gpu_rpm),
                    number(disk, 0), number(board, 0), number(bridge, 1), number(chassis, 0),
                    number(memory_used, 1), number(memory_total, 1), number(memory_pct, 0),
                    number(battery, 0), power, control,
                ]
                if has_system_fan:
                    fields.append(number(system_rpm))
                writer.writerow(fields)
        return len(rows), chipset_count
