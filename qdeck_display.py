"""Windows color profiles for displays identified by their GDI device name."""

import ctypes as C
from ctypes import wintypes as W
import ntpath
from dataclasses import dataclass


class Adapter(C.Structure):
    _fields_ = [("low", W.DWORD), ("high", W.LONG)]


class Source(C.Structure):
    _fields_ = [("adapter", Adapter), ("id", W.UINT), ("mode", W.UINT), ("status", W.UINT)]


class Target(C.Structure):
    _fields_ = [("adapter", Adapter), ("id", W.UINT), ("mode", W.UINT),
                ("output", W.UINT), ("rotation", W.UINT), ("scaling", W.UINT),
                ("refresh_numerator", W.UINT), ("refresh_denominator", W.UINT),
                ("scanline", W.UINT), ("available", W.BOOL), ("status", W.UINT)]


class DisplayPath(C.Structure):
    _fields_ = [("source", Source), ("target", Target), ("flags", W.UINT)]


class ModeInfo(C.Structure):
    _fields_ = [("type", W.UINT), ("id", W.UINT), ("adapter", Adapter),
                ("details", C.c_uint64 * 6)]


class DeviceInfo(C.Structure):
    _fields_ = [("type", W.UINT), ("size", W.UINT), ("adapter", Adapter), ("id", W.UINT)]


class SourceName(C.Structure):
    _fields_ = [("header", DeviceInfo), ("name", W.WCHAR * 32)]


class TargetName(C.Structure):
    _fields_ = [("header", DeviceInfo), ("flags", W.UINT), ("output", W.UINT),
                ("manufacturer", W.WORD), ("product", W.WORD), ("connector", W.UINT),
                ("name", W.WCHAR * 64), ("path", W.WCHAR * 128)]


class AdvancedColor(C.Structure):
    _fields_ = [("header", DeviceInfo), ("flags", W.UINT), ("encoding", W.UINT),
                ("bits_per_channel", W.UINT)]


@dataclass(frozen=True)
class Monitor:
    device: str
    identity: str
    title: str
    signal: float


def monitor_label(target):
    # The eDP panel may have no friendly name. Its own device path carries its EDID ID.
    parts = target.path.split("#")
    return target.name.strip() or (parts[1] if len(parts)>1 else "")


def active_displays(*, physical=False):
    user32 = C.windll.user32
    only_active = 2
    paths, modes = W.UINT(), W.UINT()
    for _ in range(3):
        result = user32.GetDisplayConfigBufferSizes(only_active, C.byref(paths), C.byref(modes))
        if result:
            raise OSError(f"GetDisplayConfigBufferSizes ({result})")
        sources, timings = (DisplayPath * paths.value)(), (ModeInfo * modes.value)()
        result = user32.QueryDisplayConfig(only_active, C.byref(paths), sources,
                                           C.byref(modes), timings, None)
        if result == 122:
            continue
        if result:
            raise OSError(f"QueryDisplayConfig ({result})")
        displays = {}
        for route in sources[:paths.value]:
            header = DeviceInfo(1, C.sizeof(SourceName), route.source.adapter, route.source.id)
            source = SourceName(header)
            if user32.DisplayConfigGetDeviceInfo(C.byref(source)):
                continue
            header = DeviceInfo(2, C.sizeof(TargetName), route.target.adapter, route.target.id)
            target = TargetName(header)
            user32.DisplayConfigGetDeviceInfo(C.byref(target))
            if physical:
                t = route.target
                identity = target.path or f"{t.adapter.high}:{t.adapter.low}:{t.id}"
                hz = round(t.refresh_numerator / t.refresh_denominator, 2) if t.refresh_denominator else 0
                displays.setdefault(source.name, []).append(
                    Monitor(source.name, identity, monitor_label(target), hz))
                continue
            color = AdvancedColor(DeviceInfo(9, C.sizeof(AdvancedColor),
                                             route.target.adapter, route.target.id))
            advanced = (not user32.DisplayConfigGetDeviceInfo(C.byref(color))
                        and bool(color.flags & 2))
            displays.setdefault(source.name, []).append(
                (target.name, route.target.adapter, route.source.id, advanced))
        return displays
    raise OSError("显示配置正在变化，请重新检测。")


def color_display(device):
    displays = active_displays().get(device, [])
    if len(displays) != 1:
        raise OSError("在镜像模式或当前显示器不可用时，请使用 Windows 显示设置。")
    return displays[0]


def _procedure(name, *types):
    try:
        function = getattr(C.windll.mscms, name)
    except AttributeError as exc:
        raise OSError("当前 Windows 版本不支持此颜色配置接口。") from exc
    function.argtypes = types
    function.restype = C.c_long
    return function


def _check(result):
    if result < 0:
        raise OSError(f"Windows 颜色配置调用失败（0x{result & 0xFFFFFFFF:08X}）。")


def _scope(adapter, source):
    scope = W.UINT()
    _check(_procedure("ColorProfileGetDisplayUserScope", Adapter, W.UINT, C.POINTER(W.UINT))(
        adapter, source, C.byref(scope)))
    return scope.value


def _free(pointer):
    if pointer:
        free = C.windll.kernel32.LocalFree
        free.argtypes = [C.c_void_p]
        free.restype = C.c_void_p
        free(C.cast(pointer, C.c_void_p))


def profiles(device):
    _, adapter, source, advanced = color_display(device)
    scope = _scope(adapter, source)
    count = W.DWORD()
    names = C.POINTER(W.LPWSTR)()
    try:
        _check(_procedure("ColorProfileGetDisplayList", W.UINT, Adapter, W.UINT,
                          C.POINTER(C.POINTER(W.LPWSTR)), C.POINTER(W.DWORD))(
            scope, adapter, source, C.byref(names), C.byref(count)))
        items = [names[i] for i in range(count.value) if names[i]]
    finally:
        _free(names)
    default = W.LPWSTR()
    try:
        rc = _procedure("ColorProfileGetDisplayDefault", W.UINT, Adapter, W.UINT,
                        W.UINT, W.UINT, C.POINTER(W.LPWSTR))(
            scope, adapter, source, 0, 8 if advanced else 7, C.byref(default))
        selected = default.value if rc >= 0 else None
    finally:
        _free(default)
    if selected and selected not in items:
        items.insert(0, selected)
    return list(dict.fromkeys(items)), selected


def set_profile(device, name):
    if name not in profiles(device)[0]:
        raise OSError("该配置文件未关联到所选显示器。")
    _, adapter, source, advanced = color_display(device)
    _check(_procedure("ColorProfileSetDisplayDefaultAssociation",
                      W.UINT, W.LPCWSTR, W.UINT, W.UINT, Adapter, W.UINT)(
        _scope(adapter, source), name, 0, 8 if advanced else 7, adapter, source))


def add_profile(device, path):
    _, adapter, source, advanced = color_display(device)
    scope = _scope(adapter, source)
    install = C.WinDLL("mscms", use_last_error=True).InstallColorProfileW
    install.argtypes = [W.LPCWSTR, W.LPCWSTR]
    install.restype = W.BOOL
    if not install(None, path) and C.get_last_error() != 183:
        raise C.WinError(C.get_last_error())
    name = ntpath.basename(path)
    _check(_procedure("ColorProfileAddDisplayAssociation",
                      W.UINT, W.LPCWSTR, Adapter, W.UINT, W.BOOL, W.BOOL)(
        scope, name, adapter, source, False, advanced))
    return name
