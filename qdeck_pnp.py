"""Shared Windows device enumeration and status checks. No device changes during detection."""

import ctypes
from ctypes import wintypes
from functools import cache
from uuid import UUID

DISPLAY_CLASS = "{4d36e968-e325-11ce-bfc1-08002be10318}"
PRESENT_BY_CLASS = 0x100 | 0x200  # Present devices, filtered by setup class.
CR_BUFFER_SMALL = 0x1A
DN_STARTED = 0x08
DN_HAS_PROBLEM = 0x400
CM_PROB_DISABLED = 22


class PropertyKey(ctypes.Structure):
    _fields_ = [("guid", ctypes.c_ubyte * 16), ("pid", wintypes.DWORD)]

    def __init__(self, guid, pid):
        super().__init__((ctypes.c_ubyte * 16).from_buffer_copy(UUID(guid).bytes_le), pid)


@cache
def cfgmgr():
    api = ctypes.WinDLL("cfgmgr32")
    dword = wintypes.DWORD
    out = ctypes.POINTER(dword)
    signatures = {
        "CM_Get_Device_ID_List_SizeW": (out, wintypes.LPCWSTR, dword),
        "CM_Get_Device_ID_ListW": (wintypes.LPCWSTR, wintypes.LPWSTR, dword, dword),
        "CM_Locate_DevNodeW": (out, wintypes.LPCWSTR, dword),
        "CM_Get_Parent": (out, dword, dword),
        "CM_Get_DevNode_PropertyW": (dword, ctypes.POINTER(PropertyKey), out, ctypes.c_void_p, out, dword),
        "CM_Get_DevNode_Status": (out, out, dword, dword),
        "CM_Enable_DevNode": (dword, dword),
        "CM_Disable_DevNode": (dword, dword),
    }
    for name, args in signatures.items():
        method = getattr(api, name)
        method.argtypes = args
        method.restype = dword
    return api


def present_instances(api, device_class):
    for _ in range(2):
        size = wintypes.DWORD()
        result = api.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), device_class, PRESENT_BY_CLASS)
        if result:
            break
        buffer = ctypes.create_unicode_buffer(max(1, size.value))
        result = api.CM_Get_Device_ID_ListW(device_class, buffer, len(buffer), PRESENT_BY_CLASS)
        if not result:
            return [value for value in buffer[:].split("\0") if value]
        if result != CR_BUFFER_SMALL:
            break
    return None


def locate(api, instance):
    devnode = wintypes.DWORD()
    if not api.CM_Locate_DevNodeW(ctypes.byref(devnode), instance, 0):
        return devnode.value
    return None


def device_property(api, node, key, value):
    kind = wintypes.DWORD()
    size = wintypes.DWORD(ctypes.sizeof(value))
    result = api.CM_Get_DevNode_PropertyW(node, ctypes.byref(key), ctypes.byref(kind),
                                         ctypes.byref(value), ctypes.byref(size), 0)
    return value.value if not result else None


def node_enabled(api, node):
    status, problem = wintypes.DWORD(), wintypes.DWORD()
    result = api.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem), node, 0)
    if not result:
        if status.value & DN_HAS_PROBLEM and problem.value == CM_PROB_DISABLED:
            return False
        if status.value & DN_STARTED and not status.value & DN_HAS_PROBLEM:
            return True
    return None


def nvidia_disabled():
    """Only report a disabled dGPU when Windows confirms problem code 22."""
    try:
        api = cfgmgr()
        devices = present_instances(api, DISPLAY_CLASS) or []
        nvidia = [name for name in devices if name.upper().startswith("PCI\\VEN_10DE&")]
        if len(nvidia) != 1:
            return False
        node = locate(api, nvidia[0])
        return node is not None and node_enabled(api, node) is False
    except (AttributeError, OSError):
        return False
