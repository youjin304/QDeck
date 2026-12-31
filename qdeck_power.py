"""Windows battery status and Energy Saver notifications."""

import ctypes
from ctypes import wintypes


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


BATT_HIGH, BATT_LOW, BATT_CRITICAL, BATT_CHARGING, BATT_NO_BATTERY = 1, 2, 4, 8, 128
UNKNOWN_FLAG = 255


def _read_status():
    status = _SystemPowerStatus()
    try:
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return status
    except (AttributeError, OSError):
        pass
    return None


def ac_line_status():
    """Return the Windows AC status byte, or None if unavailable."""
    status = _read_status()
    return status.ACLineStatus if status is not None else None


def battery_status():
    status = _read_status()
    if status is None:
        return None
    raw_flag = status.BatteryFlag
    flag = 0 if raw_flag == UNKNOWN_FLAG else raw_flag
    no_battery = bool(flag & BATT_NO_BATTERY)
    seconds = status.BatteryLifeTime if status.BatteryLifeTime <= 86400 * 30 else None
    return {
        "ac": bool(status.ACLineStatus) if status.ACLineStatus in (0, 1) else None,
        "percent": status.BatteryLifePercent if status.BatteryLifePercent <= 100 else None,
        "charging": None if no_battery or raw_flag == UNKNOWN_FLAG else bool(flag & BATT_CHARGING),
        "no_battery": no_battery,
        "high": bool(flag & BATT_HIGH),
        "low": bool(flag & BATT_LOW),
        "critical": bool(flag & BATT_CRITICAL),
        "saver_on": status.SystemStatusFlag in (1, 2),
        "seconds_left": seconds,
        "minutes_left": seconds // 60 if seconds else None,
    }


# GUID_ENERGY_SAVER_STATUS, in Windows GUID byte order.
_ENERGY_SAVER = bytes.fromhex("00840e55 9be2 d441 a716 446655440000")
_DEVICE_NOTIFY_CALLBACK = 2
_PBT_POWERSETTINGCHANGE = 0x8013


def _energy_saver_value(setting):
    if len(setting) == 24 and setting[:16] == _ENERGY_SAVER and setting[16:20] == b"\x04\0\0\0":
        level = int.from_bytes(setting[20:24], "little")
        if level in (0, 1, 2):
            return level != 0
    return None


class SleepNotifications:
    """System-wide notification, independent of the Qt window or tray handle."""
    def __init__(self, changed):
        self.handle = ctypes.c_void_p()
        try:
            power = ctypes.WinDLL("powrprof")
            register = power.PowerRegisterSuspendResumeNotification
            register.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            register.restype = wintypes.DWORD
            self._unregister = power.PowerUnregisterSuspendResumeNotification
            self._unregister.argtypes = [ctypes.c_void_p]
            self._unregister.restype = wintypes.DWORD
        except (AttributeError, OSError):
            return

        routine = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p)

        @routine
        def notification(_context, event, _setting):
            if event in (4, 18):  # PBT_APMSUSPEND / PBT_APMRESUMEAUTOMATIC
                changed(event == 4)
            return 0

        class Subscriber(ctypes.Structure):
            _fields_ = [("callback", routine), ("context", ctypes.c_void_p)]

        self._subscriber = Subscriber(notification, None)
        if register(_DEVICE_NOTIFY_CALLBACK, ctypes.byref(self._subscriber), ctypes.byref(self.handle)):
            self.handle = ctypes.c_void_p()

    def close(self):
        if self.handle and self._unregister(self.handle) == 0:
            self.handle = ctypes.c_void_p()


class EnergySaverNotifications:
    def __init__(self, changed):
        self.handle = ctypes.c_void_p()
        self._unregister = None
        try:
            power = ctypes.WinDLL("powrprof")
            register = power.PowerSettingRegisterNotification
            register.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                 ctypes.POINTER(ctypes.c_void_p)]
            register.restype = wintypes.DWORD
            self._unregister = power.PowerSettingUnregisterNotification
            self._unregister.argtypes = [ctypes.c_void_p]
            self._unregister.restype = wintypes.DWORD
        except (AttributeError, OSError):
            return

        routine = ctypes.WINFUNCTYPE(wintypes.DWORD, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p)

        @routine
        def notification(_context, event, address):
            if event == _PBT_POWERSETTINGCHANGE and address:
                header = ctypes.string_at(address, 20)
                if header[16:] == b"\x04\0\0\0":
                    state = _energy_saver_value(header + ctypes.string_at(address + 20, 4))
                    if state is not None:
                        changed(state)
            return 0

        class Subscriber(ctypes.Structure):
            _fields_ = [("callback", routine), ("context", ctypes.c_void_p)]

        self._subscriber = Subscriber(notification, None)
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(_ENERGY_SAVER)
        if register(ctypes.byref(guid), _DEVICE_NOTIFY_CALLBACK,
                    ctypes.byref(self._subscriber), ctypes.byref(self.handle)):
            self.handle = ctypes.c_void_p()

    def close(self):
        if self.handle and self._unregister(self.handle) == 0:
            self.handle = ctypes.c_void_p()
