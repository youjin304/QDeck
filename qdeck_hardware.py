"""Device profiles and readings from firmware and Windows sensors."""
from __future__ import annotations

import ctypes
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from functools import lru_cache

from qdeck_data import Log, find_asset
from qdeck_demo_display import demo_vga_generation
from qdeck_oem_profile import OemCapabilities, capabilities, installed_brand
from qdeck_ec_trace import ec_activity
from qdeck_power import battery_status
from qdeck_pnp import nvidia_disabled
from qdeck_sampling import Sample, sampler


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
    "NLZF": "广达 NLZF",
    "NLYA": "广达 NLYA",
    "NLY": "广达 NLY",
}

NL5_SKUS = frozenset({0x33, 0x35})
PLACEHOLDER_BOARDS = {"", "TYPE2PROJECTNAME", "DEFAULT STRING", "TO BE FILLED BY O.E.M."}


def _nl5_retail_alias(manufacturer, model, board):
    model = "".join(model.upper().split())
    board_alias = "".join(board.split())
    for vendor_pattern, model_pattern in (
        (r"\bCOLORFUL\b|七彩虹", r"(?:COLORFUL|七彩虹)?(?:隐星)?G16PRO(?:25)?"),
        (r"\bHASEE\b|神舟", r"(?:HASEE|神舟)?(?:战神)?T10PRO"),
    ):
        if (re.search(vendor_pattern, manufacturer, re.IGNORECASE)
                and re.fullmatch(model_pattern, model)
                and (board in PLACEHOLDER_BOARDS or re.fullmatch(model_pattern, board_alias))):
            return True
    return False


def demo_display_flow(native):
    return demo_vga_generation(getattr(native, "native_sku", None)) == "new"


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
    oem: OemCapabilities | None = None
    # Third-party observations only. Never take over on the strength of a saved config.
    trial_registers: bool = False

    @property
    def minimum_poll_ms(self) -> int:
        # Older register profiles allowed 4 s even before the 911X default changed.
        if self.fan_register_control:
            return 4000
        return self.default_poll_ms if self.uses_native_wmi or self.has_fan_control else 500

    @property
    def uses_native_wmi(self) -> bool:
        return bool(self.native_skus) or self.probe_firmware_identity

    @property
    def identity_only(self) -> bool:
        return self.probe_firmware_identity and self.firmware_reads == {GmWmiSensors.CODE_SUPPORT}

    @property
    def has_fan_control(self) -> bool:
        return self.fan_register_control or self.uses_native_fan_control

    @property
    def uses_native_fan_control(self) -> bool:
        return GmWmiSensors.CODE_FAN in self.firmware_writes

    @property
    def pawnio_eligible(self) -> bool:
        return (self.fan_register_control and not self.trial_registers and not self.uses_native_fan_control
                and self.oem is not None and self.oem.sku in (0x30, 0x31) and self.oem.protocol == 0x010D
                and self.name in ("雷神 911X · NLXB", "神舟 S8 · QNLXS"))

    @property
    def requires_session_arm(self) -> bool:
        return self.uses_native_fan_control or self.trial_registers

    def chassis_match(self, model: str, native=None, *, manufacturer="") -> tuple[str, str]:
        """Return the chassis label and the evidence used to select it."""
        model = "".join(model.upper().split())
        sku, protocol = firmware_identity_text(native)
        firmware_evidence = f"固件 SKU {sku}、协议 {protocol}" if sku and protocol else ""
        if self.trial_registers:
            if not self.oem:
                return "", f"{self.name} · 等待固件身份校验"
            return "广达 NLX", f"{self.name} · {firmware_evidence} · 第三方风扇档案"
        if self.oem:
            info = self.oem
            return f"广达 {info.family}", (
                f"SKU 0x{info.sku:02X} · 协议 0x{info.protocol:04X} · {info.fans} 风扇"
                + (" · Casper" if info.brand == "casper" else ""))
        board_family = QUANTA_CHASSIS_BY_BOARD.get(self.board)
        if board_family:
            reason = f"SMBIOS 主板型号 {self.board}"
            return board_family, f"{reason} · {firmware_evidence}" if firmware_evidence else reason
        if model == "QNLXS" and self.board in PLACEHOLDER_BOARDS:
            identity = (native.native_sku, native.native_protocol) if native else None
            if self.register_firmware_identity is not None and identity == self.register_firmware_identity:
                return QUANTA_CHASSIS_BY_BOARD["NLXB"], "QNLXS 搭配 SP122、EC 5.27，且固件回报 SKU 0x30 和协议 0x010D"
            if self.register_firmware_identity is None:
                return "", "已识别 QNLXS，当前 BIOS / EC 组合尚未登记"
            if identity is None or None in identity:
                return "", "已识别 QNLXS，等待固件 SKU 和协议回帧"
            return "", "QNLXS 固件回帧与已登记组合不符"

        if _nl5_retail_alias(manufacturer, model, self.board):
            if (firmware_evidence and native.native_sku in NL5_SKUS
                    and native.native_protocol >= 0x0200):
                return "广达 NL5", f"SMBIOS 厂商与商品型号吻合 · {firmware_evidence}"
            if firmware_evidence:
                return "", f"SMBIOS 指向 NL5，{firmware_evidence}未命中已验证的 NL5 组合"
            return "广达 NL5（按机型匹配）", "SMBIOS 厂商与商品型号吻合，待真机固件核对"
        return "", "主板型号和厂商 / 商品型号未命中已登记组合"

    @property
    def status(self) -> str:
        if self.trial_registers:
            return "双风扇上限 · 实验性 · 需本次手动接管" if self.fan_register_control else "等待固件身份校验"
        if self.oem and not self.fan_register_control:
            return "原厂自定义风扇 · 启动时核对固件" if self.oem.custom_fan else "固件监控 · 风扇由本机调度"
        if self.fan_register_control:
            if self.register_firmware_identity:
                return "双风扇寄存器档案 · 启动时核对固件"
            return "已匹配双风扇控制档案 · 键盘灯固件操作已禁用"
        if self.native_skus:
            return "原生 WMI 测试档案"
        if self.identity_only:
            return "读取固件身份 · 使用 Windows 监控"
        if self.probe_firmware_identity:
            return "仅监控 · 风扇由固件调度"
        if self.firmware_reads:
            return "使用固件监控 · 风扇由本机调度"
        return "当前机型与固件组合尚未验证，仅使用系统监控"


def _nlx_fan_profile(name, board, register_identity=None, *, default_poll_ms=4000) -> DeviceProfile:
    gm = GmWmiSensors
    return DeviceProfile(name, board, default_poll_ms=default_poll_ms,
                         firmware_reads=frozenset({gm.CODE_TEMP, gm.CODE_SUPPORT, gm.CODE_MODE}),
                         firmware_writes=frozenset({gm.CODE_MODE}), fan_register_control=True,
                         probe_firmware_identity=register_identity is not None,
                         register_firmware_identity=register_identity)


def _trial_nlx(name, board):
    # Discovery can only request identity. The confirmed profile is built below.
    return DeviceProfile(name, board, firmware_reads=frozenset({GmWmiSensors.CODE_SUPPORT}),
                         register_firmware_identity=(0x30, 0x010D),
                         probe_firmware_identity=True, trial_registers=True)


def match_device_profile(vendor, model, board, bios, ec, *, cpu="", graphics="") -> DeviceProfile:
    vendor, model, board, bios, ec = (str(value or "").strip().upper()
                                     for value in (vendor, model, board, bios, ec))
    gm = GmWmiSensors
    reads = frozenset({gm.CODE_TEMP, gm.CODE_SUPPORT})
    if (vendor == "COLORFUL" and model == "G15 24" and bios == "DQ121"
            and re.search(r"\b13620H\b", cpu, re.I)):
        return _trial_nlx("七彩虹 隐星 G15 24 · DQ121", board)
    if model == "QNLXS":
        if (vendor in {"HASEE", "HASEE COMPUTER", "神舟"} and bios == "SQ131"
                and re.search(r"\b12650H\b", cpu, re.I)
                and re.search(r"\bRTX\s+4060\b", graphics, re.I)):
            return _trial_nlx("神舟 QNLXS · SQ131", board)
        if (bios, ec) == ("SP122", "5.27"):
            return _nlx_fan_profile("神舟 S8 · QNLXS", board, (0x30, 0x010D))
        return DeviceProfile("广达 QNLXS", board, default_poll_ms=4000, firmware_reads=reads,
                             probe_firmware_identity=True)
    if vendor in {"THUNDEROBOT", "雷神"} and model == "911X" and board == "NLXB":
        if bios == "TP122" and ec == "5.27":
            return _nlx_fan_profile("雷神 911X · NLXB", board, default_poll_ms=5000)
        return DeviceProfile("雷神 911X · NLXB", board)
    if board in {"NLXB", "NL5", "NLZD"} or _nl5_retail_alias(vendor, model, board):
        return DeviceProfile(f"广达 {board}" if board in QUANTA_CHASSIS_BY_BOARD else "广达 NL5 候选",
                             board, firmware_reads=frozenset({gm.CODE_SUPPORT}),
                             probe_firmware_identity=True)
    if board in QUANTA_CHASSIS_BY_BOARD:
        return DeviceProfile(f"广达 {board}", board)
    return DeviceProfile("未匹配档案", board)


def firmware_profile(base, sku, protocol, brand):
    """Resolve capabilities separately from the legacy register wiring."""
    info = capabilities(sku, protocol, brand)
    gm = GmWmiSensors
    if info is None:
        return DeviceProfile("未识别固件", base.board)
    if base.trial_registers and not info.custom_fan:
        if brand == "casper" or base.register_firmware_identity != (sku, protocol):
            return DeviceProfile("固件身份不符 · 仅监控", base.board,
                                 firmware_reads=frozenset({gm.CODE_TEMP, gm.CODE_SUPPORT}),
                                 probe_firmware_identity=True, oem=info)
        return replace(base, oem=info, fan_register_control=True, native_skus=frozenset({sku}),
                       firmware_reads=frozenset({gm.CODE_TEMP, gm.CODE_SUPPORT}))
    if (base.fan_register_control and not info.custom_fan and brand != "casper"
            and sku in (0x30, 0x31) and protocol == 0x010D
            and base.register_firmware_identity in (None, (sku, protocol))):
        return replace(base, oem=info, probe_firmware_identity=True, native_skus=frozenset({sku}))

    # Explicitly exclude the NLXB / QNLXS keyboard bus even if firmware
    # advertises a backlit keyboard. This chassis has a known input failure.
    zones = () if base.board == "NLXB" or base.fan_register_control or base.trial_registers or "QNLXS" in base.name else info.zones
    reads = {gm.CODE_SUPPORT, gm.CODE_TEMP}
    writes = set()
    if info.custom_fan:
        reads.add(gm.CODE_FAN_OWNER)
        writes.update((gm.CODE_FAN_OWNER, gm.CODE_FAN))
    if info.fans == 3:
        reads.add(gm.CODE_SYSTMP)
    if protocol >= 0x0106:
        reads.add(gm.CODE_MODE)
        writes.add(gm.CODE_MODE)
    if zones:
        writes.add(gm.CODE_LED)
    return DeviceProfile(f"广达 {info.family} · SKU 0x{sku:02X}", base.board, 4000,
                         frozenset(reads), frozenset(writes), native_skus=frozenset({sku}),
                         fan_count=info.fans, light_zones=zones, probe_firmware_identity=True, oem=info)


@lru_cache(maxsize=1)
def _smbios_profile():
    firmware = smbios_bios_ec()
    identity = system_identity()
    bios = firmware.get("version")
    cpu, graphics = "", []
    if str(bios).strip().upper() in {"SQ131", "DQ121"}:
        cpu, graphics = diagnostic_hardware()
    return match_device_profile(*identity, bios, firmware.get("ec"), cpu=cpu, graphics=" ".join(graphics))


_session_profile = None


def device_profile() -> DeviceProfile:
    return _session_profile or _smbios_profile()


def identify_machine():
    """Called once, after obtaining the instance lock and before starting the tray or Qt monitor."""
    global _session_profile
    if _session_profile is not None:
        return _session_profile
    base = _smbios_profile()
    from qdeck_sampling import close_sampler
    gm = GmWmiSensors
    probe = DeviceProfile("固件识别", base.board, firmware_reads=frozenset({gm.CODE_SUPPORT}),
                          probe_firmware_identity=True)
    # The first host can only query 513 on the exact RW_GMWMI instance.
    # The session host must independently reproduce both values before use.
    try:
        sensor = gm(probe)
        frame = sensor._smi(gm.CODE_SUPPORT) if sensor.available else None
        if sensor._native_reply(gm.CODE_SUPPORT, frame):
            _session_profile = firmware_profile(base, gm._u32(frame, 4),
                                                int.from_bytes(frame[:2], "little"), installed_brand(*system_identity()[:2]))
        else:
            _session_profile = DeviceProfile("系统监控", base.board)
    except (OSError, ValueError, RuntimeError, ImportError):
        Log.exception("固件身份识别")
        _session_profile = DeviceProfile("系统监控", base.board)
    finally:
        close_sampler()
    return _session_profile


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




class NullSensors:
    name = "无传感器"
    available = False

    def read_frame(self, curves=None):
        return Sample()

    def read(self):
        return None, None

    def close(self):
        pass


class LHMSensors:
    name = "LibreHardwareMonitor"
    available = True

    def __init__(self, dll_path: str, *, read_motherboard=True):
        self.monitor = sampler(device_profile())
        self.monitor.request("open board" if read_motherboard else "open storage")
        self.extra = {}

    def read_frame(self, curves=None):
        frame = self.monitor.thermal("lhm", curves)
        self.extra = {key: value for key, value in (
            ("mb", frame.Board), ("sb", frame.Bridge), ("ssd", frame.Ssd)) if value is not None}
        return frame

    def read(self):
        frame = self.read_frame()
        return frame.Cpu, frame.Gpu

    def close(self):
        self.monitor.request("close")


class SimSensors:
    name = "模拟数据"
    available = True

    def __init__(self):
        self.simulator = sampler()

    def read_frame(self, curves=None):
        return self.simulator.thermal("simulate", curves)

    def read(self):
        frame = self.read_frame()
        return frame.Cpu, frame.Gpu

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
    # These nominal GET commands can change CMOS or EC state on legacy firmware.
    DISPLAY_COMMANDS = frozenset({0x0202, 0x0203})
    CODE_SYSTMP = 519        # GetHardwareInformation2()：a2=系统温度
    CODE_FAN = 517           # 911X 上没有可用的固件风扇写入分支
    CODE_FAN_OWNER = 518
    CODE_MODE = 768          # SetPowerMode()：a2=0高性能 1游戏 2办公
    NATIVE_INSTANCE = r"ACPI\PNP0C14\0x1_0"

    def __init__(self, profile=None, *, io_lock=None):
        self._reader = None
        self._last = None
        self.profile = profile if profile is not None else device_profile()
        self._lock = io_lock if io_lock is not None else threading.RLock()
        self._last_exchange = 0.0
        self._last_write = False
        self.native_sku = None
        self.native_protocol = None
        self.native_verified = False
        self.cpu_monitor_only = False
        self._identity_prefix = None
        if not self.profile.firmware_reads:
            return
        try:
            self._reader = sampler(self.profile)
            self.available = self._reader.request("probe") == "ready"
        except Exception:
            Log.exception("固件传感器初始化")

    def _smi(self, code: int, a2=0, a3=0, a4=0, a5=0, a6=0, write=False):
        """调用固件命令。写入需要显式启用，且命中命令白名单。"""
        if not self.available or code in self.DISPLAY_COMMANDS:
            return None
        native = self.profile.uses_native_wmi
        allowed = (self._can_write(code, a2) if write else
                   code in self.profile.firmware_reads and code != self.CODE_LED)
        if not allowed:
            Log.write(f"[gmwmi] 当前档案拒绝{'写入' if write else '读取'}命令 {code}")
            return None
        try:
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
                try:
                    self._reader = sampler(self.profile)
                    buf = self._reader.exchange(b)
                finally:
                    if native:
                        self._last_exchange = time.monotonic()
                        self._last_write = write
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
        if self.profile.oem:
            return self.native_verified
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
        self.cpu_monitor_only = False
        self._identity_prefix = None
        if not self.available:
            return False, "未找到档案要求的 RW_GMWMI 实例"
        frame = self._smi(self.CODE_SUPPORT) if self.profile.oem else self._native_frame(self.CODE_SUPPORT, 8)
        if self.profile.oem and (not self._native_reply(self.CODE_SUPPORT, frame)
                or self._u32(frame, 4) != self.profile.oem.sku
                or int.from_bytes(frame[:2], "little") != self.profile.oem.protocol):
            return False, "固件身份复核失败，仅使用系统监控"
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
        if self.profile.identity_only:
            return False, f"已读取固件身份 · SKU 0x{sku:02X}，使用 Windows 监控"
        cpu, gpu = self.read_all()[:2]
        if cpu is not None and nvidia_disabled():
            self.cpu_monitor_only = True
            return False, "启动时独显已禁用，仅监控。恢复独显后请重启 QDeck 以复核风扇通道。"
        if cpu is None or gpu is None:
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
    def read_frame(self, curves=None):
        buf = self._smi(self.CODE_TEMP)
        native = self.profile.uses_native_wmi
        if native and not self._native_reply(
                self.CODE_TEMP, buf, require_echo=not self.profile.probe_firmware_identity):
            return Sample()
        if not buf or len(buf) < 24:
            return Sample()
        if self._identity_prefix is not None and buf[:20] == self._identity_prefix:
            return Sample()
        system = None
        if self.native_verified and self.profile.fan_count == 3:
            system = self._smi(self.CODE_SYSTMP)
            if not self._native_reply(self.CODE_SYSTMP, system, require_echo=True):
                system = None
        reader = getattr(self, "_reader", None) or sampler()
        return reader.decode(buf, system, curves)

    def read_all(self):
        frame = self.read_frame()
        values = frame.Cpu, frame.Gpu, frame.CpuFan, frame.GpuFan, frame.SystemFan, None
        if not self.profile.uses_native_wmi:
            if frame.Cpu is None and frame.Gpu is None:
                return self._last or values
            self._last = values
        return values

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

    def read_frame(self, curves=None):
        if self.primary is not None and self.primary.available:
            frame = self.primary.read_frame(curves)
        else:
            frame = Sample()
        # A disabled adapter may still have a stale EC reading. Never feed it
        # (or a fallback iGPU temperature) into the discrete fan curve.
        frame.GpuDisabled = nvidia_disabled()
        if frame.GpuDisabled:
            frame.Gpu = None
            frame.Computed = None
            frame.FirmwareReady = False
        self.firmware_temperatures_ready = frame.FirmwareReady
        if frame.FirmwareReady or (frame.GpuDisabled and frame.Cpu is not None):
            return frame
        if self._fallback_factory is not None:
            self.fallback = self._fallback_factory()
            self._fallback_factory = None
        # Mixed-source readings need a fresh calculation after merging.
        complete_backup = frame.Cpu is None and frame.Gpu is None and not frame.GpuDisabled
        backup = self.fallback.read_frame(curves if complete_backup else None)
        frame.fill_missing(backup)
        if complete_backup:
            frame.Computed = backup.Computed
        return frame

    def read_sample(self):
        frame = self.read_frame()
        return (frame.Cpu, frame.Gpu), (frame.CpuFan, frame.GpuFan, frame.SystemFan)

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


# 4.6 GPU 频率 / 功耗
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


_ACPI_TZ_CACHE = [None, None]     # [上次查询结束的单调时间, 温度C]


def acpi_thermal_zone_c(min_interval_s: float = 300.0):
    """低频缓存 ACPI 热区温度，限制对 EC 的读取压力。"""
    previous, cached = _ACPI_TZ_CACHE
    if previous is not None and time.monotonic() - previous < min_interval_s:
        return cached
    try:
        value = sampler(device_profile()).request("zone")
        val = float(value) if value else None
    except (OSError, ValueError):
        val = None
    _ACPI_TZ_CACHE[:] = (time.monotonic(), val)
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


class _PageFileInfo(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("reserved", ctypes.c_uint32),
                ("total", ctypes.c_size_t), ("used", ctypes.c_size_t), ("peak", ctypes.c_size_t)]


def _pagefile_bytes(page_size):
    callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(_PageFileInfo), ctypes.c_void_p)
    total = used = 0

    @callback
    def collect(context, info, filename):
        nonlocal total, used
        total += info.contents.total
        used += info.contents.used
        return 1

    try:
        enum = ctypes.windll.psapi.EnumPageFilesW
        if enum(collect, None):
            return total * page_size, used * page_size
    except (AttributeError, OSError):
        pass
    return None, None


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

        pf_total, pf_used = _pagefile_bytes(ps)

        return {
            "pagefile_total": pf_total,
            "pagefile_used": pf_used,
            "pagefile_pct": ((pf_used / pf_total * 100.0) if pf_total else None),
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


class NvmlGpu:
    name = "NVML"

    def __init__(self):
        self.available = sampler(device_profile()).request("gpu ready") == "ready"

    def clocks(self):
        frame = _system_sample()
        return frame.GpuCoreMhz, frame.GpuMemoryMhz

    def power_usage(self):
        return _system_sample().GpuPower

    def power(self):
        limit = sampler(device_profile()).request("gpu limit")
        return self.power_usage(), float(limit) if limit and limit != "-" else None

    def utilization(self):
        frame = _system_sample()
        return frame.GpuUsage, frame.GpuMemoryUsage

    def memory(self):
        frame = _system_sample()
        return frame.GpuMemoryUsed, frame.GpuMemoryTotal

    def temp(self):
        value = sampler(device_profile()).request("gpu temperature")
        return int(value) if value and value != "-" else None

    def why_unavailable(self):
        return "" if self.available else "NVML 不可用"

    def close(self):
        self.available = False


@lru_cache(maxsize=1)
def gpu_nvml():
    try:
        gpu = NvmlGpu()
        if gpu.available:
            return gpu
    except OSError:
        Log.exception("gpu_nvml")
    return None


def _system_sample():
    return sampler(device_profile()).metrics(Sample())


def cpu_mhz():
    frame = _system_sample()
    return frame.CpuMhz, frame.CpuMaxMhz


def cpu_power_w():
    return _system_sample().CpuPower


def build_sensors(use_sim: bool = False, prefer_gmwmi: bool = True, native=None):
    """优先使用固件通道，初始化失败时回退到 LibreHardwareMonitor。"""
    if use_sim:
        return SimSensors()

    profile = device_profile()
    gm = None
    if native is not None and (native.native_verified or native.cpu_monitor_only):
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
