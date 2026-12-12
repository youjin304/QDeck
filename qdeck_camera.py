"""Detect and control the Windows device node for the built-in camera."""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import time

from qdeck_pnp import PropertyKey, cfgmgr, device_property, locate, node_enabled, present_instances


CAMERA_CLASS = "{ca3e7ab9-b4c3-4ae6-8251-579ef933890f}"
CR_ACCESS_DENIED = 0x33
CM_DISABLE_PERSIST = 0x08

IN_LOCAL_MACHINE_CONTAINER = PropertyKey("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 4)
REMOVAL_POLICY = PropertyKey("a45c254e-df1c-4efd-8020-67d146a850e0", 33)
EXPECT_NO_REMOVAL = 1


@dataclass(frozen=True)
class CameraState:
    instance: str | None = None
    enabled: bool | None = None
    message: str = ""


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
    instances = present_instances(api, CAMERA_CLASS)
    if instances is None:
        return CameraState(message="无法读取摄像头列表")
    cameras = []
    for instance in instances:
        if instance.upper().startswith(("ROOT\\", "SWD\\", "SW\\")):
            continue
        node = locate(api, instance)
        if node is None or not device_property(api, node, IN_LOCAL_MACHINE_CONTAINER, ctypes.c_ubyte()):
            continue
        enabled = node_enabled(api, node)
        state = CameraState(instance, enabled, "摄像头状态不可用" if enabled is None else "")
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
