# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller 打包配置

用法（在项目目录下执行）：
    python -m PyInstaller --noconfirm --clean fan_control.spec

相比旧的 fan_control_1.1.spec 的关键区别
----------------------------------------
1. 排除 matplotlib / numpy / scipy / pandas 等：
   新版界面完全用 Tkinter Canvas 手绘，不再需要这些，可执行文件从 ~39MB 降到 ~10MB，
   启动时也不用再 import 这几个大件。
2. 显式声明 pythonnet / clr_loader 为 hiddenimports：
   它们是被 import clr 动态加载的，PyInstaller 静态分析抓不到，漏了就读不到温度。
3. 把 LibreHardwareMonitorLib.dll / ec-probe.exe 一起带上：
   运行时找不到时程序会回退到“只读监控”，但打包带上才能开箱即用。
4. console=False：窗口程序，不弹黑框。
"""

import os

ROOT = os.path.abspath(os.getcwd())
ENTRY = os.path.join(ROOT, "fan_control.py")


def pick(*rel_paths):
    """返回第一个存在的文件/目录，方便不同目录结构下都能打包。"""
    for rel in rel_paths:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            return p
    return None


# ---- 需要一起打包的运行时资源 ----
# 只挑真正用得到的文件，绝不整目录照搬。
# 踩过的坑：曾经把整个 data 目录打进包，里面有两个 ~39MB 的历史备份 exe
# 和 21MB 字体，产物从 ~10MB 膨胀到 100MB+，而它们压根用不到。
#
# 目录约定（见 README.md）：运行时资源一律放 data\，
# 源码里的 find_asset() 也把 data\ 当第一搜索位置，两边对得上。
WANT_DATA = (
    "LibreHardwareMonitorLib.dll",   # 读温度必需
    "fancontrol.ico",                # ★ 图标：窗口 / 任务栏 / 托盘 / 固定快捷方式共用 ★
    "LeiShen.ico",                   # 旧图标（兼容保留，没有就跳过）
    "CPU.png",                       # 顶部 CPU 图标（没有就跳过）
    "GPU.png",                       # 顶部 GPU 图标（没有就跳过）
)
SEARCH_DIRS = (
    "data",
    ".",
)

datas = []
for name in WANT_DATA:
    for rel in SEARCH_DIRS:
        p = os.path.join(ROOT, rel, name)
        if os.path.isfile(p):
            datas.append((p, "data"))
            break

# 性能模式按钮使用参考界面中的三个图标。
for name in ("perf_office.png", "perf_game.png", "perf_rage.png"):
    p = os.path.join(ROOT, "data", "icons", name)
    if os.path.isfile(p):
        datas.append((p, os.path.join("data", "icons")))

lucide_dir = os.path.join("data", "icons", "lucide")
datas.append((os.path.join(ROOT, lucide_dir), lucide_dir))

# ---- 需要作为二进制一起放的可执行工具 ----
# ec-probe.exe 要和它的依赖程序集放在一起（代码按 data\ 找）
binaries = []
for rel in ("data", ".", os.path.join("data", "bin")):
    p = os.path.join(ROOT, rel, "ec-probe.exe")
    if os.path.isfile(p):
        binaries.append((p, "data"))
        break

# ---- 明显用不到的大件，全部排除，减小体积、加快启动 ----
EXCLUDES = [
    "matplotlib", "numpy", "scipy", "pandas", "IPython", "notebook",
    "PyQt5", "PyQt6", "PySide2", "PySide6", "wx",
    "setuptools", "pip", "pkg_resources", "wheel",
    "pytest", "unittest", "pydoc", "doctest", "lib2to3",
    "sqlite3", "xmlrpc", "ftplib", "smtplib", "imaplib", "poplib",
    "pystray._gtk", "pystray._appindicator", "pystray._xorg", "pystray._darwin",
    "PIL.ImageQt", "PIL.ImageShow",
]

a = Analysis(
    [ENTRY],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "pythonnet",
        "clr_loader",
        "clr",              # pythonnet 的入口模块名
        "tkinter",
        "tkinter.font",
        "tkinter.filedialog",
        "tkinter.messagebox",
        "PIL.Image",
        "PIL.ImageDraw",
        "PIL.ImageTk",
        "PIL.ImageEnhance",
        "pystray._win32",   # Windows 托盘后端
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="QDeck",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=["LibreHardwareMonitorLib.dll", "pythonnet", "clr_loader"],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # 内嵌图标 = exe 的图标 = 窗口/任务栏/托盘图标，三处必须同一个文件。
    # 注意：Windows 自己建的"固定到任务栏"快捷方式，IconLocation 写的是
    # `,0`，即"用这个内嵌图标"。所以这份 .ico 必须自带 16/20/24/32... 全套
    # 尺寸，且各尺寸长得像同一个标志 —— 否则任务栏取 24px 那帧时会
    # 显示成"另一个图标"。生成脚本见 tools\make_icon.py。
    icon=pick(os.path.join("data", "fancontrol.ico"),
              os.path.join("data", "LeiShen.ico"),
              "fancontrol.ico", "LeiShen.ico"),
    # 写 EC 必须管理员权限。让 Windows 在启动瞬间就弹 UAC，
    # 比“先起 Python、再 ShellExecuteW 重启自己”更快也更干净（省一次进程冷启动）。
    uac_admin=True,
)
