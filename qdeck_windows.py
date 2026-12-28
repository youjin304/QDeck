"""Windows integration for permissions, shell, input, power plans, and displays."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from ctypes import wintypes

from qdeck_data import APP_ID, Log, custom_icon_path, find_asset, icons_dir
from qdeck_power import ac_line_status


OEM_CONTROL_CENTER_PROCESSES = ("ControlCenter.exe", "ControlCenterDaemon.exe", "ControlCenterDemo.exe")


def set_caption_colors(hwnd, background, text):
    """Keep Windows non-client controls and defer to system high contrast."""
    if sys.platform != "win32" or sys.getwindowsversion().build < 22000:
        return

    class HighContrast(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("flags", wintypes.DWORD),
                    ("scheme", wintypes.LPWSTR)]

    try:
        info = HighContrast(ctypes.sizeof(HighContrast))
        if not ctypes.windll.user32.SystemParametersInfoW(0x0042, info.size, ctypes.byref(info), 0):
            return
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        for attribute, color in ((35, background), (36, text)):  # DWMWA_CAPTION_COLOR, TEXT_COLOR
            value = 0xFFFFFFFF if info.flags & 1 else int.from_bytes(bytes.fromhex(color[1:]), "little")
            ref = wintypes.DWORD(value)
            set_attribute(wintypes.HWND(hwnd), attribute, ctypes.byref(ref), ctypes.sizeof(ref))
    except (AttributeError, OSError, ValueError):
        return  # Native frame colors are optional.


def recover_keyboard_driver(options):
    """Run the managed journal check only for an elevated, live, packaged session."""
    if (options.sim or options.dry_run or getattr(options, "keyboard_check", False)
            or not getattr(sys, "frozen", False) or not is_admin()):
        return
    import winreg
    from pathlib import Path
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\QDeckKeyboard"):
            pass
        helper = Path(__file__).resolve().parent / "data/QDeck.KeyboardSetup.exe"
        result = subprocess.run([str(helper), "--recover"], creationflags=subprocess.CREATE_NO_WINDOW, timeout=12)
        options.keyboard_recovery = result.returncode
    except (OSError, subprocess.TimeoutExpired):
        # Pending transactions still block the guard if recovery cannot run.
        return


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate_and_exit() -> int:
    """以管理员身份重启自己（保留命令行参数），然后退出当前进程。

    返回 ShellExecuteW 结果码：>32 表示提权请求已被接受；5 表示用户拒绝。
    """
    rc = 0
    try:
        argv = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
        params = subprocess.list2cmdline(argv)
        rc = int(ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1))
    except Exception:
        rc = 0
    if rc > 32:
        # 提权进程已启动，本进程让位
        sys.exit(0)
    return rc


# 3.5 温度单位：内部一律用摄氏度，只在显示/输入时换算
TEMP_UNITS = ("C", "F")
TEMP_UNIT_LABEL = {"C": "°C", "F": "°F"}


def c_to_display(celsius: float, unit: str) -> float:
    """摄氏度 → 显示单位（F 时转华氏）。"""
    if celsius is None:
        return None
    return celsius * 9.0 / 5.0 + 32.0 if unit == "F" else float(celsius)


def display_to_c(shown: float, unit: str) -> float:
    """显示单位 → 摄氏度（内部计算一律用摄氏度）。"""
    if shown is None:
        return None
    return (float(shown) - 32.0) * 5.0 / 9.0 if unit == "F" else float(shown)


def fmt_temp(celsius: float, unit: str, digits: int = 0, with_unit: bool = False) -> str:
    """按当前温标格式化温度。度号与字母分开编码，兼容普通西文字体。"""
    if celsius is None:
        return "--"
    v = c_to_display(celsius, unit)
    s = f"{v:.{digits}f}"
    return f"{s} {TEMP_UNIT_LABEL[unit]}" if with_unit else s


def current_icon_path() -> str | None:
    """当前生效的图标路径：用户自定义 > 数据目录里按配色重画的那份 > 程序自带。

    ★ 为什么中间那一档必须有 ★
    换主题时程序会把「当前配色」画进 数据目录\\icons\\icon.ico —— 快捷方式、
    桌面图标读的就是它；而程序自带那份（打包后在 %TEMP%\\_MEIxxxx 里）
    是**出厂色**，永远不跟着主题变。
    以前这里直接返回自带那份，于是窗口/托盘是一套色、快捷方式是另一套色，
    用户看到的就是「一个深色一个浅色，一点都不统一」。
    """
    custom = custom_icon_path()
    if os.path.isfile(custom):
        return custom
    themed = os.path.join(icons_dir(), "icon.ico")
    if os.path.isfile(themed):
        return themed
    return find_asset("fancontrol.ico", "icon.ico", "LeiShen.ico")


def stable_icon_path() -> str | None:
    """返回一个**路径长期有效**的 .ico，专门用来写进快捷方式。

    ★ 为什么不能直接把 current_icon_path() 写进 .lnk ★
    onefile 打包时程序自带图标在 sys._MEIPASS 里，那是
    %TEMP%\\_MEIxxxxxx —— 程序一退出就被删掉。快捷方式里存了这种路径，
    图标先是能显示，重启一次就变成白纸/系统默认图标，
    用户看到的就是"我设的图标又没了"。
    所以这里把自带图标复制一份到数据目录，再用那个副本的路径。
    """
    custom = custom_icon_path()
    if os.path.isfile(custom):
        return custom
    src = find_asset("fancontrol.ico", "icon.ico", "LeiShen.ico")
    if not src:
        return None
    dst = os.path.join(icons_dir(), "icon.ico")
    try:
        if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst)):
            return dst
        need = True
        if os.path.isfile(dst):
            try:
                need = os.path.getsize(dst) != os.path.getsize(src)
            except OSError:
                need = True
        if need:
            shutil.copy2(src, dst)
        return dst if os.path.isfile(dst) else src
    except OSError:
        Log.exception("stable_icon_path")
        return src


def refresh_shell_icons() -> None:
    """通知外壳刷新图标缓存。

    改完 .lnk 的 IconLocation 后不广播的话，任务栏/桌面可能还显示旧图 ——
    Windows 的图标缓存不会自己发现文件变了。
    """
    if os.name != "nt":
        return
    try:
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST,
                                             None, None)
    except Exception:
        Log.exception("refresh_shell_icons")


def pinned_shortcut_dirs() -> list[str]:
    """返回"固定到任务栏 / 开始菜单"的快捷方式所在目录。"""
    appdata = os.environ.get("APPDATA") or ""
    if not appdata:
        return []
    return [
        # 任务栏固定项（右键"固定到任务栏"就落在这里）
        os.path.join(appdata, "Microsoft", "Internet Explorer",
                     "Quick Launch", "User Pinned", "TaskBar"),
        # 开始菜单固定项
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
    ]


def sync_pinned_shortcuts(icon: str | None = None, target: str | None = None) -> list[str]:
    """把固定到任务栏/开始菜单的快捷方式图标，改成用户当前选的图标。

    ★ 发现的问题 ★
    "图标固定在任务栏会变成另一个样子，不是设定的图标。"
    原因：Windows 自己生成固定快捷方式时，IconLocation 写的是 `,0`，
    也就是"用目标 exe 内嵌的那个图标"。而界面里换的图标只作用于
    **正在运行的窗口**（WM_SETICON），管不到已经固定好的那枚按钮 ——
    程序关掉后，任务栏上显示的就是 exe 里那份出厂图标。
    旧版本的提示语干脆让用户"取消固定再重新固定"，可重新固定拿到的
    还是 exe 图标，等于没说。

    现在改成：找到指向本程序的固定快捷方式，直接把它的 IconLocation
    指到当前图标文件上。这样固定按钮和窗口就是同一张图。

    target 显式指定"哪个目标算本程序"，默认按当前进程推断。

    ★ 为什么整批只起一次 PowerShell ★
    逐个 .lnk 起一次进程的话，任务栏 + 开始菜单几十个快捷方式就是
    几十次进程创建（每次约 300ms），启动时同步一遍会把界面卡住好几秒。
    所以把扫描逻辑整段交给 PowerShell，一次跑完。
    """
    if os.name != "nt":
        return []
    icon = icon or stable_icon_path()
    if not icon or not os.path.isfile(icon):
        return []

    def q(s: str) -> str:
        return s.replace("'", "''")

    if target:
        bexe = os.path.abspath(target)
    else:
        bexe = shortcut_target_spec()[0]
    dirs = [d for d in pinned_shortcut_dirs() if os.path.isdir(d)]
    if not dirs:
        return []

    ps = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "$ErrorActionPreference='SilentlyContinue'; "
        "$w = New-Object -ComObject WScript.Shell; "
        f"$want = [IO.Path]::GetFullPath('{q(icon)}'); "
        f"$exe  = [IO.Path]::GetFullPath('{q(bexe)}'); "
        "$dirs = @(" + ",".join(f"'{q(d)}'" for d in dirs) + "); "
        "foreach ($d in $dirs) { "
        "  Get-ChildItem -LiteralPath $d -Filter *.lnk -File | ForEach-Object { "
        "    $s = $w.CreateShortcut($_.FullName); "
        "    if (-not $s.TargetPath) { return } "
        "    try { $t = [IO.Path]::GetFullPath($s.TargetPath) } catch { return } "
        "    if ($t -ne $exe) { return } "
        # 系统建的固定项是 ',0'（= 用 exe 内嵌图标），正是要修的那种；
        # 自己写过的则是 '路径,0'，比较前先剥掉 ',序号' 后缀。
        "    $cur = ($s.IconLocation -replace ',-?\\d+$','').Trim(); "
        "    try { $cf = [IO.Path]::GetFullPath($cur) } catch { $cf = '' } "
        "    if ($cf -ne $want) { "
        "      $s.IconLocation = $want; $s.Save(); Write-Output $_.FullName } "
        "  } "
        "}"
    )
    rc, out = _run_powershell_quiet(ps, timeout=30)
    done = []
    if rc == 0:
        done = [ln.strip() for ln in out.splitlines()
                if ln.strip().lower().endswith(".lnk")]
    else:
        Log.write(f"[icon] 同步固定快捷方式失败 rc={rc} {out[:200]}")
    if done:
        refresh_shell_icons()
        Log.write(f"[icon] 已同步 {len(done)} 个固定快捷方式 -> {icon}")
    else:
        # 留一行痕迹，方便排查"为什么没同步"（目标对不上？没固定过？）
        Log.write(f"[icon] 固定快捷方式无需改动（目标={bexe} 图标={icon}）")
    return done


def shortcut_target_spec() -> tuple[str, str, str]:
    """返回 (目标, 参数, 工作目录) —— 无论跑源码还是跑打包后的 exe。"""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        return exe, "", os.path.dirname(exe)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    interp = pyw if os.path.isfile(pyw) else sys.executable
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fan_control.py")
    return interp, f'"{script}"', os.path.dirname(script)


def _run_powershell_quiet(ps: str, timeout: int = 20, *, env=None) -> tuple[int, str]:
    """跑一段 PowerShell 并隐藏窗口，返回 (返回码, 输出)。

    固定用 UTF-8 解码：脚本里已经设了 [Console]::OutputEncoding，
    不指定的话 Python 会按系统 ANSI(GBK) 解，中文路径就成乱码。
    """
    try:
        si = None
        if os.name == "nt":
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = subprocess.SW_HIDE
        p = subprocess.run(
            [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          r"System32\WindowsPowerShell\v1.0\powershell.exe"),
             "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, startupinfo=si, env=env)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception:
        Log.exception("_run_powershell_quiet")
        return -1, ""


def make_icon_from_image(src: str, dst: str) -> bool:
    """把任意图片转成多尺寸 .ico（自定义图标用）。

    尺寸里必须带上 20 / 40 / 96：Windows 在 125% / 150% / 200% 缩放下
    分别要这几档，缺了就只能拿邻近尺寸去缩，任务栏会发虚。
    """
    try:
        from PIL import Image
        img = Image.open(src).convert("RGBA")
        # 裁成正方形（取中间），否则做出来的图标会被拉伸
        w, h = img.size
        side = min(w, h)
        img = img.crop(((w - side) // 2, (h - side) // 2,
                        (w - side) // 2 + side, (h - side) // 2 + side))
        sizes = [256, 128, 96, 64, 48, 40, 32, 24, 20, 16]
        frames = [img.resize((s, s), Image.LANCZOS) for s in sizes]
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        frames[0].save(dst, format="ICO", sizes=[(s, s) for s in sizes],
                       append_images=frames[1:])
        return True
    except Exception:
        Log.exception("make_icon_from_image")
        return False


WH_KEYBOARD_LL = 13
HC_ACTION = 0
WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312

VK_LWIN, VK_RWIN = 0x5B, 0x5C
VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
VK_LSHIFT, VK_RSHIFT = 0xA0, 0xA1
VK_LCONTROL, VK_RCONTROL = 0xA2, 0xA3
VK_LMENU, VK_RMENU = 0xA4, 0xA5
VK_TAB, VK_ESCAPE, VK_F4 = 0x09, 0x1B, 0x73
VK_F24 = 0x87
_TOUCHPAD_INPUT = 0x51445450
_INPUT_KEYBOARD, _KEYEVENTF_EXTENDEDKEY, _KEYEVENTF_KEYUP = 1, 0x0001, 0x0002
_LLKHF_INJECTED = 0x10


def touchpad_enabled() -> bool | None:
    import winreg

    path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\PrecisionTouchPad\Status"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, path, access=winreg.KEY_QUERY_VALUE) as key:
                value, kind = winreg.QueryValueEx(key, "Enabled")
                if kind == winreg.REG_DWORD:
                    return bool(value)
        except OSError:
            continue
    return None


class _KeyboardInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_void_p)]


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_void_p)]


class _InputData(ctypes.Union):
    _fields_ = [("keyboard", _KeyboardInput), ("mouse", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("data", _InputData)]


def send_touchpad_shortcut() -> bool:
    """Request the Windows touchpad toggle using Ctrl+Win+F24."""
    if any(_is_down(key) for key in (VK_CONTROL, VK_LWIN, VK_RWIN, VK_SHIFT, VK_MENU, VK_F24)):
        return False

    keys = (VK_LCONTROL, VK_LWIN, VK_F24)
    strokes = [(key, 0) for key in keys] + [(key, _KEYEVENTF_KEYUP) for key in reversed(keys)]
    inputs = (_Input * len(strokes))()
    for event, (key, flags) in zip(inputs, strokes):
        if key == VK_LWIN:
            flags |= _KEYEVENTF_EXTENDEDKEY
        event.type = _INPUT_KEYBOARD
        event.data.keyboard = _KeyboardInput(key, 0, flags, 0, _TOUCHPAD_INPUT)

    send = ctypes.windll.user32.SendInput
    send.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    send.restype = wintypes.UINT
    sent = send(len(inputs), inputs, ctypes.sizeof(_Input))
    if 0 < sent < len(inputs):
        # Release only the keys whose down events were accepted and whose up events are pending.
        releases = inputs[max(sent, len(inputs) - sent):]
        send(len(releases), (_Input * len(releases))(*releases), ctypes.sizeof(_Input))
    return sent == len(inputs)

#: 可以屏蔽的按键 / 组合。key 存进配置，label 给界面用。
#: 顺序就是界面上的顺序：Win 键是主开关，其余是"顺带一起按死"的常见误触。
KEY_BLOCK_ITEMS = (
    ("win", "Win 键", "开始菜单和所有 Win 组合键（Win+D / Win+G / Win+L…）一律不响应"),
    ("alt_tab", "Alt+Tab", "切窗口。全屏游戏里误触一下就可能切出去"),
    ("alt_f4", "Alt+F4", "关闭当前窗口。手滑关掉游戏最气人"),
    ("ctrl_esc", "Ctrl+Esc", "另一条打开开始菜单的路，只屏蔽 Win 键挡不住它"),
    ("alt_esc", "Alt+Esc", "按窗口顺序轮换，比 Alt+Tab 更隐蔽"),
)
#: 主开关，界面上单独一个大按钮
KEY_BLOCK_MAIN = "win"


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_void_p)]


class _MSG(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", wintypes.UINT),
                ("wParam", ctypes.c_void_p), ("lParam", ctypes.c_void_p),
                ("time", wintypes.DWORD), ("pt_x", wintypes.LONG),
                ("pt_y", wintypes.LONG), ("lPrivate", wintypes.DWORD)]


_HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_int,
                               ctypes.c_void_p, ctypes.c_void_p)


def _is_down(vk: int) -> bool:
    """某个键当前是否按着（高位为 1）。钩子回调里判断修饰键就靠它。"""
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False


class KeyBlocker:
    """全局按键屏蔽。

    原理：装一个 WH_KEYBOARD_LL 低级键盘钩子，回调里判断这次按键是不是
    我们要拦的，是就返回 1（Windows 收到 1 就把这个按键丢掉，不再往下发）。
    不改注册表、不改键盘驱动、不动系统设置，纯"过路拦截"。

    钩子必须装在**有消息循环的线程**上，所以这里单开一条线程跑
    GetMessage 循环，和 Tk 主线程互不干扰。
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._opts: dict = {}
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._hook = None
        self._proc = None            # 必须留引用：被 GC 掉钩子会直接崩
        self._ready = threading.Event()
        self.error = ""
        #: 累计拦截次数。给界面显示用 —— 用户能一眼看出"它真的在工作"，
        #: 而不是只能凭 Win 键按不动去猜。
        self.blocked_count = 0
        #: 按键诊断：钩子线程往里塞，UI 线程读。开着才记（免得白占开销）
        self.monitor = False
        self.clean_until = 0.0
        self.recent: deque = deque(maxlen=60)

    # ---------- 对外的开关 ----------
    def options(self) -> dict:
        with self._lock:
            return dict(self._opts)

    def active(self) -> bool:
        with self._lock:
            return bool(self._thread and self._thread.is_alive()
                        and any(self._opts.values()))

    def blocked_keys(self) -> list:
        """当前实际拦下来的项（给界面显示用）。"""
        with self._lock:
            if not (self._thread and self._thread.is_alive()):
                return []
            return [k for k, _l, _t in KEY_BLOCK_ITEMS if self._opts.get(k)]

    def set_options(self, opts: dict) -> bool:
        """设置要屏蔽哪些；全关就卸钩子。返回是否正在屏蔽。"""
        with self._lock:
            self._opts = {k: bool(opts.get(k)) for k, _l, _t in KEY_BLOCK_ITEMS}
            want = any(self._opts.values())
        if want:
            self._ensure_running()
        elif not self.monitor and not self.clean_until:
            self.stop()
        return want

    def start_cleaning(self, deadline):
        if not self._ensure_running():
            return False
        self.clean_until = deadline
        return True

    def end_cleaning(self):
        self.clean_until = 0.0
        if not self.monitor and not self.active():
            self.stop()

    def start_monitor(self) -> bool:
        """按键诊断：只记录、不拦截。没开屏蔽时也会把钩子装上。"""
        self.monitor = True
        return self._ensure_running()

    def stop_monitor(self) -> None:
        """关掉按键诊断。如果同时没在屏蔽，就把钩子整个卸掉。"""
        self.monitor = False
        with self._lock:
            still = any(self._opts.values())
        if not still and not self.clean_until:
            self.stop()

    def take_recent(self, limit: int = 20) -> list:
        """取最近的按键记录（给界面轮询用），读完就清空。"""
        out = []
        try:
            while self.recent and len(out) < limit:
                out.append(self.recent.popleft())
        except Exception:
            pass
        return out

    # ---------- 线程与钩子 ----------
    def _ensure_running(self) -> bool:
        if self._thread and self._thread.is_alive():
            return True
        self._ready.clear()
        self.error = ""
        self._thread = threading.Thread(target=self._run, name="key-block",
                                        daemon=True)
        self._thread.start()
        # 等钩子真正装好再返回，界面上的"已屏蔽"才不会撒谎
        self._ready.wait(timeout=3.0)
        if self._hook is None:
            Log.write(f"[keys] 键盘钩子安装失败：{self.error or '未知原因'}")
            return False
        Log.write(f"[keys] 已屏蔽：{self.blocked_keys()}")
        return True

    def stop(self) -> None:
        """卸钩子。没在跑就是空操作。"""
        t = self._thread
        if not t or not t.is_alive():
            self._thread = None
            self._hook = None
            return
        try:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        except Exception:
            Log.exception("keyblock PostThreadMessage")
        t.join(timeout=0.2)
        self._thread = None
        self._hook = None
        if self._opts and any(self._opts.values()):
            Log.write("[keys] 键盘钩子已卸载")

    def _run(self) -> None:
        """钩子线程：装钩子 → 跑消息循环 → 退出时卸钩子。"""
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        try:
            user32.SetWindowsHookExW.restype = ctypes.c_void_p
            user32.SetWindowsHookExW.argtypes = [
                ctypes.c_int, _HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
            user32.CallNextHookEx.restype = ctypes.c_void_p
            user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                              ctypes.c_void_p, ctypes.c_void_p]
            user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            user32.GetMessageW.argtypes = [ctypes.POINTER(_MSG), ctypes.c_void_p,
                                           wintypes.UINT, wintypes.UINT]
            kernel32.GetModuleHandleW.restype = ctypes.c_void_p
            kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        except Exception:
            pass

        self._tid = kernel32.GetCurrentThreadId()
        self._proc = _HOOKPROC(self._hook_cb)
        try:
            hmod = kernel32.GetModuleHandleW(None)
            self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc,
                                                  hmod or None, 0)
        except Exception as exc:
            self.error = str(exc)
            self._hook = None
        if not self._hook:
            try:
                self.error = self.error or f"SetWindowsHookEx 失败(错误码 {ctypes.get_last_error()})"
            except Exception:
                pass
            self._ready.set()
            return

        self._ready.set()
        msg = _MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessageW(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            Log.exception("keyblock message loop")
        finally:
            try:
                if self._hook:
                    user32.UnhookWindowsHookEx(ctypes.c_void_p(self._hook))
            except Exception:
                pass
            self._hook = None

    def _should_block(self, vk: int) -> bool:
        """这次按键要不要吞掉。只读配置，不碰界面，回调里必须够快。"""
        with self._lock:
            opts = dict(self._opts)
        if not any(opts.values()):
            return False
        if opts.get("win") and vk in (VK_LWIN, VK_RWIN):
            return True
        alt = _is_down(VK_MENU) or _is_down(VK_LMENU) or _is_down(VK_RMENU)
        ctrl = (_is_down(VK_CONTROL) or _is_down(VK_LCONTROL)
                or _is_down(VK_RCONTROL))
        if vk == VK_TAB and alt and opts.get("alt_tab"):
            return True
        if vk == VK_F4 and alt and opts.get("alt_f4"):
            return True
        if vk == VK_ESCAPE and ctrl and opts.get("ctrl_esc"):
            return True
        if vk == VK_ESCAPE and alt and opts.get("alt_esc"):
            return True
        return False

    def _hook_cb(self, nCode, wParam, lParam):
        """键盘钩子回调。**必须极快**：它挂在整条键盘流上。

        这里只做三件事：记一笔给"按键诊断"看、判断是不是要拦的键、
        返回 1 或放行。任何异常都吞掉并放行 —— 宁可这次不拦，
        也绝不能让键盘卡住。
        """
        try:
            if nCode == HC_ACTION:
                msg = int(wParam) if wParam else 0
                if msg in (WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP):
                    # Expire even if the UI timer is delayed or the window is hidden.
                    if self.clean_until and time.monotonic() < self.clean_until:
                        # Releases may belong to keys held before cleaning began.
                        # Forward them even if an overlapping shortcut is blocked.
                        if msg in (WM_KEYUP, WM_SYSKEYUP):
                            return ctypes.windll.user32.CallNextHookEx(None, nCode, wParam, lParam)
                        return 1
                    kb = ctypes.cast(lParam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                    # 按键诊断：只往 deque 里塞一个元组，不做任何运算/IO
                    if self.monitor:
                        try:
                            self.recent.append(
                                (time.time(), int(kb.vkCode), int(kb.scanCode),
                                 int(kb.flags),
                                 msg in (WM_KEYDOWN, WM_SYSKEYDOWN)))
                        except Exception:
                            pass
                    touchpad_win_key = (kb.vkCode == VK_LWIN and kb.dwExtraInfo == _TOUCHPAD_INPUT
                                        and kb.flags & _LLKHF_INJECTED)
                    if not touchpad_win_key and self._should_block(int(kb.vkCode)):
                        self.blocked_count += 1
                        return 1        # 吞掉：Windows 不再往下分发
                        # 注：这里**不做任何提示** —— 回调挂在整条键盘流上，
                        # 做 UI/IO 会让键盘卡。提示只在"开关状态变化"时弹，
                        # 见 apply_key_block()。
        except Exception:
            pass
        try:
            return ctypes.windll.user32.CallNextHookEx(None, nCode, wParam, lParam)
        except Exception:
            return 0


# 9.55 单实例：只允许跑一个
#
# ★ 为什么必须做 ★
# 两个实例会**同时往 EC 写**。写 EC 有"变化才写 + 死区"的逻辑，两个进程
# 各自维护自己的"上次写了什么"，互相不知道对方 —— 同一个寄存器被交替写
# 两个值，风扇会来回抽。另外托盘会出现两个图标、日志交错、
# 退出时谁负责交回 0xFF 也不确定。
#
# 做法：命名互斥体 + 命名事件。
#   第二个实例：建互斥体时发现已存在 -> SetEvent 通知第一个 -> 自己退出
#   第一个实例：一条线程等这个事件，等到就把主窗口叫出来
_MUTEX_NAME = "Local\\QDeck_SingleInstance"
_SHOW_EVENT = "Local\\QDeck_ShowRequest"
#: 互斥体句柄要一直留着 —— 进程活着它就在，进程一退系统自动释放
_MUTEX_HANDLE = None
_SINGLE_ERR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_WAIT_OBJECT_0 = 0


def acquire_single_instance(name: str = _MUTEX_NAME) -> bool:
    """抢单实例锁。是第一个实例返回 True，已有实例在跑返回 False。

    ★ name 只有自检会换 ★
    自检跑的时候用户很可能正开着软件，拿正式锁名去抢，第一把就只会
    拿到"已存在" —— 于是 first/second 双双 False，断言假失败（踩过）。
    换一个自检专用的名字，测的还是同一段 CreateMutexW 逻辑，但不受
    现成实例影响。正式跑的时候默认值就是 _MUTEX_NAME，行为不变。
    """
    global _MUTEX_HANDLE
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        h = k32.CreateMutexW(None, False, name)
        if not h:
            return True          # 建不出来就别拦，宁可多开也别打不开
        if ctypes.get_last_error() == _SINGLE_ERR_ALREADY_EXISTS:
            k32.CloseHandle(ctypes.c_void_p(h))
            return False
        if name == _MUTEX_NAME:
            _MUTEX_HANDLE = h    # 留着，进程退出时系统自动释放
        # 自检用的临时锁不必留句柄：进程一退系统就收走了
        return True
    except Exception:
        Log.exception("acquire_single_instance")
        return True


def signal_existing_instance() -> bool:
    """通知已在跑的那个实例"把窗口叫出来"。返回有没有通知成功。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenEventW.restype = ctypes.c_void_p
        h = k32.OpenEventW(_EVENT_MODIFY_STATE, False, _SHOW_EVENT)
        if not h:
            return False
        try:
            k32.SetEvent(ctypes.c_void_p(h))
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
        Log.write("[single] 已通知在跑的实例显示窗口")
        return True
    except Exception:
        Log.exception("signal_existing_instance")
        return False


def wait_show_requests(on_request, stop_flag) -> None:
    """在后台线程里等"叫窗口出来"的请求（第一个实例调这个）。

    stop_flag 是个 callable，返回 True 就退出 —— 用 callable 而不是
    直接传事件对象，是为了不跟 threading 再多依赖一层。
    """
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateEventW.restype = ctypes.c_void_p
        h = k32.CreateEventW(None, False, False, _SHOW_EVENT)
        if not h:
            Log.write("[single] 建不了通知事件，双击图标不会唤起窗口")
            return
        try:
            while not stop_flag():
                r = k32.WaitForSingleObject(ctypes.c_void_p(h), 500)
                if r == _WAIT_OBJECT_0:
                    try:
                        on_request()
                    except Exception:
                        Log.exception("wait_show_requests/callback")
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    except Exception:
        Log.exception("wait_show_requests")


# 9.6 全局快捷键：RegisterHotKey，窗口不在前台也能触发
#: 可以绑快捷键的动作。key 存配置，label 给界面，hint 是提示。
HOTKEY_ACTIONS = (
    ("toggle_keyblock", "切换按键屏蔽",
     "打游戏时一键开关 Win 键屏蔽，不用切回主界面"),
    ("toggle_window", "显示 / 隐藏主界面", "在游戏里快速看一眼温度"),
    ("minimize_tray", "最小化到托盘", "把窗口收起来，后台继续控风扇"),
    ("apply_now", "立即按曲线调一次", "不等采样周期，马上重算一次风扇转速"),
)
QT_HOTKEY_ACTIONS = (
    *HOTKEY_ACTIONS,
    ("toggle_fullscreen", "切换全屏 / 小窗", ""),
    ("toggle_camera", "启用 / 禁用内置摄像头", "复用设备页的摄像头开关"),
    ("toggle_touchpad", "启用 / 禁用触摸板", ""),
    ("identify_keyboard", "识别外接键盘", ""),
    ("toggle_internal_keyboard", "屏蔽 / 恢复内置键盘", "手动屏蔽需在外接键盘轻按 F8，恢复时无需验证"),
)


MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008
MOD_NOREPEAT = 0x4000

_VK_NAMES: dict = {}
for _i, _ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _VK_NAMES[_ch] = 0x41 + _i
for _i, _ch in enumerate("0123456789"):
    _VK_NAMES[_ch] = 0x30 + _i
for _i in range(1, 25):
    _VK_NAMES[f"F{_i}"] = 0x6F + _i
_VK_NAMES.update({
    "SPACE": 0x20, "TAB": 0x09, "ENTER": 0x0D, "RETURN": 0x0D,
    "ESC": 0x1B, "ESCAPE": 0x1B, "BACKSPACE": 0x08, "DELETE": 0x2E,
    "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PAGEDOWN": 0x22, "PRIOR": 0x21, "NEXT": 0x22,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    "MINUS": 0xBD, "EQUAL": 0xBB, "BRACKETLEFT": 0xDB, "BRACKETRIGHT": 0xDD,
    "BACKSLASH": 0xDC, "SEMICOLON": 0xBA, "APOSTROPHE": 0xDE,
    "COMMA": 0xBC, "PERIOD": 0xBE, "SLASH": 0xBF, "GRAVE": 0xC0,
    "NUMPAD0": 0x60, "NUMPAD1": 0x61, "NUMPAD2": 0x62, "NUMPAD3": 0x63,
    "NUMPAD4": 0x64, "NUMPAD5": 0x65, "NUMPAD6": 0x66, "NUMPAD7": 0x67,
    "NUMPAD8": 0x68, "NUMPAD9": 0x69,
})
_MOD_ALIASES = {
    "CTRL": MOD_CONTROL, "CONTROL": MOD_CONTROL,
    "ALT": MOD_ALT, "SHIFT": MOD_SHIFT,
    "WIN": MOD_WIN, "CMD": MOD_WIN, "SUPER": MOD_WIN, "META": MOD_WIN,
}
_BRACKET_KEYS = {"[": (0, 0xDB), "]": (0, 0xDD),
                 "{": (MOD_SHIFT, 0xDB), "}": (MOD_SHIFT, 0xDD)}
_HOTKEY_NAMES = {vk: name for name, vk in reversed(tuple(_VK_NAMES.items()))}
_HOTKEY_NAMES.update({0xDB: "[", 0xDD: "]"})


def format_hotkey(mods, vk):
    main = _HOTKEY_NAMES.get(vk)
    if not mods or not main:
        return ""
    names = [name for flag, name in ((MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"),
                                      (MOD_SHIFT, "Shift"), (MOD_WIN, "Win")) if mods & flag]
    return "+".join([*names, main])
#: 纯修饰键的 keysym，录制时当中间状态，不算最终按键
_TK_MODIFIER_KEYSYMS = {
    "Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R",
    "Super_L", "Super_R", "Meta_L", "Meta_R", "Caps_Lock", "Num_Lock",
    "ISO_Level3_Shift", "Win_L", "Win_R",
}


def parse_hotkey(text: str):
    """把 "Ctrl+Alt+W" 解析成 (mods, vk)。解析不了返回 (0, 0)。"""
    if not text:
        return 0, 0
    mods, vk = 0, 0
    for part in str(text).replace(" ", "").split("+"):
        if not part:
            continue
        up = part.upper()
        if up in _MOD_ALIASES:
            mods |= _MOD_ALIASES[up]
        elif up in _VK_NAMES and not vk:
            vk = _VK_NAMES[up]
        elif up in _BRACKET_KEYS and not vk:
            implied, vk = _BRACKET_KEYS[up]
            mods |= implied
        else:
            return 0, 0
    # Windows owns the touchpad gesture. Binding it would feed the
    # synthetic gesture back to this hotkey instead of toggling the pad.
    if not vk or not mods or (mods == (MOD_CONTROL | MOD_WIN) and vk == VK_F24):
        return 0, 0          # 必须"至少一个修饰键 + 一个普通键"
    return mods, vk

class GlobalHotkeys:
    """通过 Windows RegisterHotKey 注册应用快捷键。"""

    def __init__(self, on_fire=None, actions=HOTKEY_ACTIONS):
        self.on_fire = on_fire
        self.actions = actions
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()
        self._binds: dict = {}          # hk_id -> (action, text)
        self._ids: list = []
        self.errors: list = []          # [(action, text, 原因)]

    def active_binds(self) -> dict:
        """当前真正注册上的 {action: 热键文本}。"""
        return {a: t for _i, (a, t) in self._binds.items()}

    def stop(self) -> None:
        t = self._thread
        if not t or not t.is_alive():
            self._thread = None
            self._ids = []
            self._binds = {}
            return
        try:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        except Exception:
            Log.exception("hotkeys PostThreadMessage")
        t.join(timeout=0.2)
        self._thread = None
        self._ids = []
        self._binds = {}

    def apply(self, binds: dict, enabled: bool = True) -> list:
        """按配置重新注册。返回 [(action, 热键文本, 失败原因)]。

        做法是"整个重来"：先全撤掉再重注册。改快捷键是低频操作，
        重启一条线程比维护增量增删简单得多，也不会留下幽灵注册。
        """
        self.stop()
        self.errors = []
        if not enabled:
            return []
        want = {}
        for action, _label, _hint in self.actions:
            text = str((binds or {}).get(action, "") or "").strip()
            if text:
                want[action] = text
        if not want:
            return []
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, args=(want,),
                                        name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        if self.errors:
            Log.write(f"[hotkey] 注册失败：{self.errors}")
        else:
            Log.write(f"[hotkey] 已注册：{self.active_binds()}")
        return list(self.errors)

    def _run(self, want: dict) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        msg = _MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        ok = {}
        for action, text in want.items():
            mods, vk = parse_hotkey(text)
            if not vk:
                self.errors.append((action, text, "格式不对"))
                continue
            hk_id = 0xB000 + len(ok) + 1        # 0x0000-0xBFFF 是给别的程序用的
            if user32.RegisterHotKey(None, hk_id, mods | MOD_NOREPEAT, vk):
                ok[hk_id] = (action, text)
                self._ids.append(hk_id)
            else:
                code = ctypes.get_last_error()
                reason = {5: "当前桌面会话不允许注册", 1409: "组合键已被占用"}.get(
                    code, f"Windows 拒绝注册（错误 {code}）")
                self.errors.append((action, text, reason))
        self._binds = ok
        self._ready.set()
        if not ok:
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if int(msg.message or 0) == WM_HOTKEY:
                    hit = ok.get(int(msg.wParam or 0))
                    if hit and self.on_fire:
                        try:
                            self.on_fire(hit[0])
                        except Exception:
                            Log.exception("hotkey callback")
        except Exception:
            Log.exception("hotkeys message loop")
        finally:
            for hk_id in list(ok.keys()):
                try:
                    user32.UnregisterHotKey(None, hk_id)
                except Exception:
                    pass


_TASK_INFO_CACHE: dict = {"at": 0.0, "key": "", "info": None}
#: 缓存有效期（秒）。设短了还是会重复读，设长了状态更新不及时，5 秒合适。
_TASK_INFO_TTL = 5.0

#: 计划任务"还没跑过"的返回码（SCHED_S_TASK_HAS_NOT_RUN）。
#: 注意它高位是 0 —— **属于成功类**，不是失败。startup 任务刚建好就是这样。
SCHED_S_TASK_HAS_NOT_RUN = 0x00041303


def task_result_ok(res) -> bool:
    """计划任务的返回码算不算成功。

    用 HRESULT 的通用规则：最高位是 0 就是成功。
    不能只认 0 —— 刚建好还没跑过的任务是 0x00041303（"尚未运行"），
    那也是正常的，判成失败会平白吓用户一跳。
    """
    if res is None:
        return True
    return (int(res) & 0x80000000) == 0


def task_result_is_not_run(res) -> bool:
    return res is not None and (int(res) & 0xFFFFFFFF) == SCHED_S_TASK_HAS_NOT_RUN


# ----------------------------------------------------------------------
# 刷新率切换
#
# ★ 为什么这个可以放心做 ★
# 刷新率是**纯 Windows 显示 API** 的事（EnumDisplaySettings /
# ChangeDisplaySettingsEx），走的是显卡驱动，**完全不碰 EC**。
# 也就是说：没有跨机型风险，不需要管理员，切换失败驱动自己会拒绝。
# 这和灯光那种"猜固件语义"是两回事。
# ----------------------------------------------------------------------
class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32),
        ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
        ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD),
    ]


DM_DISPLAYFREQUENCY = 0x00400000
ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
CDS_UPDATEREGISTRY = 0x00000001
DISP_CHANGE_SUCCESSFUL = 0


def _devmode():
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    return dm


def display_mode(device=None, index=ENUM_CURRENT_SETTINGS):
    u = ctypes.windll.user32
    u.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DEVMODEW)]
    dm = _devmode()
    return dm if u.EnumDisplaySettingsW(device, index, ctypes.byref(dm)) else None


def current_refresh_rate(device=None):
    """当前刷新率（Hz）。读不到返回 None。"""
    try:
        dm = display_mode(device)
        return (int(dm.dmDisplayFrequency) or None) if dm else None
    except Exception:
        Log.exception("current_refresh_rate")
        return None


def display_choices(device, current):
    """Return only combinations advertised for the selected desktop source."""
    choices = {}
    def include(dm):
        size = (dm.dmPelsWidth, dm.dmPelsHeight)
        if min(size) > 0 and dm.dmDisplayFrequency > 1:
            choices.setdefault(size, set()).add(dm.dmDisplayFrequency)
    include(current)
    for index in range(4096):
        dm = display_mode(device, index)
        if dm is None:
            break
        if (dm.dmBitsPerPel, dm.dmDisplayOrientation, dm.dmDisplayFlags) == (
                current.dmBitsPerPel, current.dmDisplayOrientation, current.dmDisplayFlags):
            include(dm)
    return {key: sorted(rates) for key, rates in choices.items()}


def list_refresh_rates(device=None, *, current_mode=None):
    """当前分辨率下可选的刷新率列表（升序）。"""
    try:
        cur = current_mode if current_mode is not None else display_mode(device)
        if cur is None:
            return []
        return display_choices(device, cur).get((cur.dmPelsWidth, cur.dmPelsHeight), [])
    except Exception:
        Log.exception("list_refresh_rates")
        return []


def desktop_mode(device):
    mode = display_mode(device)
    return (mode.dmPelsWidth, mode.dmPelsHeight, mode.dmDisplayFrequency) if mode else None


def _matching_mode(device, desired):
    current = display_mode(device)
    if current is None:
        return None
    for index in range(4096):
        dm = display_mode(device, index)
        if dm is None:
            break
        if ((dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency) == desired
                and dm.dmBitsPerPel == current.dmBitsPerPel
                and dm.dmDisplayOrientation == current.dmDisplayOrientation
                and dm.dmDisplayFlags == current.dmDisplayFlags):
            return dm
    return None


def _apply_display(device, desired, fields, persist):
    """Test an enumerated mode, then verify the actual desktop independently."""
    try:
        dm = _matching_mode(device, desired)
        if dm is None:
            return False, f"驱动未提供此显示模式 {desired}"
        dm.dmFields = fields
        change = ctypes.WinDLL("user32").ChangeDisplaySettingsExW
        change.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(DEVMODEW), ctypes.c_void_p,
                           wintypes.DWORD, ctypes.c_void_p]
        change.restype = ctypes.c_long
        for stage, flags in (("预检", 2), ("应用", CDS_UPDATEREGISTRY if persist else 0)):
            rc = change(device, ctypes.byref(dm), None, flags, None)
            if rc != DISP_CHANGE_SUCCESSFUL:
                reason = {1: "需要重启", -1: "驱动失败", -2: "不支持该模式", -3: "无法保存设置",
                          -4: "标志无效", -5: "参数无效", -6: "双屏模式不支持"}.get(rc, "未知错误")
                return False, f"{stage}失败 {desired} · {reason} ({rc})"
        for attempt in range(11):
            actual = desktop_mode(device)
            if actual == desired:
                return True, f"{desired[0]} × {desired[1]} · {desired[2]} Hz"
            if attempt < 10:
                time.sleep(.05)
        return False, f"显示模式未生效。请求 {desired}，实际 {actual}"
    except Exception as error:
        Log.exception("display mode")
        return False, f"显示设置调用失败 · {error}"


def set_resolution(size, device, *, persist=True, hz=None):
    current = desktop_mode(device)
    if not current:
        return False, "读不到当前显示设置"
    desired = (*size, current[2] if hz is None else hz)
    fields = 0x00080000 | 0x00100000  # DM_PELSWIDTH | DM_PELSHEIGHT
    # Keep the tested frequency when saving and when the size requires a new rate.
    if persist or desired[2] != current[2]:
        fields |= DM_DISPLAYFREQUENCY
    return _apply_display(device, desired, fields, persist)


def set_refresh_rate(hz: int, device=None, *, persist=True, resolution=None) -> tuple:
    if resolution is not None:  # Compatibility with callers from the original 5.37.
        return set_resolution(resolution, device, persist=persist, hz=hz)
    current = desktop_mode(device)
    if not current:
        return False, "读不到当前显示设置"
    return _apply_display(device, (*current[:2], int(hz)), DM_DISPLAYFREQUENCY, persist)


def task_result_hint(res) -> str:
    """把常见的失败码翻译成人话。"""
    code = int(res) & 0xFFFFFFFF if res is not None else 0
    return {0x80070002: "找不到文件（程序的路径变了？）",
            0x80070005: "拒绝访问（权限不够）",
            0x80070420: "任务已被禁用",
            0x80070424: "任务不存在了",
            0x80041321: "任务文件损坏"}.get(code, "")


# ----------------------------------------------------------------------
# 控制台 的性能模式
#
# 反解 C:\Program Files (x86)\Leishen\ControlCenter 得到的结论：
#
#   它切一次模式做两件互相独立的事 ——
#     ① 切 Windows 电源方案：三个 .pow 文件就是三份方案导出，
#        由 SetPwrPlan.exe 注册进系统，守护进程再用
#        PowerSetActiveScheme 切过去。这一半我们能完整看到、也能做。
#     ② 通过固件通道下发厂商预设的模式编号。911X 的 DSDT 更新档位和 NVIDIA 策略，
#        CPU 的 PL1MAX 由 DPTF SSDT 指定。QDeck 仅在已匹配的机型上手动联动。
#
# 验证过的对应关系（方案 GUID 直接从 .pow 的 hive 里读出来，和系统注册的完全一致）：
PERF_DISPLAY_NAME = {"PowerSaving": "办公", "Game": "游戏", "HighPerformance": "狂暴"}

PERF_MODES = [
    # (ControlCenter 键, 显示名, 电源方案 GUID, 对应的风扇模式, 一句话)
    ("PowerSaving", "办公", "5da85d85-eb0c-4710-a805-6da8bbcf1f02",
     "办公模式", "省电优先，风扇最安静"),
    ("Game", "游戏", "653fbb7f-248b-41d0-aa49-03fabbfd5e8e",
     "游戏模式", "性能与噪音均衡"),
    ("HighPerformance", "狂暴", "a9932169-f1fb-4dff-9034-fe1c4ca1886e",
     "狂暴模式", "性能拉满，风扇最猛"),
]
#: ControlCenter 键 -> (显示名, GUID, 风扇模式, 说明)
PERF_MODE_INFO = {k: (PERF_DISPLAY_NAME.get(k, n), g, m, d)
                  for k, n, g, m, d in PERF_MODES}
#: 电源方案 GUID(小写, 无花括号) -> ControlCenter 键
PERF_GUID_TO_KEY = {g.lower().strip("{}"): k for k, _n, g, _m, _d in PERF_MODES}
# Private GUIDs keep our plans distinct from the OEM installer and uninstaller.
QDECK_POWER_GUIDS = {
    "PowerSaving": "314658bc-3744-5e9c-bf31-52009c22bbe2",
    "Game": "a3df803a-a69c-5108-b85e-4019416f3914",
    "HighPerformance": "35214245-83f8-56b2-aa94-4aacf6f8dac7",
}
PERF_GUID_TO_KEY.update({guid: key for key, guid in QDECK_POWER_GUIDS.items()})
_BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
_BOOST = {"PowerSaving": 3, "Game": 1, "HighPerformance": 2}

#: ControlCenter 键 -> SMI SetPowerMode(768) 的模式号
#: 来自反编译源码 refresh_power_plan()：
#:     CHOOSE_SYS_HIGH   -> powerMode = 0   (高性能/狂暴)
#:     CHOOSE_CUS_GAMING -> powerMode = 1   (游戏)
#:     CHOOSE_CUS_AUDIO  -> powerMode = 2   (办公)
PERF_EC_MODE = {"HighPerformance": 0, "Game": 1, "PowerSaving": 2}

#: 硬编码的路径只作为**最后的兜底** —— 正常走下面的发现逻辑。
#: 不同品牌父键名不同（雷神=LeiShen，别的可能是机械师/火影/…），
#: 不同的人盘符和目录也可能不同，写死就等于只能在我这台机器上跑。
CC_REG_PATH_FALLBACK = r"SOFTWARE\WOW6432Node\LeiShen\ControlCenter"
# GMRegisty.REG_MAIN 11, shared by the GUI and the tray daemon.
CC_REG_VALUE = "ModeBeforeDC"

#: 认这个键的"指纹值"：控制台一定会有其中几个
_CC_REG_MARKERS = {"LEDModule", "FanControlStatus", "FanControlSelect",
                   "IsSetDefault", "WinKey"}
_CC_CACHE: dict = {"reg": None, "dir": None}


def find_cc_registry():
    """★ 自动找控制台的注册表键 ★

    不能写死品牌名。做法：遍历 HKLM\\SOFTWARE[\\WOW6432Node] 下每个品牌，
    看它下面有没有名为 ControlCenter 的子键，且带广达那套指纹值。

    找不到返回 None —— 调用方必须能接受"没有"。
    """
    if _CC_CACHE["reg"] is not None:
        return _CC_CACHE["reg"] or None
    try:
        import winreg
        for root in (r"SOFTWARE\WOW6432Node", r"SOFTWARE"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as k:
                    n = winreg.QueryInfoKey(k)[0]
                    for i in range(n):
                        try:
                            brand = winreg.EnumKey(k, i)
                        except OSError:
                            continue
                        cand = f"{root}\\{brand}\\ControlCenter"
                        try:
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                                cand) as sub:
                                m = winreg.QueryInfoKey(sub)[1]
                                if m < 2:
                                    continue
                                names = set()
                                for j in range(min(m, 64)):
                                    try:
                                        names.add(winreg.EnumValue(sub, j)[0])
                                    except OSError:
                                        pass
                                if len(names & _CC_REG_MARKERS) >= 2:
                                    Log.write(f"[cc] 找到注册表键：{cand}")
                                    _CC_CACHE["reg"] = cand
                                    return cand
                        except OSError:
                            continue
            except OSError:
                continue
    except Exception:
        Log.exception("find_cc_registry")
    _CC_CACHE["reg"] = ""            # 空串 = 查过了没有，别重复扫
    return None


def _cc_reg_path() -> str:
    return find_cc_registry() or CC_REG_PATH_FALLBACK


def _proc_paths(names) -> list:
    """用 Win32 API 找出指定进程名的完整路径（不需要 wmic、不起子进程）。

    ★ 为什么不用 wmic ★
    Windows 11 已经把它移除了 —— 实测跑出 `FileNotFoundError: [WinError 2]`，
    而且日志里会留一大段 traceback。就算系统还有它，起子进程也慢得多。
    CreateToolhelp32Snapshot 是纯 API：不依赖外部程序、不受系统版本影响。
    """
    out = []
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID = ctypes.c_void_p(-1).value
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD),
                        ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_void_p),
                        ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID:
            return out
        try:
            want = {n.lower() for n in names}
            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if not k32.Process32FirstW(ctypes.c_void_p(snap),
                                       ctypes.byref(pe)):
                return out
            while True:
                if (pe.szExeFile or "").lower() in want:
                    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,
                                        False, pe.th32ProcessID)
                    if h:
                        try:
                            buf = ctypes.create_unicode_buffer(1024)
                            size = wintypes.DWORD(1024)
                            if k32.QueryFullProcessImageNameW(
                                    ctypes.c_void_p(h), 0, buf,
                                    ctypes.byref(size)):
                                out.append(buf.value)
                        finally:
                            k32.CloseHandle(ctypes.c_void_p(h))
                if not k32.Process32NextW(ctypes.c_void_p(snap),
                                          ctypes.byref(pe)):
                    break
        finally:
            k32.CloseHandle(ctypes.c_void_p(snap))
    except Exception:
        Log.exception("_proc_paths")
    return out


def find_cc_dir():
    """★ 自动找控制台装在哪 ★

    按可靠性依次尝试：
      ① 从**正在运行的** ControlCenterDaemon.exe / ControlCenter.exe 拿路径
      ② 扫 Program Files / Program Files (x86) / 各盘根下的常见位置
      ③ 找不到返回 None

    ★ 找不到时**不猜** ★ 依赖它的功能必须优雅降级。
    """
    if _CC_CACHE["dir"] is not None:
        return _CC_CACHE["dir"] or None
    # ① 正在运行的进程（最可靠 —— 它就在那儿跑着）
    # ★ 用 Win32 API，不用 wmic ★ Windows 11 已经把 wmic 移除了；
    # 这里以前会抛 FileNotFoundError 并在日志里留一段 traceback。
    try:
        for p in _proc_paths(("ControlCenterDaemon.exe", "ControlCenter.exe")):
            if p and os.path.isfile(p):
                d = os.path.dirname(p)
                Log.write(f"[cc] 从进程找到控制台目录：{d}")
                _CC_CACHE["dir"] = d
                return d
    except Exception:
        Log.exception("find_cc_dir/process")

    # ② 扫常见位置
    roots = [os.environ.get("ProgramFiles(x86)"),
             os.environ.get("ProgramFiles"),
             os.environ.get("ProgramW6432")]
    try:
        for root in [r for r in roots if r and os.path.isdir(r)]:
            try:
                for vendor in os.listdir(root):
                    cand = os.path.join(root, vendor, "ControlCenter")
                    if os.path.isfile(os.path.join(
                            cand, "ControlCenterDaemon.exe")):
                        Log.write(f"[cc] 扫描找到控制台目录：{cand}")
                        _CC_CACHE["dir"] = cand
                        return cand
            except OSError:
                continue
        # 各盘根目录下再扫一层（有人装在 D:\Leishen\ControlCenter）
        for drive in ("D:", "E:", "F:"):
            base = drive + "\\"
            if not os.path.isdir(base):
                continue
            try:
                for vendor in os.listdir(base):
                    cand = os.path.join(base, vendor, "ControlCenter")
                    if os.path.isfile(os.path.join(
                            cand, "ControlCenterDaemon.exe")):
                        Log.write(f"[cc] 扫描找到控制台目录：{cand}")
                        _CC_CACHE["dir"] = cand
                        return cand
            except OSError:
                continue
    except Exception:
        Log.exception("find_cc_dir/scan")
    Log.write("[cc] 没找到控制台目录 —— 相关功能自动降级")
    _CC_CACHE["dir"] = ""
    return None


def find_cc_exe(name: str = "ControlCenter.exe"):
    """在找到的控制台目录里取某个可执行文件。找不到返回 None。"""
    d = find_cc_dir()
    if not d:
        return None
    p = os.path.join(d, name)
    return p if os.path.isfile(p) else None


_OFFICIAL_CC_SERVICE = r"SYSTEM\CurrentControlSet\Services\ControlCenter"
_QDECK_TASK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Read-Task {
    try { $root.GetTask('\' + $name) }
    catch {
        if ($_.Exception.GetBaseException().HResult -notin -2147024894, -2147024893) { throw }
    }
}

try {
    $name = $env:QDECK_TASK
    $operation = $env:QDECK_TASK_OPERATION
    $program = $env:QDECK_TASK_PROGRAM
    $arguments = $env:QDECK_TASK_ARGUMENTS
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $sid = $identity.User.Value
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    $root = $service.GetFolder('\')
    $task = Read-Task

    if ($task) {
        $xml = [xml]$task.Xml
        $ns = [Xml.XmlNamespaceManager]::new($xml.NameTable)
        $ns.AddNamespace('task', 'http://schemas.microsoft.com/windows/2004/02/mit/task')
        $principal = ([string]$xml.SelectSingleNode('/task:Task/task:Principals/task:Principal/task:UserId', $ns).InnerText).Trim()
        if ($principal -eq $identity.Name) { $principal = $sid }
        if ($principal.StartsWith('.\')) { $principal = $env:COMPUTERNAME + $principal.Substring(1) }
        if ($principal -and $principal -ne $sid -and $principal -notlike 'S-1-*') {
            try {
                $principal = ([Security.Principal.NTAccount]$principal).Translate(
                    [Security.Principal.SecurityIdentifier]).Value
            } catch [Security.Principal.IdentityNotMappedException] {}
        }
        if ($principal -ne $sid) {
            'conflict account'
            return
        }
        $actions = $xml.SelectNodes('/task:Task/task:Actions/*', $ns)
        if ($actions.Count -ne 1 -or $actions[0].LocalName -ne 'Exec') {
            'conflict actions'
            return
        }
        $action = $actions[0]
        $savedPath = [Environment]::ExpandEnvironmentVariables(([string]$action.Command).Replace('\"', '"').Trim().Trim('"'))
        if ($savedPath -match '^[a-z]:[\\/]') { $savedPath = [IO.Path]::GetFullPath($savedPath) }
        $savedArgs = [string]$action.Arguments
        $filename = [IO.Path]::GetFileName($savedPath)
        $current = $savedPath -eq $program -and $savedArgs -eq $arguments
        $oldSource = $filename -match '^pythonw?\.exe$' -and
            $savedArgs -match '(^|[\\/])(?:fan_control|qdeck_520)\.py"?(?:\s|$)'
        if (!$current -and $filename -ne 'QDeck.exe' -and !$oldSource) {
            'conflict command'
            return
        }
    }

    if ($operation -eq 'disable') {
        if ($task) {
            $task.Enabled = $false
            if ((Read-Task).Enabled) { throw 'Scheduled task is still enabled.' }
            'disabled'
        } else {
            'missing'
        }
    } elseif ($operation -eq 'enable') {
        $definition = $service.NewTask(0)
        $definition.RegistrationInfo.Description = 'QDeck'
        $definition.Principal.UserId = $sid
        $definition.Principal.LogonType = 3
        $definition.Principal.RunLevel = 1
        $definition.Settings.DisallowStartIfOnBatteries = $false
        $definition.Settings.StopIfGoingOnBatteries = $false
        $definition.Settings.ExecutionTimeLimit = 'PT0S'
        $trigger = $definition.Triggers.Create(9)
        $trigger.UserId = $sid
        $action = $definition.Actions.Create(0)
        $action.Path = $program
        $action.Arguments = $arguments
        $action.WorkingDirectory = [IO.Path]::GetDirectoryName($program)
        $task = $root.RegisterTaskDefinition($name, $definition, 6, $sid, $null, 3, $null)
        $action = $task.Definition.Actions.Item(1)
        if (!$task.Enabled -or $action.Path -ne $program -or $action.Arguments -ne $arguments) {
            throw 'Unable to verify the QDeck scheduled task.'
        }
        'enabled'
    } elseif (!$task) {
        'missing'
    } elseif (!$task.Enabled) {
        'disabled'
    } elseif ($filename -eq 'QDeck.exe' -and $savedPath -match '^[a-z]:[\\/]' -and
              !(Test-Path -LiteralPath $savedPath -PathType Leaf)) {
        'stale'
    } elseif (!$current) {
        'outdated'
    } else {
        'enabled'
    }
} catch {
    $failure = $_.Exception.GetBaseException()
    'error {0:X8} {1}' -f $failure.HResult, $failure.Message
}
"""


def qdeck_startup(program: str, arguments: str, operation: str = "query") -> tuple[str, str]:
    if operation == "enable" and not is_admin():
        return "error", "请以管理员身份运行 QDeck 后重试"
    env = os.environ.copy()
    env.update(QDECK_TASK=APP_ID, QDECK_TASK_PROGRAM=program, QDECK_TASK_ARGUMENTS=arguments,
               QDECK_TASK_OPERATION=operation)
    rc, output = _run_powershell_quiet(_QDECK_TASK_SCRIPT, timeout=15, env=env)
    status = output.strip()
    conflicts = {
        "conflict account": "无法确认同名任务由当前 Windows 账户运行，请查看任务的「常规」页。",
        "conflict actions": "同名任务的操作不是单一的「启动程序」，请查看任务的「操作」页。",
        "conflict command": "同名任务的启动命令无法识别为 QDeck，请查看任务的「操作」页。",
    }
    if not rc and status in conflicts:
        Log.write(f"[startup] QDeck {operation}: {status}")
        return "conflict", conflicts[status]
    if not rc and status in {"enabled", "disabled", "missing", "outdated", "stale"}:
        return status, ""
    Log.write(f"[startup] QDeck {operation}: {status or '无响应'}（退出码 {rc}）")
    if status.startswith("error 80070005 "):
        return "error", "Windows 拒绝访问计划任务"
    if status.startswith("error "):
        return "error", status.removeprefix("error ")
    return "error", "无法访问 Windows 任务计划程序，详见运行日志"


_OFFICIAL_CC_TASK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$name = '\ControlCenter\ControlCenter'
try {
    $scheduler = New-Object -ComObject Schedule.Service
    $scheduler.Connect()
    $root = $scheduler.GetFolder('\')
    try {
        $task = $root.GetTask($name)
    } catch {
        if ($_.Exception.HResult -notin -2147024894, -2147024893) { throw }
        $name = '\ControlCenter'
        $task = $root.GetTask($name)
    }

    $actions = $task.Definition.Actions
    if ($actions.Count -ne 1 -or $actions.Item(1).Type -ne 0) {
        'unexpected-actions'
        return
    }
    $action = $actions.Item(1)
    $command = [Environment]::ExpandEnvironmentVariables(([string]$action.Path).Trim().Trim('"'))
    if (-not [IO.Path]::IsPathRooted($command) -and $action.WorkingDirectory) {
        $directory = [Environment]::ExpandEnvironmentVariables($action.WorkingDirectory.Trim().Trim('"'))
        $command = [IO.Path]::Combine($directory, $command)
    }
    $official = $env:QDECK_OFFICIAL_CC_EXECUTABLES -split '\|'
    if ($command -notmatch '^(?:[A-Za-z]:[\\/]|\\\\)' -or [IO.Path]::GetFullPath($command) -notin $official) {
        'unexpected-command'
        return
    }

    $request = $env:QDECK_OFFICIAL_CC_STARTUP
    if ($request -and $task.Enabled -ne ($request -eq 'enable')) {
        $task.Enabled = ($request -eq 'enable')
        $task = $root.GetTask($name)
    }
    if ($task.Enabled) { 'enabled' } else { 'disabled' }
} catch {
    'error {0:X8} {1}' -f $_.Exception.HResult, $name
}
"""


def official_cc_driver():
    """返回已识别的原厂驱动路径和实际启动类型。"""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _OFFICIAL_CC_SERVICE) as key:
            image, _ = winreg.QueryValueEx(key, "ImagePath")
            start, _ = winreg.QueryValueEx(key, "Start")
            service_type, _ = winreg.QueryValueEx(key, "Type")
        if not isinstance(image, str) or not isinstance(start, int) or service_type != 1:
            return None
        driver = os.path.expandvars(image.strip().strip('"').removeprefix("\\??\\"))
        if (not os.path.isabs(driver)
                or os.path.basename(driver).casefold() not in {"controlcenter.sys", "controlcenter64.sys"}):
            return None
        return driver, start
    except OSError:
        return None


def find_official_cc_exe():
    """从已安装的官方驱动定位控制台。"""
    info = official_cc_driver()
    if info:
        gui = os.path.join(os.path.dirname(info[0]), "ControlCenter.exe")
        if os.path.isfile(gui):
            return gui
    return None


def _official_cc_startup(automatic: bool | None = None) -> tuple[bool | None, str]:
    from base64 import b64encode

    driver = official_cc_driver()
    if not driver:
        return None, "未识别到官方 ControlCenter 安装目录"
    if not is_admin():
        return None, "请以管理员身份运行 QDeck"

    folder = os.path.dirname(driver[0])
    env = os.environ.copy()
    env["QDECK_OFFICIAL_CC_EXECUTABLES"] = "|".join(os.path.join(folder, name) for name in OEM_CONTROL_CENTER_PROCESSES)
    env["QDECK_OFFICIAL_CC_STARTUP"] = "" if automatic is None else ("enable" if automatic else "disable")
    powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                              r"System32\WindowsPowerShell\v1.0\powershell.exe")
    command = b64encode(_OFFICIAL_CC_TASK_SCRIPT.encode("utf-16-le")).decode("ascii")
    operation = "读取" if automatic is None else "修改"
    fallback = f"无法{operation}原厂自启任务，见运行日志"
    try:
        result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                                env=env, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        Log.write(f"[startup] {operation}原厂自启任务: {exc}")
        return None, fallback

    status = result.stdout.decode("ascii", errors="replace").strip()
    if not result.returncode and status in {"enabled", "disabled"}:
        return status == "enabled", ""
    if status == "unexpected-actions":
        return None, "自启任务与原厂启动配置不符"
    if status == "unexpected-command":
        return None, "自启任务未指向已识别的原厂程序"
    error = result.stderr.decode("oem", errors="replace").strip()
    Log.write(f"[startup] {operation}原厂自启任务: {status or error}（退出码 {result.returncode}）")
    if status.startswith(("error 80070002 ", "error 80070003 ")):
        return None, "Windows 未找到原厂自启任务"
    if status.startswith("error 80070005 "):
        return None, f"Windows 拒绝{operation}原厂自启任务"
    return None, fallback


def official_cc_startup_state() -> tuple[bool | None, str]:
    return _official_cc_startup()


def set_official_cc_startup(automatic: bool) -> tuple[bool, str]:
    actual, detail = _official_cc_startup(automatic)
    if actual != automatic:
        return False, detail or "未能确认官方登录任务已修改"
    return True, ""


def request_windows_restart():
    """User-confirmed restart, without forcing applications to close."""
    directory = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < size < len(directory):
        return False
    try:
        result = subprocess.run([os.path.join(directory.value, "shutdown.exe"), "/r", "/t", "0"],
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=5, check=False)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        Log.exception("request_windows_restart")
        return False


def on_battery() -> bool:
    """现在是不是在用电池。读不到就当**不是** —— 宁可放行，别误拦。"""
    return ac_line_status() == 0


#: 用电池时不允许切过去的模式
#:
#: ★ 这一条是照抄原控制台的行为 ★
#: 实测：原控制台在离电（拔掉电源）后就不让切「游戏」和「狂暴」。
#: 这不是它懒得做，是有道理的 ——
#:   ① 电池放电会非常快；
#:   ② 那两个模式的功耗上限可能超出电池能提供的功率，EC 会被迫硬压，
#:      结果反而不如老老实实用办公模式。
#: 我们既然要"和原控制台一样可靠"，就得守同样的约束。
BATTERY_BLOCKED_MODES = ("Game", "HighPerformance")


def screen_model_text(device=None, *, include_refresh=True) -> str:
    """屏幕标识：厂商 + 型号码（EDID 里能拿到的部分）。

    走 EnumDisplayDevices 拿显示器 DeviceID（形如 MONITOR\\<厂商码><型号码>\\…），
    纯 ctypes，不需要 WMI。

    ⚠ 这只是**厂商 + 型号码**，不是「厂商+型号码」之外那种完整型号 ——
    笔记本内屏的 EDID 描述块通常不带型号字符串（BOE 的尤其常见）。
    界面上要如实写成"屏幕标识"，别写成"型号"。
    """
    try:
        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD),
                        ("DeviceName", ctypes.c_wchar * 32),
                        ("DeviceString", ctypes.c_wchar * 128),
                        ("StateFlags", wintypes.DWORD),
                        ("DeviceID", ctypes.c_wchar * 128),
                        ("DeviceKey", ctypes.c_wchar * 128)]
        u = ctypes.WinDLL("user32")
        u.EnumDisplayDevicesW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD,
                                          ctypes.POINTER(DISPLAY_DEVICEW),
                                          wintypes.DWORD]
        i = 0
        while i < 16:
            dd = DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if not u.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
                break
            if dd.StateFlags & 0x1 and (device is None or dd.DeviceName.casefold() == device.casefold()):
                j = 0
                while j < 8:
                    mon = DISPLAY_DEVICEW()
                    mon.cb = ctypes.sizeof(DISPLAY_DEVICEW)
                    if not u.EnumDisplayDevicesW(dd.DeviceName, j,
                                                 ctypes.byref(mon), 0):
                        break
                    dev = (mon.DeviceID or "").upper()
                    if dev.startswith("MONITOR\\"):
                        parts = dev.split("\\")
                        code = parts[1] if len(parts) > 1 else ""
                        mfg, prod = code[:3], code[3:]
                        mfg = {"BOE": "京东方", "LGD": "LG", "AUO": "友达",
                               "CSO": "华星", "SDC": "三星",
                               "CMN": "群创"}.get(mfg, mfg)
                        hz = current_refresh_rate(device) if include_refresh else None
                        return f"{mfg} {prod}" + (f" {hz}Hz" if hz else "")
                    j += 1
            i += 1
    except Exception:
        Log.exception("screen_model_text")
    return ""




def get_control_center_mode():
    """原厂恢复供电时使用的档位，不能当作当前固件读数。"""
    try:
        import winreg
        path = find_cc_registry()
        if path:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
                mode, kind = winreg.QueryValueEx(k, CC_REG_VALUE)
                if kind == winreg.REG_DWORD and mode in PERF_EC_MODE.values():
                    return mode
    except OSError:
        return None
    except Exception:
        Log.exception("get_control_center_mode")
        return None


def set_control_center_mode(mode: int) -> bool:
    """Sync a verified manual selection. Leave the remembered AC mode intact on DC."""
    if mode not in PERF_EC_MODE.values():
        return False
    gui = find_official_cc_exe()
    if not gui or ac_line_status() != 1:
        return True
    path = find_cc_registry()
    if not path:
        return False
    try:
        import winreg
        access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, access) as k:
            folder, _ = winreg.QueryValueEx(k, "PATH")
            if os.path.normcase(os.path.normpath(folder)) != os.path.normcase(os.path.dirname(gui)):
                return False
            previous, kind = winreg.QueryValueEx(k, CC_REG_VALUE)
            if kind != winreg.REG_DWORD or previous not in PERF_EC_MODE.values():
                return False
            if previous == mode:
                return True
            if ac_line_status() != 1:
                return False
            winreg.SetValueEx(k, CC_REG_VALUE, 0, winreg.REG_DWORD, mode)
            if winreg.QueryValueEx(k, CC_REG_VALUE) != (mode, winreg.REG_DWORD):
                return False
        Log.write(f"[perfmode] ControlCenter {CC_REG_VALUE}={previous} -> {mode}")
        return True
    except Exception:
        Log.exception("set_control_center_mode")
        return False


def _guid_bytes_to_str(b: bytes) -> str:
    """16 字节 GUID -> {8-4-4-4-12} 字符串。前三个字段是小端。

    这里不用 struct —— 本文件没 import 它，用 int.from_bytes 更省事。
    """
    return "{%08x-%04x-%04x-%s-%s}" % (
        int.from_bytes(b[0:4], "little"),
        int.from_bytes(b[4:6], "little"),
        int.from_bytes(b[6:8], "little"),
        b[8:10].hex(), b[10:16].hex())


def _guid_str_to_bytes(s: str) -> bytes:
    t = s.strip().strip("{}").replace("-", "")
    if len(t) != 32:
        raise ValueError(f"GUID 格式不对：{s!r}")
    return (int(t[0:8], 16).to_bytes(4, "little")
            + int(t[8:12], 16).to_bytes(2, "little")
            + int(t[12:16], 16).to_bytes(2, "little")
            + bytes.fromhex(t[16:32]))


def _powrprof():
    """懒加载 powrprof 并设好签名（只做一次）。"""
    global _POWRPROF
    if _POWRPROF is not None:
        return _POWRPROF
    try:
        from ctypes import wintypes as _wt
        lib = ctypes.WinDLL("powrprof")
        lib.PowerGetActiveScheme.argtypes = [_wt.HKEY,
                                             ctypes.POINTER(ctypes.c_void_p)]
        lib.PowerGetActiveScheme.restype = _wt.DWORD
        lib.PowerSetActiveScheme.argtypes = [_wt.HKEY, ctypes.c_void_p]
        lib.PowerSetActiveScheme.restype = _wt.DWORD
        lib.PowerEnumerate.argtypes = [_wt.HKEY, ctypes.c_void_p, ctypes.c_void_p, _wt.DWORD,
                                       _wt.DWORD, ctypes.c_void_p, ctypes.POINTER(_wt.DWORD)]
        lib.PowerEnumerate.restype = _wt.DWORD
        # LocalFree 必须显式声明参数类型：默认按 int 传会把 64 位指针截断
        k32 = ctypes.WinDLL("kernel32")
        k32.LocalFree.argtypes = [ctypes.c_void_p]
        k32.LocalFree.restype = ctypes.c_void_p
        _POWRPROF = (lib, k32)
    except Exception:
        Log.exception("_powrprof")
        _POWRPROF = False
    return _POWRPROF


_POWRPROF = None


def active_power_scheme() -> str:
    """读当前活动电源方案的 GUID。

    ★ 直接调 powrprof，不起进程 ★
    实测 0.038ms/次（`powercfg /getactivescheme` 要 30ms 起一个进程），
    所以可以放心地在 UI 轮询里每帧问一次。
    """
    pair = _powrprof()
    if not pair:
        return ""
    lib, k32 = pair
    try:
        p = ctypes.c_void_p()
        if lib.PowerGetActiveScheme(None, ctypes.byref(p)) != 0 or not p:
            return ""
        raw = ctypes.string_at(p, 16)
        k32.LocalFree(p)
        return _guid_bytes_to_str(raw)
    except Exception:
        Log.exception("active_power_scheme")
        return ""


def set_active_power_scheme(guid: str) -> bool:
    """切到指定电源方案。返回是否成功。

    切电源方案是**每个用户都能做**的操作，不需要管理员。
    """
    pair = _powrprof()
    if not pair:
        return False
    lib = pair[0]
    try:
        buf = ctypes.create_string_buffer(_guid_str_to_bytes(guid), 16)
        rc = lib.PowerSetActiveScheme(None, ctypes.cast(buf, ctypes.c_void_p))
        if rc != 0:
            Log.write(f"[perfmode] PowerSetActiveScheme rc={rc} guid={guid}")
        return rc == 0
    except Exception:
        Log.exception("set_active_power_scheme")
        return False


def perf_mode_of_scheme(guid: str) -> str:
    """Recognize either the OEM or the corresponding standalone scheme."""
    return PERF_GUID_TO_KEY.get((guid or "").lower().strip("{}"), "")


def installed_power_schemes() -> dict:
    """系统里已注册的电源方案：{GUID小写: 友好名}。

    读注册表而不是 `powercfg /list` —— 不起进程，而且能同时拿到
    FriendlyName 和 Description（狂暴模式就是从 Description 里看到的）。
    """
    out = {}
    # 注意是 SYSTEM\CurrentControlSet\Control\Power\...，
    # 不是 SOFTWARE\Microsoft\Windows\CurrentVersion\Power\...
    root = r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes"
    try:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as k:
                n = winreg.QueryInfoKey(k)[0]
                for i in range(n):
                    name = winreg.EnumKey(k, i)
                    try:
                        with winreg.OpenKey(k, name) as sub:
                            fn = winreg.QueryValueEx(sub, "FriendlyName")[0]
                            try:
                                de = winreg.QueryValueEx(sub, "Description")[0]
                            except OSError:
                                de = ""
                        # OEM 方案存的是明文；微软自带的是 @dll,-id 间接串
                        def plain(s):
                            s = str(s or "")
                            return "" if s.startswith("@") else s
                        out[name.lower()] = (plain(fn), plain(de))
                    except OSError:
                        out[name.lower()] = ("", "")
        except OSError:
            pass
    except Exception:
        Log.exception("installed_power_schemes")
    return out


def power_scheme_guids():
    """PowerEnumerate also works when the registry scheme tree denies direct reads."""
    pair = _powrprof()
    if pair:
        plans = set()
        guid = ctypes.create_string_buffer(16)
        while True:
            size = wintypes.DWORD(16)
            rc = pair[0].PowerEnumerate(None, None, None, 16, len(plans), guid, ctypes.byref(size))
            if rc == 259:  # ERROR_NO_MORE_ITEMS
                return plans
            if rc or size.value != 16:
                break
            value = _guid_bytes_to_str(guid.raw).strip("{}")
            if value in plans:
                break
            plans.add(value)
    return set(installed_power_schemes())


def _powercfg(*args):
    exe = os.path.join(os.environ["SystemRoot"], "System32", "powercfg.exe")
    try:
        result = subprocess.run([exe, *args], timeout=8, creationflags=subprocess.CREATE_NO_WINDOW,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            return True
        Log.write(f"[perfmode] powercfg {args[0]} rc={result.returncode}")
    except (OSError, subprocess.TimeoutExpired):
        Log.exception(f"powercfg {args[0]}")
    return False


def _standalone_scheme(key, schemes):
    """Build just the missing mode, preserving the source plan and its user settings."""
    guid = QDECK_POWER_GUIDS[key]
    if guid in schemes:
        return guid
    source = _BALANCED if _BALANCED in schemes else active_power_scheme().strip("{}").lower()
    if not source or source not in schemes:
        return ""
    if not _powercfg("/duplicatescheme", source, guid):
        return ""
    # Windows boost policy: efficient / enabled / aggressive on AC, efficient on DC.
    # No change to brightness, lid actions, thermal limits or OEM power tables.
    ready = False
    try:
        if not _powercfg("/setacvalueindex", guid, "SUB_PROCESSOR", "PERFBOOSTMODE", str(_BOOST[key])):
            return ""
        if not _powercfg("/setdcvalueindex", guid, "SUB_PROCESSOR", "PERFBOOSTMODE", "3"):
            return ""
        if not _powercfg("/changename", guid, "QDeck · " + PERF_DISPLAY_NAME[key], "QDeck"):
            return ""
        ready = True
        return guid
    finally:
        if not ready:
            _powercfg("/delete", guid)


def activate_performance(key):
    """Run on the I/O worker. A missing OEM plan is normal on clean installations."""
    name, original, *_ = PERF_MODE_INFO[key]
    needs_ac = key in BATTERY_BLOCKED_MODES
    if needs_ac and on_battery():
        return False, "切换前已断开电源。"
    schemes = power_scheme_guids()
    guid = original if original in schemes else _standalone_scheme(key, schemes)
    if not guid:
        return False, f"Windows 未能创建「{name}」电源方案。请检查电源策略和运行日志。"
    if needs_ac and on_battery():
        return False, "切换前已断开电源。"
    if not set_active_power_scheme(guid):
        return False, f"Windows 未能启用「{name}」电源方案。"
    if active_power_scheme().lower().strip("{}") != guid:
        return False, "Windows 未确认所选电源方案，已停止后续联动。"
    return True, ""
