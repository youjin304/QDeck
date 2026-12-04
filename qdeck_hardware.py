"""Device profiles and readings from firmware and Windows sensors."""
from __future__ import annotations

import ctypes
import os
import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

from qdeck_data import Log, find_asset
from qdeck_ec_trace import ec_activity
from qdeck_power import battery_status


@lru_cache(maxsize=1)
def system_identity() -> tuple[str, str, str]:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\BIOS") as key:
            values = []
            for field in ("SystemManufacturer", "SystemProductName", "BaseBoardProduct"):
                try:
                    values.append(str(winreg.QueryValueEx(key, field)[0]).strip())
                except OSError:
                    values.append("")
            return tuple(values)
    except (ImportError, OSError):
        return "", "", ""


def system_model_name() -> str:
    return system_identity()[1]


def firmware_identity_text(native) -> tuple[str | None, str | None]:
    sku = getattr(native, "native_sku", None)
    protocol = getattr(native, "native_protocol", None)
    return (f"0x{sku:02X}" if sku is not None else None,
            f"0x{protocol:04X}" if protocol is not None else None)


QUANTA_CHASSIS_BY_BOARD = {
    "NLXB": "广达 NLX",
    "NL5": "广达 NL5",
    "NLZD": "广达 NLZD",
    "NLZE": "广达 NLZE",
    "NLY": "广达 NLY",
}


@dataclass(frozen=True)
class DeviceProfile:
    name: str
    board: str
    default_poll_ms: int = 5000
    firmware_reads: frozenset[int] = frozenset()
    firmware_writes: frozenset[int] = frozenset()
    fan_register_control: bool = False
    native_skus: frozenset[int] = frozenset()
    fan_count: int = 2
    light_zones: tuple[tuple[int, str], ...] = ()
    probe_firmware_identity: bool = False
    register_firmware_identity: tuple[int, int] | None = None

    @property
    def uses_native_wmi(self) -> bool:
        return bool(self.native_skus) or self.probe_firmware_identity

    @property
    def has_fan_control(self) -> bool:
        return self.fan_register_control or self.uses_native_fan_control

    @property
    def uses_native_fan_control(self) -> bool:
        return GmWmiSensors.CODE_FAN in self.firmware_writes

    @property
    def requires_session_arm(self) -> bool:
        return self.uses_native_fan_control

    def chassis_match(self, model: str, native=None, *, manufacturer="") -> tuple[str, str]:
        """Return the chassis label and the evidence used to select it."""
        model = "".join(model.upper().split())
        board_family = QUANTA_CHASSIS_BY_BOARD.get(self.board)
        if board_family:
            return board_family, f"SMBIOS 主板型号 {self.board}"
        board_is_placeholder = self.board in {"", "TYPE2PROJECTNAME", "DEFAULT STRING", "TO BE FILLED BY O.E.M."}
        if model == "QNLXS" and board_is_placeholder:
            identity = (native.native_sku, native.native_protocol) if native else None
            if self.register_firmware_identity is not None and identity == self.register_firmware_identity:
                return QUANTA_CHASSIS_BY_BOARD["NLXB"], "QNLXS 搭配 SP122、EC 5.27，且固件回报 SKU 0x30 和协议 0x010D"
            if self.register_firmware_identity is None:
                return "", "已识别 QNLXS，当前 BIOS / EC 组合尚未登记"
            if identity is None or None in identity:
                return "", "已识别 QNLXS，等待固件 SKU 和协议回帧"
            return "", "QNLXS 固件回帧与已登记组合不符"

        # OEMs sometimes repeat the retail name in both SMBIOS fields.
        board = "".join(self.board.split())
        for vendor_pattern, model_pattern in (
            (r"\bCOLORFUL\b|七彩虹", r"(?:COLORFUL|七彩虹)?(?:隐星)?G16PRO(?:25)?"),
            (r"\bHASEE\b|神舟", r"(?:HASEE|神舟)?(?:战神)?T10PRO"),
        ):
            if (re.search(vendor_pattern, manufacturer, re.IGNORECASE)
                    and re.fullmatch(model_pattern, model)
                    and (board_is_placeholder or re.fullmatch(model_pattern, board))):
                return "广达 NL5（按机型匹配）", "SMBIOS 厂商与商品型号吻合，待真机固件核对"
        return "", "主板型号和厂商 / 商品型号未命中已登记组合"

    @property
    def status(self) -> str:
        if self.fan_register_control:
            if self.register_firmware_identity:
                return "双风扇寄存器档案 · 启动时核对固件"
            return "已匹配双风扇控制档案 · 键盘灯固件操作已禁用"
        if self.native_skus:
            return "原生 WMI 测试档案"
        if self.probe_firmware_identity:
            return "仅监控 · 风扇由固件调度"
        if self.firmware_reads:
            return "使用固件监控 · 风扇由本机调度"
        return "当前机型与固件组合尚未验证，仅使用系统监控"


def _nlx_fan_profile(name, board, register_identity=None) -> DeviceProfile:
    gm = GmWmiSensors
    return DeviceProfile(name, board, default_poll_ms=4000,
                         firmware_reads=frozenset({gm.CODE_TEMP, gm.CODE_SUPPORT, gm.CODE_MODE}),
                         firmware_writes=frozenset({gm.CODE_MODE}), fan_register_control=True,
                         probe_firmware_identity=register_identity is not None,
                         register_firmware_identity=register_identity)


def match_device_profile(vendor, model, board, bios, ec) -> DeviceProfile:
    vendor, model, board, bios, ec = (str(value or "").strip().upper()
                                     for value in (vendor, model, board, bios, ec))
    gm = GmWmiSensors
    reads = frozenset({gm.CODE_TEMP, gm.CODE_SUPPORT})
    if model == "QNLXS":
        if (bios, ec) == ("SP122", "5.27"):
            return _nlx_fan_profile("神舟 S8 · QNLXS", board, (0x30, 0x010D))
        return DeviceProfile("广达 QNLXS", board, default_poll_ms=4000, firmware_reads=reads,
                             probe_firmware_identity=True)
    if vendor in {"THUNDEROBOT", "雷神"} and model == "911X" and board == "NLXB":
        if bios == "TP122" and ec == "5.27":
            return _nlx_fan_profile("雷神 911X · NLXB", board)
        return DeviceProfile("雷神 911X · NLXB", board)
    if vendor in {"THUNDEROBOT", "雷神"}:
        keyboard = ((3, "键盘左区"), (4, "键盘中区"), (5, "键盘右区"))
        if board == "NLZD" and model in {"ZERO", "ZERO 2023", "ZERO 2024"}:
            if bios == "TP186" and re.fullmatch(r"\d+\.\d+", ec):
                return DeviceProfile("雷神 ZERO · NLZD", board, default_poll_ms=4000,
                                     firmware_reads=reads, firmware_writes=frozenset({gm.CODE_LED}),
                                     native_skus=frozenset({0x32}),
                                     light_zones=keyboard + ((7, "尾灯"), (8, "Logo 灯")))
            return DeviceProfile("雷神 ZERO · NLZD", board)
        if board == "NL5" and model.replace(" ", "") in {"猎刃16", "雷神猎刃16", "LEISHEN16", "R16"}:
            if re.fullmatch(r"TP\d+", bios) and re.fullmatch(r"\d+\.\d+", ec):
                return DeviceProfile("雷神 猎刃 16 · NL5", board, default_poll_ms=4000,
                                     firmware_reads=reads | {gm.CODE_SYSTMP, gm.CODE_FAN_OWNER},
                                     firmware_writes=frozenset({gm.CODE_FAN, gm.CODE_FAN_OWNER, gm.CODE_LED}),
                                     native_skus=frozenset({0x33, 0x35}), fan_count=3,
                                     light_zones=keyboard + ((8, "Logo 灯"),))
            return DeviceProfile("雷神 猎刃 16 · NL5", board)
    if board in QUANTA_CHASSIS_BY_BOARD:
        return DeviceProfile(f"广达 {board}", board)
    return DeviceProfile("未匹配档案", board)


@lru_cache(maxsize=1)
def device_profile() -> DeviceProfile:
    firmware = smbios_bios_ec()
    return match_device_profile(*system_identity(), firmware.get("version"), firmware.get("ec"))


def diagnostic_hardware():
    import winreg
    cpu, graphics = "", []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}") as key:
            for index in range(winreg.QueryInfoKey(key)[0]):
                child = winreg.EnumKey(key, index)
                if not child.isdecimal():
                    continue
                try:
                    with winreg.OpenKey(key, child) as adapter:
                        name = winreg.QueryValueEx(adapter, "DriverDesc")[0]
                        if name and name not in graphics:
                            graphics.append(name)
                except OSError:
                    continue
    except OSError:
        pass
    return cpu, graphics


def smbios_bios_ec() -> dict:
    """读 SMBIOS Type 0，拿 BIOS 厂商/版本/日期 和 **EC 固件版本**。

    为什么能这么读：
        SMBIOS 的 Type 0（BIOS Information）结构里，偏移 0x14 / 0x15 就是
        Embedded Controller Firmware Major / Minor Release（SMBIOS 2.4+）。
        整张表用 kernel32 的 GetSystemFirmwareTable('RSMB', 0, ...) 直接取。

    返回 {} 或 {"vendor","version","date","ec"}；ec 为 None 表示厂商没填。

    ★ 为什么要它 ★
    用户报"风扇不对 / EC 超时"时，第一件事就是问 BIOS 和 EC 版本。
    让用户开机进 BIOS 看太麻烦 —— 这里直接读出来，诊断报告里带上。
    """
    try:
        import struct as _st
        k32 = ctypes.windll.kernel32
        k32.GetSystemFirmwareTable.restype = ctypes.c_uint32
        k32.GetSystemFirmwareTable.argtypes = [ctypes.c_uint32, ctypes.c_uint32,
                                               ctypes.c_void_p, ctypes.c_uint32]
        # ⚠ 这里必须是 0x52534D42，不能写 struct.unpack("<I", b"RSMB") ✗
        # Windows 的 provider 签名是"把 ASCII 按顺序拼成一个 DWORD"：
        #   'R'=0x52 'S'=0x53 'M'=0x4D 'B'=0x42  →  0x52534D42
        # 用 "<I" 解出来是 0x424D5352（字节序反了），Windows 认不出这个
        # provider，GetSystemFirmwareTable 直接返回 0 —— 于是 BIOS/EC 那一栏
        # 永远显示"读取失败"，而且不抛异常，特别难查。
        sig = 0x52534D42          # 'RSMB'
        size = k32.GetSystemFirmwareTable(sig, 0, None, 0)
        if not size:
            return {}
        buf = ctypes.create_string_buffer(size)
        got = k32.GetSystemFirmwareTable(sig, 0, buf, size)
        if not got:
            return {}
        raw = buf.raw[:got]
        if len(raw) < 9:
            return {}
        table_len = _st.unpack_from("<I", raw, 4)[0]
        body = raw[8:8 + table_len] if table_len else raw[8:]
        i, n = 0, len(body)
        while i + 4 <= n:
            stype, slen = body[i], body[i + 1]
            if slen < 4 or i + slen > n:
                break
            if stype == 0:
                sb = body[i:i + slen]
                strs = []
                j = i + slen
                while j < n:
                    if body[j] == 0 and (j + 1 >= n or body[j + 1] == 0):
                        break
                    k = body.find(b"\x00", j)
                    if k < 0:
                        break
                    strs.append(body[j:k].decode("latin-1", "replace"))
                    j = k + 1

                def _str(idx):
                    return strs[idx - 1] if 0 < idx <= len(strs) else ""

                out = {
                    "vendor": _str(sb[4]) if slen > 4 else "",
                    "version": _str(sb[5]) if slen > 5 else "",
                    "date": _str(sb[8]) if slen > 8 else "",
                    "ec": None,
                }
                if slen > 0x15:
                    a, b = sb[0x14], sb[0x15]
                    if not (a == 0xFF and b == 0xFF):
                        out["ec"] = f"{a}.{b}"
                return out
            j = i + slen
            while j + 1 < n and not (body[j] == 0 and body[j + 1] == 0):
                j += 1
            i = j + 2
        return {}
    except Exception:
        Log.exception("smbios_bios_ec")
        return {}


# 4. 传感器：LibreHardwareMonitor（懒加载，Computer 只 Open 一次）
class NullSensors:
    name = "无传感器"
    available = False

    def read(self):
        return None, None

    def close(self):
        pass


class LHMSensors:
    """复用同一个 Computer 实例：原版每 2 秒重建一次，是主要的 CPU 浪费点。"""

    name = "LibreHardwareMonitor"

    def __init__(self, dll_path: str, *, read_motherboard=True):
        import clr  # pythonnet；只有这里才需要
        clr.AddReference(dll_path)
        from LibreHardwareMonitor import Hardware  # noqa: N813
        self._H = Hardware
        self.computer = Hardware.Computer()
        self.computer.IsCpuEnabled = True
        self.computer.IsGpuEnabled = True
        try:
            # ★ 只开主板和存储 ★
            # 千万**别开 IsControllerEnabled** —— 那一类里挂着
            # AquaComputer 的 USB 水冷控制盒，它的构造函数要用 HidSharp.dll，
            # 而本程序根本没带那个文件，于是 Computer.Open() 直接抛：
            #   FileNotFoundException: 未能加载文件或程序集 "HidSharp"
            # 结果就是**所有传感器全废**（温度一个都读不到）。
            # 笔记本也不需要水冷控制盒，所以这一类直接不开。
            for _flag, enabled in (("IsMotherboardEnabled", read_motherboard), ("IsStorageEnabled", True)):
                try:
                    setattr(self.computer, _flag, enabled)
                except Exception:
                    pass              # 老版本 LHM 没这个开关，忽略
        except Exception:
            pass
        # Open() 一定要兜住：只要某类硬件缺依赖，整个传感器就起不来了。
        # 宁可少几项温度，也不能一个都没有。
        try:
            self.computer.Open()
        except Exception:
            Log.exception("sensors/LHM Open")
            try:
                self.computer.IsMotherboardEnabled = False
                self.computer.IsStorageEnabled = False
                self.computer.Open()
            except Exception:
                Log.exception("sensors/LHM Open 回退也失败")
        self.available = True
        self._cache = (None, None)
        #: 主板 / 蓝桥 / 硬盘温度（有就放，没有就不放键）。
        #: 单独用字典带着走，不动 read() 的 (cpu, gpu) 二元组签名 ——
        #: read() 有好几处调用点，改返回值会波及一大片。
        self._extra = {}

    @property
    def extra(self):
        """最近一次读到的附加温度：{"mb":…, "sb":…, "ssd":…}。"""
        return dict(self._extra)

    def read(self):
        """返回 (cpu_temp, gpu_temp)，读不到就是 None。异常不会往上抛。"""
        try:
            cpu = gpu = None
            for hw in self.computer.Hardware:
                try:
                    hw.Update()
                except Exception:
                    continue
                htype = str(hw.HardwareType).lower()
                if htype.startswith("cpu"):
                    cpu = self._pick_cpu(hw) or cpu
                elif htype.startswith(("gpunvidia", "gpuamd", "gpuati", "gpuintel")):
                    gpu = self._pick_gpu(hw) or gpu
                elif htype.startswith("motherboard"):
                    # 主板：SuperIO 挂在它的 SubHardware 下面，
                    # System / Chipset 就是主板温度和蓝桥温度。
                    try:
                        self._extra.update(self._pick_board(hw))
                    except Exception:
                        pass
                elif htype.startswith("storage"):
                    try:
                        t = self._pick_storage(hw)
                        if t is not None:
                            self._extra["ssd"] = t
                    except Exception:
                        pass
                elif htype.startswith("controller"):
                    try:
                        self._extra.update(self._pick_board(hw))
                    except Exception:
                        pass
            self._cache = (cpu, gpu)
            return self._cache
        except Exception:
            Log.exception("sensors.read")
            return self._cache

    @staticmethod
    def _temps(hw):
        out = []
        for s in hw.Sensors:
            try:
                if str(s.SensorType).lower().startswith("temperature") and s.Value is not None:
                    out.append((str(s.Name), float(s.Value)))
            except Exception:
                continue
        return out

    def _pick_cpu(self, hw):
        temps = self._temps(hw)
        if not temps:
            return None
        # 优先级：Package → Tctl/Tdie → Core Average → 核心最高值
        for key in ("Package", "Tctl", "Tdie", "Core Average"):
            for name, val in temps:
                if key.lower() in name.lower():
                    return val
        cores = [v for n, v in temps if "core" in n.lower()]
        return max(cores) if cores else temps[0][1]

    def _pick_gpu(self, hw):
        temps = self._temps(hw)
        if not temps:
            return None
        for key in ("GPU Core", "Core", "Hot Spot", "GPU"):
            for name, val in temps:
                if key.lower() in name.lower():
                    return val
        return temps[0][1]

    # ---------------- 主板 / 蓝桥 / 硬盘 ----------------
    # 这几个是"有就显示、没有就不显示"，所以每个都单独返回、允许 None。
    # 主板温度在 LHM 里藏在 **SubHardware**（SuperIO 芯片）下面 ——
    # 只看 hw.Sensors 是拿不到的，必须往下钻一层。
    @staticmethod
    def _temps_deep(hw):
        """递归取温度，包含 SubHardware（SuperIO 挂在主板下面）。"""
        out = []
        stack = [hw]
        guard = 0
        while stack and guard < 64:
            guard += 1
            h = stack.pop()
            try:
                for s in h.Sensors:
                    try:
                        if (str(s.SensorType).lower().startswith("temperature")
                                and s.Value is not None):
                            out.append((str(s.Name), float(s.Value)))
                    except Exception:
                        continue
            except Exception:
                pass
            try:
                for sub in h.SubHardware:
                    stack.append(sub)
            except Exception:
                pass
        return out

    def _pick_board(self, hw):
        """返回 {"mb": 主板温度, "sb": 蓝桥/芯片组温度}，没有就不放键。"""
        res = {}
        vals = []
        for name, val in self._temps_deep(hw):
            nl = name.lower()
            vals.append(val)
            if "chipset" in nl or "pch" in nl or "南桥" in name:
                res.setdefault("sb", val)
            elif ("system" in nl or "mainboard" in nl or "motherboard" in nl
                  or "board" in nl):
                res.setdefault("mb", val)
        # 只认到 temperature 传感器但名字不匹配时：给个"主板"兜底，
        # 但**不猜蓝桥** —— 猜错会把 CPU 进风温度当芯片组温度显示。
        if "mb" not in res and vals:
            res["mb"] = max(vals)
        return res

    def _pick_storage(self, hw):
        """硬盘温度：一块盘可能有多个 sensor，取最高的那个。"""
        vals = [v for _, v in self._temps_deep(hw)]
        return max(vals) if vals else None

    def close(self):
        try:
            self.computer.Close()
        except Exception:
            pass


class SimSensors:
    """模拟数据：用来验证界面/曲线/记忆功能，完全不碰 EC 和硬件。"""

    name = "模拟数据"
    available = True

    def __init__(self):
        import math
        self._math = math
        self.t = 0.0

    def read(self):
        self.t += 0.4
        m = self._math
        cpu = 46 + 26 * m.sin(self.t / 7.0) + 4 * m.sin(self.t / 1.3)
        gpu = 44 + 24 * m.sin(self.t / 9.0 + 1.2) + 3 * m.sin(self.t / 1.7)
        return round(cpu, 1), round(gpu, 1)

    def close(self):
        pass


class GmWmiSensors:
    """读取固件传感器。固件写操作必须经过命令白名单。"""

    name = "固件通道"
    available = False

    #: 命令码（从反编译源码里读出来的常量）
    GET, SET = 64000, 64256
    CODE_TEMP = 512          # GetHardwareInformation()：a2=CPU温度 a3=GPU温度
    CODE_LED = 256           # 键盘灯命令，911X 上实测会影响键盘输入
    CODE_SUPPORT = 513       # GetSupportStatus()：a0>=262 才支持新模式协议
    CODE_SYSTMP = 519        # GetHardwareInformation2()：a2=系统温度
    CODE_FAN = 517           # 911X 上没有可用的固件风扇写入分支
    CODE_FAN_OWNER = 518
    CODE_MODE = 768          # SetPowerMode()：a2=0高性能 1游戏 2办公
    NATIVE_INSTANCE = r"ACPI\PNP0C14\0x1_0"

    def __init__(self, profile=None, *, io_lock=None):
        self._scope = None
        self._query = None
        self._last = (None,) * 6
        self.profile = profile if profile is not None else device_profile()
        self._lock = io_lock if io_lock is not None else threading.RLock()
        self._last_exchange = 0.0
        self._last_write = False
        self.native_sku = None
        self.native_protocol = None
        self.native_verified = False
        self._identity_prefix = None
        if not self.profile.firmware_reads:
            return
        try:
            import clr                      # pythonnet；和 LHM 用的是同一套
            clr.AddReference("System.Management")
            from System import TimeSpan
            from System.Management import (EnumerationOptions, ManagementObjectSearcher,
                                           ManagementScope, PutOptions, SelectQuery)
            self._searcher_cls = ManagementObjectSearcher
            self._scope = ManagementScope("root\\wmi")
            self._query = SelectQuery("RW_GMWMI")
            self._enumeration = EnumerationOptions()
            self._put_options = PutOptions()
            self._enumeration.Timeout = self._put_options.Timeout = TimeSpan.FromSeconds(2)
            initial = self._read_raw()
            if initial is None:
                return
            if self.profile.uses_native_wmi:
                initial[0].Dispose()
            self.available = True
        except Exception:
            Log.write("[gmwmi] 不可用（这台机器没有这条通道或 pythonnet 不支持）")

    # ---------- 底层：一次 固件通道 往返 ----------
    def _read_raw(self):
        native = self.profile.uses_native_wmi
        try:
            if native:
                search = self._searcher_cls(self._scope, self._query, self._enumeration)
                try:
                    collection = search.Get()
                    en = collection.GetEnumerator()
                    try:
                        while en.MoveNext():
                            obj = en.Current
                            accepted = False
                            try:
                                if str(obj["InstanceName"]).casefold() == self.NATIVE_INSTANCE.casefold():
                                    buf = [int(x) for x in obj["BufferBytes"]]
                                    accepted = len(buf) == 32
                                    if accepted:
                                        return obj, buf
                            finally:
                                if not accepted:
                                    obj.Dispose()
                    finally:
                        en.Dispose()
                        collection.Dispose()
                    return None
                finally:
                    search.Dispose()
            col = self._searcher_cls(self._scope, self._query).Get()
            en = col.GetEnumerator()
            if not en.MoveNext():
                return None
            return en.Current, [int(x) for x in en.Current["BufferBytes"]]
        except Exception:
            return None

    def _smi(self, code: int, a2=0, a3=0, a4=0, a5=0, a6=0, write=False):
        """调用固件命令。写入需要显式启用，且命中命令白名单。"""
        if not self.available:
            return None
        native = self.profile.uses_native_wmi
        allowed = (self._can_write(code, a2) if write else
                   code in self.profile.firmware_reads and code != self.CODE_LED)
        if not allowed:
            Log.write(f"[gmwmi] 当前档案拒绝{'写入' if write else '读取'}命令 {code}")
            return None
        try:
            from System import Array, Byte
            b = bytearray(32)
            b[0:2] = (self.SET if write else self.GET).to_bytes(2, "little")
            b[2:4] = code.to_bytes(2, "little")
            b[4:8] = a2.to_bytes(4, "little")
            b[8:12] = a3.to_bytes(4, "little")
            b[12:16] = a4.to_bytes(4, "little")
            b[16:20] = a5.to_bytes(4, "little")
            b[20:24] = a6.to_bytes(4, "little")
            direction = "写入" if write else "读取"
            with self._lock, ec_activity.track(f"固件 WMI {direction} · 命令 {code}") as operation:
                if native:
                    gap = 0.2 if write or self._last_write else 0.05
                    time.sleep(max(0, gap - (time.monotonic() - self._last_exchange)))
                obj, _buf = self._read_raw() or (None, None)
                if obj is None:
                    operation.result = "未获得 WMI 对象"
                    return None
                try:
                    obj.SetPropertyValue("BufferBytes", Array[Byte](list(b)))
                    if native:
                        obj.Put(self._put_options)
                    else:
                        obj.Put()
                    response, buf = self._read_raw() or (None, None)
                    if native and response is not None:
                        response.Dispose()
                finally:
                    if native:
                        self._last_exchange = time.monotonic()
                        self._last_write = write
                        obj.Dispose()
                operation.result = "收到响应" if buf is not None else "无响应数据"
            return buf
        except Exception:
            Log.exception("gmwmi._smi")
            return None

    @property
    def can_set_power_mode(self):
        if not self.available or self.CODE_MODE not in self.profile.firmware_writes:
            return False
        if not self.profile.uses_native_wmi:
            return True
        identity = self.profile.register_firmware_identity
        return (self.native_verified and identity is not None
                and (self.native_sku, self.native_protocol) == identity)

    def _can_write(self, code, value):
        if code not in self.profile.firmware_writes:
            return False
        if code == self.CODE_MODE:
            return value in (0, 1, 2) and self.can_set_power_mode
        if code == self.CODE_LED and value not in dict(self.profile.light_zones):
            return False
        return (self.profile.uses_native_wmi and self.native_verified
                and code in (self.CODE_FAN, self.CODE_FAN_OWNER, self.CODE_LED))

    def support_new_power_mode(self):
        buf = self._smi(self.CODE_SUPPORT)
        if not buf or len(buf) < 4:
            return None
        protocol = self._u32(buf, 0) & 0xFFFF
        return protocol if 0 < protocol < self.GET else None

    def read_power_mode(self):
        # DAT2 应由固件覆盖。用无效档位排除原样回显的请求。
        frame = self._smi(self.CODE_MODE, a2=0xFFFFFFFF)
        if self._native_reply(self.CODE_MODE, frame, require_echo=True):
            mode = self._u32(frame, 4)
            if mode in (0, 1, 2):
                return mode
        return None

    def set_power_mode(self, mode: int):
        if not self._can_write(self.CODE_MODE, mode):
            return False, "固件档案或档位校验未通过。"
        with self._lock:
            before = self.read_power_mode()
            if before is None:
                return False, "未能读出当前固件档位，已取消写入。"
            if before == mode:
                return True, ""
            self._smi(self.CODE_MODE, a2=mode, write=True)
            actual = self.read_power_mode()
        Log.write(f"[perfmode] 固件档位切换前={before} 目标={mode} 读回={actual}")
        if actual is None:
            return False, "切换后未能读回固件档位。"
        if actual != mode:
            return False, f"固件仍处于档位 {actual}，目标档位为 {mode}。"
        return True, ""

    @staticmethod
    def _u32(buf, off):
        return int.from_bytes(bytes(buf[off:off + 4]), "little") & 0xFFFFFFFF

    def _native_reply(self, code, buf, *, require_echo=False):
        if buf is None or len(buf) != 32 or not any(buf):
            return False
        group = int.from_bytes(bytes(buf[:2]), "little")
        echoed = group == self.GET and int.from_bytes(bytes(buf[2:4]), "little") == code
        return echoed or (not require_echo and group not in (self.GET, self.SET))

    def _native_frame(self, code, end):
        # SKU 和 OMCC 的部分固件版本不回显命令。同一值连读两次，排除不同命令的回显。
        with self._lock:
            first = self._smi(code)
            if not self._native_reply(code, first):
                return None
            second = self._smi(code)
            if self._native_reply(code, second) and first[:end] == second[:end]:
                return second
        return None

    def verify_native(self):
        self.native_sku = self.native_protocol = None
        self.native_verified = False
        self._identity_prefix = None
        if not self.available:
            return False, "未找到档案要求的 RW_GMWMI 实例"
        frame = self._native_frame(self.CODE_SUPPORT, 8)
        if frame is None:
            return False, "未取得稳定的固件身份回帧"
        sku = self._u32(frame, 4)
        protocol = int.from_bytes(bytes(frame[:2]), "little")
        if self.profile.probe_firmware_identity and not (0 < sku <= 0xFF and 0 < protocol < self.GET):
            return False, "固件身份回帧缺少有效的 SKU 或协议版本"
        if self.profile.probe_firmware_identity:
            self._identity_prefix = frame[:20]
        self.native_sku = sku
        if 0 < protocol < self.GET:
            self.native_protocol = protocol
        if self.profile.native_skus and sku not in self.profile.native_skus:
            return False, f"固件 SKU 0x{sku:02X}，未通过此机型的档案校验"
        if any(temp is None for temp in self.read_all()[:2]):
            return False, "已读取固件身份，固件温度自检失败"
        self.native_verified = True
        return True, f"固件监控已就绪 · SKU 0x{sku:02X}"

    def fan_owner(self):
        frame = self._native_frame(self.CODE_FAN_OWNER, 8)
        return self._u32(frame, 4) if frame is not None else None

    def set_fan_owner(self, owner):
        return (self._native_write(self.CODE_FAN_OWNER, a2=owner)
                and self.fan_owner() == owner)

    def write_native_fans(self, cpu, gpu, system):
        return self._native_write(self.CODE_FAN, a2=cpu, a3=gpu, a4=system)

    def set_light_color(self, zone, rgb):
        red, green, blue = rgb
        color = blue | green << 8 | red << 16 | 0x12 << 24
        return self._native_write(self.CODE_LED, a2=zone, a3=color)

    def _native_write(self, code, **arguments):
        frame = self._smi(code, write=True, **arguments)
        if frame is None or len(frame) != 32:
            return False
        group = int.from_bytes(bytes(frame[:2]), "little")
        if group not in (self.GET, self.SET):
            return True
        return group == self.SET and int.from_bytes(bytes(frame[2:4]), "little") == code

    # ---------- 对外 ----------
    def read_all(self):
        """返回温度与转速。原生风扇控制只接受当前帧。"""
        buf = self._smi(self.CODE_TEMP)
        native = self.profile.uses_native_wmi
        if native and not self._native_reply(
                self.CODE_TEMP, buf, require_echo=not self.profile.probe_firmware_identity):
            return (None,) * 6
        if not buf or len(buf) < 24:
            return self._last
        if self._identity_prefix is not None and buf[:20] == self._identity_prefix:
            return (None,) * 6
        cpu = self._u32(buf, 4) or None
        gpu = self._u32(buf, 8) or None
        f1 = self._u32(buf, 12) or None
        f2 = self._u32(buf, 16) or None
        f3 = None
        if self.native_verified and self.profile.fan_count == 3:
            system = self._smi(self.CODE_SYSTMP)
            if self._native_reply(self.CODE_SYSTMP, system, require_echo=True):
                f3 = self._u32(system, 8) & 0xFFFF
        # 越界就当成读失败，别把垃圾当温度喂给曲线
        if cpu is not None and not (0 < cpu < 150):
            cpu = None
        if gpu is not None and not (0 < gpu < 150):
            gpu = None
        f1 = f1 if f1 and 0 < f1 < 20000 else None
        f2 = f2 if f2 and 0 < f2 < 20000 else None
        f3 = f3 if f3 is not None and 0 <= f3 < 20000 else None
        sample = cpu, gpu, f1, f2, f3, None
        if native:
            return sample
        if cpu is not None or gpu is not None:
            self._last = sample
        return self._last

    def read(self):
        """和 LHMSensors 同一个接口：返回 (cpu温度, gpu温度)。"""
        cpu, gpu = self.read_all()[0:2]
        return cpu, gpu

    def led_get(self):
        return None

    def close(self):
        pass


class SensorsProxy:
    """优先用固件温度，保留备用传感器。"""

    def __init__(self, primary, fallback, *, fallback_factory=None):
        self.primary = primary
        self.fallback = fallback
        self._fallback_factory = fallback_factory
        self.available = True
        self.firmware_temperatures_ready = False

    @property
    def name(self) -> str:
        if self.primary is not None and self.primary.available:
            return self.primary.name
        return getattr(self.fallback, "name", "无传感器")

    def read(self):
        return self.read_sample()[0]

    def read_sample(self):
        fans = (None, None, None)
        cpu = gpu = None
        if self.primary is not None and self.primary.available:
            snapshot = self.primary.read_all()
            cpu, gpu = snapshot[:2]
            fans = (snapshot + fans)[2:5]
        self.firmware_temperatures_ready = cpu is not None and gpu is not None
        if self.firmware_temperatures_ready:
            return (cpu, gpu), fans
        if self._fallback_factory is not None:
            self.fallback = self._fallback_factory()
            self._fallback_factory = None
        backup_cpu, backup_gpu = self.fallback.read()
        return (backup_cpu if cpu is None else cpu, backup_gpu if gpu is None else gpu), fans

    def read_fans(self):
        """风扇转速。返回 (风扇1, 风扇2, 风扇3) —— 第三个读不到就是 None。

        ★ 按机型能力 ★
        双风扇机型 a6 恒为 0；三风扇机型第三个才非 0。
        调用方拿 f3 判断要不要显示。
        """
        try:
            if self.primary is not None and self.primary.available:
                r = self.primary.read_all()
                return r[2] if len(r) > 2 else None, \
                       r[3] if len(r) > 3 else None, \
                       r[4] if len(r) > 4 else None
        except Exception:
            pass
        return None, None, None

    def led_get(self):
        """读键盘灯颜色。不支持就返回 None。"""
        try:
            if self.primary is not None and self.primary.available:
                return self.primary.led_get()
        except Exception:
            pass
        return None

    def close(self):
        for s in (self.primary, self.fallback):
            try:
                if s is not None:
                    s.close()
            except Exception:
                pass


# 4.6 GPU 频率 / 功耗 —— 直调 NVML，不加载 .NET
#: NVML 返回码：0 = 成功，其余都不是
NVML_SUCCESS = 0
#: 时钟类型（nvmlClockType_t）
NVML_CLOCK_GRAPHICS = 0
NVML_CLOCK_MEM = 2
#: 温度传感器（nvmlTemperatureSensors_t）
NVML_TEMPERATURE_GPU = 0


# 4.5 内存占用 —— GlobalMemoryStatusEx，零依赖
class _MemoryStatusEx(ctypes.Structure):
    """MEMORYSTATUSEX —— GlobalMemoryStatusEx 的结构体。

    ★ 字段顺序和类型必须和 Windows 头文件一致 ★
    这个结构体是"调用方填 dwLength、系统填其余"的老式 API，
    少一个字段或类型写错都会读出垃圾数（或者直接失败）。
    """
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


_SSD_T_CACHE = [0.0, None]        # [上次取值时刻, 温度C]
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
#: 程序启动时刻 —— "本次运行"的 EC 事件统计从这个时间开始算。
_APP_START_TS = time.time()


def ec_tick(label: str) -> None:
    """记一条"启动时间线"：距进程启动多少毫秒时碰了 EC。

    ★ 为什么需要它 ★
    每次启动后 1~2 分钟内必定冒出「1 次事件 13 + 4~5 次事件 15」这样一簇，
    而且删掉 caps 探测（6 次 SMI）之后**一簇都没少** —— 说明罪魁是启动
    流程里几个**挨得太近**的 EC 请求：1 秒内连发几条，8051 的串行队列
    被打满，整簇一起超时。Windows 事件日志分不出是谁，所以这里主动打点，
    每个动作一行带毫秒时间戳，下次开机扫一遍就知道哪几条挤在一起。
    """
    try:
        ms = (time.time() - _APP_START_TS) * 1000.0
        Log.write(f"[timeline] +{ms:8.0f} ms  {label}")
    except Exception:
        pass


def ssd_temp_c(min_interval_s: float = 60.0):
    """硬盘温度后端暂未实现。"""
    return None


_ACPI_TZ_CACHE = [0.0, None]      # [上次取值时刻, 温度C]


def acpi_thermal_zone_c(min_interval_s: float = 300.0):
    """低频缓存 ACPI 热区温度，限制对 EC 的读取压力。"""
    import time as _tm
    now = _tm.time()
    if _ACPI_TZ_CACHE[1] is not None and now - _ACPI_TZ_CACHE[0] < min_interval_s:
        return _ACPI_TZ_CACHE[1]
    val = None
    # ★ 走已经加载好的 .NET（pythonnet），不起任何子进程 ★
    # GmWmiSensors 为了读固件通道已经 import clr 了，这里复用同一个 CLR，
    # 只多一条 WMI 查询（不进则退，失败就返回 None）。
    # 比"每 30 秒起一个 powershell"好得多：不闪窗口、不产生进程、不吃
    # CPU 尖峰，内存也只多几百 KB。
    try:
        import clr                                   # noqa: F401
        clr.AddReference("System.Management")
        from System.Management import (ManagementObjectSearcher,
                                       ManagementScope, SelectQuery)
        scope = ManagementScope("root\\wmi")
        q = SelectQuery("MSAcpi_ThermalZoneTemperature")
        col = ManagementObjectSearcher(scope, q).Get()
        enum = col.GetEnumerator()
        if enum.MoveNext():
            # CurrentTemperature 单位是 0.1K（开尔文×10）
            k10 = float(enum.Current["CurrentTemperature"])
            val = round(k10 / 10.0 - 273.15, 1)
    except Exception:
        val = None
    _ACPI_TZ_CACHE[0] = now
    _ACPI_TZ_CACHE[1] = val
    return val


def mem_status():
    """内存占用：**物理 / 提交 / 虚拟** 三组分开返回；读不到返回 None。

    ★ 零依赖 ★ 和 CPU 功耗那次一样 —— Windows 自带 API，ctypes 直接调，
    不加载 .NET、不加任何包。

    ★ 三个"内存"根本不是一回事，混在一起显示会误导人 ★
      物理 ullTotalPhys      —— 主板上插的容量
      提交 ullTotalPageFile  —— 物理 + 页面文件，即任务管理器里的"提交大小"
      虚拟 ullTotalVirtual   —— **当前进程**能用的虚拟地址空间上限
    前两个反映整机，第三个只对进程自己有意义 —— 所以必须分开列。

    返回 dict：
      phys_used/phys_total/phys_pct    物理
      page_used/page_total/page_pct    提交（含页面文件）
      virt_used/virt_total/virt_pct    进程虚拟地址
      load_pct                         系统报告的整体负载
    """
    try:
        fn = ctypes.windll.kernel32.GlobalMemoryStatusEx
    except Exception:
        return None
    try:
        st = _MemoryStatusEx()
        st.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if not fn(ctypes.byref(st)):
            return None

        def part(total, avail):
            total, avail = int(total), int(avail)
            used = max(0, total - avail)
            return used, total, ((used / total * 100.0) if total else 0.0)

        pu, pt, pp = part(st.ullTotalPhys, st.ullAvailPhys)
        gu, gt, gp = part(st.ullTotalPageFile, st.ullAvailPageFile)
        vu, vt, vp = part(st.ullTotalVirtual, st.ullAvailVirtual)
        return {
            "phys_used": pu, "phys_total": pt, "phys_pct": pp,
            "page_used": gu, "page_total": gt, "page_pct": gp,
            "virt_used": vu, "virt_total": vt, "virt_pct": vp,
            "load_pct": float(st.dwMemoryLoad),
        }
    except Exception:
        Log.exception("mem_status")
        return None


def fmt_bytes(n) -> str:
    """把字节数写成人类看得懂的形式（1024 进制，一位小数）。"""
    try:
        n = float(n)
    except Exception:
        return "--"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024.0
    return "--"


class _PerformanceInformation(ctypes.Structure):
    """PERFORMANCE_INFORMATION —— GetPerformanceInfo 的结构体。

    ★ 所有 *_Total / *Available 字段的单位都是"页"，不是字节 ★
    要乘上系统页大小（GetSystemInfo 的 dwPageSize，一般是 4096）才是字节。
    这一点特别容易搞错 —— 直接当字节用会得到小得离谱的数。
    """
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("CommitTotal", ctypes.c_size_t),
        ("CommitLimit", ctypes.c_size_t),
        ("CommitPeak", ctypes.c_size_t),
        ("PhysicalTotal", ctypes.c_size_t),
        ("PhysicalAvailable", ctypes.c_size_t),
        ("SystemCache", ctypes.c_size_t),
        ("KernelTotal", ctypes.c_size_t),
        ("KernelPaged", ctypes.c_size_t),
        ("KernelNonpaged", ctypes.c_size_t),
        ("PageSize", ctypes.c_size_t),
        ("HandleCount", ctypes.c_ulong),
        ("ProcessCount", ctypes.c_ulong),
        ("ThreadCount", ctypes.c_ulong),
    ]


def _page_bytes() -> int:
    """系统页大小（字节）。拿不到就退回 4096。"""
    try:
        class _SI(ctypes.Structure):
            _fields_ = [("wProcessorArchitecture", ctypes.c_ushort),
                        ("wReserved", ctypes.c_ushort),
                        ("dwPageSize", ctypes.c_ulong),
                        ("lpMinimumApplicationAddress", ctypes.c_void_p),
                        ("lpMaximumApplicationAddress", ctypes.c_void_p),
                        ("dwActiveProcessorMask", ctypes.c_void_p),
                        ("dwNumberOfProcessors", ctypes.c_ulong),
                        ("dwProcessorType", ctypes.c_ulong),
                        ("dwAllocationGranularity", ctypes.c_ulong),
                        ("wProcessorLevel", ctypes.c_ushort),
                        ("wProcessorRevision", ctypes.c_ushort)]
        si = _SI()
        ctypes.windll.kernel32.GetSystemInfo(ctypes.byref(si))
        return int(si.dwPageSize) or 4096
    except Exception:
        return 4096


def pagefile_status():
    """读取分页文件和系统提交量。"""
    try:
        fn = ctypes.windll.psapi.GetPerformanceInfo
    except Exception:
        try:
            fn = ctypes.windll.kernel32.K32GetPerformanceInfo
        except Exception:
            return None
    try:
        pi = _PerformanceInformation()
        pi.cb = ctypes.sizeof(_PerformanceInformation)
        if not fn(ctypes.byref(pi), pi.cb):
            return None
        ps = _page_bytes()

        def b(pages):
            return int(pages) * ps

        phys_total = b(pi.PhysicalTotal)
        phys_avail = b(pi.PhysicalAvailable)
        commit_total = b(pi.CommitTotal)
        commit_limit = b(pi.CommitLimit)
        phys_used = max(0, phys_total - phys_avail)

        # ★ 页面文件的大小**不能**从某个字段直接读 ★
        # 这个结构体里那个 PageSize 是"一页多少字节"（本机 4096），
        # 不是"页面文件多大" —— 我第一版就栽在这儿：
        # 把 PageSize 当页数再乘一次页大小，算出 16777216 字节（16 MB）
        # 这种荒唐数（= 4096 × 4096）。数字小得离谱就是它错了。
        #
        # 正确做法是**推算**，这也正是任务管理器那几行的来源：
        #     页面文件大小 = 提交上限 − 物理总量
        #     页面文件已用 = 已提交   − 物理已用
        pf_total = max(0, commit_limit - phys_total)
        pf_used = max(0, commit_total - phys_used)

        return {
            "pagefile_total": pf_total,
            "pagefile_used": pf_used,
            "pagefile_pct": ((pf_used / pf_total * 100.0) if pf_total else 0.0),
            "commit_total": commit_total,
            "commit_limit": commit_limit,
            "commit_peak": b(pi.CommitPeak),
            "phys_total": phys_total,
            "phys_avail": phys_avail,
            "phys_used": phys_used,
            "cache": b(pi.SystemCache),
            "page_size": ps,
            "handles": int(pi.HandleCount),
            "processes": int(pi.ProcessCount),
            "threads": int(pi.ThreadCount),
        }
    except Exception:
        Log.exception("pagefile_status")
        return None


# 4.55 磁盘 —— 盘符 / 类型 / 容量；外接靠 GetDriveTypeW 区分，零依赖
#: GetDriveTypeW 的返回值
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5

#: 盘符 -> {"label","fs","total","free"}。★ 见 disk_list() 里为什么要有缓存 ★
_DISK_CACHE: dict = {}


def disk_list(deep: bool = False) -> list:
    """枚举当前盘符，首次读取或显式刷新时查询卷详情。"""
    try:
        buf = ctypes.create_unicode_buffer(512)
        n = ctypes.windll.kernel32.GetLogicalDriveStringsW(511, buf)
        if not n:
            return []
        roots = [r for r in buf[:n].split("\x00") if r.strip()]
    except Exception:
        Log.exception("disk_list/roots")
        return []

    if deep:
        _DISK_CACHE.clear()

    out = []
    for root in roots:
        try:
            dtype = int(ctypes.windll.kernel32.GetDriveTypeW(root))
        except Exception:
            continue
        info = _DISK_CACHE.get(root)
        if info is None:
            # ★ 只在第一次碰到这个盘符时做贵查询 ★
            info = _disk_probe(root)
            _DISK_CACHE[root] = info
        d = dict(info)
        d["root"] = root
        d["type"] = dtype
        d["external"] = (dtype == DRIVE_REMOVABLE)
        d["network"] = (dtype == DRIVE_REMOTE)
        out.append(d)

    # 拔掉的盘：清掉缓存，免得字典一直长
    alive = {r for r in roots}
    for k in [k for k in _DISK_CACHE if k not in alive]:
        _DISK_CACHE.pop(k, None)
    return out


def _disk_probe(root: str) -> dict:
    """查一个盘的卷标 / 文件系统 / 容量。**可能慢**，所以只调一次。"""
    info = {"label": "", "fs": "", "total": 0, "free": 0}
    try:
        vol = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        serial = ctypes.c_ulong(0)
        maxlen = ctypes.c_ulong(0)
        flags = ctypes.c_ulong(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            root, vol, 260, ctypes.byref(serial), ctypes.byref(maxlen),
            ctypes.byref(flags), fs, 260)
        if ok:
            info["label"] = vol.value or ""
            info["fs"] = fs.value or ""
    except Exception:
        Log.exception("disk_probe/volume")
    try:
        free_avail = ctypes.c_ulonglong(0)
        total = ctypes.c_ulonglong(0)
        total_free = ctypes.c_ulonglong(0)
        if ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                root, ctypes.byref(free_avail), ctypes.byref(total),
                ctypes.byref(total_free)):
            info["total"] = int(total.value)
            info["free"] = int(free_avail.value)
    except Exception:
        Log.exception("disk_probe/space")
    return info


def disk_kind(d: dict) -> str:
    if d.get("network"):
        return "网络"
    if d.get("external"):
        return "外接"
    return "光驱" if d.get("type") == DRIVE_CDROM else "本地"


def fmt_disk_line(d: dict) -> str:
    """把一个盘写成一行短标签。"""
    root = str(d.get("root", "")).rstrip("\\")
    lab = d.get("label") or ""
    bits = [root, disk_kind(d)]
    if lab:
        bits.append(lab)
    if d.get("total"):
        bits.append(f"剩余 {fmt_bytes(d['free'])} / 共 {fmt_bytes(d['total'])}")
    return "  ".join(bits)


#: 风扇满速实测转速（强冷）= 100%。概览页和历史曲线图共用这一组，
#: 两处各自写一遍的话，百分比迟早会不一致。
#: 实测方法：按一次厂商的「一键强冷」，等转速稳定后读 fan_rpm1 / fan_rpm2。
#: 雷神 911X / 广达模具：扇1 5097、扇2 5061，取整成 5100 / 5060。
FAN_PEAK_RPM = (5100, 5060)          # (扇1/CPU, 扇2/GPU)


def fan_pct(ec_pct, rpm, idx):
    """风扇百分比：EC 有值就用 EC 的，没有就用 RPM 换算（强冷 = 100%）。

    ★ 为什么需要这个兜底 ★
    只读监控时 EC 跑自动档，那个百分比寄存器是 0xFF（"自动"）——
    根本没有百分比。而 RPM 一直有。不换算的话：
      · 概览页只能显示"自动"
      · 历史曲线图**画不出风扇线**（那两个字段是 None）
    用"强冷 = 100%"这个基准换算之后，两处都能看见风扇状态。
    """
    if ec_pct is not None:
        return ec_pct
    try:
        if rpm:
            return min(100.0, float(rpm) / FAN_PEAK_RPM[idx] * 100.0)
    except Exception:
        pass
    return None

def battery_csv_pair():
    battery = battery_status()
    if not battery or battery["no_battery"]:
        return None, None
    ac = battery["ac"]
    return battery["percent"], int(ac) if ac is not None else None


class _NvmlUtilization(ctypes.Structure):
    """nvmlUtilization_t —— GPU / 显存占用百分比。"""
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class NvmlGpu:
    """NVIDIA 显卡的实时时钟、功耗、占用。

    ★ 为什么不用 LHM ★
    频率和功耗本来也能让 LibreHardwareMonitor 读，但那要把整个 .NET
    运行时拉起来（约 +37 MB、启动多几百毫秒）。NVML 是 NVIDIA 显卡
    驱动**自带的纯 C 接口**，ctypes 直接调即可 —— 零依赖、几十毫秒，
    而且不额外占常驻内存。

    ★ 只管 NVIDIA ★
    AMD / Intel 核显走的是另外的接口（ADL / IGCL），本类不碰。
    不是 NVIDIA 就 available=False，上层显示成「—」，不影响别的功能。

    ★ 绝不抛异常 ★
    这个类只提供"锦上添花"的数据。任何一步失败都退化成读不到，
    不允许因为它把整个传感器链弄挂 —— 温度读不到会瞎控风扇。
    """

    def __init__(self):
        self.available = False
        self.name = "NVML"
        self._lib = None
        self._dev = ctypes.c_void_p(None)
        self._why = ""            # 读不到的原因，给日志和界面用
        try:
            self._load()
        except Exception:
            Log.exception("NvmlGpu/init")

    def _load(self):
        # nvml.dll 由 NVIDIA 驱动装在 System32，WinDLL 会自己找到。
        # 没有 NVIDIA 卡 / 驱动未装时这里就抛 OSError —— 属于正常情况。
        try:
            lib = ctypes.WinDLL("nvml.dll")
        except OSError as exc:
            self._why = f"没有 nvml.dll（{exc.__class__.__name__}）"
            return
        self._lib = lib

        # ★ 函数名有 v2 和非 v2 两代 ★
        # 新驱动只导出 nvmlInit_v2 / nvmlDeviceGetHandleByIndex_v2，
        # 老驱动只有不带后缀的。两个都试，谁在就用谁。
        def bind(*names):
            for n in names:
                fn = getattr(lib, n, None)
                if fn is not None:
                    return fn
            return None

        init = bind("nvmlInit_v2", "nvmlInit")
        if init is None:
            self._why = "nvml.dll 里没有 nvmlInit"
            return
        rc = init()
        if rc != NVML_SUCCESS:
            self._why = f"nvmlInit 返回 {rc}"
            return

        get_count = bind("nvmlDeviceGetCount_v2", "nvmlDeviceGetCount")
        get_handle = bind("nvmlDeviceGetHandleByIndex_v2",
                          "nvmlDeviceGetHandleByIndex")
        if get_handle is None:
            self._why = "nvml.dll 里没有取设备句柄的函数"
            return

        try:
            cnt = ctypes.c_uint(0)
            if get_count is not None:
                if get_count(ctypes.byref(cnt)) != NVML_SUCCESS or cnt.value <= 0:
                    self._why = "NVML 报告 0 块显卡"
                    return
            dev = ctypes.c_void_p()
            if get_handle(ctypes.c_uint(0), ctypes.byref(dev)) != NVML_SUCCESS:
                self._why = "取不到 0 号显卡句柄"
                return
            self._dev = dev
        except Exception:
            Log.exception("NvmlGpu/handle")
            self._why = "取句柄时异常"
            return

        # ---- 把要用的函数绑上签名 ----
        # 不设 argtypes/restype 的话，64 位指针会被截成 32 位 —— 必崩。
        def proto(name, argtypes, restype=ctypes.c_int):
            fn = getattr(lib, name, None)
            if fn is not None:
                fn.argtypes = argtypes
                fn.restype = restype
            return fn

        P = ctypes.c_void_p
        self._f_clock = proto("nvmlDeviceGetClockInfo",
                              [P, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)])
        self._f_power = proto("nvmlDeviceGetPowerUsage",
                              [P, ctypes.POINTER(ctypes.c_uint)])
        self._f_limit = proto("nvmlDeviceGetEnforcedPowerLimit",
                              [P, ctypes.POINTER(ctypes.c_uint)])
        self._f_temp = proto("nvmlDeviceGetTemperature",
                             [P, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)])
        # ★ 显存占用：「已用 / 总」 ★
        # 结构体和 _NvmlUtilization 一样由 NVML 定义，三个字段全是
        # unsigned long long（单位：字节）。就地声明，只给这一个函数用 ——
        # 这样不用去模块顶上另开一段，改动面最小。
        # 同一个 nvml.dll、同一个设备句柄，多读一次是几微秒，不影响轮询。
        class _NvmlMemory(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong),
                        ("free", ctypes.c_ulonglong),
                        ("used", ctypes.c_ulonglong)]
        self._mem_cls = _NvmlMemory          # 留个引用，免得被回收
        self._f_mem = proto("nvmlDeviceGetMemoryInfo",
                            [P, ctypes.POINTER(_NvmlMemory)])
        self._f_util = proto("nvmlDeviceGetUtilizationRates",
                             [P, ctypes.POINTER(_NvmlUtilization)])
        self.available = True
        Log.write("[sensors] NVML 可用，GPU 频率/功耗走它（不加载 .NET）")

    # ---------- 几个取数小工具 ----------
    def _u32(self, fn, *args):
        """调一个写单个 uint 的 NVML 函数，成功返回 int，否则 None。"""
        if fn is None:
            return None
        try:
            v = ctypes.c_uint(0)
            if fn(self._dev, *args, ctypes.byref(v)) != NVML_SUCCESS:
                return None
            return int(v.value)
        except Exception:
            return None

    # ---------- 对外接口（和别的传感器后端保持同一形状）----------
    def clocks(self):
        """(核心 MHz, 显存 MHz)，读不到就是 None。"""
        if not self.available:
            return None, None
        core = self._u32(self._f_clock, NVML_CLOCK_GRAPHICS)
        mem = self._u32(self._f_clock, NVML_CLOCK_MEM)
        return core, mem

    def power_usage(self):
        """GPU 实时功耗，单位瓦。"""
        if not self.available:
            return None
        mw = self._u32(self._f_power)
        return round(mw / 1000.0, 1) if mw is not None else None

    def power(self):
        """(当前功耗 W, 功耗上限 W)，单位瓦，读不到就是 None。

        NVML 给的是**毫瓦**，这里换算成瓦并保留一位小数。
        """
        if not self.available:
            return None, None
        watts = self.power_usage()
        lim = self._u32(self._f_limit)
        return watts, round(lim / 1000.0, 1) if lim is not None else None

    def utilization(self):
        """(GPU 占用 %, 显存占用 %)，读不到就是 None。"""
        if not self.available or self._f_util is None:
            return None, None
        try:
            u = _NvmlUtilization()
            if self._f_util(self._dev, ctypes.byref(u)) != NVML_SUCCESS:
                return None, None
            return int(u.gpu), int(u.memory)
        except Exception:
            return None, None

    def memory(self):
        """(显存已用, 显存总量)，单位字节；读不到就是 (None, None)。

        nvmlDeviceGetMemoryInfo 一次填三个 unsigned long long：
        total / free / used。这里只要 used 和 total —— 百分比由界面自己算，
        这一层不重复存一个能算出来的数。

        注意：NVML 的 used 是「总量 - 空闲」，含驱动自己预留的那部分，
        所以会比任务管理器里看到的略大一点。那是口径差别，不是读错。
        """
        if not self.available or self._f_mem is None:
            return None, None
        try:
            m = self._mem_cls()
            if self._f_mem(self._dev, ctypes.byref(m)) != NVML_SUCCESS:
                return None, None
            return int(m.used), int(m.total)
        except Exception:
            return None, None

    def temp(self):
        """GPU 温度 °C，读不到就是 None。"""
        if not self.available:
            return None
        return self._u32(self._f_temp, NVML_TEMPERATURE_GPU)

    def why_unavailable(self) -> str:
        return self._why

    def close(self):
        try:
            if self._lib is not None:
                fn = getattr(self._lib, "nvmlShutdown", None)
                if fn is not None:
                    fn()
        except Exception:
            pass
        self.available = False


#: NVML 单例。找不到显卡是常态，失败也只试一次，别每次轮询都重来。
_NVML_SINGLETON = None
_NVML_TRIED = False


def gpu_nvml():
    """取 NVML 单例；不可用返回 None。

    ★ 只尝试一次 ★
    没有 N 卡时每次轮询都去 WinDLL 一次是白费力气（而且会刷日志），
    所以失败也记下来，之后直接返回 None。
    """
    global _NVML_SINGLETON, _NVML_TRIED
    if not _NVML_TRIED:
        _NVML_TRIED = True
        try:
            g = NvmlGpu()
            if g.available:
                _NVML_SINGLETON = g
            else:
                Log.write(f"[sensors] NVML 不可用：{g.why_unavailable()}")
        except Exception:
            Log.exception("gpu_nvml")
    return _NVML_SINGLETON


# 4.7 CPU 频率 —— CallNtPowerInformation(ProcessorInformation)
#: POWER_INFORMATION_LEVEL::ProcessorInformation
_PI_PROCESSOR_INFORMATION = 11
#: GetActiveProcessorCount(ALL_PROCESSOR_GROUPS)
_ALL_PROCESSOR_GROUPS = 0xFFFF


class _ProcessorPowerInformation(ctypes.Structure):
    """PROCESSOR_POWER_INFORMATION —— 每个逻辑核一组。"""
    _fields_ = [("Number", ctypes.c_ulong),
                ("MaxMhz", ctypes.c_ulong),
                ("CurrentMhz", ctypes.c_ulong),
                ("MhzLimit", ctypes.c_ulong),
                ("MaxIdleState", ctypes.c_ulong),
                ("CurrentIdleState", ctypes.c_ulong)]


#: (CallNtPowerInformation, GetActiveProcessorCount) 的懒加载缓存；
#: 加载失败记成 False，之后不再重试。
_POWRPROF_CPU = None


def _powrprof_cpu():
    global _POWRPROF_CPU
    if _POWRPROF_CPU is None:
        try:
            lib = ctypes.WinDLL("powrprof")
            fn = lib.CallNtPowerInformation
            # 参数类型必须显式声明：OutputBuffer 是 64 位指针，
            # 默认按 int 传会被截断成 32 位 —— 那就直接写坏内存了。
            fn.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong,
                           ctypes.c_void_p, ctypes.c_ulong]
            fn.restype = ctypes.c_long
            k32 = ctypes.WinDLL("kernel32")
            k32.GetActiveProcessorCount.argtypes = [ctypes.c_ushort]
            k32.GetActiveProcessorCount.restype = ctypes.c_ulong
            _POWRPROF_CPU = (fn, k32)
        except Exception:
            Log.exception("_powrprof_cpu")
            _POWRPROF_CPU = False
    return _POWRPROF_CPU


def _cpu_nominal_mhz():
    """额定频率 MHz（= 上面 MaxMhz 那个数），读不到 None。"""
    pair = _powrprof_cpu()
    if not pair:
        return None
    fn, k32 = pair
    try:
        n = int(k32.GetActiveProcessorCount(_ALL_PROCESSOR_GROUPS))
        if n <= 0 or n > 1024:
            return None
        buf = (_ProcessorPowerInformation * n)()
        rc = fn(_PI_PROCESSOR_INFORMATION, None, 0,
                ctypes.byref(buf), ctypes.sizeof(buf))
        if rc != 0 or buf[0].MaxMhz == 0:
            return None
        mx = 0
        for i in range(n):
            mx = max(mx, int(buf[i].MaxMhz))
        return mx or None
    except Exception:
        Log.exception("_cpu_nominal_mhz")
        return None


#: PDH：性能计数器。% Processor Performance 是**相对额定频率**的百分比。
PDH_FMT_DOUBLE = 0x00000200
_PDH_LIB = None
_PDH_QUERY = None
_PDH_COUNTER = None


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    """PDH_FMT_COUNTERVALUE —— CStatus + 一个联合体。

    ★ 联合体这一层不能省 ★
    结构是 { DWORD CStatus; union { long; double; LONGLONG; ... } u; }。
    按 CStatus + double 直接平铺是**错的** —— 对齐后联合体在偏移 8，
    中间有 4 字节填充。少写这 4 字节会读到一个错位的 double。
    """
    class _U(ctypes.Union):
        _fields_ = [("longValue", ctypes.c_long),
                    ("doubleValue", ctypes.c_double),
                    ("largeValue", ctypes.c_longlong),
                    ("AnsiStringValue", ctypes.c_char_p),
                    ("WideStringValue", ctypes.c_wchar_p)]
    _anonymous_ = ("u",)
    _fields_ = [("CStatus", ctypes.c_ulong), ("u", _U)]


def _pdh_open():
    """开一次 PDH 查询并挂上计数器；成功返回 (lib, query, counter)。

    ★ 用 PdhAddEnglishCounterW ★
    中文 Windows 上的计数器名是中文的（"处理器信息"），
    带 English 的那个函数只认英文名，反而在任何语言下都通用。
    """
    global _PDH_LIB, _PDH_QUERY, _PDH_COUNTER
    if _PDH_LIB is False:
        return None
    if _PDH_LIB is not None and _PDH_COUNTER:
        return _PDH_LIB, _PDH_QUERY, _PDH_COUNTER
    try:
        lib = ctypes.WinDLL("pdh")
        P = ctypes.POINTER(ctypes.c_void_p)
        lib.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_size_t, P]
        lib.PdhOpenQueryW.restype = ctypes.c_ulong
        lib.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p,
                                              ctypes.c_wchar_p,
                                              ctypes.c_size_t, P]
        lib.PdhAddEnglishCounterW.restype = ctypes.c_ulong
        lib.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
        lib.PdhCollectQueryData.restype = ctypes.c_ulong
        lib.PdhGetFormattedCounterValue.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(_PDH_FMT_COUNTERVALUE)]
        lib.PdhGetFormattedCounterValue.restype = ctypes.c_ulong

        q = ctypes.c_void_p()
        if lib.PdhOpenQueryW(None, 0, ctypes.byref(q)) != 0:
            raise OSError("PdhOpenQueryW 失败")
        c = ctypes.c_void_p()
        # 用 _Total 而不是逐个核取最大：这个计数器本来就是按核给的，
        # _Total 已经是我们想要的那条曲线，且少绕一圈。
        path = r"\Processor Information(_Total)\% Processor Performance"
        if lib.PdhAddEnglishCounterW(q, path, 0, ctypes.byref(c)) != 0:
            raise OSError("PdhAddEnglishCounterW 失败（可能没有该计数器）")
        # 先采一次当基线 —— 差值型计数器第一次采不到值
        lib.PdhCollectQueryData(q)
        _PDH_LIB, _PDH_QUERY, _PDH_COUNTER = lib, q, c
        return lib, q, c
    except Exception:
        Log.exception("_pdh_open")
        _PDH_LIB = False
        return None


#: 上一次换算得到的**可信** CPU 频率（MHz）。
#: 作用：PDH 偶尔给出瞬时尖峰（换算成 5000~9000 MHz 那种），
#: 这里记住最后一个合理值，尖峰时沿用它，界面就不会闪 "--"。
_CPU_MHZ_LAST = [None]

#: 当前的频率上限（MHz）。初始为 None，第一次调用时按"额定 × 2.2"算出来；
#: 之后可以被 cpu_mhz() 自学习抬高 —— 见那里关于 13980HX/7945HX 的注释。
_CPU_MHZ_CAP = [None]

#: 连续超过上限的次数。达到 5 次就认为"不是尖峰，是这台机器真的这么快"，
#: 把上限抬高。单次超限会被丢弃，不会触发抬高。
_CPU_MHZ_OVER = [0]


def cpu_mhz():
    """读处理器频率，失败时退回最近一次有效值。"""
    nominal = _cpu_nominal_mhz()
    got = _pdh_open()
    if not got:
        return None, nominal
    lib, q, c = got
    try:
        if lib.PdhCollectQueryData(q) != 0:
            return None, nominal
        val = _PDH_FMT_COUNTERVALUE()
        typ = ctypes.c_ulong()
        rc = lib.PdhGetFormattedCounterValue(
            c, PDH_FMT_DOUBLE, ctypes.byref(typ), ctypes.byref(val))
        if rc != 0 or val.CStatus != 0:
            return None, nominal
        pct = float(val.doubleValue)
        # 合理区间兜底：低于 5% 或高于 400% 都当成读数异常
        if not (5.0 <= pct <= 400.0):
            return None, nominal
        if not nominal:
            return None, None
        mhz = nominal * pct / 100.0

        if _CPU_MHZ_CAP[0] is None:
            _CPU_MHZ_CAP[0] = min(6000.0, nominal * 2.2)
        _hard = 8000.0
        _cap = min(_hard, _CPU_MHZ_CAP[0])
        if mhz < 200.0 or mhz > _cap:
            _CPU_MHZ_OVER[0] += 1
            if _CPU_MHZ_OVER[0] >= 5 and mhz <= _hard:
                _CPU_MHZ_CAP[0] = min(_hard, mhz * 1.05)
                _CPU_MHZ_OVER[0] = 0
                Log.write(f"[cpu] 频率上限自动抬到 {_CPU_MHZ_CAP[0]:.0f} MHz"
                          f"（连续 5 次实测超过旧上限，说明这台机器睿频更高）")
            else:
                prev = _CPU_MHZ_LAST[0]
                return (prev if prev is not None else None), nominal
        else:
            _CPU_MHZ_OVER[0] = 0
        _CPU_MHZ_LAST[0] = int(round(mhz))
        return int(round(mhz)), nominal
    except Exception:
        Log.exception("cpu_mhz")
        return None, nominal


#: CPU 封装功耗：PDH 的 \Energy Meter(...PKG)\Power（Intel RAPL）。
#:
#: ★ 这是白拿的 ★
#: 本机实测，PDH 直接把 RAPL 暴露出来了：
#:     \Energy Meter(RAPL_Package0_PKG)\Power
#: 所以**不需要驱动、不需要 .NET、不需要那 37 MB** ——
#: 和 CPU 频率用的是同一条 pdh.dll 通道。
#: （原先判断"只能走 MSR + 签名驱动"是错的。）
#:
#: ★ 实例名不写死 ★
#: 先用 PdhExpandWildCardPathW 展开 \Energy Meter(*)\Power，
#: 再挑名字里带 PKG 的那个 —— 万一平台换了命名，这里还认得出来。
_PDH_POWER = None
_PDH_POWER_TRIED = False


def _pdh_power_open():
    """挂上 CPU 封装功耗的计数器，成功返回 (lib, query, counter)。"""
    global _PDH_POWER, _PDH_POWER_TRIED
    if _PDH_POWER_TRIED:
        return _PDH_POWER
    _PDH_POWER_TRIED = True
    try:
        lib = ctypes.WinDLL("pdh")
        P = ctypes.POINTER(ctypes.c_void_p)
        lib.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_size_t, P]
        lib.PdhOpenQueryW.restype = ctypes.c_ulong
        lib.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p,
                                              ctypes.c_wchar_p,
                                              ctypes.c_size_t, P]
        lib.PdhAddEnglishCounterW.restype = ctypes.c_ulong
        lib.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
        lib.PdhCollectQueryData.restype = ctypes.c_ulong
        lib.PdhGetFormattedCounterValue.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(_PDH_FMT_COUNTERVALUE)]
        lib.PdhGetFormattedCounterValue.restype = ctypes.c_ulong
        exp = lib.PdhExpandWildCardPathW
        exp.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                        ctypes.POINTER(ctypes.c_ulong), ctypes.c_ulong]
        exp.restype = ctypes.c_ulong

        # ① 展开通配，找 PKG 那个实例
        size = ctypes.c_ulong(0)
        exp(None, r"\Energy Meter(*)\Power", None, ctypes.byref(size), 0)
        if size.value <= 0:
            Log.write("[power] PDH 里没有 Energy Meter，CPU 功耗读不到")
            return None
        buf = ctypes.create_unicode_buffer(size.value)
        if exp(None, r"\Energy Meter(*)\Power", buf,
               ctypes.byref(size), 0) != 0:
            return None
        paths = [x for x in buf[:size.value].split("\0") if x]
        pick = ""
        for p in paths:                       # 先找封装（PKG）
            if "_PKG" in p.upper():
                pick = p
                break
        if not pick:                          # 再退到总计
            for p in paths:
                if "_TOTAL" in p.upper():
                    pick = p
                    break
        if not pick:
            Log.write(f"[power] Energy Meter 里没有 PKG 实例：{paths}")
            return None

        # ② 挂上去
        q = ctypes.c_void_p()
        if lib.PdhOpenQueryW(None, 0, ctypes.byref(q)) != 0:
            return None
        c = ctypes.c_void_p()
        if lib.PdhAddEnglishCounterW(q, pick, 0, ctypes.byref(c)) != 0:
            return None
        lib.PdhCollectQueryData(q)            # 采一次当基线（差值型计数器）
        _PDH_POWER = (lib, q, c)
        Log.write(f"[power] CPU 功耗走 PDH：{pick}")
        return _PDH_POWER
    except Exception:
        Log.exception("_pdh_power_open")
        return None


def cpu_power_w():
    """CPU 封装功耗（瓦），读不到返回 None。"""
    got = _pdh_power_open()
    if not got:
        return None
    lib, q, c = got
    try:
        if lib.PdhCollectQueryData(q) != 0:
            return None
        val = _PDH_FMT_COUNTERVALUE()
        typ = ctypes.c_ulong()
        if lib.PdhGetFormattedCounterValue(
                c, PDH_FMT_DOUBLE, ctypes.byref(typ),
                ctypes.byref(val)) != 0:
            return None
        if val.CStatus != 0:
            return None
        # ★ 这个计数器的单位是毫瓦，不是瓦 ★
        # 实测空载读到 7500~11000 —— 也就是 7.5~11 W，正是一颗笔记本
        # CPU 封装空载的样子。
        # 我原先按"瓦"处理，于是 10948 被下面那道 0~300W 的合理性检查
        # 当成读数异常丢掉 —— **这才是"一直读不到"的真正原因**，
        # 和计数器路径、机器名前缀、采样间隔都没关系
        # （逐步诊断里每个 rc 都是 0x00000000）。
        w = float(val.doubleValue) / 1000.0
        # 合理区间 0~300W：超出就是读数异常（刚开机 / 刚唤醒 / 第一次采）
        if not (0.0 <= w <= 300.0):
            return None
        return round(w, 1)
    except Exception:
        Log.exception("cpu_power_w")
        return None


def build_sensors(use_sim: bool = False, prefer_gmwmi: bool = True, native=None):
    """优先使用固件通道，初始化失败时回退到 LibreHardwareMonitor。"""
    if use_sim:
        return SimSensors()

    profile = device_profile()
    gm = None
    if native is not None and native.native_verified:
        gm = native
    elif prefer_gmwmi and not profile.uses_native_wmi and profile.firmware_reads:
        try:
            gm = GmWmiSensors()
            if gm.available:
                Log.write("[sensors] 用 固件通道读温度与风扇")
            else:
                gm = None
        except Exception:
            Log.exception("build_sensors/gmwmi")
            gm = None

    if gm is not None:
        return SensorsProxy(gm, NullSensors(), fallback_factory=lambda: _lhm_sensors(profile))
    fallback = _lhm_sensors(profile)
    return fallback if isinstance(fallback, NullSensors) else SensorsProxy(None, fallback)


def _lhm_sensors(profile):
    dll = find_asset("LibreHardwareMonitorLib.dll")
    if not dll:
        Log.write("[sensors] LibreHardwareMonitorLib.dll 未找到，进入只读监控")
        return NullSensors()
    try:
        s = LHMSensors(dll, read_motherboard=bool(profile.firmware_reads) and not profile.probe_firmware_identity)
        Log.write(f"[sensors] LHM ready: {dll}")
        return s
    except Exception:
        Log.exception("build_sensors")
        return NullSensors()
