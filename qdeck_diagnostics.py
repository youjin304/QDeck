"""ACPI event queries, reports, and process memory diagnostics."""
from __future__ import annotations

import ctypes
import datetime as _dt
import re
import subprocess
import time
from collections import deque
from ctypes import wintypes

from qdeck_config import effective_write_gap
from qdeck_data import APP_NAME, Log, log_path
from qdeck_ec_trace import ec_activity
from qdeck_hardware import (
    GmWmiSensors, demo_display_flow, device_profile, diagnostic_hardware, firmware_identity_text,
    smbios_bios_ec, system_identity,
)
from qdeck_windows import is_admin


def acpi_event_command(*, timeouts_only=False, limit=64, minutes=1440):
    condition = "EventID=13" if timeouts_only else "(EventID=13 or EventID=15)"
    if minutes is not None:
        span = max(1, int(minutes)) * 60_000
        condition += f" and TimeCreated[timediff(@SystemTime) >= 0 and timediff(@SystemTime) <= {span}]"
    query = f"*[System[Provider[@Name='ACPI'] and {condition}]]"
    return ["wevtutil", "qe", "System", "/q:" + query, f"/c:{limit}",
            "/rd:true", "/f:xml", "/uni:true"]


def parse_acpi_events(output):
    text = output.decode("utf-16-le", errors="replace")
    records = []
    for event in re.findall(r"<System(?:\s[^>]*)?>(.*?)</System>", text, re.S):
        number = re.search(r"<EventID(?:\s[^>]*)?>(13|15)</EventID>", event)
        record = re.search(r"<EventRecordID>(\d+)</EventRecordID>", event)
        stamp = re.search(r"\bSystemTime=['\"]([^'\"]+)['\"]", event)
        if number and record and stamp:
            try:
                timestamp = _dt.datetime.fromisoformat(stamp[1].replace("Z", "+00:00"))
            except ValueError:
                continue
            if timestamp.tzinfo is not None:
                records.append((timestamp.timestamp(), int(record[1]), int(number[1])))
    return records


def new_acpi_events(events, previous):
    """Use the newest record of either type as the cursor. First scan sets the baseline."""
    indexed = {record: (stamp, record, number) for stamp, record, number in events
               if number in (13, 15)}
    current = max(indexed, default=0)
    fresh = [indexed[k] for k in sorted(indexed) if previous is not None and k > previous]
    for stamp, record, number in fresh:
        when = _dt.datetime.fromtimestamp(stamp).isoformat(timespec="milliseconds")
        context = ec_activity.event_context((stamp, record, number), remember=True)
        Log.write(f"[ec] Windows ACPI {number} · {when} · 记录 {record} · 前后 5 秒内已记录的操作"
                  + " · " + (" | ".join(context) or "无匹配记录"))
    return current, fresh


def recent_acpi_events(*, timeouts_only=False, minutes=1440, limit=800, timeout=8, log_error=True):
    try:
        command = acpi_event_command(timeouts_only=timeouts_only, minutes=minutes, limit=limit)
        result = subprocess.run(command, capture_output=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode == 0:
            return parse_acpi_events(result.stdout)
        if log_error:
            detail = result.stderr.decode("utf-16-le", errors="replace").strip("\ufeff \r\n")
            Log.write(f"[ec] Windows ACPI 事件查询失败 ({result.returncode}): {detail}")
    except (OSError, subprocess.TimeoutExpired):
        if log_error:
            Log.exception("ACPI 事件查询")
    return None


def acpi_ec_event_counts(minutes: int = 1440) -> dict:
    """统计时间窗口内的 ACPI 事件 13 和 15。"""
    events = recent_acpi_events(minutes=minutes, timeout=20, log_error=False) or ()
    return {str(number): sum(event[2] == number for event in events) for number in (13, 15)}


EC_REPLAY_SECONDS = 15


def temperature_replay(history, timestamp):
    """Match retained samples and QDeck operations to an ACPI event by timestamp."""
    samples, extras, _ = history.snapshot_all()
    rows = []
    for sample, extra in zip(samples, extras):
        offset = sample[0].timestamp() - timestamp
        if abs(offset) <= EC_REPLAY_SECONDS:
            rows.append((offset, sample, extra[7] if len(extra) > 7 else None))
    return rows, ec_activity.near(timestamp, tolerance=EC_REPLAY_SECONDS)


def acpi_wmi_sensor_buffer() -> dict:
    """读 ACPI-WMI 固件通道缓冲区（RW_GMWMI），解析温度/转速。

    实测布局（2026-10，雷神 911X）：
        [0] 状态   [1] 操作码 0xFA(读传感器)   [3] 数量
        [4..7]  CPU 温度   [8..11]  GPU 温度
        [12..15] CPU 转速  [16..19] GPU 转速

    ★ 只读 ★ 不改 Active、不写 BufferBytes。
    """
    if GmWmiSensors.CODE_TEMP not in device_profile().firmware_reads:
        return {}
    try:
        ps = ("$ErrorActionPreference='Stop';"
              "Get-CimInstance -Namespace root/WMI -ClassName RW_GMWMI | "
              "ForEach-Object { (($_.BufferBytes | ForEach-Object "
              "{ $_.ToString('X2') }) -join '') }")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, errors="replace", timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        hexs = (r.stdout or "").strip().splitlines()
        if not hexs:
            return {}
        raw = bytes.fromhex(hexs[0].strip())
        if len(raw) < 20:
            return {}
        u = lambda off: int.from_bytes(raw[off:off + 4], "little")
        return {"raw": raw, "cpu": u(4), "gpu": u(8),
                "cpu_rpm": u(12), "gpu_rpm": u(16)}
    except Exception:
        Log.exception("acpi_wmi_sensor_buffer")
        return {}


def recent_ec_log(limit=40, *, errors_only=False):
    lines = deque(maxlen=limit)
    path = log_path()
    for log in (path + ".1", path):
        try:
            with open(log, encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if "[ec]" in line and (not errors_only or any(
                            word in line for word in ("失败", "超时", "未确认"))):
                        lines.append(line.rstrip())
        except FileNotFoundError:
            continue
    return list(lines)


def build_adaptation_report(app, *, version) -> dict:
    """Collect hardware identity and existing check results without issuing firmware requests."""
    manufacturer, model, board = system_identity()
    firmware = smbios_bios_ec()
    cpu, graphics = diagnostic_hardware()
    profile = app.device_profile
    ec = app.ec
    native = getattr(ec, "native", None)
    family, reason = profile.chassis_match(model, native, manufacturer=manufacturer)
    sku = getattr(native, "native_sku", None)
    protocol = getattr(native, "native_protocol", None)
    if ec is None:
        check = "监控未初始化"
    elif ec.simulated:
        check = "模拟运行"
    elif not profile.firmware_reads and not profile.has_fan_control:
        check = "档案只开放系统监控"
    elif profile.identity_only:
        check = "已取得固件身份，仅使用 Windows 监控" if sku is not None else "未取得固件身份回帧"
    elif (profile.register_firmware_identity is not None and sku is not None and protocol is not None
          and (sku, protocol) != profile.register_firmware_identity):
        check = "固件身份与风扇寄存器档案不符"
    elif profile.native_skus and sku is not None and sku not in profile.native_skus:
        check = "固件 SKU 与档案不符"
    elif not ec.probe_ok:
        check = "启动自检未通过"
    elif profile.uses_native_fan_control and not ec.native_fan_supported:
        check = "自定义风扇协议未通过校验"
    elif profile.fan_register_control:
        if not ec.can_control:
            check = "接管不可用 · 请查看本机 EC 诊断"
        elif ec.restore_required:
            check = "已尝试接管 · 交还时须核对双路自动档"
        else:
            check = "双路自动档待接管时检查" if profile.trial_registers else "工具已就绪 · 待接管时检查双路读回"
    else:
        check = "启动自检已通过"

    sku_text, protocol_text = firmware_identity_text(native)
    return {
        "schema_version": 1,
        "qdeck_version": version,
        "system": {"manufacturer": manufacturer, "model": model, "board": board,
                   "bios_version": firmware.get("version"), "ec_version": firmware.get("ec"),
                   "cpu": cpu, "graphics": graphics},
        "chassis": {"family": family or None, "reason": reason},
        "firmware": {"sku": sku_text, "protocol": protocol_text,
                     "demo_new_display_flow": demo_display_flow(native),
                     "native_verified": bool(getattr(native, "native_verified", False))},
        "control": {"profile": profile.name, "status": profile.status, "check": check,
                    "fan_backend": ("RW_GMWMI" if profile.uses_native_fan_control
                                    else "PawnIO" if getattr(ec, "pawnio", False) is True
                                    else "ec-probe" if profile.fan_register_control else None),
                    "fan_ready": bool(ec and ec.can_control),
                    "monitor_source": getattr(app.worker, "status", None),
                    "write_commands": sorted(profile.firmware_writes)},
    }


def ec_fuse_state(worker):
    result = getattr(worker, "ec_fuse_result", None)
    if result is None:
        return "正在停止曲线控制"
    if not result:
        return "自动调度未确认"
    return "已阻止曲线接管" if getattr(worker, "ec_fuse_prevented", False) else "已确认自动调度"


def build_diagnostic_report(app=None, *, version="5.10", probe_buffer=True) -> str:
    """收集版本、固件、EC 状态及近期日志。"""
    import platform as _pf
    lines = []

    def add(k, v):
        lines.append(f"{k:<14}: {v}")

    lines.append("=" * 60)
    lines.append(f"{APP_NAME} 诊断报告")
    lines.append("=" * 60)
    add("生成时间", time.strftime("%Y-%m-%d %H:%M:%S"))
    add("程序版本", version)

    lines.append("")
    lines.append("【系统】")
    profile = device_profile()
    manufacturer, model, _ = system_identity()
    ec = getattr(app, "ec", None)
    native = getattr(ec, "native", None)
    add("系统厂商", manufacturer or "未知")
    add("机型", model or "未知")
    add("主板型号", profile.board or "未知")
    family, reason = profile.chassis_match(model, native, manufacturer=manufacturer)
    add("模具家族", family or "待确认")
    add("识别依据", reason)
    add("机型档案", profile.name)
    add("控制能力", profile.status)
    add("档案默认轮询", f"{profile.default_poll_ms} ms")
    cpu, graphics = diagnostic_hardware()
    add("CPU", cpu or "未知")
    add("显卡驱动条目", " / ".join(graphics) or "未知")
    try:
        add("Windows", _pf.platform())
        add("架构", _pf.machine())
    except Exception:
        pass
    try:
        add("管理员", "是" if is_admin() else "否")
    except Exception:
        pass

    lines.append("")
    lines.append("【BIOS / EC 固件】")
    info = smbios_bios_ec()
    if info:
        add("BIOS 厂商", info.get("vendor") or "?")
        add("BIOS 版本", info.get("version") or "?")
        add("BIOS 日期", info.get("date") or "?")
        add("EC 固件", info.get("ec") or "厂商未在 SMBIOS 中填写")
    else:
        add("SMBIOS", "读取失败")
    sku, protocol = firmware_identity_text(native)
    add("固件 SKU", sku or "未取得")
    add("固件协议版本", protocol or "未取得")

    worker = getattr(app, "worker", None)
    add("采样状态", getattr(worker, "status", "未初始化"))
    if probe_buffer and GmWmiSensors.CODE_TEMP in profile.firmware_reads and not profile.probe_firmware_identity:
        lines.append("")
        lines.append("【固件通道（ACPI-WMI RW_GMWMI，只读）】")
        buf = acpi_wmi_sensor_buffer()
        if buf:
            add("状态", "可用，32 字节")
            add("原始", buf["raw"].hex(" "))
            add("解码", f"CPU {buf['cpu']}C / GPU {buf['gpu']}C  "
                        f"CPU风机 {buf['cpu_rpm']}RPM / GPU风机 {buf['gpu_rpm']}RPM")
        else:
            add("状态", "不可用或读取失败")

    lines.append("")
    lines.append("【ACPI 事件（最近 24 小时）】")
    events = recent_acpi_events()
    if events is None:
        add("事件日志", "读取失败，请查看 [ec] 日志")
    else:
        add("事件 13", f"{sum(event[2] == 13 for event in events)} 次（EC 超时未响应）")
        add("事件 15", f"{sum(event[2] == 15 for event in events)} 次（返回未请求的数据）")
        if len(events) >= 800:
            add("查询范围", "最近 800 条匹配记录")
        for stamp, record, number in events[:12]:
            when = _dt.datetime.fromtimestamp(stamp).isoformat(sep=" ", timespec="milliseconds")
            add(f"ACPI {number}", f"{when} · 记录 {record}")
            for operation in ec_activity.event_context((stamp, record, number)):
                lines.append(f"  QDeck 同期操作（±5 秒） · {operation}")

    lines.append("")
    lines.append("【QDeck 本次运行的近期 EC 操作】")
    lines.append("同期操作用于对照时间，ACPI 事件本身不标识请求发起方。")
    lines.extend(ec_activity.tail() or ["暂无记录"])

    lines.append("")
    lines.append("【EC 控制器】")
    try:
        if ec is not None:
            if native is not None:
                add("传感器通道", "原生 WMI（RW_GMWMI）" if native.native_verified else "系统监控")
            elif not ec.profile.fan_register_control:
                add("传感器通道", "系统监控")
            add("风扇控制通道", getattr(ec, "fan_backend", "未知"))
            if ec.profile.fan_register_control:
                requests = ec_activity.fan_requests()
                for backend, detail in requests.items():
                    add(f"{backend} 请求", detail)
                if requests:
                    lines.append("本次运行的工具请求含失败、复核与交还。耗时包含进程启动或管道等待，不能等同于 EC 硬件访问次数或耗时。")
                else:
                    add("寄存器请求", "本次运行暂无已结束的请求")
            add("风扇控制就绪", "是" if ec.can_control else "否")
            add("只读监控", "是" if getattr(ec, "dry_run", True) else "否（跟随曲线）")
            add("写入次数", getattr(ec, "write_count", 0))
            add("写入失败次数", getattr(ec, "fail_count", 0))
            add("读取失败次数", getattr(ec, "read_fail_count", 0))
            add("读回确认异常次数", getattr(ec, "confirm_fail_count", 0))
            add("启动自检", getattr(ec, "startup_probe_msg", "未知"))
            if getattr(ec, "pawnio_read_test", ""):
                add("PawnIO 单次读回", ec.pawnio_read_test)
            add("当前控制状态", getattr(ec, "probe_msg", "未知"))
            for label, value in fan_failure_details(ec):
                add(label, value)
            if getattr(ec, "last_fan_check", ""):
                add("最近异常读回", ec.last_fan_check)
            add("上次错误", getattr(ec, "last_error", "") or "无")
        else:
            add("状态", "未初始化")
    except Exception:
        Log.exception("diag/ec")
    if getattr(worker, "ec_fused", False):
        add("ACPI 超时保护", ec_fuse_state(worker))
    else:
        add("ACPI 超时保护", "未触发")

    lines.append("")
    lines.append("【配置要点】")
    try:
        cfg = getattr(app, "cfg", None)
        if cfg is not None:
            for key, label in (("dry_run", "dry_run"),
                               ("poll_ms", "轮询间隔ms"),
                               ("ec_write_min_gap_s", "写入间隔设置s"),
                               ("hysteresis_pct", "死区%"),
                               ("ec_fuse_enabled", "EC 保护启用"),
                               ("ec_fuse_count", "EC 保护阈值"),
                               ("ec_fuse_window_min", "EC 保护窗口分钟"),
                               ("read_ec_in_readonly", "只读下读EC")):
                add(label, cfg.get("control", key, default="（默认）"))
            add("实际最小写入间隔s", effective_write_gap(cfg.get("control", "ec_write_min_gap_s", default=None)))
    except Exception:
        Log.exception("diag/cfg")

    lines.append("")
    lines.append("【最近 40 行 [ec] 日志】")
    try:
        ecs = recent_ec_log()
        lines.extend("  " + text for text in ecs)
        if not ecs:
            lines.append("  （暂无 EC 记录）")
    except Exception:
        Log.exception("diag/log")

    lines.append("")
    lines.append("=" * 60)
    return "\n".join(lines)


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


class _MemoryCountersEx2(PROCESS_MEMORY_COUNTERS_EX):
    _fields_ = [("PrivateWorkingSetSize", ctypes.c_size_t), ("SharedCommitUsage", ctypes.c_ulonglong)]


def fan_failure_details(ec):
    """Bounded, in-memory evidence. Never query the controller from a report."""
    for label, field in (("最近调速通信异常", "last_control_failure"),
                         ("最近交还通信异常", "last_release_issue"),
                         ("最近交还结果", "last_release_result")):
        value = getattr(ec, field, "")
        if isinstance(value, str) and value:
            yield label, value


def _process_memory_info(counter_type, handle=None):
    read = ctypes.windll.psapi.GetProcessMemoryInfo
    read.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    read.restype = wintypes.BOOL
    get_process = ctypes.windll.kernel32.GetCurrentProcess
    get_process.restype = ctypes.c_void_p
    counters = counter_type()
    counters.cb = ctypes.sizeof(counters)
    if not read(get_process() if handle is None else handle, ctypes.byref(counters), counters.cb):
        raise OSError("GetProcessMemoryInfo failed")
    return counters


def _child_memory(counter_type, child):
    if child is None or child.poll() is not None:
        return None
    try:
        return _process_memory_info(counter_type, int(child._handle))
    except OSError:
        if child.poll() is None:
            raise
        return None


def _memory_by_process(counter_type):
    from qdeck_sampling import sampling_process
    return _process_memory_info(counter_type), _child_memory(counter_type, sampling_process())


def _combined_memory(counter_type, fan_process=None):
    total, worker = _memory_by_process(counter_type)
    for child in (worker, _child_memory(counter_type, fan_process)):
        if child is None:
            continue
        total.WorkingSetSize += child.WorkingSetSize
        total.PrivateUsage += child.PrivateUsage
        if counter_type is _MemoryCountersEx2:
            total.PrivateWorkingSetSize += child.PrivateWorkingSetSize
    return total


def working_sets_mb(fan_process=None):
    main, worker = _memory_by_process(PROCESS_MEMORY_COUNTERS_EX)
    fans = _child_memory(PROCESS_MEMORY_COUNTERS_EX, fan_process)
    return tuple(p.WorkingSetSize / 1048576 if p else 0 for p in (main, worker, fans))


def memory_breakdown_mb():
    main, worker = _memory_by_process(PROCESS_MEMORY_COUNTERS_EX)
    mib = 1024 ** 2
    return (main.WorkingSetSize / mib, worker.WorkingSetSize / mib if worker else 0,
            (main.PrivateUsage + (worker.PrivateUsage if worker else 0)) / mib)


def process_memory_counts(fan_process=None):
    counters = _combined_memory(_MemoryCountersEx2, fan_process)
    return {"working_set": counters.WorkingSetSize,
            "private_working_set": counters.PrivateWorkingSetSize,
            "private_commit": counters.PrivateUsage}


def process_memory_mb() -> tuple:
    """返回 (工作集 MiB, 私有提交 MiB)。"""
    try:
        c = _combined_memory(PROCESS_MEMORY_COUNTERS_EX)
        return c.WorkingSetSize / 1048576.0, c.PrivateUsage / 1048576.0
    except Exception:
        return 0.0, 0.0


def trim_working_set() -> tuple:
    """整理工作集并返回前后数值。"""
    try:
        before = process_memory_mb()[0]
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        ok = False
        try:                       # Win7+ 优先用 K32EmptyWorkingSet
            k32.K32EmptyWorkingSet.argtypes = [ctypes.c_void_p]
            ok = bool(k32.K32EmptyWorkingSet(k32.GetCurrentProcess()))
        except Exception:
            ok = False
        if not ok:
            psapi = ctypes.WinDLL("psapi")
            psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
            ok = bool(psapi.EmptyWorkingSet(k32.GetCurrentProcess()))
        if not ok:
            Log.write("[mem] EmptyWorkingSet 失败")
            return 0.0, 0.0
        after = process_memory_mb()[0]
        Log.write(f"[mem] 整理工作集 {before:.1f} MB -> {after:.1f} MB"
                  f"（私有提交不变）")
        return before, after
    except Exception:
        Log.exception("trim_working_set")
        return 0.0, 0.0
