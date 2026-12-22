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

from qdeck_config import ConfigStore, curve_speed
from qdeck_data import Log, app_data_dir, resource_dir, script_dir
from qdeck_diagnostics import recent_acpi_events
from qdeck_ec_trace import ec_activity
from qdeck_hardware import (
    GmWmiSensors, build_sensors, device_profile,
)
from qdeck_sampling import close_sampler, sampler
from qdeck_probe_files import PROBE_ASSEMBLIES
from qdeck_windows import OEM_CONTROL_CENTER_PROCESSES, _proc_paths, is_admin


class FanApplyResult(Enum):
    APPLIED = auto()
    UNCHANGED = auto()
    THROTTLED = auto()
    READ_ONLY = auto()
    FAILED = auto()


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

    def __init__(self, cfg: ConfigStore, simulated: bool = False):
        self.cfg = cfg
        self.simulated = simulated
        self.profile = device_profile()
        self.exe = None
        self.cwd = None
        self._io_lock = threading.RLock()
        self._control_lock = threading.Lock()
        self._stop_writes = threading.Event()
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
        self.last_error = ""
        self.last_probe_failure = None
        self._probe_log_last = {}
        self._warned_missing = False
        self.needs_admin = False
        self.probe_value = ""
        #: 本次运行是否真的往 EC 写过东西（决定退出时要不要恢复）
        self.wrote_anything = False
        self._write_attempted = False
        #: dry-run 下被拦下的写入次数（界面会显示，便于确认真的没写）
        self._blocked_writes = 0
        #: 启动自检：确认能真的读到 EC，否则提前把问题写进日志
        if simulated:
            self.probe_ok, self.probe_msg = False, "模拟模式：硬件通道已隔离"
        elif self.profile.uses_native_wmi:
            self.native = GmWmiSensors(self.profile, io_lock=self._io_lock)
            self.probe_ok, self.probe_msg = self.native.verify_native()
            if self.profile.fan_register_control:
                identity = self.native.native_sku, self.native.native_protocol
                if self.probe_ok and self.profile.register_firmware_identity in (None, identity):
                    self._resolve_probe()
                    self.probe_ok, self.probe_msg = self._selftest_read()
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
            self.probe_ok, self.probe_msg = self._selftest_read()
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
    def _selftest_read(self) -> tuple:
        """启动时检查 ec-probe 能否读取风扇寄存器。"""
        if not self.exe:
            return False, "未找到可用的 ec-probe.exe"
        missing = self._sibling_report(self.exe)
        if missing:
            return False, f"ec-probe 缺少运行依赖：{', '.join(missing)}"
        if not is_admin():
            self.needs_admin = True
            return False, "跟随曲线需要管理员权限"
        for reg in (self.REG_CPU, self.REG_GPU):
            reading = self._read_reg_verified(reg, source="启动自检")
            if not ec_is_auto(reading) and parse_ec_pct(reading) is None:
                return False, f"风扇寄存器 {reg} 读回未通过，仅监控"
            if reg == self.REG_CPU:
                self.probe_value = reading[:40]
        return True, "ec-probe 双风扇读回正常"

    # ------------------------------------------------------------------
    @property
    def dry_run(self) -> bool:
        d = self.cfg.data
        control = d["control"]
        return (self.simulated or not self.profile.has_fan_control or bool(control.get("dry_run"))
                or self._stop_writes.is_set()
                or (self.profile.requires_session_arm and not self.session_armed)
                or not bool(control.get("write_enabled", True)))

    @property
    def ready(self) -> bool:
        return not self.dry_run and self.can_control

    @property
    def can_control(self) -> bool:
        channel_ok = (self.native_fan_supported and is_admin() if self.profile.uses_native_fan_control
                      else self.profile.fan_register_control and bool(self.exe))
        return (channel_ok and self.probe_ok and not self.needs_admin
                and not self._stop_writes.is_set())

    def set_session_follow(self, enabled):
        if enabled and self.profile.fan_register_control and _proc_paths(self.OEM_PROCESSES):
            self.probe_msg = "请先退出官方控制台再启用跟随曲线"
            return False
        self.session_armed = bool(enabled and self.can_control)
        if self.session_armed and self.profile.fan_register_control:
            self.probe_msg = "ec-probe 双风扇读回正常"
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
            with self._io_lock, ec_activity.track(operation_name) as operation:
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
                if verb == "write":
                    self._write_attempted = True
            out = (proc.stdout or "") + (proc.stderr or "")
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
        """写一个寄存器。dry-run / 白名单拦截都在 _run_probe 里兜底。"""
        if not self.exe:
            if not self._warned_missing:
                self._warned_missing = True
                self.last_error = "未找到可用的 ec-probe.exe（缺依赖或路径不对）"
                Log.write(f"[ec] {self.last_error}")
            return False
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
            return self._apply_locked(cpu_pct, gpu_pct, force, source)

    def _apply_locked(self, cpu_pct: float, gpu_pct: float, force: bool,
                      source: str) -> FanApplyResult:
        minimum = 30 if self.profile.uses_native_fan_control else 0
        cpu_pct = max(minimum, min(100, int(round(cpu_pct))))
        gpu_pct = max(minimum, min(100, int(round(gpu_pct))))
        if self.dry_run:
            return FanApplyResult.READ_ONLY
        if not self.can_control:
            self.last_error = self.probe_msg
            return FanApplyResult.FAILED
        def _need_step(desired, last, dead, prev_dir):
            if last is None:
                return True
            d = desired - last
            if d == 0:
                return False
            same = (prev_dir == 0) or ((d > 0) == (prev_dir > 0))
            thr = max(1, dead if same else dead * 3)
            return abs(d) >= thr

        # 按各通道最后成功的值判定。相同目标无需额外访问固件。
        dead = int(self.cfg.get("control", "hysteresis_pct", default=3) or 3)
        _lc, _lg = self.last_written
        if (cpu_pct, gpu_pct) == (_lc, _lg):
            return FanApplyResult.UNCHANGED
        need_cpu = force or _need_step(cpu_pct, _lc, dead, getattr(self, "_dir_cpu", 0))
        need_gpu = force or _need_step(gpu_pct, _lg, dead, getattr(self, "_dir_gpu", 0))
        if not need_cpu and not need_gpu:
            return FanApplyResult.UNCHANGED
        gap = max(4.0, float(self.cfg.get("control", "ec_write_min_gap_s", default=2.5) or 0))
        last_write = getattr(self, "_last_write_at", None)
        if last_write is not None and time.monotonic() - last_write < gap:
            return FanApplyResult.THROTTLED

        if self.profile.uses_native_fan_control:
            applied = self._apply_native(cpu_pct if need_cpu else _lc, gpu_pct if need_gpu else _lg, source)
            return FanApplyResult.APPLIED if applied else FanApplyResult.FAILED

        if _proc_paths(self.OEM_PROCESSES):
            message = "请先退出官方控制台再启用跟随曲线"
            if self.restore_required:
                self._fan_control_failure(source, message)
            else:
                self.probe_msg = message
                self.cfg.set(True, "control", "dry_run")
            return FanApplyResult.FAILED
        targets = ((need_cpu, self.REG_CPU, cpu_pct), (need_gpu, self.REG_GPU, gpu_pct))
        for needed, reg, speed in targets:
            if not needed:
                continue
            failures = self.fail_count
            if not self._write_reg(reg, speed, source):
                self._fan_control_failure(source, self.last_error or "风扇命令写入失败",
                                          recorded=self.fail_count != failures)
                return FanApplyResult.FAILED
            if needed and reg == self.REG_CPU and need_gpu:
                time.sleep(0.15)
        for needed, reg, speed in targets:
            if needed and not self._confirm_fan(reg, speed, source):
                return FanApplyResult.FAILED
        self._last_write_at = time.monotonic()
        if need_cpu and _lc is not None and cpu_pct != _lc:
            self._dir_cpu = 1 if cpu_pct > _lc else -1
        if need_gpu and _lg is not None and gpu_pct != _lg:
            self._dir_gpu = 1 if gpu_pct > _lg else -1
        self.last_written = (cpu_pct if need_cpu else _lc, gpu_pct if need_gpu else _lg)
        return FanApplyResult.APPLIED

    def _apply_native(self, cpu_pct, gpu_pct, source):
        if _proc_paths(self.OEM_PROCESSES):
            return self._fan_control_failure(source, "官方控制台正在运行")
        owner = self.native.fan_owner()
        if not self.restore_required:
            if owner != 0:
                return self._fan_control_failure(source, "固件控制权无法确认，或已有其他软件接管")
            self._write_attempted = True
            if not self.native.set_fan_owner(1):
                return self._fan_control_failure(source, "固件未确认接管")
        elif owner != 1:
            return self._fan_control_failure(source, "固件控制权发生变化")
        if self._stop_writes.is_set():
            return self._fan_control_failure(source, "写入已停止")
        system_pct = max(cpu_pct, gpu_pct) if self.profile.fan_count == 3 else 255
        if not self.native.write_native_fans(cpu_pct, gpu_pct, system_pct):
            return self._fan_control_failure(source, "风扇命令未获得响应")
        for key, previous, current in zip(("_dir_cpu", "_dir_gpu"), self.last_written, (cpu_pct, gpu_pct)):
            if previous is not None and previous != current:
                setattr(self, key, 1 if current > previous else -1)
        self.last_written = cpu_pct, gpu_pct
        self._last_write_at = time.monotonic()
        self.wrote_anything = True
        self.write_count += 1
        return True

    def _confirm_fan(self, reg, target, source):
        """Only a valid, different duty can be a delayed update. Never resend it."""
        started = time.monotonic()
        readings = []
        for attempt in range(2):
            if attempt and (self._stop_writes.wait(0.12) or self.dry_run):
                break
            before = self.read_fail_count
            raw = self._read_reg_verified(reg, source="写入复核" if attempt else "写入确认",
                                          timeout=1 if attempt else 8)
            actual = parse_ec_pct(raw)
            if actual == target and not attempt:
                return True
            automatic = ec_is_auto(raw)
            read_failed = self.read_fail_count != before
            if read_failed:
                value = "读取失败"
            elif automatic:
                value = "自动档 (0xFF)"
            elif actual is None:
                value = "格式或范围异常 " + repr(raw[:32])
            else:
                value = f"{actual}%"
            readings.append(f"{value} ({(time.monotonic() - started)*1000:.0f} ms)")
            if actual == target or actual is None:
                break
        detail = f"风扇 {reg} 目标 {target}% · 读回 " + " → ".join(readings)
        self.last_fan_check = ("延迟复核通过 · " if actual == target else "") + detail
        if actual == target:
            Log.write(f"[ec] 延迟复核通过 [{source}] {detail}")
            return True
        if read_failed:
            Log.write(f"[ec] 确认中断 [{source}] {detail}")
        return self._fan_control_failure(source, detail, "读回确认", recorded=read_failed)

    def _fan_control_failure(self, source, message, operation="写入", *, recorded=False):
        channel = "WMI 风扇控制" if self.profile.uses_native_fan_control else "ec-probe 风扇控制"
        if not recorded:
            self._record_probe_failure(operation, channel, source, message)
        self.stop_writes()
        if self.profile.fan_register_control:
            self.cfg.set(True, "control", "dry_run")
        required = self.restore_required
        restored = self._restore_auto_locked(False)
        state = "已恢复自动调度" if restored else "自动调度未确认"
        self.probe_msg = f"{state if required else '已停止接管'} · {message}"
        return False

    def firmware_sample_failed(self):
        with self._control_lock:
            if self.restore_required and not self._stop_writes.is_set():
                self._fan_control_failure("采样保护", "CPU 或 GPU 温度读取失败", operation="读取")

    def stop_writes(self) -> None:
        self._stop_writes.set()

    def restore_auto(self, force: bool = False) -> bool:
        """恢复并读回两路风扇的自动调度。只有确认接管或显式恢复时写入。"""
        with self._control_lock:
            return self._restore_auto_locked(force)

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
                    self.last_written = (None, None)
                    self.wrote_anything = self._write_attempted = False
                    self._last_write_at = None
                    Log.write("[ec] 原生 WMI 风扇控制已交回固件")
                    return True
            self.last_error = "原生 WMI 自动调度未确认"
            Log.write(f"[ec] {self.last_error}")
            return False
        if not force and not self.restore_required:
            Log.write("[ec] 本次未写过 EC，退出时无需恢复（不碰硬件）")
            return True
        if not self.exe:
            return False
        for attempt in range(3):
            ok_c = self._write_reg(self.REG_CPU, 0xFF, "restore", allow_in_dry=True)
            ok_g = self._write_reg(self.REG_GPU, 0xFF, "restore", allow_in_dry=True)
            back_cpu = self._read_reg_verified(self.REG_CPU, source="恢复确认")
            back_gpu = self._read_reg_verified(self.REG_GPU, source="恢复确认")
            if ok_c and ok_g and ec_is_auto(back_cpu) and ec_is_auto(back_gpu):
                self.last_written = (None, None)
                self.wrote_anything = False
                self._write_attempted = False
                Log.write(f"[ec] 已交回 EC 自动控制（CPU={back_cpu}, GPU={back_gpu}, 第{attempt + 1}次"
                          f"{', force' if force else ''}）")
                return True
            Log.write(f"[ec] 恢复自动控制第{attempt + 1}次未确认："
                      f"write cpu={ok_c} gpu={ok_g} readback cpu={back_cpu!r} gpu={back_gpu!r}")
            if attempt < 2:
                time.sleep(0.4)
        self.last_error = "双风扇自动调度读回未确认"
        Log.write("[ec] 警告：恢复自动控制未能确认，风扇可能仍处于手动转速")
        return False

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
            f"最小写入间隔={control.get('ec_write_min_gap_s', 2.5)} s · "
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
        try:
            self._run()
        except Exception:
            self._stop_requested.set()
            self.status = "采样线程发生错误，见运行日志"
            Log.exception("硬件监控线程")
            if not self.use_sim:
                self.ec.firmware_sample_failed()
        finally:
            self._sampler = None
            if self.sensors is not None:
                try:
                    self.sensors.close()
                except Exception:
                    Log.exception("关闭传感器")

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
            return not restore or bool(self.ec.restore_auto())
        except Exception:
            Log.exception("worker.restore")
            return False
        finally:
            if not self.thread or not self.thread.is_alive():
                close_sampler()

    def curves(self):
        mode = self.cfg.get("current_mode", default="办公模式")
        return self.cfg.mode_curve(mode, "cpu"), self.cfg.mode_curve(mode, "gpu")

    def _read_ec_fan(self, reg: str):
        """读取寄存器中的风扇控制百分比。"""
        try:
            raw = self.ec._read_reg_verified(reg)
            return parse_ec_pct(raw)
        except Exception:
            return None

    def _run(self) -> None:
        self.status = "正在加载传感器…"
        self.sensors = build_sensors(self.use_sim, native=self.ec.native)
        self.status = self.sensors.name if self.sensors.available else "传感器不可用"
        self._guarded = self.ec.native is not None or self.ec.profile.fan_register_control
        minimum = self.ec.profile.default_poll_ms if self._guarded else 500
        host = self._sampler = sampler(None if self.use_sim else self.ec.profile)
        while self.running:
            host.tick.clear()
            frame = self.sensors.read_frame()
            if not self.running:
                break
            self._control(frame)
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
            if self.on_sample is not None and self.running:
                self.on_sample()
            host.request(f"schedule {interval}")
            if self.running and not host.tick.wait(interval / 1000 + 3):
                raise TimeoutError("Sampling timer did not respond")
            if self.running and host.process.poll() is not None:
                raise BrokenPipeError("Sampling process exited")

    def _control(self, frame):
        cpu, gpu = frame.Cpu, frame.Gpu
        ready = cpu is not None and gpu is not None
        control_ready = ready and (not self.ec.native or frame.FirmwareReady)
        cpu_target = gpu_target = None
        if ready:
            self._misses = 0
            cpu_curve, gpu_curve = self.curves()
            cpu_target = curve_speed(cpu_curve, cpu)
            gpu_target = curve_speed(gpu_curve, gpu)
            if (control_ready and self.running and not self.use_sim
                    and self.cfg.get("control", "auto_apply", default=True)):
                self.ec.apply(cpu_target or 0, gpu_target or 0, source="auto")
        elif frame.GpuDisabled and cpu is not None:
            self._misses = 0
        else:
            self._misses += 1
            if self._misses in (10, 60):
                Log.write(f"[worker] 温度读取失败 {self._misses} 次 (cpu={cpu}, gpu={gpu})")
        if self._guarded and not control_ready and not self.use_sim:
            self.ec.firmware_sample_failed()

        dry_run = self.ec.dry_run
        read_ec = (not self.use_sim and ready and dry_run and self.ec.profile.fan_register_control
                   and self.ec.can_control and self.cfg.get("control", "read_ec_in_readonly", default=False))
        ec_cpu = ec_gpu = None
        ec_auto = False
        if read_ec:
            raw_cpu = self.ec._read_reg_verified(self.ec.REG_CPU)
            ec_cpu, ec_auto = parse_ec_pct(raw_cpu), ec_is_auto(raw_cpu)
            ec_gpu = self._read_ec_fan(self.ec.REG_GPU)
        disp_cpu, disp_gpu = (ec_cpu, ec_gpu) if dry_run else self.ec.last_written
        self._current = {
            "cpu": cpu, "gpu": gpu, "gpu_disabled": frame.GpuDisabled,
            "ok": ready, "time": _dt.datetime.now(),
            "cpu_fan": disp_cpu, "gpu_fan": disp_gpu,
            "curve_cpu": cpu_target, "curve_gpu": gpu_target,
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
        try:
            self._ec_safety_watch()
        except Exception:
            Log.exception("worker/ec_watch")
        return int(self.cfg.get("control", "poll_ms", default=5000))


    def _ec_safety_watch(self) -> None:
        """按时间窗口检查 EC 超时，达到阈值后恢复本机调度并保存只读模式。"""
        if self.use_sim or not self.running or self.ec.dry_run or not self.ec.restore_required:
            return                      # 没在写，就没必要查
        if getattr(self, "ec_fused", False) or not self.cfg.get("control", "ec_fuse_enabled", default=True):
            return
        now = time.monotonic()
        last_check = getattr(self, "_ec_watch_at", None)
        if last_check is not None and now - last_check < 60:
            return                      # 一分钟查一次就够
        self._ec_watch_at = now
        try:
            minutes = int(self.cfg.get("control", "ec_fuse_window_min", default=10) or 10)
            threshold = int(self.cfg.get("control", "ec_fuse_count", default=4) or 4)
        except (TypeError, ValueError, OverflowError):
            minutes, threshold = 10, 4
        events = recent_acpi_events(timeouts_only=True, minutes=minutes, log_error=False)
        if not events or not self.running or self.ec.dry_run:
            return
        count = len(events)
        if count < threshold:
            detail = (count, threshold, minutes)
            if getattr(self, "_fuse_note_key", None) != detail:
                self._fuse_note_key = detail
                Log.write(f"[ec] {minutes} 分钟内 ACPI 事件 13 共 {count} 次"
                          f"（熔断阈值 {threshold} 次），暂不熔断")
            return
        self.ec.stop_writes()
        self.ec_fused = True
        self.status = "EC 保护已触发 · 正在交还控制权"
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
        self.status = ("EC 保护已触发 · 已确认自动调度" if ok
                       else "EC 保护已触发 · 自动调度未确认")
        self.ec_fuse_result = ok


class History:
    """保存固定长度的采样历史和对应的 CSV 附加字段。"""

    def __init__(self, minutes: int = 40, interval_s: float = 2.0):
        self.maxlen = max(60, int(minutes * 60 / max(0.5, interval_s)))
        self.samples: deque = deque(maxlen=self.maxlen)
        self.extra: deque = deque(maxlen=self.maxlen)
        self.lock = threading.Lock()
        self.version = 0

    def add(self, cpu, gpu, cpu_fan, gpu_fan,
            cpu_rpm=None, gpu_rpm=None, extras=None) -> None:
        with self.lock:
            self.samples.append((_dt.datetime.now(), cpu, gpu,
                                 cpu_fan, gpu_fan, cpu_rpm, gpu_rpm))
            self.extra.append(tuple(extras) if extras else ())
            self.version += 1

    def clear(self) -> None:
        with self.lock:
            self.samples.clear()
            self.extra.clear()
            self.version += 1

    def recent(self, count):
        from itertools import islice
        with self.lock:
            rows = list(islice(reversed(self.samples), count))
        rows.reverse()
        return rows

    def snapshot(self, *, previous_version=None):
        with self.lock:
            samples = None if self.version == previous_version else list(self.samples)
            return samples, self.version

    def snapshot_all(self):
        with self.lock:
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
