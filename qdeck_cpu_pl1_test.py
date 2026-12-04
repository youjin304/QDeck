"""Temporary PL1 test for the hardware verified in the 911X trial."""

import ctypes
import json
import os
from pathlib import Path
import struct
import time
from contextlib import contextmanager
from ctypes import wintypes

import qdeck_data
import qdeck_hardware
import qdeck_windows


TEST_MARKER = "qdeck-cpu-pl1-test.txt"
MIN_WATTS, MAX_WATTS, DEFAULT_WATTS = 45, 64, 60
TEST_DURATIONS = (30, 60, 180)
DEFAULT_DURATION = 60
POWER_UNIT = 0x606
PACKAGE_LIMIT = 0x610
PL1_MASK = 0x7FFF


def enabled():
    return Path(qdeck_data.resource_dir(), "data", TEST_MARKER).is_file()


def supported_device():
    vendor, model, board = (part.upper() for part in qdeck_hardware.system_identity())
    if vendor not in {"THUNDEROBOT", "雷神"} or (model, board) != ("911X", "NLXB"):
        return False
    bios = qdeck_hardware.smbios_bios_ec()
    if ((bios.get("version") or "").upper(), bios.get("ec")) != ("TP122", "5.27"):
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0]
            vendor = winreg.QueryValueEx(key, "VendorIdentifier")[0]
    except (ImportError, OSError):
        return False
    return vendor == "GenuineIntel" and "i7-12650H" in cpu


@contextmanager
def opened_driver():
    # Open the already-running NBFC driver. This test never installs or starts a driver.
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                               wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    api.CreateFileW.restype = wintypes.HANDLE
    api.DeviceIoControl.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID,
                                    wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                    ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID)
    api.DeviceIoControl.restype = wintypes.BOOL
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    api.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    api.CreateMutexW.restype = wintypes.HANDLE
    api.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    ctypes.set_last_error(0)
    guard = api.CreateMutexW(None, True, r"Global\QDeckCpuPl1Test")
    error = ctypes.get_last_error()
    if not guard:
        raise ctypes.WinError(error)
    if error == 183:
        api.CloseHandle(guard)
        raise OSError("已有一项 CPU PL1 测试正在运行")
    handle = None
    try:
        device = api.CreateFileW(r"\\.\WinRing0_1_2_0", 0xC0000000, 3, None, 3, 0, None)
        if device == ctypes.c_void_p(-1).value:
            error = ctypes.get_last_error()
            raise OSError(f"现有 NBFC 驱动不可用（Windows 错误 {error}）")
        handle = device

        def transfer(function, request, response_size):
            source = ctypes.create_string_buffer(request)
            response = ctypes.create_string_buffer(response_size) if response_size else None
            count = wintypes.DWORD()
            code = (40000 << 16) | (function << 2)
            if not api.DeviceIoControl(handle, code, source, len(request), response,
                                       response_size, ctypes.byref(count), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if count.value != response_size:
                raise OSError("CPU 功耗寄存器返回长度异常")
            return response.raw if response is not None else b""

        yield transfer
    finally:
        if handle is not None:
            api.CloseHandle(handle)
        api.ReleaseMutex(guard)
        api.CloseHandle(guard)


def try_limit(watts, read, write, publish, wait, *, duration=DEFAULT_DURATION):
    if type(watts) is not int or not MIN_WATTS <= watts <= MAX_WATTS:
        raise ValueError(f"测试范围为 {MIN_WATTS}–{MAX_WATTS} W")
    if type(duration) is not int or duration not in TEST_DURATIONS:
        raise ValueError("测试时长须为 30 秒、1 分钟或 3 分钟")
    divisor = 1 << (read(POWER_UNIT) & 0xF)
    original = read(PACKAGE_LIMIT)
    old_pl1 = (original & PL1_MASK) / divisor
    old_pl2 = ((original >> 32) & PL1_MASK) / divisor
    if original >> 63 or not (original & (1 << 15)) or (old_pl1, old_pl2) != (65, 115):
        raise OSError(f"当前 PL1／PL2 为 {old_pl1:g}／{old_pl2:g} W，寄存器不符合实测条件")
    if read(PACKAGE_LIMIT) != original:
        raise OSError("写入前寄存器已变化，请稍后重试")

    requested = (original & ~PL1_MASK) | (watts * divisor)

    def verify():
        if (read(PACKAGE_LIMIT) & PL1_MASK) != (requested & PL1_MASK):
            raise OSError("试验期间 PL1 被固件或其他调校程序更改")

    try:
        write(requested)
        if read(PACKAGE_LIMIT) != requested:
            raise OSError("写后读回与目标不一致")
        publish("running", f"已读回 PL1 {watts} W · {duration} 秒后自动恢复")
        wait(verify)
    finally:
        current = read(PACKAGE_LIMIT)
        if (current & PL1_MASK) == (requested & PL1_MASK) and not current >> 63:
            write((current & ~PL1_MASK) | (original & PL1_MASK))
        if (read(PACKAGE_LIMIT) & PL1_MASK) != (original & PL1_MASK):
            raise OSError("未能确认原值已恢复，请检查其他调校工具或重启")
    return f"已恢复 PL1 {old_pl1:g} W"


def run_worker(watts, duration, directory):
    status_file = directory / "status.json"
    cancel_file = directory / "cancel"

    def publish(state, message):
        qdeck_data.Log.write(f"[pl1-test] {message}")
        temp_file = status_file.with_suffix(".tmp")
        temp_file.write_text(json.dumps({"state": state, "message": message}), encoding="utf-8")
        os.replace(temp_file, status_file)

    def wait(verify):
        deadline = time.monotonic() + duration
        while (time.monotonic() < deadline and not cancel_file.exists()
               and qdeck_windows.ac_line_status() == 1):
            time.sleep(0.2)
            verify()

    try:
        if not enabled() or not supported_device() or not qdeck_windows.is_admin():
            raise OSError("此测试需要用管理员启动已验证的 911X 测试版")
        if qdeck_windows.ac_line_status() != 1:
            raise OSError("请连接电源后再测试")
        if cancel_file.exists():
            publish("done", "已取消 CPU PL1 测试")
            return 0
        with opened_driver() as transfer:
            def read(register):
                return struct.unpack("<Q", transfer(0x821, struct.pack("<I", register), 8))[0]

            def write(value):
                transfer(0x822, struct.pack("<IQ", PACKAGE_LIMIT, value), 0)

            message = try_limit(watts, read, write, publish, wait, duration=duration)
    except (OSError, ValueError) as error:
        publish("error", f"PL1 测试未完成 · {error}")
        return 1
    publish("done", message)
    return 0
