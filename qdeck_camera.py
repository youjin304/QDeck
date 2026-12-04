"""Detect and control the Windows device node for the built-in camera."""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from functools import cache
import time
from uuid import UUID


CAMERA_CLASS = "{ca3e7ab9-b4c3-4ae6-8251-579ef933890f}"
PRESENT_CAMERA_DEVICES = 0x100 | 0x200  # Present devices, filtered by setup class.
CR_BUFFER_SMALL = 0x1A
CR_ACCESS_DENIED = 0x33
DN_STARTED = 0x08
DN_HAS_PROBLEM = 0x400
CM_PROB_DISABLED = 22
CM_DISABLE_PERSIST = 0x08


class PropertyKey(ctypes.Structure):
    _fields_ = [("guid", ctypes.c_ubyte * 16), ("pid", wintypes.DWORD)]

    def __init__(self, guid, pid):
        super().__init__((ctypes.c_ubyte * 16).from_buffer_copy(UUID(guid).bytes_le), pid)


IN_LOCAL_MACHINE_CONTAINER = PropertyKey("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 4)
REMOVAL_POLICY = PropertyKey("a45c254e-df1c-4efd-8020-67d146a850e0", 33)
EXPECT_NO_REMOVAL = 1


@dataclass(frozen=True)
class CameraState:
    instance: str | None = None
    enabled: bool | None = None
    message: str = ""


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


def camera_instances(api):
    for _ in range(2):
        size = wintypes.DWORD()
        result = api.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), CAMERA_CLASS, PRESENT_CAMERA_DEVICES)
        if result:
            break
        buffer = ctypes.create_unicode_buffer(max(1, size.value))
        result = api.CM_Get_Device_ID_ListW(CAMERA_CLASS, buffer, len(buffer), PRESENT_CAMERA_DEVICES)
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


def camera_state(api, instance, node):
    status, problem = wintypes.DWORD(), wintypes.DWORD()
    result = api.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem), node, 0)
    if not result:
        if status.value & DN_HAS_PROBLEM and problem.value == CM_PROB_DISABLED:
            return CameraState(instance, False)
        if status.value & DN_STARTED and not status.value & DN_HAS_PROBLEM:
            return CameraState(instance, True)
    return CameraState(instance, message="摄像头状态不可用")


def fixed_device(api, node):
    return device_property(api, node, REMOVAL_POLICY, wintypes.DWORD()) == EXPECT_NO_REMOVAL


def fixed_internal_parent(api, node):
    # 禁用后，摄像头接口的移除策略可能改变，父设备仍能表明安装位置。
    parent = wintypes.DWORD()
    if api.CM_Get_Parent(ctypes.byref(parent), node, 0):
        return False
    return (bool(device_property(api, parent.value, IN_LOCAL_MACHINE_CONTAINER, ctypes.c_ubyte()))
            and fixed_device(api, parent.value))


def built_in_camera():
    api = cfgmgr()
    instances = camera_instances(api)
    if instances is None:
        return CameraState(message="无法读取摄像头列表")
    cameras = []
    for instance in instances:
        if instance.upper().startswith(("ROOT\\", "SWD\\", "SW\\")):
            continue
        node = locate(api, instance)
        if node is None or not device_property(api, node, IN_LOCAL_MACHINE_CONTAINER, ctypes.c_ubyte()):
            continue
        state = camera_state(api, instance, node)
        if fixed_device(api, node) or (state.enabled is False and fixed_internal_parent(api, node)):
            cameras.append(state)
    if len(cameras) == 1:
        return cameras[0]
    message = "检测到多个内置摄像头" if cameras else "未识别到内置摄像头"
    return CameraState(message=message)


def set_camera_enabled(instance, enabled):
    current = built_in_camera()
    if current.instance != instance or current.enabled is None:
        return current, "无法确认内置摄像头，请重新检测。"
    if current.enabled is enabled:
        return current, ""

    api = cfgmgr()
    node = locate(api, instance)
    if node is None:
        return built_in_camera(), "摄像头已断开，请重新检测。"
    result = api.CM_Enable_DevNode(node, 0) if enabled else api.CM_Disable_DevNode(node, CM_DISABLE_PERSIST)
    if result:
        message = "切换摄像头需要管理员权限。" if result == CR_ACCESS_DENIED else f"Windows 切换失败（0x{result:02X}）。"
        return built_in_camera(), message

    deadline = time.monotonic() + 1.5
    while True:
        current = built_in_camera()
        if current.instance == instance and current.enabled is enabled:
            return current, ""
        if time.monotonic() >= deadline:
            return current, "Windows 未确认摄像头状态已切换。"
        time.sleep(0.1)
