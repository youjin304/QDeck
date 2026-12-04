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

from qdeck_config import ConfigStore, curve_speed
from qdeck_data import Log, data_dir, find_asset, script_dir
from qdeck_diagnostics import recent_acpi_events
from qdeck_ec_trace import ec_activity
from qdeck_hardware import (
    GmWmiSensors, SensorsProxy, acpi_thermal_zone_c, battery_csv_pair, build_sensors,
    cpu_mhz, cpu_power_w, device_profile, fan_pct, gpu_nvml, mem_status, ssd_temp_c,
)
from qdeck_probe_files import PROBE_ASSEMBLIES
from qdeck_windows import OEM_CONTROL_CENTER_PROCESSES, _proc_paths, is_admin


class ECController:
    #: 寄存器（沿用原版协议：0x2C = CPU 风扇，0x2D = GPU 风扇）
    REG_CPU = "0x2C"
    REG_GPU = "0x2D"
    REG_RESTORE = "0xFF"
    OEM_PROCESSES = OEM_CONTROL_CENTER_PROCESSES

    #: ★ 允许写入的寄存器白名单（大写）★
    #: EC 比 BIOS 更底层，写错别的地址可能造成不可预期的后果。
    #: 只放风扇控制相关的三个，任何其它地址一律在 _run_probe 里被拦掉。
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
            if self.profile.register_firmware_identity:
                identity = self.native.native_sku, self.native.native_protocol
                if self.probe_ok and identity == self.profile.register_firmware_identity:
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
        return [n for n in ECController.REQUIRED_SIBLINGS if n.lower() not in have]

    def _candidates(self) -> list:
        """按优先级列出候选 ec-probe.exe。

        先用用户指定路径，再查找已安装的 NBFC 和随包提供的副本。
        选择工具前会检查同目录的运行依赖。
        """
        out = []
        env = os.environ.get("FANCONTROL_EC_PROBE", "").strip()
        if env:
            out.append(env)
        cfg_exe = self.cfg.get("control", "ec_probe", default="") or ""
        if cfg_exe:
            out.append(cfg_exe)
        out += [
            r"C:\Program Files (x86)\NoteBook FanControl\ec-probe.exe",
            r"C:\Program Files\NoteBook FanControl\ec-probe.exe",
        ]
        # 其它位置的兜底（含打包进 _MEIPASS 的那份）
        # 注意别再写死开发机路径（形如 <盘>:\<你的目录>）：换台电脑、换个盘符就变成
        # 一条永远不存在的候选，只会拖慢启动。find_asset 已经把
        # data / 程序目录 / 数据目录都覆盖了。
        for p in (find_asset("ec-probe.exe"),
                  os.path.join(script_dir(), "ec-probe.exe"),
                  os.path.join(script_dir(), "data", "ec-probe.exe"),
                  os.path.join(data_dir(), "ec-probe.exe")):
            if p:
                out.append(p)
        return out

    def _resolve_probe(self) -> None:
        """挑一个依赖齐全的 ec-probe；并单独记一个“能跑但缺依赖”的兜底。"""
        fallback = None
        seen = set()
        for cand in self._candidates():
            if not cand:
                continue
            key = os.path.normcase(os.path.abspath(cand))
            if key in seen or not os.path.isfile(cand):
                continue
            seen.add(key)
            missing = self._sibling_report(cand)
            if not missing:
                self.exe, self.cwd = cand, os.path.dirname(os.path.abspath(cand))
                Log.write(f"[ec] using ec-probe: {self.exe}")
                return
            Log.write(f"[ec] 跳过 {cand}：同目录缺少 {', '.join(missing)}")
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
        if self.profile.register_firmware_identity:
            if not is_admin():
                self.needs_admin = True
                return False, "跟随曲线需要管理员权限"
            for reg in (self.REG_CPU, self.REG_GPU):
                reading = self._read_reg_verified(reg, source="启动自检")
                if not ec_is_auto(reading) and parse_ec_pct(reading) is None:
                    return False, f"风扇寄存器 {reg} 读回未通过，仅监控"
            return True, "ec-probe 双风扇读回正常"
        ok, out = self._run_probe(["read", self.REG_CPU], timeout=8, source="启动自检")
        text = out.strip()
        low = text.lower()
        if "740" in text or "需要提升" in text or "requires elevation" in low:
            self.needs_admin = True
            return True, "需要管理员权限（未提权，暂时只读）"
        if not ok or not text or self._probe_error(text):
            failure = text or "ec-probe 无输出"
            self._record_probe_failure("读取", self.REG_CPU, "启动自检", failure)
            return False, self.last_error
        self.probe_value = text.splitlines()[0][:40]
        return True, f"读取正常（0x2C={self.probe_value}）"

    # ------------------------------------------------------------------
    @property
    def dry_run(self) -> bool:
        d = self.cfg.data
        control = d["control"]
        return (self.simulated or not self.profile.has_fan_control or bool(control.get("dry_run"))
                or (self.profile.requires_session_arm and (not self.session_armed or self._stop_writes.is_set()))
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
        if enabled and self.profile.register_firmware_identity and _proc_paths(self.OEM_PROCESSES):
            self.probe_msg = "请先退出官方控制台再启用跟随曲线"
            return False
        self.session_armed = bool(enabled and self.can_control)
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
            if self.profile.register_firmware_identity and (
                    not self.probe_ok or reg not in (self.REG_CPU.upper(), self.REG_GPU.upper())):
                return False, "风扇寄存器未通过自检或超出档案范围"
            if reg not in self.ALLOWED_WRITE_REGS:
                self.last_error = f"拒绝写入未授权寄存器 {reg}"
                Log.write(f"[ec] ★ 拦截 ★ {self.last_error}（只允许 "
                          f"{'/'.join(sorted(self.ALLOWED_WRITE_REGS))}）")
                return False, self.last_error
            restoring = (allow_in_dry and len(args) == 3
                         and reg in (self.REG_CPU.upper(), self.REG_GPU.upper())
                         and args[2].lower() == "0xff")
            if (self.dry_run or self._stop_writes.is_set()) and not restoring:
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
            if text:
                self._record_probe_failure("写入", reg, f"{source} {value:#x}".strip(), text)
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
        with self._control_lock:
            if self._stop_writes.is_set():
                return False
            return self._apply_locked(cpu_pct, gpu_pct, force, source)

    def _apply_locked(self, cpu_pct: float, gpu_pct: float, force: bool,
                      source: str) -> bool:
        minimum = 30 if self.profile.uses_native_fan_control else 0
        cpu_pct = max(minimum, min(100, int(round(cpu_pct))))
        gpu_pct = max(minimum, min(100, int(round(gpu_pct))))
        if self.dry_run:
            return True
        if not self.can_control:
            self.last_error = self.probe_msg
            return False
        def _need_step(desired, last, dead, prev_dir):
            if last is None:
                return True
            d = desired - last
            if d == 0:
                return False
            same = (prev_dir == 0) or ((d > 0) == (prev_dir > 0))
            thr = max(1, dead if same else dead * 3)
            return abs(d) >= thr

        now = time.monotonic()
        if not force or self.profile.requires_session_arm:
            _gap = float(self.cfg.get("control", "ec_write_min_gap_s",
                                      default=2.5) or 0)
            if self.profile.requires_session_arm:
                _gap = max(_gap, 4.0)

            # 连续两次写入失败后，自动写入退避 30 秒。
            _fails = getattr(self, "_consec_fail", 0)
            _last_fail = getattr(self, "_last_fail_at", 0.0)
            if _fails >= 2 and now - _last_fail < 30.0:
                return True

            last_write = getattr(self, "_last_write_at", None)
            if last_write is not None and now - last_write < _gap:
                return True
        # 按各通道最后成功的值判定。相同目标无需额外访问固件。
        dead = int(self.cfg.get("control", "hysteresis_pct", default=3) or 3)
        _lc, _lg = self.last_written
        need_cpu = force or _need_step(cpu_pct, _lc, dead, getattr(self, "_dir_cpu", 0))
        need_gpu = force or _need_step(gpu_pct, _lg, dead, getattr(self, "_dir_gpu", 0))
        if not need_cpu and not need_gpu:
            return True

        if self.profile.uses_native_fan_control:
            return self._apply_native(cpu_pct if need_cpu else _lc, gpu_pct if need_gpu else _lg, source)

        verify_registers = self.profile.register_firmware_identity is not None
        if verify_registers and _proc_paths(self.OEM_PROCESSES):
            return self._fan_control_failure(source, "检测到官方控制台正在运行")
        ok_cpu = True
        ok_gpu = True
        if need_cpu:
            ok_cpu = self._write_reg(self.REG_CPU, cpu_pct, source)
            if ok_cpu and need_gpu:
                try:
                    time.sleep(0.15)
                except Exception:
                    pass
        if need_gpu and (ok_cpu or not verify_registers):
            ok_gpu = self._write_reg(self.REG_GPU, gpu_pct, source)
        if verify_registers:
            if not (ok_cpu and ok_gpu):
                return self._fan_control_failure(source, self.last_error or "风扇命令写入失败")
            for needed, reg, speed in ((need_cpu, self.REG_CPU, cpu_pct), (need_gpu, self.REG_GPU, gpu_pct)):
                if needed and parse_ec_pct(self._read_reg_verified(reg, source="写入确认")) != speed:
                    return self._fan_control_failure(source, f"风扇寄存器 {reg} 写入值未确认")
        self._last_write_at = time.monotonic()
        # 连续失败计数（用于上面的退避）；成功率由 _write_reg 自己记
        if ok_cpu and ok_gpu:
            self._consec_fail = 0
        else:
            self._consec_fail = getattr(self, "_consec_fail", 0) + 1
            self._last_fail_at = time.monotonic()
        # 各通道独立保留最后一次成功写入的值和方向。
        if ok_cpu and need_cpu and _lc is not None and cpu_pct != _lc:
            self._dir_cpu = 1 if cpu_pct > _lc else -1
        if ok_gpu and need_gpu and _lg is not None and gpu_pct != _lg:
            self._dir_gpu = 1 if gpu_pct > _lg else -1
        if ok_cpu and need_cpu:
            _lc = cpu_pct
        if ok_gpu and need_gpu:
            _lg = gpu_pct
        self.last_written = (_lc, _lg)
        if ok_cpu and ok_gpu:
            return True
        if not ok_cpu and not ok_gpu:
            self.last_error = self.last_error or "两个寄存器写入都失败"
        return False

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

    def _fan_control_failure(self, source, message, operation="写入"):
        channel = "WMI 风扇控制" if self.profile.uses_native_fan_control else "ec-probe 风扇控制"
        self._record_probe_failure(operation, channel, source, message)
        self.stop_writes()
        restored = self._restore_auto_locked(False)
        self.probe_msg = f"{message} · {'已停止接管' if restored else '自动调度未确认'}"
        return False

    def firmware_sample_failed(self):
        with self._control_lock:
            if self.restore_required and not self._stop_writes.is_set():
                self._fan_control_failure("采样保护", "固件温度回帧失效", operation="读取")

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

    def _read_reg_verified(self, reg: str, source="采样读回") -> str:
        """读寄存器，返回清洗后的字符串（失败返回空串）。"""
        ok, out = self._run_probe(["read", reg], timeout=8, source=source)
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
    m = re.search(r"\(0x([0-9A-Fa-f]{1,2})\)", text)
    if m:
        val = int(m.group(1), 16)
    else:
        m2 = re.search(r"\b(\d{1,3})\b", text)
        if not m2:
            return None
        val = int(m2.group(1))
    if val >= 255:          # 0xFF = 自动控制，没有明确转速
        return None
    return val if 0 <= val <= 100 else None


def ec_timing_text(cfg):
    control = cfg.get("control", default={})
    return (f"采样={control.get('poll_ms', 5000)} ms · "
            f"最小写入间隔={control.get('ec_write_min_gap_s', 2.5)} s · "
            f"死区={control.get('hysteresis_pct', 3)}%")


class ControlWorker:
    def __init__(self, cfg: ConfigStore, ec: ECController, history: "History", use_sim: bool):
        self.cfg = cfg
        self.ec = ec
        self.history = history
        self.use_sim = use_sim
        self.sensors = None
        self.running = False
        self.thread: threading.Thread | None = None
        self.latest = {"cpu": None, "gpu": None, "cpu_fan": None, "gpu_fan": None,
                       "time": None, "ok": False}
        self.lock = threading.Lock()
        self.status = "启动中…"

    def start(self) -> None:
        self.running = True
        self.thread = threading.Thread(target=self._run, name="fan-control", daemon=True)
        self.thread.start()

    def stop(self, restore: bool = True) -> bool:
        """停止采集线程；restore=True 时把风扇交回 EC，返回是否确认成功。"""
        self.running = False
        if restore:
            self.ec.stop_writes()
        t = self.thread
        if t:
            t.join(timeout=3.0)
        if self.sensors and not (t and t.is_alive()):
            try:
                self.sensors.close()
            except Exception:
                pass
        if not restore:
            return True
        try:
            return bool(self.ec.restore_auto())
        except Exception:
            Log.exception("worker.restore")
            return False

    def curves(self):
        mode = self.cfg.get("current_mode", default="办公模式")
        return self.cfg.mode_curve(mode, "cpu"), self.cfg.mode_curve(mode, "gpu")

    def _ec_is_auto(self) -> bool:
        """检查 CPU 风扇寄存器是否处于自动调度。"""
        try:
            raw = self.ec._read_reg_verified(self.ec.REG_CPU)
        except Exception:
            return False
        return ec_is_auto(raw)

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
        misses = 0
        while self.running:
            interval = max(self.ec.profile.default_poll_ms / 1000.0 if self.ec.native else 0.5,
                           self.cfg.get("control", "poll_ms", default=5000) / 1000.0)
            try:
                if isinstance(self.sensors, SensorsProxy):
                    (cpu, gpu), (fan_rpm1, fan_rpm2, fan_rpm3) = self.sensors.read_sample()
                else:
                    cpu, gpu = self.sensors.read()
                    fan_rpm1 = fan_rpm2 = fan_rpm3 = None
                cpu_fan = gpu_fan = None
                temps_ready = cpu is not None and gpu is not None
                if temps_ready:
                    misses = 0
                    cc, gc = self.curves()
                    cpu_fan = curve_speed(cc, cpu)
                    gpu_fan = curve_speed(gc, gpu)
                    if self.running and self.cfg.get("control", "auto_apply", default=True):
                        self.ec.apply(cpu_fan or 0, gpu_fan or 0, source="auto")
                else:
                    if self.ec.native:
                        self.ec.firmware_sample_failed()
                    misses += 1
                    if misses in (10, 60):
                        Log.write(f"[worker] 温度读取失败 {misses} 次 (cpu={cpu}, gpu={gpu})")

                # 跟随曲线使用最近成功写入的值。仅在只读监控显式开启时轮询寄存器。
                dry_run = self.ec.dry_run
                read_ec = (temps_ready and dry_run and self.ec.profile.fan_register_control
                           and self.ec.can_control
                           and self.cfg.get("control", "read_ec_in_readonly", default=False))
                if read_ec:
                    # 同一次读回用于识别自动档和控制百分比。
                    raw_cpu = self.ec._read_reg_verified(self.ec.REG_CPU)
                    ec_cpu = parse_ec_pct(raw_cpu)
                    ec_auto = ec_is_auto(raw_cpu)
                    ec_gpu = self._read_ec_fan(self.ec.REG_GPU)
                else:
                    ec_cpu = ec_gpu = None
                    ec_auto = False
                if dry_run:
                    # 只读监控：显示真实值（自动档时明确写"自动"）
                    disp_cpu, disp_gpu = ec_cpu, ec_gpu
                else:
                    # 跟随曲线：曲线目标与最后成功写入的值分开记录。
                    disp_cpu, disp_gpu = self.ec.last_written

                # ★ GPU 频率 / 功耗 / 占用 ★
                # 走 NVML（NVIDIA 驱动自带，ctypes 直调）—— 不加载 .NET。
                # 它的定位是"锦上添花"：任何一步读不到都给 None，
                # 界面上显示成「—」。**绝不允许它影响温度那条链** ——
                # 温度读不到会瞎控风扇，那才是要命的事。
                # 显存占用也走这条：一次 nvmlDeviceGetMemoryInfo 就够，几微秒。
                gpu_core = gpu_mem = gpu_pw = gpu_pw_lim = None
                gpu_util = gpu_mem_util = None
                gpu_vram_used = gpu_vram_total = None
                try:
                    _nv = gpu_nvml()
                    if _nv is not None:
                        gpu_core, gpu_mem = _nv.clocks()
                        gpu_pw, gpu_pw_lim = _nv.power()
                        gpu_util, gpu_mem_util = _nv.utilization()
                        gpu_vram_used, gpu_vram_total = _nv.memory()
                except Exception:
                    Log.exception("worker/nvml")

                # ★ CPU 频率 ★
                # 一次调用拿到所有逻辑核的 P-state，取最大值。
                # 同样只读、同样失败给 None —— 一样不许影响温度那条链。
                cpu_now = cpu_max = None
                try:
                    cpu_now, cpu_max = cpu_mhz()
                except Exception:
                    Log.exception("worker/cpu_mhz")

                # ★ CPU 功耗 ★
                # PDH 的 RAPL（\Energy Meter(RAPL_Package0_PKG)\Power）——
                # 和上面频率同一条通道，不加载 .NET、不加内存。
                cpu_pw = None
                try:
                    cpu_pw = cpu_power_w()
                except Exception:
                    Log.exception("worker/cpu_power")

                # 频率/功耗作为**附加列**进历史（只喂 CSV，不进图）。
                # 顺序：CPU频率、CPU功耗、GPU核心、GPU显存、GPU功耗、
                #       电池%、是否插电、调度、
                #       硬盘/主板/蓝桥/机身温度、内存已用/总量/占用%
                _tex = {}
                try:
                    _sn = getattr(self, "sensors", None)
                    if _sn is not None:
                        _tex = getattr(_sn, "extra", {}) or {}
                except Exception:
                    _tex = {}
                _mu = _mt = _mp = None
                try:
                    _ms = mem_status() or {}
                    _mu = _ms.get("phys_used")
                    _mt = _ms.get("phys_total")
                    _mp = _ms.get("phys_pct")
                    if _mu is not None:
                        _mu = float(_mu) / (1024.0 ** 3)
                    if _mt is not None:
                        _mt = float(_mt) / (1024.0 ** 3)
                except Exception:
                    pass
                history_cpu = disp_cpu if self.ec.native else fan_pct(disp_cpu, fan_rpm1, 0)
                history_gpu = disp_gpu if self.ec.native else fan_pct(disp_gpu, fan_rpm2, 1)
                if cpu is not None or gpu is not None or any(rpm is not None for rpm in (fan_rpm1, fan_rpm2, fan_rpm3)):
                    self.history.add(cpu, gpu, history_cpu, history_gpu,
                                     fan_rpm1, fan_rpm2,
                                     ((cpu_now, cpu_pw, gpu_core, gpu_mem, gpu_pw)
                                      + battery_csv_pair()
                                      + ("本机" if self.ec.dry_run else "软件",)
                                      + (_tex.get("ssd") or ssd_temp_c(),
                                         _tex.get("mb"),
                                         _tex.get("sb"),
                                         None if self.use_sim else acpi_thermal_zone_c())
                                      + (_mu, _mt, _mp)))
                with self.lock:
                    self.latest = {"cpu": cpu, "gpu": gpu,
                                   "cpu_fan": disp_cpu, "gpu_fan": disp_gpu,
                                   "curve_cpu": cpu_fan, "curve_gpu": gpu_fan,
                                   "ec_cpu": ec_cpu, "ec_gpu": ec_gpu,
                                   "ec_auto": ec_auto, "ec_read": read_ec,
                                   "fan_rpm1": fan_rpm1,
                                   "fan_rpm2": fan_rpm2,
                                   "fan_rpm3": fan_rpm3,
                                   "cpu_mhz": cpu_now,
                                   "cpu_max_mhz": cpu_max,
                                   "cpu_power": cpu_pw,
                                   "gpu_core_mhz": gpu_core,
                                   "gpu_mem_mhz": gpu_mem,
                                   "gpu_power": gpu_pw,
                                   "gpu_power_limit": gpu_pw_lim,
                                   "gpu_util": gpu_util,
                                   "gpu_mem_util": gpu_mem_util,
                                   "gpu_mem_used": gpu_vram_used,
                                   "gpu_mem_total": gpu_vram_total,
                                   "time": _dt.datetime.now(), "ok": temps_ready}
            except Exception:
                Log.exception("worker loop")
            # ★ EC 故障熔断 ★ 只在真写过 EC 的时候才会真的去查
            try:
                self._ec_safety_watch()
            except Exception:
                Log.exception("worker/ec_watch")
            # 用 sleep 分片，停止时不用等一整个周期
            slept = 0.0
            while self.running and slept < interval:
                step = min(0.15, interval - slept)
                threading.Event().wait(step)
                slept += step


    def _ec_safety_watch(self) -> None:
        """按时间窗口检查 EC 超时，达到阈值后恢复本机调度并保存只读模式。"""
        if not self.running or self.ec.dry_run or not self.ec.restore_required:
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

    def snapshot(self):
        with self.lock:
            return list(self.samples), self.version

    def snapshot_all(self):
        with self.lock:
            return list(self.samples), list(self.extra), self.version

    def export_csv(self, path: str, *, spreadsheet: bool = False) -> int:
        rows, extras, _ = self.snapshot_all()
        extras = [()] * (len(rows) - len(extras)) + extras

        def number(value, decimals=None):
            return None if value is None else round(float(value), decimals)

        if spreadsheet:
            header = ["日期", "时间",
                      "CPU\n温度 °C", "CPU\nMHz", "CPU\n功耗 W", "CPU\n风扇 %", "CPU\nRPM",
                      "GPU\n温度 °C", "GPU\nMHz", "显存\nMHz", "GPU\n功耗 W", "GPU\n风扇 %", "GPU\nRPM",
                      "硬盘\n°C", "主板\n°C", "蓝桥\n°C", "机身\n°C",
                      "内存\n已用 GB", "内存\n总量 GB", "内存\n占用 %", "电量\n%", "供电", "调度"]
        else:
            header = ["时间",
                      "CPU温度", "CPU频率MHz", "CPU功耗W", "CPU风扇百分比", "CPU风扇RPM",
                      "GPU温度", "GPU核心MHz", "GPU显存MHz", "GPU功耗W", "GPU风扇百分比", "GPU风扇RPM",
                      "硬盘温度", "主板温度", "蓝桥温度", "机身温度",
                      "内存已用GB", "内存总量GB", "内存占用%", "电池电量%", "是否插电", "调度"]

        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for row, extra in zip(rows, extras):
                stamp, cpu, gpu, cpu_fan, gpu_fan, cpu_rpm, gpu_rpm = (row + (None, None))[:7]
                (cpu_mhz, cpu_w, gpu_mhz, vram_mhz, gpu_w, battery, ac, control,
                 disk, board, bridge, chassis, memory_used, memory_total, memory_pct) = (
                    tuple(extra) + (None,) * 15)[:15]
                if spreadsheet:
                    time_columns = [stamp.strftime("%y.%m.%d"), stamp.strftime("%H:%M:%S")]
                    power = {0: "用电池", 1: "已插电"}.get(ac)
                else:
                    time_columns = [stamp.strftime("%Y-%m-%d %H:%M:%S")]
                    power = number(ac, 0)
                writer.writerow([
                    *time_columns,
                    number(cpu), number(cpu_mhz, 0), number(cpu_w, 1), number(cpu_fan), number(cpu_rpm),
                    number(gpu), number(gpu_mhz, 0), number(vram_mhz, 0), number(gpu_w, 1),
                    number(gpu_fan), number(gpu_rpm),
                    number(disk, 0), number(board, 0), number(bridge, 0), number(chassis, 0),
                    number(memory_used, 1), number(memory_total, 1), number(memory_pct, 0),
                    number(battery, 0), power, control,
                ])
        return len(rows)
