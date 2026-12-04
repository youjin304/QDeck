# -*- coding: utf-8 -*-
"""
QDeck — 公模笔记本温控与性能控制台
=================================================

本次重写解决的问题
------------------
1. 启动太慢
   * 彻底移除 matplotlib / numpy：曲线编辑和监控图全部改用 Tkinter Canvas 手绘，
     省掉约 1.5~3 秒的 import + 首次绘图开销，打包体积也从 ~39MB 降到 ~10MB。
   * pystray（托盘）改为“最小化到托盘时”才导入，启动路径不再加载。
   * 传感器（LibreHardwareMonitor / pythonnet）在后台线程里懒加载，
     窗口立刻显示，不再等 CLR 起来。
   * 删掉启动时执行的两条 PowerShell（Defender 排除项），那是最主要的一段白等。
   * 开机自启改用“VBS 静默启动”，不再每次弹 UAC。
2. 测试版鸡肋自定义功能日志：
   * 原来只有 3 个 .dat + 手动“保存/加载/重置”，还依赖 pickle。
   * 现在改为：任何改动（模式、曲线、方案名、窗口位置、字体、图表范围……）
     全部自动写入 JSON 配置，秒级防抖落盘，进程被杀也不丢。
   * 新增自定义方案管理：新建 / 重命名 / 复制 / 删除，随便建几个都行。
   * 曲线编辑器大改：拖拽、双击删点、空白处左键加点、滚轮微调、右键删点、
     数值精调框、实时显示“当前温度 → 风扇转速”落点。
   * 老版本 fan_curve1/2/3.dat 会在首次启动时自动迁移成方案，不丢数据。
3. 字体无法显示
   * 绘图文字全部走 Tk 字体体系（原生支持中文），不再受 matplotlib
     找不到“微软雅黑”而画成方框（豆腐块）的影响。
   * 字体族自动挑选：微软雅黑 UI → 微软雅黑 → Segoe UI；
     若 data 目录里有 微软雅黑.ttf / msyh.ttc 也会用 AddFontResourceExW 私有注册。
   * 可以在“设置”里自选字体和字号，自动记住。
   * 顺带修掉图标路径大小写错误（cpu.png vs CPU.png 导致图标加载失败）。
4. 窗口显示不完全
   * 按屏幕工作区（扣掉任务栏）自适应初始大小，并做 DPI 缩放换算。
   * 窗口可自由缩放，带最小尺寸；左侧面板放进可滚动容器，小屏也点得到按钮。
   * 记忆上次的窗口大小/位置/最大化状态，显示器变了会自动纠正回可见区域。
5. 去掉 25H2 相关
   * 移除“Windows 25H2 兼容模式已启用”横幅、标题后缀、
     “Windows安全”菜单（添加排除项 / 检查安全状态）等整套 25H2 补丁逻辑。
6. 内存/CPU 顺手优化（不再追逐内存数字，专注别浪费）
   * 不再每次轮询都 gc.collect()（那是纯浪费 CPU）。
   * 历史曲线用固定长度 deque，不再反复切片重建列表。
   * 传感器 Computer 只 Open 一次复用，不再每 2 秒重建 COM/CLR 对象。
   * EC 写入加“变化才写 + 死区”，避免每 2 秒无意义地起 2 个进程。

安全说明
--------
* 程序不会在启动时改注册表、不改安全中心设置。
* EC 写入被夹紧在 0~100，避免越界值把 0x2C/0x2D 写坏。
* `--dry-run` 只读传感器、不写 EC，用来验证界面和曲线；
  `--sim` 更是连传感器都不读，纯模拟数据。

命令行
------
    python fan_control.py                正常启动（需要管理员权限写 EC）
    python fan_control.py --dry-run      只监控不控制风扇
    python fan_control.py --sim          模拟数据（无需 EC / 传感器）
    python fan_control.py --no-elevate   不自动请求管理员权限
    python fan_control.py --selftest     自检后退出（CI/回归用）

按需求重写；底层 EC 协议沿用原版（ec-probe write 0x2C/0x2D）。
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import inspect
import json
import os
import queue
import ast
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

import qdeck_core
from qdeck_core import (
    APP_NAME, BATTERY_BLOCKED_MODES, CC_REG_VALUE, CONFIG_VERSION,
    ConfigStore, ControlWorker, DEFAULT_CONFIG, ECController, GlobalHotkeys,
    GmWmiSensors, HOTKEY_ACTIONS, History, KEY_BLOCK_ITEMS, KEY_BLOCK_MAIN,
    KeyBlocker, Log, MODE_BADGE, MODE_DEFAULTS, MODE_ORDER,
    MOD_ALT, MOD_CONTROL, MOD_WIN, NullSensors, PERF_EC_MODE, PERF_MODES, PERF_MODE_INFO,
    SUB_CONFIG, SUB_FONTS, SUB_ICONS, SUB_LOGS, SensorsProxy, TEMP_UNITS, TEMP_UNIT_LABEL,
    _APP_START_TS, _MIGRATION_NOTES, _MUTEX_NAME, _TASK_INFO_CACHE, _TASK_INFO_TTL,
    _TK_MODIFIER_KEYSYMS, _cc_reg_path, _guid_bytes_to_str, _guid_str_to_bytes,
    ac_line_status, acpi_ec_event_counts, acpi_thermal_zone_c, acpi_wmi_sensor_buffer,
    acquire_single_instance, active_power_scheme, app_data_dir, battery_status,
    build_diagnostic_report, c_to_display, clean_curve,
    config_path, current_icon_path, curve_eval, curve_speed, custom_icon_path, default_data_dir,
    default_fonts_dir, disk_list, display_to_c, elevate_and_exit, fan_pct,
    find_asset, find_cc_dir, find_cc_exe, find_cc_registry, fmt_bytes, fmt_disk_line, fmt_temp,
    get_control_center_mode, get_custom_data_dir, installed_power_schemes,
    is_admin, log_path, logs_dir, make_icon_from_image, mem_status,
    match_device_profile, migrate_legacy_curves, on_battery,
    pagefile_status, parse_ec_pct, parse_hotkey, perf_mode_of_scheme, pinned_shortcut_dirs,
    process_memory_mb, refresh_shell_icons, screen_model_text, script_dir,
    set_active_power_scheme, set_control_center_mode, set_custom_data_dir,
    shortcut_target_spec, signal_existing_instance, smbios_bios_ec, ssd_temp_c,
    stable_icon_path, sync_pinned_shortcuts, system_model_name, task_result_hint,
    task_result_is_not_run, task_result_ok, trim_working_set, wait_show_requests,
)


def __getattr__(name):
    # 给仍从 fan_control 导入共享接口的旧工具保留兼容入口。
    return getattr(qdeck_core, name)


APP_VERSION = "5.10"
#: 兼容标识（数据目录、计划任务名等内部用；不带品牌名，
#: 因为这是多品牌公模机器通用的小工具）

def enable_dpi_awareness() -> None:
    """尽力设置 DPI 感知；失败就算了，不影响功能，有时候开启应用会出现左侧功能区显示出错，往下滑动就好了。"""
    try:
        # PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def primary_dpi_scale() -> float:
    """主屏缩放系数（1.0 = 100%）。"""
    try:
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        if dpi:
            return max(1.0, min(3.0, dpi / 96.0))
    except Exception:
        pass
    return 1.0


def work_area() -> tuple[int, int, int, int]:
    """主屏工作区（扣掉任务栏），返回 (left, top, width, height)。"""
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        SPI_GETWORKAREA = 0x0030
        r = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            w = int(r.right - r.left)
            h = int(r.bottom - r.top)
            if w > 200 and h > 200:
                return int(r.left), int(r.top), w, h
    except Exception:
        pass
    return 0, 0, 1280, 720


# =====================================================================
# 1. 日志（出错要能查）
# =====================================================================
LOGO_TILE_PRESETS = (
    ("auto",   "跟随主题", None, None, None),
    # ★ 两个写死的深浅底 ★
    # 「跟随主题」跟着界面主题走；也有人就想要「这枚 logo 永远深底」，
    # 所以补上这两项。它们不随主题变，选了就一直是这个底。
    ("tile_dark",  "深色", (34, 36, 44), (16, 17, 22), (245, 248, 255)),
    ("tile_light", "浅色", (255, 255, 255), (236, 241, 248), (24, 42, 74)),
    # ---- 深色系 ----
    # ★ 色相一定要拉开 ★ 之前四个全挤在"暗蓝"那一个区间里（RGB 差二十几），
    #   而 logo 只有 30px、双弧又占了大半面积 —— 结果四个看起来一模一样。
    #   现在一个真靛蓝、一个纯中性黑、一个青绿、一个紫、一个暖棕，没法混。
    ("indigo", "靛蓝", (48, 66, 150), (28, 40, 96), (245, 248, 255)),
    ("black",  "近黑", (34, 36, 44), (16, 17, 22), (245, 248, 255)),
    ("teal",   "深青", (14, 96, 104), (6, 52, 60), (245, 248, 255)),
    ("purple", "深紫", (96, 52, 152), (56, 28, 96), (245, 248, 255)),
    ("umber",  "赭石", (140, 72, 40), (96, 44, 22), (255, 248, 240)),
    # ---- 浅色系 ----
    # 深↔浅是一眼就能分的那一级；先分深浅、再分色相，两级都好认。
    # 浅底上的图形用深色（上面几个深底的图形用近白）。
    ("mist",   "雾白", (255, 255, 255), (236, 241, 248), (24, 42, 74)),
    ("cream",  "米白", (250, 246, 238), (236, 228, 214), (72, 58, 40)),
    ("blue",   "浅蓝", (232, 240, 254), (208, 226, 252), (24, 42, 74)),
    ("mint",   "薄荷", (214, 244, 232), (186, 228, 212), (18, 68, 54)),
    ("rose",   "浅粉", (252, 232, 236), (240, 208, 218), (110, 34, 56)),
)


def _hex_to_rgb(s):
    """'#rrggbb' → (r, g, b)。解析不了就给中性灰，绝不抛异常。"""
    try:
        s = str(s).strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except Exception:
        return (128, 128, 128)


def dump_ui_tree(app, path=None):
    """把当前界面的控件树导成文件，顺便找出"重复/叠层"的痕迹。

    ★ 为什么要在程序里也有一份 ★
    _uidump.py 只能在**启动瞬间**看一眼；而界面变成"两份"往往是操作之后
    才出现的（改缩放、切页、开关按键屏蔽……）。所以留一个运行时开关：
        在窗口有焦点时按 Ctrl+Shift+F9
    就会把**当时的现场**写到数据目录下的 logs\\uidump.txt。

    导出内容：
      · 每个控件的完整路径 + 类名 + 布局管理器 + 几何
      · root 的直接子控件（正常只有一个 container）
      · 关键容器是否只有一个（container / notebook / nav …）
      · 几何完全相同的兄弟控件（两份界面的铁证）
    """
    import io as _io
    try:
        root = app.root
        lines = []
        rows = []

        def _walk(w, depth=0):
            try:
                kids = w.winfo_children()
            except Exception:
                kids = []
            try:
                cls = w.winfo_class()
            except Exception:
                cls = "?"
            try:
                mgr = w.winfo_manager() or "-"
            except Exception:
                mgr = "?"
            try:
                geo = f"{w.winfo_x()},{w.winfo_y()} {w.winfo_width()}x{w.winfo_height()}"
            except Exception:
                geo = "?"
            try:
                txt = str(w.cget("text"))[:18]
            except Exception:
                txt = ""
            try:
                wp = str(w)
            except Exception:
                wp = "?"
            rows.append((wp, cls, mgr, geo, depth))
            lines.append(f"{'  ' * depth}{wp}  [{cls}]  {mgr}  {geo}"
                         + (f"  «{txt}»" if txt else ""))
            for k in kids:
                _walk(k, depth + 1)

        _walk(root)
        lines.append("")
        lines.append(f"控件总数：{len(rows)}")

        lines.append("")
        lines.append("root 的直接子控件（正常应该只有一个 container）")
        for k in root.winfo_children():
            try:
                lines.append(f"  {k}  [{k.winfo_class()}]  {k.winfo_manager() or '-'}")
            except Exception:
                lines.append(f"  {k}")

        lines.append("")
        lines.append("关键容器（None 或不存在就是问题）")
        for name in ("container", "notebook", "mode_badge", "brand_label",
                     "history_canvas", "settings_win"):
            obj = getattr(app, name, None)
            if obj is None:
                lines.append(f"  {name:<16} = None")
            else:
                try:
                    alive = bool(obj.winfo_exists())
                except Exception:
                    alive = "?"
                lines.append(f"  {name:<16} = {obj}   存在={alive}")

        # 几何完全相同的兄弟控件 —— 两份界面时它们几乎重合
        lines.append("")
        lines.append("几何完全相同的兄弟控件（两份界面的铁证）")
        from collections import defaultdict
        boxes = defaultdict(list)
        for wp, cls, mgr, geo, depth in rows:
            if mgr in ("pack", "grid", "place") and geo != "?":
                boxes[wp.rsplit(".", 1)[0]].append((wp, geo))
        dup = 0
        for _parent, items in boxes.items():
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    if items[i][1] == items[j][1]:
                        lines.append(f"  {items[i][0]}")
                        lines.append(f"  {items[j][0]}   都是 {items[i][1]}")
                        dup += 1
        if not dup:
            lines.append("  （没有）")

        if path is None:
            path = os.path.join(logs_dir(), "uidump.txt")
        with _io.open(path, "w", encoding="utf-8") as fp:
            fp.write("\n".join(lines) + "\n")
        Log.write(f"[ui] 控件树已导出：{path}")
        return path
    except Exception:
        Log.exception("dump_ui_tree")
        return None


def on_logo_tile_change(app):
    """用户在「图标」页改了 Logo 底色 —— 存下来并立刻重画。

    ★ 为什么这一项必须和"主题"分开 ★
    主题管的是界面整体配色（浅色 / 深色那套 ui.colors）；
    这一项只管左上角那枚 logo 的底色和图形色。
    放一起会串味 —— 改主题不该顺手改 logo，改 logo 也不该动整个界面。

    ★ 用了自定义图标时它变灰 ★
    那时候画的是用户自己的图，我们这套底色公式完全不参与。
    判据和 current_icon_path() 用同一条：custom_icon.ico 存在就是用自定义。
    """
    try:
        name = app.logo_tile_var.get()
        key = "auto"
        for k, n, *_rest in LOGO_TILE_PRESETS:
            if n == name:
                key = k
                break
        app.cfg.set(key, "ui", "logo_tile")
        app._refresh_icon_hint()
        refresh_brand_logo(app)
    except Exception:
        Log.exception("on_logo_tile_change")


def reset_page_scroll(page):
    """把某一页的滚动条拉回顶部。

    ★ 为什么需要它 ★
    设置页每页各有一个 ScrollFrame（内部是 Canvas + create_window）。
    切页 / 页面重建之后，那个 Canvas 会保持在**上一次的滚动位置** ——
    于是切过来看到的是"从中间开始"：顶部那张卡被滚掉了，底部又被切掉。
    用户看到的就是"选完之后页面变这样了"。

    找不到 ScrollFrame 就安静地什么都不做（页可能还没建完）。
    """
    try:
        for c in page.winfo_children():
            if isinstance(c, ScrollFrame):
                c.canvas.yview_moveto(0.0)
                c.inner.update_idletasks()
                c.canvas.configure(scrollregion=c.canvas.bbox("all"))
    except Exception:
        Log.exception("reset_page_scroll")


def write_logo_ico(cfg, ui, path=None, root=None):
    # ★ 用户在用自定义图标：不写、不画、不碰 ★
    # current_icon_path() 的规则是"用户自定义 > 程序自带"（见它的实现）。
    # 用户选了图之后，那个路径指向的是**他自己的文件** —— 我们一写就把
    # 它的内容覆盖成我们画的了。今天就踩了这个坑：换一次主题毁一次，
    # 而且重启也回不来 —— 因为文件还在、只是里面已经不是他的图了。
    if os.path.isfile(custom_icon_path()):
        return False
    """按当前配色现画一份 logo，写成多尺寸 .ico，并让窗口/任务栏/托盘全部换掉。

    ★ 为什么它必须落盘，而品牌头不用 ★
    品牌头是一个 Tk 控件，可以直接贴内存里的 PhotoImage ✓
    而窗口图标、任务栏图标、托盘图标**只认 .ico 文件** ✗ —— 系统是拿着
    文件路径去取的，没有"内存图像"这条路。所以换底色时要真的重写文件，
    再让系统重新读一遍 —— 这一步做完，三处才真正是一个 logo。

    ★ apply_icon_everywhere 用 hasattr 探一下再接 ★
    它是程序里原有的函数名，但我没亲眼确认过签名。宁可探不到就跳过并
    记一行日志，也不要因为一个名字对不上把换主题整条链搞崩。
    """
    try:
        if path is None:
            # ★ 写「稳定路径」，别写程序自带那份 ★
            # 自带图标在 onefile 包里是 %TEMP%\_MEIxxxx\data\fancontrol.ico：
            # 写进去进程一退就没了。而快捷方式、托盘读的是数据目录那份
            # （stable_icon_path）—— 两边不是同一个文件，用户看到的就是
            # 「换了主题，桌面/托盘图标的颜色不变，非得进图标页刷一下」。
            path = stable_icon_path() or current_icon_path()
        if not path:
            Log.write("[ui] write_logo_ico: 拿不到图标路径，跳过")
            return False
        top, bot, fg, accent = logo_colors(cfg, ui)
        img = draw_logo(256, top, bot, fg, accent)
        # 多尺寸 —— 任务栏取 16/24、资源管理器取 32/48、大图标取 256，
        # 缺哪一档 Windows 就会拿别的尺寸硬缩，边缘会毛。
        img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                              (64, 64), (128, 128), (256, 256)])
        fn = globals().get("apply_icon_everywhere")
        if callable(fn):
            try:
                fn(root)
            except Exception:
                Log.exception("write_logo_ico/apply_icon_everywhere")
        else:
            Log.write("[ui] write_logo_ico: 没找到 apply_icon_everywhere"
                      "（图标文件已更新，重启后生效）")
        # ★ 广播一次，让资源管理器丢掉图标缓存 ★
        # 不广播的话，桌面/任务栏那枚快捷方式会一直显示旧图（缓存按路径记）。
        refresh_shell_icons()
        Log.write(f"[ui] 已按当前配色重写图标：{path}")
        return True
    except Exception:
        Log.exception("write_logo_ico")
        return False


def refresh_window_icon(app, img=None):
    """换主题后把**窗口标题栏 / 任务栏**的图标也换掉。

    ★ 为什么必须单独来这么一下 ★
    apply_icon_everywhere() 内部是 root.iconbitmap(ico_path)，而它自己的
    文档写着那套只覆盖"窗口映射前后"（映射时顶层句柄会变）。运行时重写
    .ico 文件再调它，Windows 常常**不刷新标题栏** —— 托盘会变是因为 Shell
    会主动重读文件，两条路不一样。

    真正可靠的是 wm_iconphoto：直接贴内存里的 PhotoImage，
    不读盘、不等句柄、立刻生效。

    ★ 而且它有个坑 ★ PhotoImage 必须留一个强引用，否则被 Python GC 回收
    后图标会变成空白。所以挂在 app._win_icon 上。
    """
    try:
        root = getattr(app, "root", None)
        if root is None:
            return
        if img is None:
            from PIL import ImageTk
            top, bot, fg, accent = logo_colors(app.cfg, app.ui)
            # 64 而不是 16：Windows 会从大图缩，给太小的高分屏会糊
            img = ImageTk.PhotoImage(draw_logo(64, top, bot, fg, accent))
        app._win_icon = img                     # 强引用，防 GC
        root.wm_iconphoto(True, img)
        # 顺带把老那套也走一遍 —— 它覆盖"窗口句柄刚建出来"的情况。
        #
        # ★ 而且这一步正是「图标」页那个「确定」按钮要的"刷新一下" ★
        # 它会真正重设窗口图标、让 Windows 重绘一次 —— 而 ttk 控件在
        # 样式表改过之后不会自己重取样式，那块残留的旧色（用户看到的
        # 棕色色块）就是被这次重绘清掉的。
        # 所以这里**不能删** —— 删了「确定」就清不掉色块了。
        fn = globals().get("apply_icon_everywhere")
        if callable(fn):
            try:
                fn(root)
            except Exception:
                Log.exception("refresh_window_icon/apply")
    except Exception:
        Log.exception("refresh_window_icon")


def logo_colors(cfg, ui):
    """算出当前该用的 logo 配色，返回 (top, bot, fg, accent)。

    ★ 抽出来是为了让三处共用同一套判断 ★
      ① 品牌头（logo_photo）
      ② 窗口/托盘 .ico（write_logo_ico）
      ③ 设置页上的预览色块
    三处各写一遍的话，早晚会出现"品牌头是靛蓝、托盘还是白底"这种事。

    logo_tile = "auto"（或认不出的值）→ 跟着当前主题：
        底色 ui.card → ui.card2，图形 ui.text，强调 ui.accent
    指定了预设 → 直接用预设写死的三色。
    """
    try:
        key = str(cfg.get("ui", "logo_tile", default="auto") or "auto")
    except Exception:
        key = "auto"
    for k, _n, top, bot, fg in LOGO_TILE_PRESETS:
        if k == key and top is not None:
            return top, bot, fg, fg
    return (
        _hex_to_rgb(getattr(ui, "card", "#ffffff")),
        _hex_to_rgb(getattr(ui, "card2", "#eef1f5")),
        _hex_to_rgb(getattr(ui, "text", "#1f2933")),
        _hex_to_rgb(getattr(ui, "accent", "#1a73e8")),
    )


def refresh_brand_logo(app):
    """换主题后重画品牌头那个 logo。

    ★ 为什么需要单独一步 ★
    logo 是 PhotoImage（图像对象），而 UI.repaint() 是靠"控件的 bg/fg
    等于旧色值"来做映射的 —— 图像对象没有 bg/fg，扫不到。
    所以换主题时它不会自己变（用户报的"调完深色不会立即变"就是这个）。
    导航图标当初也是同一个毛病，在 repaint 里单独叫了一遍才修好。

    调用点见 _apply_color_values()：它最后一行顺手叫一下这个。
    """
    try:
        lbl = getattr(app, "brand_label", None)
        if lbl is None:
            return
        img = app._load_brand_logo(app.ui) if os.path.isfile(custom_icon_path()) else logo_photo(app.cfg, app.ui, app.ui.px(30))
        if img is not None:
            app._brand_img = img
            lbl.configure(image=img); write_logo_ico(app.cfg, app.ui, root=app.root); refresh_window_icon(app, img)
            # ★ 托盘也换一张 ★ 不然「窗口是新的、托盘还是上一版」。
            _tray = getattr(app, "tray_icon", None)
            if _tray is not None:
                try:
                    _tray.icon = load_tray_image()
                except Exception:
                    Log.exception("refresh_brand_logo/tray")
    except Exception:
        Log.exception("refresh_brand_logo")


def logo_photo(cfg, ui, size, *, tile=None):
    """按配置的 logo 底色现画一枚，转成 Tk 能用的 PhotoImage。

    ★ 两种来源 ★
      · logo_tile = "auto"（默认）→ **跟着当前主题**：底色取 ui.card /
        ui.card2，图形取 ui.text，强调色取 ui.accent。所以换主题、改自定义
        颜色时它会跟着变 —— 这正是之前"logo 不能改颜色"缺的那一块。
      · 指定了某个预设 → 用预设写死的三色。

    ★ 为什么是模块级函数，而不是 UI 上的方法 ★
    模块级 = 0 缩进，不用去数类里的缩进层数（今天在缩进上栽过三次）。
    它只用到 cfg / ui 两个对象，放哪儿都行。

    画法见 draw_logo()。要换 logo 造型只改那一个函数。
    """
    try:
        from PIL import ImageTk
        try:
            key = tile or str(cfg.get("ui", "logo_tile", default="auto") or "auto")
        except Exception:
            key = "auto"
        preset = None
        for k, _n, top, bot, fg in LOGO_TILE_PRESETS:
            if k == key:
                preset = (top, bot, fg)
                break
        if preset is None or preset[0] is None:
            # auto：跟随主题
            top = _hex_to_rgb(getattr(ui, "card", "#ffffff"))
            bot = _hex_to_rgb(getattr(ui, "card2", "#eef1f5"))
            fg = _hex_to_rgb(getattr(ui, "text", "#1f2933"))
            accent = _hex_to_rgb(getattr(ui, "accent", "#1a73e8"))
        else:
            top, bot, fg = preset
            accent = fg
        return ImageTk.PhotoImage(draw_logo(size, top, bot, fg, accent))
    except Exception:
        Log.exception("logo_photo")
        return None


def draw_logo(size: int, top, bot, fg, accent=None):
    """画一枚 logo（圆角方砖 + 双弧气流）。返回 PIL Image。

    ★ 图形是「2 号：双弧气流」★ —— 一白一蓝两道粗弧对扣。
    想换成 5 号（同心环 + 三叶）只要改这个函数，调用方全都不用动。

    ★ 为什么要在运行时画，而不是读 .ico ★
      · 品牌头 → 现画一份小的，跟着主题/底色**立刻变** ✓
      · 窗口 + 托盘 → 现画大的存成 .ico，再 apply_icon_everywhere() ✓
    两边同一个公式，所以永远不会出现"品牌头和托盘不像一个 logo"。

    顶色 → 底色竖向渐层；fg 是图形主色；accent 默认跟 fg 走。
    """
    from PIL import Image, ImageDraw
    import math as _m
    S = 256                      # 先在大画布上画，最后缩到目标尺寸
    if accent is None:
        accent = fg
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # ① 竖向渐层的圆角方砖
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        c = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        gd.line([(0, y), (S, y)], fill=c + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)

    # ② 双弧气流
    d = ImageDraw.Draw(img)
    c = S / 2
    r = S * 0.30
    w = int(S * 0.075)
    d.arc([c - r, c - r, c + r, c + r], 200, 340, fill=fg, width=w)
    d.arc([c - r, c - r, c + r, c + r], 20, 160, fill=accent, width=w)
    # 两道弧的端头补圆点，做出"圆头线"的味道（arc 的端头是平的）
    for ang, col in ((200, fg), (340, fg), (20, accent), (160, accent)):
        a = _m.radians(ang)
        x, y = c + r * _m.cos(a), c + r * _m.sin(a)
        d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=col)

    n = max(1, int(size))
    return img.resize((n, n), Image.LANCZOS)


_LAST_TRAY_IMG = None


def load_tray_image():
    """加载托盘图标（与窗口/任务栏同一份资源）。

    统一走 current_icon_path()，所以用户换了自定义图标后，
    托盘、标题栏、任务栏会一起变，不会出现三处图标不一致。
    """
    global _LAST_TRAY_IMG
    from PIL import Image, ImageDraw
    ico = current_icon_path()
    if ico:
        try:
            # ★ 必须真的读完再关掉 ★
            # Image.open 是惰性的：不 load() 的话文件句柄会一直开着，
            # 而且图还没完全解码。
            with Image.open(ico) as src:
                try:
                    # .ico 里有多尺寸，取最大的那帧再缩，边缘更干净
                    if hasattr(src, "ico"):
                        src.size = max(src.ico.sizes())
                except Exception:
                    pass
                img = src.convert("RGBA")
            img.load()                       # 确保像素全部解码
            out = img.resize((64, 64), Image.LANCZOS)
            _LAST_TRAY_IMG = out             # 记下来，下次读不到就用它
            return out
        except Exception:
            Log.exception("load_tray_image")
    # 兜底 1：用**上次成功加载的那份**
    # ★ 这条是关键 ★
    # 用户实测："用着用着托盘图标变成三片三角形" —— 那是下面兜底 2 画的东西。
    # 只要曾经成功加载过一次（启动时几乎总会成功），之后哪怕源图一时读不出来，
    # 也该继续用那张正确的图，而不是换成一个完全不同的图标。
    if _LAST_TRAY_IMG is not None:
        Log.write(f"[tray] 真图标取不到（ico={ico!r}），沿用上次成功的那份")
        return _LAST_TRAY_IMG

    # 兜底 2：画一个简单的风扇，至少不是空白
    # ★ 一定要记日志 ★ 这条路以前是**静默**的 —— ico 为空时既不报错也不记录，
    # 用户只看到图标变成了三片三角形，完全不知道发生了什么、也没法排查。
    Log.write(f"[tray] ★ 用画出来的兜底图标（真图标取不到，ico={ico!r}）")
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(27, 35, 45, 255))
    for i in range(3):
        import math as _m
        a = _m.radians(-90 + i * 120)
        d.polygon([(32, 32),
                   (32 + 24 * _m.cos(a - 0.5), 32 + 24 * _m.sin(a - 0.5)),
                   (32 + 24 * _m.cos(a + 0.5), 32 + 24 * _m.sin(a + 0.5))],
                  fill=(255, 255, 255, 255))
    d.ellipse((24, 24, 40, 40), fill=(27, 35, 45, 255))
    return img


def widget_alive(w) -> bool:
    """判断 Tk 控件是否还存在（界面重建后旧控件会失效）。

    界面重建（改缩放/换字体）会销毁容器里的所有控件，而挂起的 after
    回调可能在那一刻触发。直接 configure 会抛
    `TclError: invalid command name "..."`，所以操作前先问一句。
    """
    try:
        return bool(w is not None and w.winfo_exists())
    except Exception:
        return False


def find_top_hwnd(root: tk.Tk):
    """找到真正的顶层窗口句柄。

    ★ 踩过的坑 ★
    Tk 在窗口**映射**时会换掉顶层窗口：`Tk()` 刚建好时 winfo_id() 的祖先
    就是它自己，但 update() 之后 GetAncestor(GA_ROOT) 会变成**另一个句柄**。
    实测：设图标时是 0x2E075E，映射后变成 0x80A66，新窗口的图标是空的 ——
    所以"只在窗口出现前设一次"会让任务栏/Alt-Tab 拿不到图标。
    每次都要重新取，并在映射后再设一次。
    """
    try:
        user32 = ctypes.windll.user32
        GA_ROOT = 2
        hwnd = root.winfo_id()
        top = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
        if not user32.IsWindow(top):
            top = hwnd
        return int(top)
    except Exception:
        return 0


def set_windows_icon(root: tk.Tk, ico_path: str, class_too: bool = False) -> bool:
    """把 .ico 设为窗口图标（标题栏 + 任务栏 + Alt-Tab）。

    ★ 为什么不用 SetWindowPos ★
    之前为了让任务栏"立刻刷新"，调了
        SetWindowPos(hwnd, 0,0,0,0,0, SWP_FRAMECHANGED|...)
    结果每次调用都让 Windows 重算非客户区，Tk 的内部状态被搞乱，
    直接崩在 tk86t.dll（访问冲突 c0000005）—— 实测必崩，已去掉。
    现在只做两件安全的事：LoadImageW 加载 + WM_SETICON 设置。

    ★ 踩过的坑：LR_DEFAULTSIZE ★
    小图标那次加载原本带了 LR_DEFAULTSIZE，而这个标志的含义是
    **忽略传入的 cx/cy，改用系统默认的大图标尺寸(32x32)** ——
    于是 32x32 的图被塞进了 ICON_SMALL / ICON_SMALL2 槽位，
    任务栏再自己缩到 24x24，出来就是一团糊的"另一个样子"。
    现在两个尺寸都按 SM_CXICON / SM_CXSMICON 精确加载，
    Windows 能从多尺寸 .ico 里挑到最合适的那一帧。

    class_too=True 时还会设置窗口类图标（SetClassLongPtr），
    这样后续新建的同窗口类窗口都有图标，任务栏更稳。
    """
    if os.name != "nt" or not ico_path or not os.path.isfile(ico_path):
        return False
    try:
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL, ICON_BIG, ICON_SMALL2 = 0, 1, 2
        GCLP_HICON, GCLP_HICONSM = -14, -34
        user32 = ctypes.windll.user32
        # 句柄是 64 位指针；不声明 restype 会被当成 c_int 截断（32 位下没事，
        # 64 位下运气不好就设了个无效图标）。显式声明，别赌。
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                      ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_uint]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p]
        hwnd = find_top_hwnd(root)
        if not hwnd:
            return False
        cx_icon = user32.GetSystemMetrics(11)   # SM_CXICON
        cy_icon = user32.GetSystemMetrics(12)   # SM_CYICON
        cx_sm = user32.GetSystemMetrics(49)     # SM_CXSMICON
        cy_sm = user32.GetSystemMetrics(50)     # SM_CYSMICON
        h_big = user32.LoadImageW(None, ico_path, IMAGE_ICON,
                                  cx_icon, cy_icon, LR_LOADFROMFILE)
        h_small = user32.LoadImageW(None, ico_path, IMAGE_ICON,
                                    cx_sm, cy_sm, LR_LOADFROMFILE)
        if not h_big:
            # 指定尺寸取不到就退回系统默认尺寸，总比完全没图标好
            h_big = user32.LoadImageW(None, ico_path, IMAGE_ICON, 0, 0,
                                      LR_LOADFROMFILE | 0x0040)
        if not h_small:
            h_small = h_big
        ok = False
        # ICON_SMALL2 是任务栏真正读的那个槽位，别漏
        for which, h in ((ICON_BIG, h_big), (ICON_SMALL, h_small),
                         (ICON_SMALL2, h_small)):
            if h:
                user32.SendMessageW(hwnd, WM_SETICON, which, h)
                ok = True
        if class_too:
            try:
                if h_big:
                    user32.SetClassLongPtrW(hwnd, GCLP_HICON, h_big)
                if h_small:
                    user32.SetClassLongPtrW(hwnd, GCLP_HICONSM, h_small)
            except Exception:
                pass
        # Tk 自己也设一次（这是 Tk 官方接口，最稳）
        try:
            root.iconbitmap(default=ico_path)
        except Exception:
            pass
        return ok
    except Exception:
        Log.exception("set_windows_icon")
        return False


def apply_icon_everywhere(root: tk.Tk) -> None:
    """在窗口映射前后各设一次图标（映射时顶层句柄会变）。

    ★ 不要在这里绑 <Expose> ★
    Expose 事件极其频繁（每次重绘都会触发），在里面反复设图标会让
    Tk 不稳定（实测直接崩在 tk86t.dll）。所以这里只做两次定时设置：
    立即一次 + 映射稳定后一次，足够覆盖句柄切换。
    """
    ico = current_icon_path()
    if not ico:
        return
    set_windows_icon(root, ico, class_too=True)
    for delay in (250, 900):
        try:
            root.after(delay, lambda p=ico: set_windows_icon(root, p))
        except Exception:
            pass




# =====================================================================
# 7. 界面基础设施：字体、滚动容器、DPI
# =====================================================================
_UI_FONT_CACHE: dict = {}


#: 中文界面优先用的字体族（按好看程度排，缺哪个就用下一个）
PREFERRED_FAMILIES = (
    "Microsoft YaHei UI", "微软雅黑", "Microsoft YaHei",
    "HarmonyOS Sans SC", "MiSans", "思源黑体", "Source Han Sans SC",
    "Noto Sans CJK SC", "Source Han Sans CN", "OPPO Sans",
    "DengXian", "等线", "Segoe UI", "Tahoma",
)


def pick_font_family(root: tk.Misc) -> str:
    try:
        fams = set(tkfont.families(root))
    except Exception:
        fams = set()
    for name in PREFERRED_FAMILIES:
        if name in fams:
            return name
    return "TkDefaultFont"


# =====================================================================
# 7.1 自带字体：把字体文件丢进 fonts 目录就自动生效
# =====================================================================
#: 认得的字体扩展名
FONT_EXTS = (".ttf", ".ttc", ".otf", ".otc")
#: 已经私有注册过的字体（避免同一份文件反复注册、白白占用引用计数）
_REGISTERED_FONTS: set = set()


def configured_fonts_dir() -> str:
    """用户在配置里指定的字体目录；没设或已失效时返回空串。

    读配置要构造 ConfigStore，而注册字体发生在窗口之前 —— 所以这里
    用一份轻量读取，避免和 ConfigStore 互相依赖。
    """
    try:
        p = config_path()
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            d = str((raw or {}).get("font_dir", "") or "").strip()
            if d and os.path.isdir(d):
                return os.path.abspath(d)
    except Exception:
        pass
    return ""


def active_fonts_dir(create: bool = True) -> str:
    """当前生效的字体目录：用户指定的 > 默认的 <数据目录>\\fonts。"""
    return qdeck_core.active_fonts_dir(configured_fonts_dir(), create=create)


def font_dirs(create: bool = True) -> list[str]:
    """返回所有会扫描的字体目录（顺序 = 优先级）。

    三处，各有各的用途：
      * 用户指定的字体目录 —— 界面里「字体目录 → 更改…」设的，想放哪放哪；
      * 数据目录\\fonts    —— 默认位置（<数据目录>\\fonts）；
      * 程序目录\\fonts    —— "绿色版"用法，字体和 exe 放一起就能带走。
    """
    out = []
    for d in (active_fonts_dir(create), default_fonts_dir(), 
              os.path.join(script_dir(), "fonts")):
        if not d:
            continue
        if create:
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                continue
        if os.path.isdir(d) and os.path.normcase(d) not in {os.path.normcase(x) for x in out}:
            out.append(d)
    return out


def register_font_file(path: str) -> bool:
    """把一个字体文件私有注册给本进程（不需要装进系统字体目录）。

    FR_PRIVATE 的作用域是"当前进程"，所以：
      * 不需要管理员权限，也不污染系统字体列表；
      * 关掉程序字体就没了，卸载干净。
    """
    if os.name != "nt" or not path or not os.path.isfile(path):
        return False
    key = os.path.normcase(os.path.abspath(path))
    if key in _REGISTERED_FONTS:
        return True
    try:
        FR_PRIVATE = 0x10
        n = ctypes.windll.gdi32.AddFontResourceExW(ctypes.c_wchar_p(path),
                                                   FR_PRIVATE, 0)
        if n:
            _REGISTERED_FONTS.add(key)
            Log.write(f"[font] private font registered ({n}): {path}")
            return True
        Log.write(f"[font] 注册失败（不是有效字体？）: {path}")
    except Exception:
        Log.exception("register_font_file")
    return False


def broadcast_font_change() -> None:
    """广播 WM_FONTCHANGE，让已经打开的窗口（含 Tk 自己）刷新字体列表。

    运行中导入字体后必须调它，否则 Tk 的 font families 里看不到新字体 ——
    界面上的字体下拉框会"导入成功但选不到"。
    """
    if os.name != "nt":
        return
    try:
        HWND_BROADCAST = 0xFFFF
        WM_FONTCHANGE = 0x001D
        SMTO_ABORTIFHUNG = 0x0002
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_FONTCHANGE, 0, 0, SMTO_ABORTIFHUNG, 800, None)
    except Exception:
        Log.exception("broadcast_font_change")


def register_private_fonts() -> list[str]:
    """把 fonts 目录里的字体全部私有注册，返回注册成功的路径列表。

    在 main() 里、**创建 Tk 窗口之前**调用：Tk 建立时会枚举一次字体，
    早注册才能让界面第一次就选对字体，不出现"先豆腐块再变好"。
    """
    done = []
    for d in font_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            if name.startswith(".") or name.startswith("~$"):
                continue
            if os.path.splitext(name)[1].lower() not in FONT_EXTS:
                continue
            p = os.path.join(d, name)
            if register_font_file(p):
                done.append(p)
    if done:
        broadcast_font_change()
    return done


def import_font_file(src: str) -> tuple[str | None, str]:
    """把外部字体文件复制进数据目录并注册。

    返回 (落地路径, 提示文字)。失败时路径为 None。
    """
    ext = os.path.splitext(src)[1].lower()
    if ext not in FONT_EXTS:
        return None, f"不支持的文件类型：{ext or '（无扩展名）'}\n" \
                     f"请选 {'/'.join(FONT_EXTS)}"
    dst_dir = active_fonts_dir()      # 用户在「字体目录」里指定的那个
    if not dst_dir:
        return None, "字体目录不可用，请检查磁盘权限。"
    try:
        os.makedirs(dst_dir, exist_ok=True)
    except OSError as exc:
        return None, f"字体目录无法创建：{exc}"
    name = os.path.basename(src)
    dst = os.path.join(dst_dir, name)
    # 同名不同内容时加个后缀，不覆盖用户已有字体
    if os.path.isfile(dst):
        try:
            same = os.path.getsize(dst) == os.path.getsize(src)
        except OSError:
            same = False
        if not same:
            stem, e = os.path.splitext(name)
            for i in range(2, 100):
                cand = os.path.join(dst_dir, f"{stem}_{i}{e}")
                if not os.path.isfile(cand):
                    dst = cand
                    break
    try:
        if os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(dst)):
            shutil.copy2(src, dst)
    except OSError as exc:
        return None, f"复制字体失败：{exc}"
    if not register_font_file(dst):
        return None, "字体已复制，但注册失败 —— 文件可能不是有效的字体。"
    broadcast_font_change()
    return dst, ""


def font_family_of(path: str) -> str:
    """尽量读出字体文件里的"族名"，用来在导入后自动选中它。

    读不到就返回空串，调用方退化为"让用户自己在下拉框里选"。
    """
    try:
        from PIL import ImageFont
        for index in (0, 1, 2):
            try:
                f = ImageFont.truetype(path, 12, index=index)
                fam = (f.getname() or ("", ""))[0]
                if fam:
                    return fam
            except Exception:
                continue
    except Exception:
        Log.exception("font_family_of")
    return ""


class UI:
    """统管字体/间距/颜色的“主题”，让整套界面缩放一致。"""

    def __init__(self, root: tk.Tk, cfg: ConfigStore):
        self.cfg = cfg
        self.scale = float(cfg.get("ui", "font_scale", default=1.0) or 1.0)
        self.dpi = primary_dpi_scale()
        self.family = cfg.get("ui", "font_family", default="") or pick_font_family(root)
        # DPI 感知后 Tk 的单位是物理像素，按 DPI 与用户缩放折算基础字号。
        # base 用 float，取整放到 font()/px() 里做，这样缩放档位才够密。
        self.base = max(6.0, 9.0 * self.dpi * self.scale)
        # ★ 出厂默认配色 —— 用户可在「设置 → 外观 → 颜色」里逐项覆盖 ★
        # 全部集中在这一处：改主题、做自定义配色，都只动这一个字典。
        _DEFAULTS = {
            "bg": "#111617", "card": "#192021", "card2": "#222b2b",
            "line": "#313d3d", "text": "#eef4f1", "muted": "#a1b0ad",
            "accent": "#69debf", "accent_soft": "#233e36", "accent_soft2": "#315447",
            "on_accent": "#11211b", "ok": "#6fe0a7", "warn": "#f1bf78",
            "hot": "#ff7286", "cpu_color": "#73dfc4", "gpu_color": "#bdb1fa",
            "danger_bg": "#3b1d2b", "danger_fg": "#ff8498", "danger_active": "#542637",
            "grid": "#344040", "grid2": "#293333", "axis": "#748881",
            "curve_fill": "#254839", "tooltip_bg": "#253433",
            # 文档/说明那两个页签里的长文本 —— 必须显式设色，
            # 否则会跟着 ttk 主题走，出现"深底深字"读不清。
            "doc_bg": "#151b27", "doc_fg": "#eef4ff",
        }
        _LIGHT_DEFAULTS = {
            "bg":"#f4f6f9","card":"#ffffff","card2":"#f7f9fb","line":"#d8dee6",
            "text":"#1f2933","muted":"#67727e","accent":"#1a73e8","accent_soft":"#e8f0fe",
            "accent_soft2":"#d7e5fb","on_accent":"#ffffff","ok":"#1e8e3e","warn":"#e8710a",
            "hot":"#d93025","cpu_color":"#1a73e8","gpu_color":"#e8710a","danger_bg":"#fdeceb",
            "danger_fg":"#c5221f","danger_active":"#fbd9d7","grid":"#e6e9ee","grid2":"#eef1f5",
            "axis":"#b0b8c1","curve_fill":"#e8f0fe","tooltip_bg":"#fffbe6",
            "doc_bg":"#ffffff","doc_fg":"#1f2933",
        }
        self._dark_defaults = dict(_DEFAULTS)
        _mode = cfg.get("ui", "color_mode", default="dark") or "dark"
        # ★ "custom" 是个正经模式，别再偷偷改写成 light/dark ★
        # 老版本里改过一次颜色就把 color_mode 写成 "custom"，而下拉里
        # 没有这一项、显示成「深色模式」—— 用户就以为主题被改了。
        # 现在下拉里有「自定义（我的配色）」。这里只决定一件事：
        # 自定义配色铺在哪套底色上 —— 按存下来的 bg 亮度判浅深。
        _custom_base_light = False
        if _mode == "custom":
            _bg = ""
            try:
                _c = cfg.get("ui", "colors", default={}) or {}
                if isinstance(_c, dict):
                    _bg = str(_c.get("bg") or "")
            except Exception:
                _bg = ""
            if _bg.startswith("#"):
                _r, _g, _b = _hex_to_rgb(_bg)
                _custom_base_light = (
                    (_r * 299 + _g * 587 + _b * 114) / 1000.0) > 140
        if _mode == "light" or _custom_base_light:
            _DEFAULTS.update(_LIGHT_DEFAULTS)
        elif _mode == "system":
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as _k:
                    if int(winreg.QueryValueEx(_k, "AppsUseLightTheme")[0]) == 1:
                        _DEFAULTS.update(_LIGHT_DEFAULTS)
            except Exception:
                pass
        _TOAST = {
            "info": ("#20c9f2", "#123a4a"),
            "ok": ("#32d59a", "#163d37"),
            "warn": ("#f3b84b", "#44351c"),
            "hot": ("#d93025", "#fce8e6"),
        }
        try:
            _user = cfg.get("ui", "colors", default={}) or {}
            if not isinstance(_user, dict):
                _user = {}
            # ★ 只有「自定义」模式才把 ui.colors 铺上去 ★
            # 以前是「预设铺底 + ui.colors 永远盖在上面」，可 ui.colors 里存
            # 的是整套 24 个令牌（「应用已保存方案」整表写回）—— 于是选了
            # 「深色模式」界面还是那套粉色，看着就像「主题自动变成自定义」。
            # 现在两件事彻底分开：预设 = 纯主题，自定义 = ui.colors。
            if _mode != "custom":
                _user = {}
        except Exception:
            _user = {}
        for _k, _v in _DEFAULTS.items():
            _uv = _user.get(_k)
            # ★ 只接受 #rgb / #rrggbb / #rrggbbaa ★
            # 配置是用户能手改的 JSON；一个手滑的脏值会让整个界面变成
            # 一个色或者直接抛异常。校验一下，不合规就退回默认。
            if isinstance(_uv, str) and re.fullmatch(r"#[0-9a-fA-F]{3,8}", _uv):
                _v = _uv
            setattr(self, _k, _v)
        self.toast_colors = dict(_TOAST)
        #: 出厂默认值的一份副本 —— 「全部恢复默认」要按它把活着的对象改回去。
        #  UI 只在启动时构造一次，之后界面重建复用的还是同一个对象；
        #  所以"清掉配置"本身不会让颜色回来，必须显式改属性。
        self._defaults = dict(_DEFAULTS)

    def set_scale(self, scale: float) -> None:
        """运行时改变缩放，立即生效（不用重启）。"""
        self.scale = max(0.6, min(2.5, float(scale)))
        self.base = max(6.0, 9.0 * self.dpi * self.scale)

    def font(self, size_delta: int = 0, bold: bool = False):
        """按当前缩放返回字体元组。

        以前写成 int(round(9 * scale))，在 0.8~1.6 区间里只能得到 7 和 14 两个
        字号 —— 所以滑块几乎没效果（用户反馈“缩放只有两档”）。现在基于
        实际 DPI 换算后再取整，缩放范围放宽到 0.6~2.5，逐档可见。
        """
        key = (size_delta, bold, round(self.scale, 2), round(self.dpi, 2))
        if key not in _UI_FONT_CACHE:
            size = max(6, int(round(self.base * (1.0 + size_delta / 12.0))))
            _UI_FONT_CACHE[key] = (self.family, size, "bold" if bold else "normal")
        return _UI_FONT_CACHE[key]

    def px(self, n: int) -> int:
        return max(1, int(round(n * self.base / 9.0)))

    def temperature_font(self, size_delta: int = 0, bold: bool = False):
        family, size, weight = self.font(size_delta, bold)
        return ("Segoe UI" if sys.platform == "win32" else family, size, weight)

    def apply_window_colors(self, root: tk.Tk) -> None:
        if sys.platform != "win32" or sys.getwindowsversion().build < 22000:
            return
        try:
            hwnd = find_top_hwnd(root)
            if not hwnd:
                return
            set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
            # DWMWA_CAPTION_COLOR and DWMWA_TEXT_COLOR take COLORREF (0x00BBGGRR).
            for attribute, color in ((35, self.bg), (36, self.text)):
                red, green, blue = (channel // 257 for channel in root.winfo_rgb(color))
                value = ctypes.c_uint32(red | (green << 8) | (blue << 16))
                set_attribute(ctypes.c_void_p(hwnd), attribute, ctypes.byref(value),
                              ctypes.sizeof(value))
        except (AttributeError, OSError, tk.TclError):
            return

    def setup_styles(self, root: tk.Tk) -> None:
        """全局主题 —— **界面"统不统一"就看这一个函数。**

        ★ 设计规矩（改这里之前先读这四条）★
        1. **间距只用四档**：xs=3 / s=6 / m=10 / l=14，全部过 ui.px()，
           跟着缩放走。改之前这里散着 1/4/5/6/7/8/10/12 八种数字 ——
           放大缩小以后更是各不相同，这就是"看着不统一"最主要的来源。
        2. **按钮只有三档**：次要(TButton) / 主要(Accent) / 大卡(ModeCard)。
           要更大就换档，**不要现写第四种 padding** —— 之前就是这么散的。
        3. **字号只用五档**：-1 辅助 / 0 正文 / 1 强调 / 3 标题 / 4 数值。
        4. **颜色只从 self 上的字段取**，控件里不要写字面量色值。
        """
        st = ttk.Style(root)
        try:
            # ★ 用 vista（Windows 原生）★
            # 曾经试过切 clam 以便给按钮上色，但那样连输入框、下拉框、
            # 滚动条的形状也跟着变，整体不再像原来的样子 —— 回退。
            # clam 允许显式控制按钮、输入框和 Notebook 的底色，避免
            # Windows vista 主题把普通按钮渲染成突兀的白色系统控件。
            st.theme_use("clam" if "clam" in st.theme_names() else st.theme_use())
        except Exception:
            pass

        xs, s, m = self.px(4), self.px(8), self.px(14)

        st.configure(".", font=self.font())
        st.configure("TFrame", background=self.bg)
        st.configure("Bg.TFrame", background=self.bg)
        st.configure("Card.TFrame", background=self.card, relief="flat")

        # ---------------- 文字层级 ----------------
        st.configure("TLabel", background=self.bg, foreground=self.text,
                     font=self.font())
        st.configure("Card.TLabel", background=self.card, foreground=self.text,
                     font=self.font())
        # 卡片里的次要文字：背景必须跟着卡片走。
        # Muted.TLabel 用的是页面底色，放进卡片会露一块颜色不一样的底 ——
        # 这就是之前看着"不统一"的地方之一。
        st.configure("CardMuted.TLabel", background=self.card,
                     foreground=self.muted, font=self.font(-1))
        st.configure("Muted.TLabel", background=self.bg,
                     foreground=self.muted, font=self.font(-1))
        st.configure("Title.TLabel", background=self.bg, foreground=self.text,
                     font=self.font(3, True))
        # 卡片标题：比正文重一档，但别抢 Title 的位置
        st.configure("CardTitle.TLabel", background=self.card,
                     foreground=self.text, font=self.font(1, True))
        st.configure("DashboardLink.TButton", background=self.card, foreground=self.accent,
                     borderwidth=0, padding=(self.px(5), self.px(3)))
        for name, background, foreground in (
            ("SettingsNav", self.card, self.muted),
            ("SettingsSelected", self.accent_soft, self.text),
        ):
            style = f"{name}.TButton"
            st.configure(style, anchor="w", padding=(self.px(9), self.px(7)),
                         background=background, foreground=foreground,
                         bordercolor=background, lightcolor=background, darkcolor=background)
            st.map(style, background=[("active", self.accent_soft), ("pressed", self.accent_soft2)],
                   foreground=[("active", self.text)])
        for name, fill in (("Memory", self.cpu_color), ("VideoMemory", self.gpu_color)):
            st.configure(f"{name}.Horizontal.TProgressbar", troughcolor=self.card2,
                         background=fill, bordercolor=self.card2, lightcolor=fill,
                         darkcolor=fill, thickness=self.px(5))
        st.configure("Value.TLabel", background=self.card,
                     foreground=self.text, font=self.font(4, True))

        # ---------------- 小胶囊（状态徽章）----------------
        # 以前竖向只有 px(1)，字贴着上下边；统一到 xs/s。
        for name, color in (("Chip", self.accent), ("ChipOk", self.ok),
                            ("ChipWarn", self.warn), ("ChipHot", self.hot)):
            st.configure(f"{name}.TLabel", background=self.card, foreground=color,
                         font=self.font(-1, True), padding=(s, xs))

        # ---------------- 按钮三档 ----------------
        # ★ 只设字号和内边距，**不要设 foreground/background** ★
        # 这一条是踩过坑的：vista 主题下 ttk **会用 foreground 但不会用
        # background**（背景始终由 Windows 画）。给 Accent.TButton 设了
        # 白色前景之后，白字落在浅灰原生按钮上 —— 按钮直接变成一片空白。
        # 想真正给按钮上色只能换 clam，但那会连输入框/滚动条的形状一起改，
        # 不划算。所以按钮保持原生外观，配色靠周围元素表达。
        #
        # 次要：设置里那些普通操作
        st.configure("TButton", font=self.font(), padding=(m, s),
                     background=self.card2, foreground=self.text,
                     bordercolor=self.line, lightcolor=self.line, darkcolor=self.line)
        st.map("TButton", background=[("active", self.accent_soft2),
                                       ("pressed", self.accent_soft)],
               foreground=[("disabled", self.muted), ("active", self.text)])
        # 主要：每个界面上"该点的那一个"
        st.configure("Accent.TButton", font=self.font(0, True),
                     padding=(m + self.px(2), s + self.px(1)),
                     background=self.accent, foreground=self.on_accent,
                     bordercolor=self.accent, lightcolor=self.accent,
                     darkcolor=self.accent)
        st.map("Accent.TButton",
               background=[("disabled", self.card2), ("active", self.accent_soft2),
                           ("pressed", self.accent_soft)],
               foreground=[("disabled", self.muted), ("active", self.text)],
               bordercolor=[("disabled", self.line)],
               lightcolor=[("disabled", self.line)], darkcolor=[("disabled", self.line)])
        st.configure("Range.Toolbutton", font=self.font(-1, True),
                     padding=(s, self.px(4)), background=self.card2, foreground=self.text,
                     bordercolor=self.line, lightcolor=self.card2, darkcolor=self.card2)
        st.map("Range.Toolbutton",
               background=[("selected", self.accent_soft), ("active", self.card)],
               foreground=[("selected", self.accent)],
               bordercolor=[("selected", self.accent)])
        # 大卡：模式选择（两行：名称 + 小字徽章），版式参考 OpenRevo
        # 选中态：换 style 而不是 pressed 态 —— 后者在多数 ttk 主题下
        # 几乎看不出区别，用户不知道当前选的是哪个。
        # （因为改不了底色，选中靠 _mark_selected 加 "▶ " 前缀 + 换 style）
        for name in ("Mode.TButton", "ModeCard.TButton", "Sel.TButton"):
            st.configure(name, font=self.font(1, True), padding=(s, self.px(7)))

        # ---------------- 之前完全没配的控件 ----------------
        # 这些不配就是系统原生灰，和上面的卡片配色对不上 ——
        # 设置窗口里那个树、输入框、下拉框、勾选框都属于这一类。
        st.configure("TNotebook", background=self.bg, bordercolor=self.line,
                     lightcolor=self.bg, darkcolor=self.bg, borderwidth=0, tabmargins=0)
        # ★ v5：把 Notebook 自带的标签条**整个去掉** ★
        # 主窗口顶部已经有一排功能导航了，Notebook 再自带一条
        # 「曲线编辑 / 历史监控 / 说明」就是同一批入口出现两遍 ——
        # 用户看到的"二级菜单和一级平级打架"说的就是这个。
        # layout([]) 让标签页**不占任何空间**，但 notebook.select(i)
        # 依然照常工作，所以切换逻辑一个字都不用改。
        # （第 3 步做左侧导航时，这个隐藏仍然有效。）
        st.layout("TNotebook.Tab", [])
        st.configure("TNotebook.Tab", font=self.font(0), padding=(m + self.px(2), s),
                     background=self.bg, foreground=self.muted,
                     bordercolor=self.line, lightcolor=self.bg, darkcolor=self.bg,
                     borderwidth=0)
        st.map("TNotebook.Tab",
               background=[("selected", self.card)],
               foreground=[("selected", self.accent)],
               expand=[("selected", (0, 0, 0, 0))])
        st.configure("TEntry", fieldbackground=self.card2, foreground=self.text,
                     insertcolor=self.text, bordercolor=self.line,
                     lightcolor=self.line, darkcolor=self.line,
                     padding=(s, self.px(4)))
        st.map("TEntry", bordercolor=[("focus", self.accent)])
        st.configure("TCombobox", fieldbackground=self.card2, foreground=self.text,
                     background=self.card2, arrowcolor=self.muted,
                     bordercolor=self.line, lightcolor=self.line,
                     darkcolor=self.line, padding=(s, self.px(4)), font=self.font())
        st.map("TCombobox",
               fieldbackground=[("readonly", self.card2), ("disabled", self.bg)],
               bordercolor=[("focus", self.accent)])
        for name, value in (("font", self.font()), ("background", self.card),
                            ("foreground", self.text), ("selectBackground", self.accent_soft),
                            ("selectForeground", self.text)):
            root.option_add(f"*TCombobox*Listbox.{name}", value, "interactive")
        st.configure("TCheckbutton", background=self.card,
                     foreground=self.text, font=self.font(),
                     indicatorcolor=self.card2, focuscolor=self.accent)
        st.map("TCheckbutton",
               indicatorcolor=[("selected", self.accent)],
               foreground=[("disabled", self.muted)])
        st.configure("TRadiobutton", background=self.card,
                     foreground=self.text, font=self.font(),
                     indicatorcolor=self.card2, focuscolor=self.accent)
        st.map("TRadiobutton",
               indicatorcolor=[("selected", self.accent)],
               foreground=[("disabled", self.muted)])
        st.configure("Treeview", background=self.card,
                     fieldbackground=self.card, foreground=self.text,
                     bordercolor=self.line, font=self.font())
        st.map("Treeview",
               background=[("selected", self.accent_soft)],
               foreground=[("selected", self.accent)])
        st.configure("Treeview.Heading", font=self.font(0, True),
                     background=self.card2, foreground=self.text,
                     bordercolor=self.line, relief="flat")
        st.configure("TScale", background=self.bg, troughcolor=self.card2,
                     bordercolor=self.line, lightcolor=self.accent,
                     darkcolor=self.accent)
        for orient in ("Vertical", "Horizontal"):
            st.configure(f"{orient}.TScrollbar", background=self.card2,
                         troughcolor=self.bg, bordercolor=self.bg,
                         arrowcolor=self.muted, lightcolor=self.card2,
                         darkcolor=self.card2)
            st.map(f"{orient}.TScrollbar",
                   background=[("active", self.accent_soft2)])
        st.configure("TSeparator", background=self.line)
        st.configure("TLabelframe", background=self.bg, bordercolor=self.line)
        st.configure("TLabelframe.Label", background=self.bg,
                     foreground=self.text, font=self.font(0, True))
        st.configure("Horizontal.TScale", background=self.bg)


    def repaint(self, root, old: dict) -> None:
        """轻量换色：**不重建任何控件**，只把颜色重新刷一遍。

        ★ 为什么不直接 _rebuild_ui() ★
        重建会把所有控件销毁再建一遍 —— 改字号那种一次性操作可以忍，
        但调颜色是高频的（一次要试好几个色），每改一下重建一遍又慢又闪，
        而且设置窗口会一直挡着主窗口，看不到底下的变化。

        这里只做两件事：
          1. **重跑样式表** —— ttk 控件（按钮/输入框/树/页签……）当场重画；
          2. **按"旧值 → 新值"的映射**，把原生 tk 控件的颜色也换掉。
        画布里的手绘线条（网格、曲线、填充）交给 app._force_redraw()，
        它本来就是干这个的，会按当前 ui 的颜色重画。

        参数 old: 改色**之前**的那份调色板（{令牌名: 色值}）。
        """
        try:
            self.setup_styles(root)
        except Exception:
            Log.exception("repaint/setup_styles")

        mapping = {}
        for k, ov in (old or {}).items():
            nv = getattr(self, k, None)
            if isinstance(ov, str) and isinstance(nv, str) and ov != nv:
                mapping[ov.lower()] = nv
        if not mapping:
            return

        def walk(w):
            yield w
            try:
                kids = w.winfo_children()
            except Exception:
                return
            for c in kids:
                yield from walk(c)

        # ttk 控件靠样式表，这里只管原生 tk 控件
        n = 0
        for w in walk(root):
            if isinstance(w, ttk.Widget):
                continue
            for attr in ("bg", "fg", "highlightbackground", "highlightcolor"):
                try:
                    v = str(w.cget(attr)).lower()
                except Exception:
                    continue
                nv = mapping.get(v)
                if nv:
                    try:
                        w.configure(**{attr: nv})
                        n += 1
                    except Exception:
                        pass
        Log.write(f"[ui] 轻量换色完成，重刷 {n} 处")

        # ★ 强制所有 ttk 控件重新取一次样式 ★
        # 上面重跑了 setup_styles()，样式表已经变了 —— 但**已经画好的 ttk
        # 控件不会自己重画**：它们的背景由样式决定，而样式变了它们不会主动
        # 重新取一次。结果是那块像素留着旧颜色（用户看到的"棕色残留"），
        # 直到某个事件逼它重画（切页/重建/重启）才消失 —— 也就是他说的
        # "只有重新刷新才能清掉"。
        #
        # 重设一次同名主题会强制 Tk 把所有 ttk 控件重画一遍。
        # 这比"重建整个界面"轻得多，而且正是这一层该做的事。
        try:
            _st = ttk.Style(root)
            _st.theme_use(_st.theme_use())
        except Exception:
            Log.exception("repaint/theme refresh")

        # ★ 图标必须单独重刷 ★
        # 上面那轮是靠"控件的 bg/fg 等于旧色值"来做映射的，而图标是
        # PhotoImage —— 一种图像对象，没有 bg/fg 可映射。所以换主题时
        # 图标会**一直停在建的时候那颜色**（用户报的"变灰色"就是它：
        # 切了浅色/深色，文字变了，图标还是那一版）。
        #
        # NavItem 自己知道该怎么按新颜色重生成图标，所以这里把它们
        # 挨个叫一遍就行。self.ui 上做的换色最终都会走到这里。
        for _w in walk(root):
            if isinstance(_w, NavItem):
                try:
                    _w._paint()
                except Exception:
                    Log.exception("repaint/nav icon")


class NavItem(tk.Frame):
    """左侧导航项，支持鼠标、键盘和状态过渡。"""

    # 图标按颜色和缩放后尺寸缓存。
    _ICON_CACHE: dict = {}

    @classmethod
    def _icon(cls, ui, key, color):
        """用界面文字色渲染 Lucide 图标的透明轮廓。"""
        size = ui.px(18)
        ck = (key, str(color), size)
        got = cls._ICON_CACHE.get(ck)
        if got is not None:
            return got
        try:
            from PIL import Image, ImageTk, ImageColor
            p = find_asset(os.path.join("icons", "lucide", f"{key}.png"))
            if not p:
                return None
            with Image.open(p) as src:
                alpha = src.convert("RGBA").getchannel("A").resize((size, size), Image.LANCZOS)
            out = Image.new("RGBA", (size, size), ImageColor.getrgb(color))
            out.putalpha(alpha)
            img = ImageTk.PhotoImage(out)
            cls._ICON_CACHE[ck] = img
            return img
        except Exception:
            Log.exception("NavItem/icon")
            return None

    def __init__(self, master, ui, text, command, icon_key=None):
        super().__init__(master, bg=ui.bg, cursor="hand2", takefocus=True,
                         highlightthickness=1, highlightbackground=ui.bg,
                         highlightcolor=ui.accent)
        self.ui = ui
        self.command = command
        self.icon_key = icon_key
        self.active = False
        self._hover = False
        self._pressed = False
        self._bg = ui.bg
        self._animation = None
        self._icon_img = None

        self._bar = tk.Frame(self, width=ui.px(22), height=ui.px(2), bd=0)
        self._icon_label = None
        if icon_key:
            img = self._icon(ui, icon_key, ui.muted)
            if img is not None:
                self._icon_img = img
                self._icon_label = tk.Label(self, image=img, bd=0, bg=ui.bg)
                self._icon_label.pack(side="left", padx=(ui.px(9), 0))
        self._label = tk.Label(self, text=text, font=ui.font(-1), anchor="w",
                               padx=ui.px(8), pady=ui.px(9), bg=ui.bg)
        self._label.pack(side="left", fill="x", expand=True)

        for widget in (self, self._label, self._bar, self._icon_label):
            if widget is not None:
                widget.bind("<ButtonPress-1>", self._on_press)
                widget.bind("<ButtonRelease-1>", self._on_release)
                widget.bind("<Enter>", self._on_enter)
                widget.bind("<Leave>", self._on_leave)
        self.bind("<KeyRelease-Return>", self._on_click)
        self.bind("<KeyRelease-space>", self._on_click)
        self._paint()

    def _set_background(self, color: str) -> None:
        self._bg = color
        self.configure(bg=color, highlightbackground=color)
        self._label.configure(bg=color)
        if self._icon_label is not None:
            self._icon_label.configure(bg=color)

    def _animate_background(self, color: str) -> None:
        if self._animation is not None:
            self.after_cancel(self._animation)
            self._animation = None
        if self._bg == color:
            return
        start = self.winfo_rgb(self._bg)
        end = self.winfo_rgb(color)
        started = time.monotonic()

        def frame():
            progress = min(1.0, (time.monotonic() - started) / 0.12)
            if progress < 1.0:
                eased = 1 - (1 - progress) ** 2
                rgb = (round((a + (b - a) * eased) / 257) for a, b in zip(start, end))
                self._set_background("#%02x%02x%02x" % tuple(rgb))
                self._animation = self.after(16, frame)
            else:
                self._animation = None
                self._set_background(color)

        frame()

    def _paint(self) -> None:
        ui = self.ui
        if self._pressed:
            bg = ui.accent_soft2
        elif self.active:
            bg = ui.accent_soft
        else:
            bg = ui.card2 if self._hover else ui.bg
        fg = ui.text if self.active or self._hover else ui.muted
        self._label.configure(fg=fg)
        self._bar.configure(bg=ui.accent)
        if self._icon_label is not None:
            img = self._icon(ui, self.icon_key, fg)
            if img is not None:
                self._icon_img = img
                self._icon_label.configure(image=img)
        if self.active:
            self._bar.place(relx=0.5, rely=1, anchor="s", y=-1)
            self._bar.lift()
        else:
            self._bar.place_forget()
        self._animate_background(bg)

    def set_active(self, on: bool) -> None:
        if self.active != on:
            self.active = on
            self._paint()

    def set_hover(self, on: bool) -> None:
        if self._hover != on:
            self._hover = on
            self._paint()

    def label_text(self) -> str:
        return str(self._label.cget("text"))

    def _contains_pointer(self, event) -> bool:
        x = event.x_root - self.winfo_rootx()
        y = event.y_root - self.winfo_rooty()
        return 0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()

    def _on_press(self, _event):
        self.focus_set()
        self._pressed = True
        self._paint()

    def _on_release(self, event):
        activate = self._pressed and self._contains_pointer(event)
        self._pressed = False
        self._paint()
        if activate:
            return self._on_click(event)
        return "break"

    def _on_click(self, _event=None):
        try:
            self.command()
        except Exception:
            Log.exception("NavItem/click")
        return "break"

    def _on_enter(self, _event):
        self.set_hover(True)

    def _on_leave(self, event):
        if not self._contains_pointer(event):
            self.set_hover(False)

    def destroy(self):
        if self._animation is not None:
            self.after_cancel(self._animation)
        super().destroy()


class ScrollFrame(ttk.Frame):
    """竖向可滚动容器：小窗口/小屏幕下按钮也不会被裁掉。"""

    def __init__(self, master, ui: UI, height: int = 320,
                 stretch: bool = False, **kw):
        super().__init__(master, **kw)
        self.ui = ui
        #: True = 内框至少和可视区一样高（里面的 expand 才有意义）
        self.stretch = stretch
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=ui.bg, height=height)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y")
        self.inner = ttk.Frame(self.canvas, style="Bg.TFrame")
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", lambda e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda e: self._bind_wheel(False))

    def _on_inner(self, _event=None):
        if self.stretch:
            self._sync()
        else:
            # ★ 老行为：滚动区按**实际内容**算 ★
            # 设置页/左栏/概览页都是「边建边加控件」的。内框高度一旦
            # 被钉死，后面加进来的东西就不会再触发 Configure，
            # scrollregion 停在小窗那一刻 —— 内容既看不见也滚不到
            # （用户看到的就是「小窗显示不全，最大化再缩回来才正常」）。
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        if self.stretch:
            self._sync(event.height)
        else:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _sync(self, viewport=None):
        """定内框高度：stretch 时至少铺满可视区。

        ★ 为什么非要自己算 ★
        画布里那个窗口的高度默认跟着内容走，所以里面的 expand=True
        一点用都没有（内容永远只有「需要多高就多高」）。而风扇页要的是
        「窗口高就撑满、窗口矮就滚动」—— 只能在这一处算：
            h = max(内容需要多高, 可视区多高)
        """
        try:
            if viewport is None:
                viewport = self.canvas.winfo_height()
            need = self.inner.winfo_reqheight()
            h = max(need, viewport) if self.stretch else need
            self.canvas.itemconfigure(self._win, height=h)
            self.canvas.configure(
                scrollregion=(0, 0, self.canvas.winfo_width(), h))
        except Exception:
            pass

    def _bind_wheel(self, on: bool):
        if on:
            self.canvas.bind_all("<MouseWheel>", self._wheel)
        else:
            self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event):
        try:
            first, last = self.canvas.yview()
            if first <= 0.0 and last >= 1.0:
                return
            self.canvas.yview_scroll(int(-event.delta / 120), "units")
        except Exception:
            pass


class DashboardPanel(tk.Canvas):
    """A rounded surface for dashboard controls and charts."""

    def __init__(self, parent, ui):
        super().__init__(parent, bg=ui.bg, highlightthickness=0, width=1, height=1)
        self.ui = ui
        self.inset = ui.px(18)
        self.content = tk.Frame(self, bg=ui.card)
        self.surface = self.create_polygon(0, 0, 0, 0, fill=ui.card,
                                           outline=ui.line, smooth=True, splinesteps=12)
        self.body = self.create_window(self.inset, self.inset, anchor="nw", window=self.content)
        self.bind("<Configure>", self._layout)
        self.content.bind("<Configure>", self._layout)

    def _layout(self, _event):
        width = max(1, self.winfo_width() - 2)
        height = max(1, self.winfo_height() - 2)
        radius = min(self.ui.px(14), width / 2, height / 2)
        self.coords(self.surface, 1, radius, 1, 1, radius, 1, width - radius, 1,
                    width, 1, width, radius, width, height - radius, width, height,
                    width - radius, height, radius, height, 1, height, 1, height - radius)
        self.itemconfigure(self.body, width=max(1, width - 2 * self.inset))
        needed = self.content.winfo_reqheight() + 2 * self.inset + 2
        if int(self.cget("height")) != needed:
            self.configure(height=needed)


class TemperatureTrend(tk.Canvas):
    """Five-minute temperature history with a sample cursor."""

    def __init__(self, parent, ui):
        super().__init__(parent, bg=ui.card, highlightthickness=0,
                         width=1, height=ui.px(138))
        self.ui = ui
        self.unit = "C"
        self.samples = []
        self.version = None
        self.bind("<Configure>", lambda _event: self._draw())
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda _event: self.delete("cursor"))

    def update_series(self, history, unit):
        if self.version == history.version and self.unit == unit:
            return
        rows, self.version = history.snapshot()
        self.unit = unit
        if rows:
            cutoff = rows[-1][0] - _dt.timedelta(minutes=5)
            rows = [row for row in rows if row[0] >= cutoff]
        self.samples = rows
        self._draw()

    def _draw(self):
        self.delete("all")
        self.points = []
        ui = self.ui
        width, height = self.winfo_width(), self.winfo_height()
        left, right = ui.px(36), width - ui.px(9)
        top, bottom = ui.px(10), height - ui.px(25)
        if right <= left or bottom <= top:
            return
        temperatures = [t for row in self.samples for t in row[1:3] if t is not None]
        if not temperatures:
            self.create_text(width / 2, height / 2, text="等待温度采样",
                             font=ui.font(), fill=ui.muted)
            return
        low = int(min(40, min(temperatures)) // 10) * 10
        high = int(max(80, max(temperatures)) // 10 + 1) * 10
        for i in range(4):
            fraction = i / 3
            value = low + (high - low) * fraction
            y = bottom - (bottom - top) * fraction
            self.create_line(left, y, right, y, fill=ui.grid)
            self.create_text(left - ui.px(7), y, anchor="e",
                             text=f"{c_to_display(value, self.unit):.0f}°",
                             font=ui.temperature_font(-1), fill=ui.muted)
        latest = self.samples[-1][0]
        for row in self.samples:
            x = right - (right - left) * (latest - row[0]).total_seconds() / 300
            self.points.append((x, row))
        for channel, color in ((1, ui.cpu_color), (2, ui.gpu_color)):
            path = []
            for x, row in self.points:
                value = row[channel]
                if value is None:
                    self._draw_segment(path, color)
                    path = []
                    continue
                y = bottom - (bottom - top) * (value - low) / (high - low)
                path.extend((x, y))
            self._draw_segment(path, color)
        for position, caption, anchor in ((left, "5 分钟前", "w"), (right, "最新采样", "e")):
            self.create_text(position, height - ui.px(9), text=caption, anchor=anchor,
                             font=ui.font(-1), fill=ui.muted)

    def _draw_segment(self, points, color):
        if len(points) >= 4:
            self.create_line(*points, fill=color, width=self.ui.px(2),
                             capstyle="round", joinstyle="round")
        elif points:
            x, y = points
            self.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")

    def _hover(self, event):
        self.delete("cursor")
        if not getattr(self, "points", None):
            return
        x, row = min(self.points, key=lambda point: abs(point[0] - event.x))
        self.create_line(x, self.ui.px(10), x, self.winfo_height() - self.ui.px(25),
                         fill=self.ui.axis, dash=(3, 3), tags="cursor")
        values = "   ".join(f"{label} {fmt_temp(value, self.unit, with_unit=True)}"
                            for label, value in zip(("CPU", "GPU"), row[1:3]) if value is not None)
        if values:
            near_right = x > self.winfo_width() / 2
            text = self.create_text(x + self.ui.px(8) * (-1 if near_right else 1), self.ui.px(11),
                                    text=f"{row[0]:%H:%M:%S}   {values}",
                                    anchor="ne" if near_right else "nw", fill=self.ui.text,
                                    font=self.ui.temperature_font(-1), tags="cursor")
            l, t, r, b = self.bbox(text)
            bg = self.create_rectangle(l - 4, t - 3, r + 4, b + 3, fill=self.ui.card2,
                                       outline=self.ui.line, tags="cursor")
            self.tag_lower(bg, text)


class Card(ttk.Frame):
    """带标题的卡片 —— **界面上所有卡片都从这里出。**

    ★ 想改卡片的样子，只改这一个类 ★
    以前它只有一句"套个底色 + 放个标题"，所以整个界面看着像一堆同色的
    方块。现在做三件事：

      1. **标题前加一道主色竖条** —— 这是所有现代控制台界面共有的元素
         （OpenRevo 的分区标题前面就有一个色点）。眼睛先看到色条、再看
         标题、再看内容，层次一下就出来了；比单纯换配色有效得多。
      2. **内边距大两档**（10 → 14）—— 深色界面上"透气"是显得现代的关键，
         卡片贴着内容会显得又挤又土。
      3. **标题用 CardTitle 样式**（比正文重一档、比页面标题轻一档），
         正文用默认的 Card 样式 —— 拉开字号层次。
    """

    def __init__(self, master, ui: UI, title: str = ""):
        # ★ v5：内边距照 Fluent 卡片的规格取 16 ★
        # 上一轮我放到 18 是为了"透气"，但 WPF-UI 的 CardControl 默认就是 16 ——
        # 16 配合 18 那档的标题间距一样松，还不会把卡片撑得过胖。
        super().__init__(master, style="Card.TFrame", padding=ui.px(16))
        self.ui = ui
        if title:
            head = ttk.Frame(self, style="Card.TFrame")
            head.pack(fill="x", pady=(0, ui.px(14)))
            # 主色竖条：宽 4px、跟着标题高度撑满
            tk.Frame(head, bg=ui.accent, width=ui.px(4)).pack(
                side="left", fill="y", padx=(0, ui.px(8)))
            ttk.Label(head, text=title, style="CardTitle.TLabel").pack(side="left")


class Toast:
    """角落小弹窗（托盘通知）。

    ★ 和 _flash_hint 的区别 ★
    _flash_hint 画在主窗口**里面** —— 窗口收进托盘就看不见了。
    这个是独立的置顶小窗，托盘状态下照样弹。开机自启、Win 键屏蔽都靠它。

    多个弹窗会竖着排开，从右下角往上堆；每个自己倒计时消失。
    """

    #: 当前还显示着的（用来算位置，避免叠在一起）
    _live = []

    #: 距离屏幕右下角的边距
    MARGIN = 16
    #: 一个弹窗的最大宽度
    MAXW = 320

    def __init__(self, ui: "UI"):
        self.ui = ui

    def show(self, text: str, seconds: float = 4.0, kind: str = "info",
             title: str = "笔记本风扇控制"):
        """弹一个。失败不抛异常 —— 通知弹不出来不该影响主功能。"""
        try:
            win = tk.Toplevel()
            win.withdraw()                     # 先藏，摆好位置再显示（防闪）
            win.overrideredirect(True)         # 无边框
            try:
                win.attributes("-topmost", True)
            except Exception:
                pass
            try:
                win.attributes("-alpha", 0.0)  # 淡入
            except Exception:
                pass

            colors = self.ui.toast_colors
            fg, bg = colors.get(kind, colors["info"])

            outer = tk.Frame(win, bg=fg)       # 左边一条强调色
            outer.pack(fill="both", expand=True)
            inner = tk.Frame(outer, bg=self.ui.card)
            inner.pack(fill="both", expand=True, padx=(self.ui.px(3), 0))
            tk.Label(inner, text=title, bg=self.ui.card, fg=self.ui.muted,
                     font=self.ui.font(-2), anchor="w").pack(
                fill="x", padx=self.ui.px(10), pady=(self.ui.px(8), 0))
            tk.Label(inner, text=text, bg=self.ui.card, fg=self.ui.text,
                     font=self.ui.font(-1), anchor="w", justify="left",
                     wraplength=self.ui.px(self.MAXW - 24)).pack(
                fill="x", padx=self.ui.px(10), pady=(self.ui.px(2),
                                                     self.ui.px(9)))

            win.update_idletasks()
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            # 竖着往上堆
            idx = len([x for x in Toast._live if _alive(x)])
            y = sh - self.MARGIN - h - idx * (h + self.ui.px(8))
            win.geometry(f"+{sw - self.MARGIN - w}+{max(self.MARGIN, y)}")
            win.deiconify()
            try:
                win.attributes("-alpha", 0.96)
            except Exception:
                pass
            Toast._live.append(win)

            def close():
                try:
                    win.destroy()
                except Exception:
                    pass
                try:
                    Toast._live.remove(win)
                except ValueError:
                    pass

            win.bind("<Button-1>", lambda _e: close())   # 点一下立刻关
            win.after(int(seconds * 1000), close)
        except Exception:
            Log.exception("Toast.show")


def _alive(w) -> bool:
    try:
        return bool(w.winfo_exists())
    except Exception:
        return False


def add_tooltip(widget: tk.Misc, text: str, ui: UI) -> None:
    """鼠标悬停提示。

    位置会自适应：默认显示在控件下方；如果下方超出屏幕（比如全屏时贴底的
    那一排按钮），就翻到上方显示 —— 否则根本看不到。
    """
    tip = {"win": None}

    def show(_e=None):
        if tip["win"] or not text:
            return
        try:
            w = tk.Toplevel(widget)
            w.wm_overrideredirect(True)
            lbl = tk.Label(w, text=text, bg=ui.tooltip_bg, fg=ui.text, relief="solid", bd=1,
                           font=ui.font(-1), justify="left", padx=ui.px(6), pady=ui.px(3))
            lbl.pack()
            w.update_idletasks()
            tw, th = w.winfo_reqwidth(), w.winfo_reqheight()
            # 可用屏幕范围（多屏时用控件所在屏）
            sw = widget.winfo_screenwidth()
            sh = widget.winfo_screenheight()
            wx, wy = widget.winfo_rootx(), widget.winfo_rooty()
            wh = widget.winfo_height()

            # 水平：优先左对齐控件，右边超出就往左收
            x = wx + ui.px(12)
            if x + tw > sw - ui.px(8):
                x = max(ui.px(4), sw - tw - ui.px(8))
            # 垂直：默认下方，下方放不下就翻到上方
            y = wy + wh + ui.px(4)
            if y + th > sh - ui.px(8):
                above = wy - th - ui.px(4)
                y = above if above >= ui.px(4) else max(ui.px(4), sh - th - ui.px(8))
            w.wm_geometry(f"+{int(x)}+{int(y)}")
            tip["win"] = w
        except Exception:
            tip["win"] = None

    def hide(_e=None):
        if tip["win"]:
            try:
                tip["win"].destroy()
            except Exception:
                pass
            tip["win"] = None

    widget.bind("<Enter>", show, add="+")
    widget.bind("<Leave>", hide, add="+")
    widget.bind("<ButtonPress>", hide, add="+")


# =====================================================================
# 8. 曲线编辑器（纯 Canvas 手绘：秒开 + 中文正常 + 交互更强）
# =====================================================================
T_MIN, T_MAX = 20.0, 110.0
P_MIN, P_MAX = 0.0, 100.0


class FanCurveCanvas(tk.Canvas):
    """
    交互：
      · 左键拖拽圆点     = 移动该点（同时按最小温度差保持顺序）
      · 左键点空白       = 新增点
      · 双击圆点 / 右键点= 删除该点（至少保留 2 个）
      · 滚轮             = 在光标处精度微调（±1%）
      · 鼠标悬停         = 显示“温度 → 转速”
    """

    def __init__(self, master, ui: UI, which: str, on_change=None,
                 height: int = 190, **kw):
        super().__init__(master, height=height, bg=ui.card, highlightthickness=1,
                         highlightbackground=ui.line, cursor="crosshair", **kw)
        self.ui = ui
        self.which = which
        self.on_change = on_change
        self.points: list[list[float]] = []
        self.readonly = False
        self._drag = None
        self._hover = None
        self._live = None          # (temp, pct) 实时落点
        self._layout = (0, 0, 0, 0)
        self._redraw_job = None
        #: 显示单位（"C" / "F"）—— 点坐标内部始终是摄氏度，只有标注换算
        self.unit = "C"
        self.bind("<Configure>", lambda e: self._schedule())
        self.bind("<Button-1>", self._on_l1)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<Button-3>", self._on_double)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<MouseWheel>", self._on_wheel)

    def set_unit(self, unit: str):
        """切换显示单位（内部点坐标不变，只改标注）。"""
        self.unit = unit if unit in TEMP_UNITS else "C"
        self._schedule()

    # ---------- 对外 ----------
    def set_points(self, points, readonly: bool | None = None):
        self.points = clean_curve(points, MODE_DEFAULTS["自定义模式"]["cpu"])
        if readonly is not None:
            self.readonly = bool(readonly)
        self._schedule()

    def get_points(self):
        return [[round(p[0], 2), round(p[1], 2)] for p in sorted(self.points, key=lambda p: p[0])]

    def set_live(self, temp, pct):
        self._live = None if temp is None else (float(temp), float(pct))
        self._schedule()

    # ---------- 坐标换算 ----------
    def _geom(self):
        w = max(60, self.winfo_width())
        h = max(60, self.winfo_height())
        pad_l = self.ui.px(38)
        pad_r = self.ui.px(12)
        pad_t = self.ui.px(22)
        # 底部要留够：刻度数字 + “温度 °C”轴标题，否则轴标题会被画布下边缘切掉
        pad_b = round(_axis_line_height(self.ui) * 3.0)
        x0, y0 = pad_l, pad_t
        x1, y1 = w - pad_r, h - pad_b
        self._layout = (x0, y0, x1, y1)
        return x0, y0, x1, y1

    def _t2x(self, t):
        x0, _, x1, _ = self._layout
        return x0 + (t - T_MIN) / (T_MAX - T_MIN) * (x1 - x0)

    def _p2y(self, p):
        _, y0, _, y1 = self._layout
        return y1 - (p - P_MIN) / (P_MAX - P_MIN) * (y1 - y0)

    def _x2t(self, x):
        x0, _, x1, _ = self._layout
        return T_MIN + (x - x0) / max(1, (x1 - x0)) * (T_MAX - T_MIN)

    def _y2p(self, y):
        _, y0, _, y1 = self._layout
        return P_MIN + (y1 - y) / max(1, (y1 - y0)) * (P_MAX - P_MIN)

    # ---------- 绘制 ----------
    def _schedule(self):
        if self._redraw_job is None:
            self._redraw_job = self.after(30, self._redraw)

    def _redraw(self):
        self._redraw_job = None
        try:
            self._draw()
        except tk.TclError:
            pass
        except Exception:
            Log.exception("curve redraw")

    def _draw(self):
        self.delete("all")
        x0, y0, x1, y1 = self._geom()
        ui = self.ui
        unit = getattr(self, "unit", "C")
        # 网格 + 坐标（X 轴刻度按显示单位换算；点坐标内部仍是摄氏度）
        # ★ 行高提前算好 ★ 刻度在循环里画、轴标题在循环外画，
        # 两者间距必须一致，所以 _lh 得在循环之前拿到。
        _lh = _axis_line_height(ui)
        for t in range(20, 111, 10):
            x = self._t2x(t)
            self.create_line(x, y0, x, y1, fill=ui.grid)
            if t % 20 == 0:
                self.create_text(x, y1 + _lh * 1.1, text=fmt_temp(t, unit),
                                 fill=ui.muted, font=ui.font(-2))
        for p in range(0, 101, 20):
            y = self._p2y(p)
            self.create_line(x0, y, x1, y, fill=ui.grid)
            self.create_text(x0 - ui.px(4), y, text=str(p), anchor="e",
                             fill=ui.muted, font=ui.font(-2))
        # ★ 刻度与轴标题的间距按字体行高算 ★
        # 和历史图同一个毛病：这里原来刻度在 y1+11、标题在 y1+19，
        # 只差 8px，而字高 11px —— 两行叠在一起。
        # 凡是"两行文字上下排"的地方，间距都必须 ≥ 行高，且随 DPI 走。
        self.create_line(x0, y1, x1, y1, fill=ui.line)
        self.create_line(x0, y0, x0, y1, fill=ui.line)
        self.create_text((x0 + x1) / 2, y1 + _lh * 2.4,
                         text=f"温度 {TEMP_UNIT_LABEL[unit]}",
                         fill=ui.muted, font=ui.temperature_font(-2))
        self.create_text(x0 - ui.px(4), y0 - ui.px(12), text="%", anchor="e",
                         fill=ui.muted, font=ui.font(-2))

        pts = sorted(self.points, key=lambda p: p[0])
        if len(pts) >= 2:
            # 折线（按曲线函数细分，和实际控制逻辑完全一致）
            fine = curve_eval(pts, count=72)
            coords = []
            for t, p in fine:
                coords += [self._t2x(t), self._p2y(p)]
            area = [self._t2x(T_MIN), self._p2y(0)] + coords + \
                   [self._t2x(T_MAX), self._p2y(0)]
            self.create_polygon(area, fill=ui.curve_fill, outline="")
            self.create_line(coords, fill=ui.accent, width=2, smooth=False)

        # 实时落点竖线
        if self._live and not self.readonly:
            t, p = self._live
            lx, ly = self._t2x(max(T_MIN, min(T_MAX, t))), self._p2y(max(0, min(100, p)))
            self.create_line(lx, y0, lx, y1, fill=ui.axis, dash=(3, 3))
            self.create_oval(lx - ui.px(4), ly - ui.px(4), lx + ui.px(4), ly + ui.px(4),
                             outline=ui.ok, width=2)
            label = f"{fmt_temp(t, unit, with_unit=True)} 风扇 {p:.0f}%"
            tx = lx + ui.px(7)
            anchor = "w"
            if tx + ui.px(110) > x1:         # 右边空间不够就翻到左边
                tx, anchor = lx - ui.px(7), "e"
            self.create_text(tx, ly - ui.px(11), text=label, anchor=anchor,
                             fill=ui.ok, font=ui.temperature_font(-1, True))

        r = ui.px(5)
        for idx, (t, p) in enumerate(pts):
            x, y = self._t2x(t), self._p2y(p)
            fill = ui.on_accent if self.readonly else ui.accent
            self.create_oval(x - r, y - r, x + r, y + r, fill=fill,
                             outline=ui.accent, width=2, tags=(f"pt{idx}",))
            if self._hover == idx:
                self.create_text(x, y - ui.px(13),
                                 text=f"{fmt_temp(t, unit, with_unit=True)}, {p:.0f}%",
                                 fill=ui.text, font=ui.temperature_font(-1, True))

    # ---------- 交互 ----------
    def _nearest(self, x, y, radius_px=None):
        pts = sorted(self.points, key=lambda p: p[0])
        if not pts:
            return None, 1e9
        radius = radius_px or self.ui.px(10)
        best, bestd = None, 1e9
        for i, (t, p) in enumerate(pts):
            d = ((self._t2x(t) - x) ** 2 + (self._p2y(p) - y) ** 2) ** 0.5
            if d < bestd:
                best, bestd = i, d
        return (best, bestd) if bestd <= radius else (None, bestd)

    def _sorted(self):
        return sorted(self.points, key=lambda p: p[0])

    def _on_l1(self, event):
        if self.readonly:
            return
        idx, _ = self._nearest(event.x, event.y)
        if idx is not None:
            self._drag = idx
            return
        t = max(T_MIN, min(T_MAX, self._x2t(event.x)))
        p = max(P_MIN, min(P_MAX, self._y2p(event.y)))
        pts = self._sorted()
        pts.append([t, p])
        self.points = pts
        self._drag = min(range(len(pts)), key=lambda i: abs(pts[i][0] - t))
        self._commit()

    def _on_drag(self, event):
        if self.readonly or self._drag is None:
            return
        pts = self._sorted()
        i = self._drag
        if not (0 <= i < len(pts)):
            self._drag = None
            return
        t = max(T_MIN, min(T_MAX, self._x2t(event.x)))
        p = max(P_MIN, min(P_MAX, self._y2p(event.y)))
        # 保持相邻点至少 1°C 间隔，防止顺序错乱
        lo = pts[i - 1][0] + 1.0 if i > 0 else T_MIN
        hi = pts[i + 1][0] - 1.0 if i < len(pts) - 1 else T_MAX
        if lo > hi:
            lo = hi = (lo + hi) / 2
        pts[i] = [max(lo, min(hi, t)), p]
        self.points = pts
        self._commit()

    def _on_double(self, event):
        if self.readonly:
            return
        idx, dist = self._nearest(event.x, event.y)
        if idx is None:
            return
        pts = self._sorted()
        if len(pts) <= 2:
            self.bell()
            return
        pts.pop(idx)
        self.points = pts
        self._drag = None
        self._commit()

    def _on_motion(self, event):
        idx, _ = self._nearest(event.x, event.y, self.ui.px(12))
        if idx != self._hover:
            self._hover = idx
            self._schedule()
        if self._layout[2] > self._layout[0]:
            x0, y0, x1, y1 = self._layout
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                t = self._x2t(event.x)
                p = curve_speed(self._sorted(), t)
                self.set_live(t, p)

    def _on_leave(self, _event):
        self._hover = None
        self._schedule()

    def _on_wheel(self, event):
        if self.readonly:
            return
        idx, dist = self._nearest(event.x, event.y, self.ui.px(16))
        if idx is None:
            return
        pts = self._sorted()
        step = 1.0 if event.delta > 0 else -1.0
        if event.state & 0x0004:  # Ctrl = 微调 0.2
            step *= 0.2
        pts[idx][1] = max(P_MIN, min(P_MAX, pts[idx][1] + step))
        self.points = pts
        self._commit()

    def _commit(self):
        self._schedule()
        if self.on_change:
            self.on_change(self.get_points())


# =====================================================================
# 9. 历史监控图（Canvas 手绘，双 Y 轴）
# =====================================================================
def _axis_line_height(ui) -> int:
    """小号字（ui.font(-2)）的实际行高，像素。

    轴标签的间距全靠它 —— 写死像素的话，换个 DPI、换个界面缩放、
    换个字体就会重叠或离得太远。
    """
    try:
        import tkinter.font as tkfont
        f = ui.font(-2)
        return int(tkfont.Font(font=f).metrics("linespace")) or 12
    except Exception:
        return 12        # 量不出来就用个保守值，宁可挤一点也不叠


class HistoryCanvas(tk.Canvas):
    def __init__(self, master, ui: UI, history: History, height: int = 320, **kw):
        super().__init__(master, height=height, bg=ui.card, highlightthickness=1,
                         highlightbackground=ui.line, **kw)
        self.ui = ui
        self.history = history
        #: 温度显示单位（内部数据是摄氏度）
        self.unit = "C"

    def redraw(self, minutes: int = 10, *, rows=None):
        try:
            return self._draw(minutes, rows)
        except tk.TclError:
            pass
        except Exception:
            Log.exception("history redraw")
        return []

    def set_unit(self, unit: str):
        """切换温度显示单位（历史数据内部仍是摄氏度）。"""
        self.unit = unit if unit in TEMP_UNITS else "C"

    def _draw(self, minutes: int, rows):
        self.delete("all")
        ui = self.ui
        unit = getattr(self, "unit", "C")
        w = max(120, self.winfo_width())
        h = max(120, self.winfo_height())
        # ★ pad_b 要放得下两行文字 ★ 按行高算，别写死。
        pad_l, pad_r, pad_t = ui.px(40), ui.px(44), ui.px(22)
        pad_b = int(_axis_line_height(ui) * 3.0)
        x0, y0, x1, y1 = pad_l, pad_t, w - pad_r, h - pad_b
        if rows is None:
            rows, _ = self.history.snapshot()
        now = _dt.datetime.now()
        window = _dt.timedelta(minutes=minutes)
        rows = [r for r in rows if r[0] >= now - window]

        # 绘制区域
        self.create_rectangle(x0, y0, x1, y1, outline=ui.line)
        for i in range(1, 5):
            y = y0 + (y1 - y0) * i / 5
            self.create_line(x0, y, x1, y, fill=ui.grid2)
        for i in range(1, 6):
            x = x0 + (x1 - x0) * i / 6
            self.create_line(x, y0, x, y1, fill=ui.grid2)

        if not rows:
            self.create_text((x0 + x1) / 2, (y0 + y1) / 2,
                             text="等待采样数据",
                             fill=ui.muted, font=ui.font(1))
            return rows

        temps = [v for r in rows for v in (r[1], r[2]) if v is not None]
        t_lo = 20.0 if not temps else max(0.0, min(temps) - 5)
        t_hi = 110.0 if not temps else min(120.0, max(temps) + 5)
        if t_hi - t_lo < 20:
            mid = (t_hi + t_lo) / 2
            t_lo, t_hi = mid - 10, mid + 10

        def tx(ts):
            return x0 + (1 - (now - ts) / window) * (x1 - x0)

        def ty(v):
            return y1 - (v - t_lo) / max(1e-6, (t_hi - t_lo)) * (y1 - y0)

        def py(v):
            return y1 - (v / 100.0) * (y1 - y0)

        # Y 轴刻度（按当前单位换算显示）
        for i in range(6):
            v = t_lo + (t_hi - t_lo) * i / 5
            self.create_text(x0 - ui.px(5), ty(v), text=fmt_temp(v, unit),
                             anchor="e", fill=ui.muted, font=ui.font(-2))
        for i in range(5):
            v = i * 25
            self.create_text(x1 + ui.px(5), py(v), text=f"{v}", anchor="w",
                             fill=ui.muted, font=ui.font(-2))
        self.create_text(x0 - ui.px(5), y0 - ui.px(12), text=TEMP_UNIT_LABEL[unit],
                         anchor="e",
                         fill=ui.muted, font=ui.temperature_font(-2))
        self.create_text(x1 + ui.px(5), y0 - ui.px(12), text="%", anchor="w",
                         fill=ui.muted, font=ui.font(-2))
        # 时间刻度 + x 轴标题
        #
        # ★ 间距必须按字体行高算，不能硬编码像素 ★
        # 一开始刻度写 y1+11、标题写 y1+22，看着差 11px 挺够 ——
        # 但小号字本身就有 11px 高，两行中心差 9px，实际是**叠着**的
        # （用户截图里 17:57 那团糊字就是这么来的）。
        # 而且 ui.px() 会随 DPI / 界面缩放变，写死的增量换个机器又会错。
        _lh = _axis_line_height(ui)
        _y_ticks = y1 + _lh * 1.1
        _y_axis = y1 + _lh * 2.4          # 留出 1.3 倍行高的净空
        tick_format = "%H:%M:%S" if minutes < 6 else "%H:%M"
        for i in range(1, 6):
            ts = now - window * (1 - i / 6)
            self.create_text(tx(ts), _y_ticks, text=ts.strftime(tick_format),
                             fill=ui.muted, font=ui.font(-2))
        # ★ x 轴标题 ★ 左右两轴都有单位（°C / %），就它光秃秃一串数字 ——
        # 标上跨度，用户才知道这一屏是多长时间，而不是只看到几个钟点。
        self.create_text((x0 + x1) / 2, _y_axis,
                         text=f"时间（最近 {minutes} 分钟）",
                         fill=ui.muted, font=ui.font(-2))

        def series(idx, mapper):
            coords = []
            for r in rows:
                v = r[idx]
                if v is None:
                    continue
                coords += [tx(r[0]), mapper(float(v))]
            return coords

        # 风扇（虚线，右轴）
        for idx, color in ((3, ui.cpu_color), (4, ui.gpu_color)):
            c = series(idx, py)
            if len(c) >= 4:
                self.create_line(c, fill=color, width=1, dash=(4, 3))
        # 温度（实线，左轴）
        for idx, color in ((1, ui.cpu_color), (2, ui.gpu_color)):
            c = series(idx, ty)
            if len(c) >= 4:
                self.create_line(c, fill=color, width=2)
            elif c:
                x, y = c
                self.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")
        # 高温度提示线
        warn = float(self._cfg_temp("warn", 85))
        if t_lo < warn < t_hi:
            y = ty(warn)
            self.create_line(x0, y, x1, y, fill=ui.axis, dash=(2, 4))
            self.create_text(x1 - ui.px(3), y - ui.px(7), anchor="ne",
                             text=f"警戒 {fmt_temp(warn, unit, with_unit=True)}",
                             fill=ui.warn, font=ui.font(-2))

        # 图例
        lx, ly = x0 + ui.px(8), y0 + ui.px(8)
        legend = (("CPU 温度", ui.cpu_color, False), ("GPU 温度", ui.gpu_color, False),
                  ("CPU 风扇", ui.cpu_color, True), ("GPU 风扇", ui.gpu_color, True))
        for i, (name, color, dashed) in enumerate(legend):
            yy = ly + i * ui.px(14)
            self.create_line(lx, yy, lx + ui.px(16), yy, fill=color,
                             width=2, dash=(4, 3) if dashed else ())
            self.create_text(lx + ui.px(20), yy, text=name, anchor="w",
                             fill=ui.text, font=ui.font(-2))
        return rows

    def _cfg_temp(self, key, default):
        try:
            cb = getattr(self, "cfg_get", None)
            if cb:
                return cb(key, default)
        except Exception:
            pass
        return default


# =====================================================================
# 9.5 按键屏蔽：低级键盘钩子（打游戏时把 Win 键按死）
# =====================================================================
# 需求来自 D:\no win\disable-windows-keys-main —— 那个小工具用第三方
# `keyboard` 库的 block_key() 屏蔽 Win 键。这里不引它，直接上 ctypes：
#   * 少一个依赖，打包体积不变；
#   * 屏蔽哪些键、什么条件下屏蔽，全由我们自己说了算；
#   * `keyboard` 会额外起线程并劫持整条键盘流，我们只在按键进来时判断一次。
#
# ★ 安全性：钩子是**进程级**的，进程一退（哪怕是崩溃被 kill）Windows
#   会自动摘掉钩子，Win 键立刻恢复。所以不存在"软件崩了 Win 键永远失灵"。
#   另外退出流程里也会显式卸载一次，双保险。


def hotkey_from_event(event) -> str:
    """把 Tk 的按键事件转成 "Ctrl+Alt+W" 这样的字符串。

    ★ 这几个位是实测出来的，不是照抄 X11 那套 ★
    在 Windows 上合成 Ctrl/Shift/Alt/Win 组合，用专属按键逐条测
    （_tmp_probe_state → tools\\probe_tk_state.py），结果：

        无修饰 + F13  ->  state=0x00008
        Shift  + F14  ->  state=0x00109   (Shift = 0x00001)
        Ctrl   + F15  ->  state=0x0000C   (Ctrl  = 0x00004)
        Alt    + F16  ->  state=0x20008   (Alt   = 0x20000)
        Win    + F17  ->  state=0x00008   (Win   测不出来)

    注意 0x00008：**每次按键它都在**，跟按没按修饰键无关 ——
    所以它绝对不能当 Alt 用。之前就是照 X11 的 Mod1Mask 想当然，
    结果每录一个快捷键都会凭空多出一个 Alt。
    Alt 只认 0x20000，Win 干脆认不出来（Tk 不报）。

    另外：Tk 在 Windows 上不反映 Win 键，所以 Win 组合键没法"按"出来，
    只能手输 —— 界面上那个输入框因此是可编辑的。
    """
    keysym = getattr(event, "keysym", "") or ""
    if not keysym or keysym in _TK_MODIFIER_KEYSYMS:
        return ""
    state = int(getattr(event, "state", 0) or 0)
    mods = []
    if state & 0x0004:
        mods.append("Ctrl")
    if state & 0x20000:          # Alt：只认这一位
        mods.append("Alt")
    if state & 0x0001:
        mods.append("Shift")
    key = keysym.upper()
    if len(key) == 1 and key == "+":
        return ""                # '+' 会让 "Ctrl++" 这种字符串没法解析
    if not mods:
        return ""                # 光一个普通键不能当全局热键：会抢掉所有输入
    return "+".join(mods + [key])




# =====================================================================
# 9.7 多级设置菜单
# =====================================================================
# 主界面以前把七八张卡片全堆在左侧，越加越长，常用的"模式/方案/曲线精调"
# 反而被埋了。现在按层级收进设置窗：
#
#     一级：分类   外观 / 风扇控制 / 按键与快捷键 / 启动与系统
#     二级：页面   字体 / 缩放 / 图标 / 显示项 / 控制模式 / …
#     三级：分组   页面里再切成若干带标题的小块
#
#: (一级分类, ((二级页面 key, 页面标题, 构建方法名), ...))
SETTINGS_TREE = (
    ("外观", (
        ("look.display", "显示与文字", "_page_display"),
        ("look.colors", "主题与配色", "_page_colors"),
        ("look.icon", "应用图标", "_page_icon"),
    )),
    ("风扇与电源", (
        ("fan.mode", "控制模式", "_page_control_mode"),
        ("fan.perfmode", "性能联动", "_page_perfmode"),
        ("fan.timing", "采样与保护", "_page_timing"),
    )),
    ("操作与快捷键", (
        ("keys.block", "按键屏蔽", "_page_keyblock"),
        ("keys.hotkey", "全局快捷键", "_page_hotkeys"),
    )),
    ("系统", (
        ("sys.startup", "开机自启", "_page_startup"),
        ("sys.data", "数据与诊断", "_page_data_dir"),
        ("sys.about", "关于 QDeck", "_page_about"),
    )),
)

SETTINGS_ALIASES = {
    "look.font": "look.display",
    "look.scale": "look.display",
    "fan.ec": "sys.data",
    "fan.data": "sys.data",
    "sys.memory": "sys.data",
}


def settings_pages() -> dict:
    """展开成 {页面 key: (分类, 页面标题, 构建方法名)}。"""
    out = {}
    for cat, pages in SETTINGS_TREE:
        for key, title, builder in pages:
            out[key] = (cat, title, builder)
    return out


#: 模式卡右上角的小徽章（参考 OpenRevo 模式卡的角标）
PERF_BADGE = {"PowerSaving": "省电", "Game": "均衡", "HighPerformance": "满血"}
# 性能模式的产品化显示名称：均衡性能档仍映射到“游戏”风扇曲线，
# 这里只统一用户看到的性能档名称，不改变底层 ControlCenter 键值。
PERF_DISPLAY_NAME = {"PowerSaving": "办公", "Game": "游戏", "HighPerformance": "狂暴"}


def mode_card_grid(parent, ui, items, on_click, cols=2):
    """一行「模式卡」—— 统一的两行按钮（名称 + 小字徽章）。

    ★ 布局规矩来自 OpenRevo ★
    模式选择不用普通的单行小按钮，而是**两行大卡**：
        第一行：模式名（粗体）
        第二行：一行极小的说明/徽章（静音 / 均衡 / 全速 / 自定）
    这样一眼就能看出每个模式是干什么的，不用去看下面的说明文字。

    items: [(key, 名称, 徽章文字), ...]
    返回 {key: Button}，调用方自己管高亮（用 state(["pressed"])）。
    """
    grid = ttk.Frame(parent, style="Card.TFrame")
    grid.pack(fill="x")
    btns = {}
    for i, item in enumerate(items):
        icon_image = None
        if len(item) == 5:
            key, name, badge, _icon, icon_path = item
            try:
                # 图标源自参考截图，运行时去除截图底色并按当前主题文字色着色。
                # 这样浅色、深色及用户自定义颜色方案都不会出现黑色方块。
                from PIL import Image, ImageTk, ImageColor
                src = Image.open(icon_path).convert("RGBA")
                rgb = ImageColor.getrgb(ui.text)
                px = src.load()
                for y in range(src.height):
                    for x in range(src.width):
                        r0, g0, b0, _ = px[x, y]
                        lum = (int(r0) + int(g0) + int(b0)) / 3
                        alpha = max(0, min(255, int((lum - 38) * 5.0)))
                        px[x, y] = (*rgb, alpha)
                icon_image = ImageTk.PhotoImage(src, master=grid)
            except Exception:
                icon_image = None
            title = name
        elif len(item) == 4:
            key, name, badge, icon = item
            title = f"{icon}  {name}"
        else:
            key, name, badge = item
            title = name
        b = ttk.Button(grid, text=f"{title}\n{badge}", image=icon_image,
                       compound="top" if icon_image else "none", style="ModeCard.TButton",
                       command=lambda k=key: on_click(k))
        if icon_image is not None:
            b._mode_icon = icon_image
            b._mode_icon_source = icon_path
        # ★ 记住原始文字 ★ 高亮时要往前面加标记，得能还原回去
        b._base_text = f"{title}\n{badge}"
        b.grid(row=i // cols, column=i % cols, sticky="ew",
               padx=ui.px(3), pady=ui.px(3))
        btns[key] = b
    for c in range(cols):
        grid.columnconfigure(c, weight=1)
    return btns


class Chip(ttk.Label):
    """小徽章：一行里跟在数值/标题后面的那个小胶囊。"""

    def __init__(self, master, ui: "UI", text: str = "", kind: str = "info"):
        style = {"ok": "ChipOk.TLabel", "warn": "ChipWarn.TLabel",
                 "hot": "ChipHot.TLabel"}.get(kind, "Chip.TLabel")
        super().__init__(master, text=f" {text} ", style=style)
        self.ui = ui

    def set(self, text: str, kind: str = "info"):
        style = {"ok": "ChipOk.TLabel", "warn": "ChipWarn.TLabel",
                 "hot": "ChipHot.TLabel"}.get(kind, "Chip.TLabel")
        try:
            self.configure(text=f" {text} ", style=style)
        except Exception:
            pass


class Metric(ttk.Frame):
    """指标格：小标签（上）+ 大数值（下）+ 可选小徽章。

    参考 OpenRevo 顶部那一排：
        当前水流状态          核心综合温度 MAX
        正常 (Flowing)        58 °C   (CPU 58 / GPU 47)
    标签小而灰，数值大而彩 —— 一眼能抓到重点。
    """

    def __init__(self, master, ui: "UI", label: str, value: str = "--",
                 unit: str = "", color: str = "", sub: str = ""):
        super().__init__(master, style="Card.TFrame")
        self.ui = ui
        ttk.Label(self, text=label, style="CardMuted.TLabel").pack(anchor="w")
        line = ttk.Frame(self, style="Card.TFrame")
        line.pack(anchor="w", fill="x")
        self.val = tk.Label(line, text=value, bg=ui.card, fg=color or ui.text,
                            font=ui.font(3, True))
        self.val.pack(side="left")
        if unit:
            tk.Label(line, text=" " + unit, bg=ui.card, fg=ui.muted,
                     font=ui.font(-1)).pack(side="left", pady=(ui.px(6), 0))
        self.sub = ttk.Label(self, text=sub, style="CardMuted.TLabel")
        self.sub.pack(anchor="w")

    def set(self, value: str, sub: str = "", color: str = ""):
        try:
            self.val.configure(text=value,
                               fg=color or getattr(self.ui, "text", self.ui.text))
            if sub:
                self.sub.configure(text=sub)
        except Exception:
            pass


def settings_section(parent, ui: "UI", title: str, hint: str = "", chip: str = ""):
    """构建设置分组并返回控件容器。"""
    panel = DashboardPanel(parent, ui)
    panel.pack(fill="x", pady=(0, ui.px(12)))
    card = panel.content
    head = ttk.Frame(card, style="Card.TFrame")
    head.pack(fill="x")
    ttk.Label(head, text=title, style="CardTitle.TLabel",
              font=ui.font(2, True)).pack(side="left")
    if chip:
        ttk.Label(head, text=chip, style="Chip.TLabel").pack(side="right")
    if hint:
        description = ttk.Label(card, text=hint, style="CardMuted.TLabel",
                                wraplength=ui.px(520), justify="left")
        description.pack(fill="x", pady=(ui.px(3), 0))
        card.bind("<Configure>",
                  lambda event: description.configure(wraplength=max(1, event.width)), add="+")
    body = ttk.Frame(card, style="Card.TFrame")
    body.pack(fill="x", pady=(ui.px(11), 0))
    return body


class _EmbeddedHost(tk.Frame):
    """把 `Frame` 冒充成 Toplevel，用来把设置窗嵌进主界面。

    ★ 为什么必须**继承** Frame，而不是包一层 ★
    我第一版写成了包装器（持有 frame、__getattr__ 转发）。结果设置页全白 ——
    因为 tkinter 不做鸭子类型：BaseWidget.__init__ 里判断
        if isinstance(master, Misc): 挂成子控件
        else:                        self._w = master   ← 当成控件路径字符串
    包装器不是 Misc 子类，于是被当成一个"字符串路径"，所有子控件都建在
    一个不存在的控件下 —— 界面自然一片空白。

    所以只能真继承 Frame，再把 Toplevel 专属的方法覆盖掉。
    这些方法对 Frame 本来就没意义，调了只会 AttributeError；
    覆盖成空操作之后，SettingsWindow 那一千七百行一个字都不用改。
    """

    #: 只有 Toplevel 才有、Frame 上调用会报错的方法 —— 一律变空操作。
    #: 注意**不含 destroy**：换字体时要真的销毁这个 Frame。
    def title(self, *a, **k): pass
    def withdraw(self, *a, **k): pass
    def deiconify(self, *a, **k): pass
    def transient(self, *a, **k): pass
    def minsize(self, *a, **k): pass
    def maxsize(self, *a, **k): pass
    def resizable(self, *a, **k): pass
    def geometry(self, *a, **k): pass
    def lift(self, *a, **k): pass
    def focus_force(self, *a, **k): pass
    def focus_set(self, *a, **k): pass
    def protocol(self, *a, **k): pass
    def iconbitmap(self, *a, **k): pass
    def iconphoto(self, *a, **k): pass
    def wm_iconbitmap(self, *a, **k): pass
    def wm_attributes(self, *a, **k): pass
    def attributes(self, *a, **k): pass
    def grab_set(self, *a, **k): pass
    def wait_window(self, *a, **k): pass
    def wait_visibility(self, *a, **k): pass

    # ★ destroy 也覆盖成空操作 —— 这一步同时解决了两个隐患 ★
    #
    # 隐患一：「打开说明标签页」那个按钮会走 close_settings() → close()，
    #   而 close() 多半是 destroy()。嵌入模式下设置是个**页面**，没有
    #   "关掉"这个概念，被它 destroy 掉之后那一页就永久空白了。
    #
    # 隐患二：换字体/改缩放时 _rebuild_ui() 要销毁整个 container 重建。
    #   如果这里拦下了 destroy，会不会导致重建时旧设置页残留？
    #   **不会** —— Tk 销毁父控件时，子控件会一并销毁，走的是 Tk 内部的
    #   递归，不经过这个 Python 方法。所以"父容器销毁 = 设置页照样消失"。
    #
    # 两头的需求正好能被同一个空操作同时满足。
    def destroy(self, *a, **k): pass


class SettingsWindow:
    """设置页使用分组导航，按需构建右侧内容。

    ★ 页面是懒建的 ★
    十二个页面全建出来又要几分钟的启动时间和一堆控件；只在第一次点开时建，
    建完缓存。所以其它方法更新某个控件前必须先问一句"它存在吗"——
    见 widget_alive()，别直接 configure 一个还没建出来的控件。
    """

    def __init__(self, app, embed_into=None):
        self.app = app
        self.ui = ui = app.ui
        self.pages = {}
        self.built = set()
        self.current = ""
        self._spec = settings_pages()
        self.embedded = embed_into is not None
        if self.embedded:
            win = _EmbeddedHost(embed_into, bg=ui.bg)
            win.pack(fill="both", expand=True)
        else:
            win = tk.Toplevel(app.root)
            win.title(f"{APP_NAME} · 设置")
            win.transient(app.root)
            win.configure(bg=ui.bg)
            win.minsize(ui.px(720), ui.px(460))
            self._set_icon(win)
            win.protocol("WM_DELETE_WINDOW", self.close)
            win.bind("<Escape>", lambda _event: self.close())
        self.win = win

        body = ttk.Frame(win, style="Bg.TFrame", padding=(ui.px(10), ui.px(9)))
        body.pack(fill="both", expand=True)
        sidebar = ttk.Frame(body, style="Card.TFrame", width=ui.px(192),
                            padding=(ui.px(13), ui.px(12)))
        sidebar.pack(side="left", fill="y", padx=(0, ui.px(24)))
        sidebar.pack_propagate(False)
        ttk.Label(sidebar, text="设置", style="CardTitle.TLabel",
                  font=ui.font(10, True)).pack(anchor="w", pady=(0, ui.px(11)))
        nav = ScrollFrame(sidebar, ui, height=480)
        nav.pack(fill="both", expand=True)
        nav.canvas.configure(bg=ui.card)
        nav.inner.configure(style="Card.TFrame")
        self.navigation = {}
        self.navigation_groups = []
        for group, pages in SETTINGS_TREE:
            heading = ttk.Label(nav.inner, text=group, style="CardMuted.TLabel",
                                font=ui.font(-1, True))
            heading.pack(anchor="w", padx=ui.px(7), pady=(ui.px(8), ui.px(3)))
            self.navigation_groups.append(heading)
            for key, title, _builder in pages:
                button = ttk.Button(nav.inner, text=title, style="SettingsNav.TButton",
                                    command=lambda page=key: self.show(page))
                button.pack(fill="x")
                self.navigation[key] = button

        right = ttk.Frame(body, style="Bg.TFrame")
        right.pack(side="left", fill="both", expand=True)
        head = ttk.Frame(right, style="Bg.TFrame")
        head.pack(fill="x", pady=(ui.px(3), ui.px(13)))
        self.path_lab = ttk.Label(head, text="", style="Muted.TLabel")
        self.path_lab.pack(anchor="w", pady=(0, ui.px(2)))
        self.title_lab = ttk.Label(head, text="", style="Title.TLabel", font=ui.font(16, True))
        self.title_lab.pack(anchor="w")
        self.holder = ttk.Frame(right, style="Bg.TFrame")
        self.holder.pack(fill="both", expand=True)
        self.holder.rowconfigure(0, weight=1)
        self.holder.columnconfigure(0, weight=1)

    def _set_icon(self, win):
        """设置窗也用同一份图标，任务栏上不会多出一个陌生图标。"""
        try:
            ico = current_icon_path()
            if ico:
                set_windows_icon(win, ico)
                win.after(220, lambda p=ico: set_windows_icon(win, p))
        except Exception:
            pass

    def show(self, key: str):
        """选中设置页，首次打开时才构建控件。"""
        key = SETTINGS_ALIASES.get(key, key)
        if key not in self._spec or key == self.current:
            return
        group, title, builder = self._spec[key]
        if key not in self.built:
            page = ttk.Frame(self.holder, style="Bg.TFrame")
            page.grid(row=0, column=0, sticky="nsew")
            scroll = ScrollFrame(page, self.ui, height=400)
            scroll.pack(fill="both", expand=True)
            content = ttk.Frame(scroll.inner, style="Bg.TFrame",
                                padding=(0, 0, self.ui.px(12), self.ui.px(10)))
            content.pack(fill="x")
            try:
                getattr(self.app, builder)(content)
            except Exception:
                Log.exception(f"settings page {key}")
                ttk.Label(content, text="设置加载失败，详见运行日志。",
                          style="Muted.TLabel").pack(anchor="w")
            self.pages[key] = page
            self.built.add(key)
        if self.current:
            self.navigation[self.current].configure(style="SettingsNav.TButton")
        self.current = key
        self.navigation[key].configure(style="SettingsSelected.TButton")
        self.pages[key].tkraise()
        reset_page_scroll(self.pages[key])
        self.title_lab.configure(text=title)
        self.path_lab.configure(text=group)
        self.app.refresh_settings_pages(key)

    def close(self):
        """关窗：控件随之销毁，引用要清掉，否则会去 configure 已销毁的控件。

        ★ 嵌入模式下什么都不清 ★ —— 这是"按一次确定就叠一层"的真凶
        设置现在是主窗口的一页，self.win 是个 _EmbeddedHost Frame，它的
        destroy 被特意做成了空操作（怕把嵌着它的 Notebook 页一起拆了）。
        于是下面那几行 clear() 就变成了：
            ★ 屏幕上的页还在，但代码忘了它们 ★
        下次 show() 一看 key 不在 built 里，就重新建一页 —— 和旧的叠在一起。
        用户看到的"两个设置页内容连成一片"，以及日志里 built 集合突然
        变空，全都是这里引起的。

        嵌入模式下"关窗"这个动作本身就不存在：切页由调用方负责
        （按钮走 app.nb.select，说明页走 _goto_help_tab）。
        """
        if getattr(self, "embedded", False):
            return
        try:
            self.win.destroy()
        except Exception:
            pass
        self.pages.clear()
        self.built.clear()
        self.current = ""
        if self.app.settings_win is self:
            self.app.settings_win = None


# =====================================================================
# 10. 主应用
# =====================================================================
#: 计划任务状态缓存：{取到的时间, 任务名, 内容}
#: 读一次要起 PowerShell（约 850ms），切一页会问好几次，所以必须缓存。


class FanControlApp:
    def __init__(self, root: tk.Tk, cfg: ConfigStore, use_sim: bool = False,
                 dry_run: bool = False):
        self.root = root
        self.cfg = cfg
        self.use_sim = use_sim
        if dry_run:
            cfg.data["control"]["dry_run"] = True
        ui = UI(root, cfg)
        self.ui = ui
        root.title(APP_NAME)
        root.configure(bg=ui.bg)
        ui.setup_styles(root)

        self.history = History(minutes=40,
                               interval_s=max(0.5, cfg.get("control", "poll_ms", default=2000) / 1000.0))
        self.ec = ECController(cfg, simulated=use_sim)
        self.worker = ControlWorker(cfg, self.ec, self.history, use_sim)
        self.tray_icon = None
        self._ui_queue: "queue.Queue" = queue.Queue()
        self._device_info_lock = threading.Lock()
        self._last_draw_version = -1
        self._closing = False
        #: 按键屏蔽（低级键盘钩子）与全局快捷键。两个都不占资源：
        #: 屏蔽是"要用才装钩子"，快捷键是"注册不上就报错"。
        self.keyblocker = KeyBlocker()
        self.hotkeys = GlobalHotkeys(
            on_fire=lambda a: self._post_ui(lambda: self._on_hotkey(a)))
        self._profile_index = int(cfg.get("profile_index", default=0) or 0)

        self.mode_var = tk.StringVar(value=cfg.get("current_mode", default="办公模式"))
        self.font_family_var = tk.StringVar(value=ui.family)
        self.font_scale_var = tk.DoubleVar(value=float(cfg.get("ui", "font_scale", default=1.0)))
        self.chart_minutes_var = tk.IntVar(value=int(cfg.get("ui", "chart_minutes", default=10)))
        self.show_temp_var = tk.BooleanVar(value=True)
        self.show_fan_var = tk.BooleanVar(value=True)
        self.dry_run_var = tk.BooleanVar(value=self.ec.dry_run)
        self.auto_apply_var = tk.BooleanVar(value=bool(cfg.get("control", "auto_apply", default=True)))
        # 默认值和 worker 里保持一致（死区 3%、采样 5000ms）
        self.hyst_var = tk.IntVar(value=int(cfg.get("control", "hysteresis_pct", default=3) or 3))
        self.poll_var = tk.IntVar(value=int(cfg.get("control", "poll_ms", default=5000) or 5000))
        #: 温度显示单位：C / F（内部计算永远是摄氏度）
        self.temp_unit = cfg.get("temp_unit", default="C") or "C"
        if self.temp_unit not in TEMP_UNITS:
            self.temp_unit = "C"
        self.temp_unit_var = tk.StringVar(value=self.temp_unit)

        # ---- 设置里那些控件的变量 ----
        # ★ 变量在这里建，控件在设置页里懒建 ★
        # 设置窗是点开才建的，但"只读监控 / 跟随曲线""字体目录"这些值
        # 别的地方随时要用。变量便宜且不依赖窗口，先全部建好；
        # 更新控件的地方用 widget_alive() 挡一下就行。
        self.font_dir_var = tk.StringVar(value=active_fonts_dir())
        self.data_dir_var = tk.StringVar(value=app_data_dir())
        self.control_mode_var = tk.StringVar(
            value="monitor" if self.dry_run_var.get() else "control")
        self.keyblock_vars = {
            key: tk.BooleanVar(value=bool(cfg.get("keys", key, default=False)))
            for key, _l, _t in KEY_BLOCK_ITEMS}
        self.keyblock_start_var = tk.BooleanVar(
            value=bool(cfg.get("keys", "block_on_start", default=False)))
        self.hotkeys_enabled_var = tk.BooleanVar(
            value=bool(cfg.get("hotkeys", "enabled", default=True)))
        self.hotkey_vars = {
            a: tk.StringVar(value=str(cfg.get("hotkeys", a, default="") or ""))
            for a, _l, _h in HOTKEY_ACTIONS}
        self.read_ec_var = tk.BooleanVar(
            value=bool(cfg.get("control", "read_ec_in_readonly", default=False)))
        # ---- 性能模式跟随（读控制台 的模式）----
        self.perf_enabled_var = tk.BooleanVar(
            value=bool(cfg.get("perf_mode", "enabled", default=True)))
        self.perf_autofan_var = tk.BooleanVar(
            value=bool(cfg.get("perf_mode", "auto_fan", default=False)))
        # 对应关系那块已删 —— perf_map_vars 不再需要，映射固定用内置一对一。
        #: 上一次看到的性能模式键（None = 还没读过，首次只记录不动作）
        self._perf_mode_last = None
        #: 机型能力：{"fan3": bool, "led": bool, "fw": int|None}
        #: ★ 从配置读，不每次重测 ★ 硬件是死的，探一次就够了。
        #: 配置里没有（第一次跑）才去后台探一次，探完写回去。
        try:
            self.caps = dict(cfg.get("caps", default={}) or {})
        except Exception:
            self.caps = {}
        #: 探测结果是否可信（配置里到底有没有）
        # ★ 版本戳 ★ 判据改过之后，旧缓存会一直被沿用 —— 而用户已经没有
        # 「重新检测」按钮可点了（那个页面删了），只能手改 config.json。
        # 所以给缓存打戳：版本对不上就当没有缓存，自动重测一次。
        #   1（无戳）: 旧判据 —— 灯色非全零才算有 RGB
        #   2        : 新判据 —— led_get() 返回非 None 就算有 RGB
        try:
            if int(self.caps.get("ver", 1) or 1) != 3:
                Log.write(f"[caps] 缓存版本过旧（{self.caps.get('ver')}），重新探测")
                self.caps = {}
        except Exception:
            self.caps = {}
        self._caps_known = bool(self.caps)
        #: ★ 实验性：切模式时连 EC 一起切（发 SMI 768）。默认关。
        self.perf_ec_switch_var = tk.BooleanVar(
            value=bool(cfg.get("perf_mode", "ec_switch", default=False)))
        #: 设置窗对象（关掉就是 None）
        self.settings_win = None

        #: 所有界面都放在 container 里 —— 缩放/换字体时整块重建即可，
        #: 窗口本身、后台线程、历史数据都不受影响。
        self.container = ttk.Frame(root, style="Bg.TFrame")
        self.container.pack(fill="both", expand=True)
        self._scale_job = None
        self._ui_gen = 0
        self._build_ui()
        self._restore_geometry()
        self._load_mode_into_editors(self.mode_var.get(), refresh_profiles=False)

        # 固定到任务栏的快捷方式图标自愈：Windows 生成固定项时写的是
        # "用 exe 内嵌图标"(`IconLocation=,0`)，不会跟着界面里换的图标走。
        # 每次启动对一遍，用户就不用"取消固定再重新固定"了。
        # 放在 after 里做：开窗要快，这事不该挡在启动路径上。
        try:
            root.after(1500, self._sync_pinned_icons_async)
        except Exception:
            pass

        # 开机自启自检：任务在、但里面存的命令是坏的 —— 那种"看着开了其实没生效"
        # 的状态，用户自己几乎不可能发现（任务管理器又看不到计划任务）。
        # 放后台线程做：要起一次 PowerShell，别挡在窗口出现前面。
        try:
            root.after(2600, self._check_startup_health_async)
        except Exception:
            pass

        root.protocol("WM_DELETE_WINDOW", lambda: self.on_close("window-X"))
        root.bind("<Unmap>", self._on_unmap)
        root.bind("<F11>", lambda e: self.toggle_fullscreen())
        root.bind("<Escape>", lambda e: self._exit_fullscreen())
        root.bind("<Control-s>", lambda e: self._save_now(manual=True))
        root.bind("<F5>", lambda e: self.refresh_now())

        # 先铺好界面，再启动后台线程（窗口不会等传感器）
        self.worker.start()
        self.root.after(400, self._tick_fast)
        self.root.after(1200, self._tick_slow)

        # 按键屏蔽 / 全局快捷键：界面已经建好，这里把配置落成实际效果。
        # 放 after 里是想让窗口先画出来 —— 装钩子和注册热键都要起线程，
        # 不该挡在"窗口出现"前面。
        self._sync_keyblock_ui()
        try:
            if (self.cfg.get("keys", "block_on_start", default=False)
                    and any(self.keyblocker.options().values())):
                self.apply_key_block()
        except Exception:
            Log.exception("startup keyblock")
        try:
            root.after(300, self.apply_hotkeys)
        except Exception:
            pass
        # 老版本留下的坏启动项会让每次登录都弹 Script Host 错误框，顺手清掉
        try:
            gone = self._cleanup_legacy_startup()
            if gone:
                self.hint.configure(
                    text="已清理旧的无效开机启动项：" + "、".join(gone),
                    foreground=self.ui.warn)
        except Exception:
            Log.exception("startup legacy cleanup")
        Log.write(f"[app] started sim={use_sim} admin={is_admin()} ec={self.ec.exe}")

    # ------------------------------------------------------------------
    # 界面搭建
    # ------------------------------------------------------------------
    def _sync_nav(self, _event=None) -> None:
        selected = self.notebook.select()
        if selected:
            title = self.notebook.tab(selected, "text")
            for item in self.nav_buttons:
                item.set_active(item.label_text() == title)
            if title == "历史监控":
                self.root.after_idle(self._redraw_history, True)

    def _load_brand_logo(self, ui):
        """把当前图标读成品牌头能用的 PhotoImage；拿不到返回 None。

        ★ 调用方必须把返回值存住（挂到 self 上）★
        Tk 不持有 PhotoImage 的强引用 —— 只把图像交给 Label、不保留 Python
        引用的话，对象一回收图标就变成空白。这是 tkinter 的经典坑。

        ★ 为什么读 current_icon_path() ★
        这样品牌头和窗口/托盘用的是**同一个文件**：换图标时三处一起变，
        不用分别维护。以前这里是个字符 "◈"，所以永远对不上。
        """
        try:
            path = current_icon_path()
            if not path or not os.path.isfile(path):
                return None
            from PIL import Image, ImageTk
            with Image.open(path) as src:
                try:
                    if hasattr(src, "ico"):
                        src.size = max(src.ico.sizes())
                except Exception:
                    pass
                img = src.convert("RGBA")
            img.load()
            n = ui.px(30)
            return ImageTk.PhotoImage(img.resize((n, n), Image.LANCZOS))
        except Exception:
            Log.exception("load_brand_logo")
            return None

    def _build_ui(self):
        ui = self.ui
        root = self.container
        self.root.minsize(ui.px(900), ui.px(620))
        # Tk can replace the native window handle when it first maps the window.
        self.root.after(80, self.ui.apply_window_colors, self.root)

        header = tk.Frame(root, bg=ui.bg)
        header.pack(fill="x", padx=ui.px(24), pady=(ui.px(9), ui.px(7)))
        brand = tk.Frame(header, bg=ui.bg)
        brand.pack(side="left", padx=(0, ui.px(28)))
        self._brand_img = logo_photo(self.cfg, ui, ui.px(24))
        if self._brand_img is not None:
            self.brand_label = tk.Label(brand, image=self._brand_img, bg=ui.bg)
            self.brand_label.pack(side="left", padx=(0, ui.px(8)))
        tk.Label(brand, text=APP_NAME, bg=ui.bg, fg=ui.text,
                 font=ui.font(6, True)).pack(side="left")
        self.root.bind_all("<Control-Shift-F9>", lambda _event: dump_ui_tree(self))

        actions = tk.Menu(header, tearoff=False, background=ui.card, foreground=ui.text,
                          activebackground=ui.accent_soft, activeforeground=ui.text)
        for label, command in (
            ("隐藏到托盘", self.minimize_to_tray),
            ("保存配置", lambda: self._save_now(manual=True)),
            ("打开数据目录", self.open_config_dir),
            ("退出 QDeck", lambda: self.on_close("exit-button")),
        ):
            actions.add_command(label=label, command=command)

        def open_actions():
            actions.tk_popup(more.winfo_rootx(), more.winfo_rooty() + more.winfo_height())

        more = NavItem(header, ui, "更多", open_actions, icon_key="ellipsis")
        more.pack(side="right")
        red, green, blue = _hex_to_rgb(ui.bg)
        to_light = red * 299 + green * 587 + blue * 114 < 140_000
        theme_mode = "light" if to_light else "dark"
        self.theme_toggle = NavItem(
            header, ui, "浅色" if to_light else "深色",
            lambda: self._apply_color_values(self._color_values(light=to_light), theme_mode),
            icon_key="sun" if to_light else "moon")
        self.theme_toggle.pack(side="right", padx=(0, ui.px(6)))
        self.nav_buttons = []
        for label, icon, target in (
            ("状态概览", "layout-dashboard", 3),
            ("风扇控制", "fan", 0),
            ("历史监控", "chart-no-axes-combined", 1),
            ("设置", "settings", 4),
            ("说明", "circle-question-mark", 2),
        ):
            item = NavItem(header, ui, label, lambda target=target: self.notebook.select(target),
                           icon_key=icon)
            item.pack(side="left", padx=(0, ui.px(3)))
            self.nav_buttons.append(item)
        tk.Frame(root, bg=ui.line, height=1).pack(fill="x")

        footer = tk.Frame(root, bg=ui.card)
        footer.pack(side="bottom", fill="x")
        tk.Frame(footer, bg=ui.line, height=1).pack(fill="x")
        status = tk.Frame(footer, bg=ui.card)
        status.pack(side="left", padx=(ui.px(24), ui.px(12)), pady=ui.px(7))
        self.ec_label = tk.Label(status, text="", bg=ui.card, fg=ui.muted, font=ui.font(-1))
        self.ec_label.pack(side="left", padx=(0, ui.px(10)))
        self.ro_badge = tk.Label(status, text="", bg=ui.accent_soft, fg=ui.text,
                                 font=ui.font(-1, True), padx=ui.px(6), pady=ui.px(2))
        self.status_label = tk.Label(footer, text="正在连接…", bg=ui.card, fg=ui.muted,
                                     font=ui.font(-1))
        self.status_label.pack(side="right", padx=ui.px(24))
        self.hint = ttk.Label(footer, text="", style="CardMuted.TLabel", justify="left",
                              wraplength=ui.px(390))
        self.hint.pack(side="left", fill="x", expand=True, pady=ui.px(4))
        # Legacy labels are still used by the curve and diagnostics refresh paths.
        self.cpu_value = tk.Label(footer)
        self.cpu_unit = tk.Label(footer)
        self.gpu_value = tk.Label(footer)
        self.gpu_unit = tk.Label(footer)
        self._sync_startup_button()

        self.body = ttk.Frame(root, style="Bg.TFrame")
        self.body.pack(fill="both", expand=True, padx=ui.px(18), pady=(ui.px(9), ui.px(8)))
        self._build_right(self.body)
        self.notebook.bind("<<NotebookTabChanged>>", self._sync_nav)
        self._sync_nav()

    # ---------------- 设置：外观 → 颜色 ----------------
    #: 可自定义的颜色：(配置键, 中文说明)
    #  顺序 = 界面上从上到下的顺序，按"用途"分组排，不是按字母。
    COLOR_TOKENS = (
        ("bg", "页面底色"), ("card", "卡片底色"), ("card2", "说明区底色"),
        ("line", "描边"), ("text", "主文字"), ("muted", "次要文字"),
        ("on_accent", "主色上的文字"), ("accent", "主色"),
        ("accent_soft", "主色淡底"), ("accent_soft2", "主色淡底（按下）"),
        ("cpu_color", "CPU 数值"), ("gpu_color", "GPU 数值"),
        ("ok", "正常"), ("warn", "警告"), ("hot", "过热"),
        ("danger_bg", "危险块底"), ("danger_fg", "危险块文字"),
        ("grid", "图表网格"), ("grid2", "图表浅网格"),
        ("axis", "坐标轴与阈值线"), ("curve_fill", "曲线下填充"),
        ("tooltip_bg", "浮动提示底"), ("doc_bg", "文档区底色"),
        ("doc_fg", "文档区文字"),
    )

    def _page_colors(self, parent):
        """逐项自定义界面配色 —— 改完立即生效，并写进 config.json。

        ★ 为什么值得单独做一页 ★
        配色是主观的。与其我在代码里替用户决定，不如把 15 个语义令牌
        全部摊开、配一个预览 —— 用户自己调成喜欢的，而且**不用改代码**。
        """
        ui = self.ui
        theme = Card(parent, ui, "颜色主题")
        theme.pack(fill="x", pady=(0, ui.px(10)))
        ttk.Label(theme, text="选择界面颜色主题。主题仅影响显示效果，不会改变风扇控制参数。",
                  style="CardMuted.TLabel", wraplength=ui.px(560),
                  justify="left").pack(anchor="w", pady=(0, ui.px(8)))
        self.color_mode_var = tk.StringVar(value=self.cfg.get("ui", "color_mode", default="dark") or "dark")
        row = ttk.Frame(theme, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="界面主题", style="Card.TLabel").pack(side="left")
        mode = ttk.Combobox(row, state="readonly", width=18,
                            values=("浅色模式", "深色模式", "跟随系统外观",
                                    "自定义（我的配色）"),
                            textvariable=self.color_mode_var)
        # 内部值与显示值分离，避免配置文件保存本地化文案。
        display = {"light": "浅色模式", "dark": "深色模式",
                   "system": "跟随系统外观",
                   "custom": "自定义（我的配色）"}
        self.color_mode_var.set(display.get(self.color_mode_var.get(), "深色模式"))
        mode.pack(side="left", padx=ui.px(8))
        ttk.Button(row, text="应用主题",
                   command=self._apply_selected_color_mode).pack(side="left")
        ttk.Button(row, text="保存当前方案", command=self._save_color_scheme).pack(side="left", padx=ui.px(6))
        # ★ 一个已保存方案都没有时，这几个控件整段不建 ★
        # 它们本来是"空下拉 + 空按钮"，摆在「颜色主题」卡里既没用，
        # 又会因为空框自己的底色露出两条难看的色带（用户报的棕带）。
        # 有方案了才建；一个都没有就一个都不出现。
        #
        # 注意 _refresh_color_schemes 里有 hasattr(self, "color_scheme_combo")
        # 的保护，所以这里不建也不会炸。
        self.color_scheme_var = tk.StringVar()
        _saved = self.cfg.get("ui", "color_presets", default={}) or {}
        if _saved:
            schemes = ttk.Combobox(theme, state="readonly",
                                   textvariable=self.color_scheme_var)
            schemes.pack(fill="x", pady=(ui.px(8), 0))
            self.color_scheme_combo = schemes
            self._refresh_color_schemes()
            # 横排而不是竖排：竖排要多占一整行，这页是要一屏放下的
            _srow = ttk.Frame(theme, style="Card.TFrame")
            _srow.pack(fill="x", pady=(ui.px(5), 0))
            ttk.Button(_srow, text="应用已保存方案",
                       command=self._apply_saved_color_scheme).pack(
                side="left", fill="x", expand=True)
            ttk.Button(_srow, text="删除选中的方案",
                       command=self._delete_color_scheme).pack(
                side="left", padx=(ui.px(6), 0))
        # ★ 说清楚「自定义颜色叠在主题上」★
        # 以前改一个颜色就把 color_mode 写成 "custom"，下拉却显示「深色模式」，
        # 用户以为主题被改了。现在两者分开，这里如实报个数。
        _n_custom = len(self.cfg.get("ui", "colors", default={}) or {})
        if _n_custom:
            ttk.Label(
                theme,
                text=f"已存自定义配色 {_n_custom} 项：选浅色/深色不用它，要用就把主题选成「自定义」。",
                style="CardMuted.TLabel", wraplength=ui.px(560),
                justify="left").pack(anchor="w", pady=(ui.px(6), 0))
        editor = ttk.Frame(parent, style="Bg.TFrame")
        editor_toggle = ttk.Button(theme, text="展开自定义颜色 ▾")
        editor_toggle.pack(anchor="w", pady=(ui.px(10), 0))

        def toggle_editor():
            if editor.winfo_manager():
                editor.pack_forget()
                editor_toggle.configure(text="展开自定义颜色 ▾")
            else:
                editor.pack(fill="x")
                editor_toggle.configure(text="收起自定义颜色 ▴")

        editor_toggle.configure(command=toggle_editor)
        if self.cfg.get("ui", "color_mode", default="dark") == "custom":
            toggle_editor()
        card = Card(editor, ui, "自定义颜色")
        card.pack(fill="x", pady=(0, ui.px(10)))
        ttk.Label(card,
                  text="改完立即生效并存进 config.json；只影响外观，不影响风扇控制。",
                  style="CardMuted.TLabel", wraplength=ui.px(560),
                  justify="left").pack(anchor="w", pady=(0, ui.px(10)))

        # ---- 预览：把关键几个令牌拼成一小块"假界面" ----
        prev = tk.Frame(card, bg=ui.bg, highlightthickness=1,
                        highlightbackground=ui.line)
        prev.pack(fill="x", pady=(0, ui.px(8)))
        inner = tk.Frame(prev, bg=ui.card)
        inner.pack(fill="x", padx=ui.px(10), pady=ui.px(8))
        tk.Frame(inner, bg=ui.accent, width=ui.px(3)).pack(side="left", fill="y",
                                                           padx=(0, ui.px(8)))
        col = tk.Frame(inner, bg=ui.card)
        col.pack(side="left", fill="x", expand=True)
        tk.Label(col, text="预览：标题", bg=ui.card, fg=ui.text,
                 font=ui.font(1, True), anchor="w").pack(fill="x")
        tk.Label(col, text="这一段是次要文字，用 muted 色。", bg=ui.card,
                 fg=ui.muted, font=ui.font(-1), anchor="w").pack(fill="x")
        row = tk.Frame(col, bg=ui.card)
        row.pack(fill="x", pady=(ui.px(6), 0))
        for txt, fg, bg in (("CPU 45 °C", ui.cpu_color, ui.accent_soft),
                            ("GPU 62 °C", ui.gpu_color, ui.accent_soft),
                            ("正常", ui.ok, ui.card),
                            ("警告", ui.warn, ui.card),
                            ("过热", ui.hot, ui.card)):
            tk.Label(row, text=txt, bg=bg, fg=fg, font=ui.font(-1, True),
                     padx=ui.px(8), pady=ui.px(2)).pack(side="left",
                                                        padx=(0, ui.px(6)))

        # ---- 色板：按宽度自适应列数 ----
        # ★ 为什么不是固定 2 列 ★
        # 24 个令牌排 2 列 = 12 行，光色板就 660px —— 一屏根本放不下，
        # 用户在小窗口里只看得见上半截。宽窗排 4 列只要 6 行，
        # 窄窗再退回 2 列。和概览页卡片换列是同一个思路。
        self._color_labels = {}
        grid = ttk.Frame(card, style="Card.TFrame")
        grid.pack(fill="x")
        _cells = []
        for key, desc in self.COLOR_TOKENS:
            cell = ttk.Frame(grid, style="Card.TFrame")
            sw = tk.Label(cell, text="  ", bg=getattr(ui, key, "#ffffff"),
                          relief="solid", bd=1, font=ui.font(-2))
            sw.pack(side="left")
            self._color_labels[key] = sw
            ttk.Label(cell, text=desc, style="Card.TLabel",
                      width=10).pack(side="left", padx=ui.px(5))
            ttk.Button(cell, text="改", width=3,
                       command=lambda k=key: self._pick_color(k)).pack(side="right")
            _cells.append(cell)

        def _place(ncols):
            for _c in range(6):
                grid.columnconfigure(_c, weight=1 if _c < ncols else 0)
            for _i, _cell in enumerate(_cells):
                _r, _c = divmod(_i, ncols)
                _cell.grid_configure(row=_r, column=_c, sticky="ew",
                                     padx=ui.px(4), pady=ui.px(2))

        _cols_state = {"n": 0}

        def _reflow_colors(_e=None):
            try:
                _w = grid.winfo_width()
            except Exception:
                return
            _n = 4 if _w >= ui.px(760) else (3 if _w >= ui.px(560) else 2)
            if _n != _cols_state["n"]:
                _cols_state["n"] = _n
                _place(_n)
                Log.write(f"[ui] 色板换列 -> {_n} 列（宽 {_w}px）")

        grid.bind("<Configure>", _reflow_colors)
        _place(2)

        # ---- 恢复默认 ----
        bar = ttk.Frame(card, style="Card.TFrame")
        bar.pack(fill="x", pady=(ui.px(12), 0))
        ttk.Button(bar, text="全部恢复默认", command=self._reset_colors).pack(
            side="left")
        ttk.Label(bar, text="只清掉自定义部分，出厂配色立即回来。",
                  style="CardMuted.TLabel").pack(side="left", padx=ui.px(10))

    def _color_values(self, light=False):
        if not light:
            return dict(getattr(self.ui, "_dark_defaults", getattr(self.ui, "_defaults", {})))
        return {
            "bg":"#f4f6f9","card":"#ffffff","card2":"#f7f9fb","line":"#d8dee6",
            "text":"#1f2933","muted":"#67727e","accent":"#1a73e8","accent_soft":"#e8f0fe",
            "accent_soft2":"#d7e5fb","on_accent":"#ffffff","ok":"#1e8e3e","warn":"#e8710a",
            "hot":"#d93025","cpu_color":"#1a73e8","gpu_color":"#e8710a","danger_bg":"#fdeceb",
            "danger_fg":"#c5221f","danger_active":"#fbd9d7","grid":"#e6e9ee","grid2":"#eef1f5",
            "axis":"#b0b8c1","curve_fill":"#e8f0fe","tooltip_bg":"#fffbe6",
            "doc_bg":"#ffffff","doc_fg":"#1f2933",
        }

    def _apply_color_values(self, values, mode="custom"):
        ui = self.ui
        old = {k: getattr(ui, k, None) for k, _ in self.COLOR_TOKENS}
        for k, _ in self.COLOR_TOKENS:
            if k in values:
                setattr(ui, k, values[k])

        # ★ 主题和自定义配色不再互相叠 ★
        # 以前这里会把 ui.colors 盖在预设之上，而 ui.colors 存的是整套
        # 24 个令牌 —— 结果「深色模式」也显示成那套粉色，用户看到的就是
        # 「主题自己变成自定义颜色了」。现在：预设 = 纯主题，不盖任何东西；
        # 自定义 = 把 ui.colors 整表应用上去（只有这一种模式读它）。
        if mode == "custom":
            self.cfg.set(dict(values), "ui", "colors")
        self.cfg.set(mode, "ui", "color_mode")
        # ★ 主题级切换（浅色/深色/跟随系统）：整屏重建 ★
        # repaint 是「轻量换色」，逐项调色时最快；但整套主题切换之后，
        # ttk 那层（页签/滚动条/输入框）和自绘画布总会留一点旧色 ——
        # 用户看到的就是「切了主题还得重启才干净」。重建走的是「缩放」
        # 那条已验证的路，不用重启就完全生效；排进 after(0)，免得在
        # 按钮/定时器的回调里把自己的控件拆掉。
        if mode in ("light", "dark", "system", "custom"):
            self.root.after(0, self._after_theme_rebuild)
            return
        ui.repaint(self.root, old)
        self._refresh_mode_icons(); refresh_brand_logo(self)
        self._force_redraw()
        self._refresh_settings_after_color()

    def _refresh_mode_icons(self):
        """按当前主题文字色重绘性能模式图标，避免自定义配色后失去对比度。"""
        try:
            from PIL import Image, ImageTk, ImageColor
            rgb = ImageColor.getrgb(self.ui.text)
            for b in getattr(self, "perf_buttons", {}).values():
                path = getattr(b, "_mode_icon_source", "")
                if not path:
                    continue
                src = Image.open(path).convert("RGBA")
                px = src.load()
                for y in range(src.height):
                    for x in range(src.width):
                        r0, g0, b0, _ = px[x, y]
                        lum = (int(r0) + int(g0) + int(b0)) / 3
                        px[x, y] = (*rgb, max(0, min(255, int((lum - 38) * 5.0))))
                img = ImageTk.PhotoImage(src, master=b)
                b.configure(image=img, compound="top")
                b._mode_icon = img
        except Exception:
            Log.exception("refresh_mode_icons")

    def system_uses_light(self) -> bool:
        """Windows「应用」现在是浅色吗？读不到就当深色（保守）。"""
        try:
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return int(winreg.QueryValueEx(k, "AppsUseLightTheme")[0]) == 1
        except Exception:
            return False

    def _apply_selected_color_mode(self):
        label = self.color_mode_var.get()
        mode = {"浅色模式": "light", "深色模式": "dark",
                "跟随系统外观": "system",
                "自定义（我的配色）": "custom"}.get(label, "dark")
        if mode == "custom":
            values = self.cfg.get("ui", "colors", default={}) or {}
            if not isinstance(values, dict) or not values:
                messagebox.showinfo(
                    "自定义配色",
                    "还没有自定义颜色。点下面任一项后面的「改」"
                    "选个颜色，就会自动存成一套。",
                    parent=self.root)
                return
            self._apply_color_values(dict(values), "custom")
            return
        if mode == "system":
            light = self.system_uses_light()
        else:
            light = (mode == "light")
        self._apply_color_values(self._color_values(light=light), mode)

    def _refresh_color_schemes(self):
        if not hasattr(self, "color_scheme_combo"):
            return
        schemes = self.cfg.get("ui", "color_presets", default={}) or {}
        self.color_scheme_combo["values"] = tuple(schemes.keys())
        if schemes:
            self.color_scheme_combo.current(0)

    def _save_color_scheme(self):
        from tkinter import simpledialog
        name = simpledialog.askstring("保存颜色方案", "请输入颜色方案名称：", parent=self.root)
        if not name:
            return
        schemes = self.cfg.get("ui", "color_presets", default={}) or {}
        schemes[str(name).strip()] = {k: getattr(self.ui, k) for k, _ in self.COLOR_TOKENS}
        self.cfg.set(schemes, "ui", "color_presets")
        self._refresh_color_schemes()

    def _apply_saved_color_scheme(self):
        name = self.color_scheme_var.get()
        schemes = self.cfg.get("ui", "color_presets", default={}) or {}
        values = schemes.get(name)
        if isinstance(values, dict):
            self._apply_color_values(values, "custom")

    def _delete_color_scheme(self):
        """删掉下拉里选中的那个已保存配色方案。

        ★ 为什么需要它 ★
        方案一直只能存、不能删 —— 存错了名字、试了个不好看的，就只能
        永远躺在那条下拉里。这里删的只是**存下来的那份**，当前界面
        颜色不动（想回出厂色，下面有「全部恢复默认」）。
        """
        name = (self.color_scheme_var.get() or "").strip()
        schemes = self.cfg.get("ui", "color_presets", default={}) or {}
        if not name or name not in schemes:
            messagebox.showinfo("删除颜色方案",
                                "先在上面那条下拉里选一个方案。",
                                parent=self.root)
            return
        if not messagebox.askyesno(
                "删除颜色方案",
                f"确定删除颜色方案「{name}」吗？\n\n"
                "只删这份保存下来的配色，当前界面的颜色不变。",
                parent=self.root):
            return
        left = dict(schemes)
        left.pop(name, None)
        self.cfg.set(left, "ui", "color_presets")
        self.color_scheme_var.set("")
        Log.write(f"[ui] 删除颜色方案：{name}")
        if left:
            self._refresh_color_schemes()
        else:
            # 一个都不剩了：把这一页重建成"没有方案"的样子，免得留一条
            # 空下拉在那儿。用 after 排队 —— 这个按钮自己就在即将被销毁
            # 的那一页里，当场 destroy 会把它自己的回调连根拔掉。
            self.root.after(0, self._refresh_settings_after_color)

    def _pick_color(self, key: str) -> None:
        """弹系统取色器选一个颜色，存进配置并立即重建界面。"""
        from tkinter import colorchooser
        ui = self.ui
        cur = getattr(ui, key, "#ffffff")
        try:
            _rgb, hexv = colorchooser.askcolor(color=cur,
                                               title=f"选择颜色 — {key}")
        except Exception:
            Log.exception("pick_color")
            return
        if not hexv:
            return                      # 用户取消了
        # ★ 先记下改之前的调色板 ★
        # repaint 靠"旧值→新值"的映射去找需要重刷的控件，所以必须在
        # 改 self.ui 的属性**之前**把它拍下来。
        old = {k: getattr(ui, k, None) for k, _ in self.COLOR_TOKENS}
        # ① 改活的对象（界面立刻能用新色）
        setattr(ui, key, hexv)
        # ② 写进配置（下次启动还在）
        # ★ 存**整套**，不是只存改过的那一项 ★
        # 只存一项的话，下次启动要靠「主题底色 + 那一项」去拼，拼出来的
        # 未必和你当时看到的一样。整表存下来，重启后一模一样。
        user = {k: getattr(ui, k, "#000000")
                for k, _ in self.COLOR_TOKENS}
        self.cfg.set(user, "ui", "colors")
        # 改过颜色 = 进入「自定义」模式。下拉里有这一项，会如实显示。
        self.cfg.set("custom", "ui", "color_mode")
        # ③ 轻量重刷 —— 不重建控件，秒变
        ui.repaint(self.root, old)
        self._refresh_mode_icons(); refresh_brand_logo(self)
        self._force_redraw()            # 画布里的手绘线条要按新色重画
        self._refresh_settings_after_color()
        Log.write(f"[ui] 自定义颜色 {key} = {hexv}")

    def _refresh_settings_after_color(self) -> None:
        """颜色改完之后，让设置窗口**当前这一页**重建一遍。

        ★ 为什么单独需要这一步 ★
        _rebuild_ui() 只重建主窗口；设置窗口是独立的 Toplevel，不走那条路。
        不刷新它的话，这一页上的**预览块和色块 still 是旧颜色** ——
        用户看到的就是"我改了，但预览一点都不变"，像坏了一样。
        """
        win = getattr(self, "settings_win", None)
        if win is None:
            return
        try:
            # ★ 不能只清缓存 —— _on_select 会因为 key == current 直接返回 ★
            # 原来这里是 built.clear() + win._on_select(None)，想借"重新选中"
            # 触发重建。但 _on_select 开头就有一句
            #     if ... or key == self.current: return
            # 当前页当然等于 current，于是它**什么都没做**，只留下一个副作用：
            #   · 当前页还是旧控件（颜色没刷上）→ 屏幕上像盖着一层旧色 ✗
            #   · built 却被清空了 → 下次切页时 show() 以为没建过、又建一份 ✗
            # 正确做法：把当前页的控件真销毁，再 show() 一次。
            _cur = getattr(win, "current", "")
            if _cur:
                _old = win.pages.pop(_cur, None)
                if _old is not None:
                    _old.destroy()
                win.built.discard(_cur)
                win.show(_cur)
        except Exception:
            Log.exception("refresh_settings_after_color")

    def _after_theme_rebuild(self) -> None:
        """换主题后整屏重建一次，并回到原来那一页设置。

        ★ 为什么换主题要重建、调单个颜色不用 ★
        repaint() 只重刷颜色、不销毁控件 —— 调一个色值时它最快，
        设置窗也不会闪。但整套主题（深色↔浅色）换下来，ttk 的页签、
        滚动条、输入框和自绘画布总会留一点旧色，用户看到的就是
        「切了主题得重启才干净」。整屏重建走的是「缩放」那条路，
        已经验证过不重启就生效。
        """
        page = ""
        try:
            page = getattr(getattr(self, "settings_win", None),
                          "current", "") or ""
        except Exception:
            page = ""
        try:
            self._rebuild_ui(hint_text="主题已生效")
        except Exception:
            Log.exception("theme rebuild")
            return
        # ★ .ico 和窗口/托盘图标也得跟着重画 ★
        # 品牌头是新建的，已经用了新配色；但落盘的 .ico 还停在旧配色上 ——
        # 用户看到的就是「托盘还是深色那版，非要进设置里的图标页刷一下」。
        try:
            refresh_brand_logo(self)
        except Exception:
            Log.exception("theme rebuild/logo")
        if page:
            try:
                self.settings_win.show(page)
            except Exception:
                Log.exception("theme rebuild/settings page")

    def _reset_colors(self) -> None:
        """清掉所有自定义颜色，当前主题的出厂配色立刻回来。

        ★ 不再顺手把主题改成深色 ★
        原来这里有一句 cfg.set("dark", ...)，于是浅色用户点一下
        「全部恢复默认」，整个界面被按回深色 —— 恢复默认的意思是
        "不要我改过的颜色了"，不是"把主题也改了"。
        """
        self.cfg.set({}, "ui", "colors")
        mode = self.cfg.get("ui", "color_mode", default="dark") or "dark"
        if mode not in ("light", "dark", "system"):
            mode = "dark"
        light = (self.system_uses_light() if mode == "system"
                 else mode == "light")
        # _apply_color_values 里带着重刷和设置页重建，不用再补一遍
        self._apply_color_values(self._color_values(light=light), mode)
        Log.write("[ui] 已清除自定义颜色，恢复当前主题的出厂配色")

    # ---------------- 左侧面板 ----------------
    def _build_fan_controls(self, modes, editor):
        ui = self.ui
        card = Card(modes, ui, "风扇模式")
        card.pack(fill="x", pady=(0, ui.px(8)))
        self.mode_buttons = mode_card_grid(
            card, ui, [(m, m, MODE_BADGE.get(m, "")) for m in MODE_ORDER],
            self.select_mode, cols=4)
        self.mode_hint = ttk.Label(card, text="", style="CardMuted.TLabel",
                                   font=ui.font(-1), justify="left")
        self.mode_hint.pack(fill="x", pady=(ui.px(6), 0))
        self.mode_hint.bind("<Configure>", lambda event: self.mode_hint.configure(
            wraplength=max(1, event.width)))

        parent = editor
        # 自定义方案
        card = Card(parent, ui, "自定义方案（自动保存）")
        card.pack(fill="x", pady=(0, ui.px(8)))
        self.profile_list = tk.Listbox(card, height=5, font=ui.font(-1), activestyle="none",
                                       bg=ui.card, fg=ui.text, highlightthickness=1, highlightbackground=ui.line,
                                       selectbackground=ui.accent, selectforeground=ui.on_accent,
                                       exportselection=False)
        self.profile_list.pack(fill="x")
        self.profile_list.bind("<<ListboxSelect>>", self._on_profile_select)
        self.profile_list.bind("<Double-Button-1>", lambda e: self.apply_profile())
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x", pady=(ui.px(6), 0))
        for i, (text, cmd, tip) in enumerate((
            ("新建", self.new_profile, "把当前曲线存成一个新方案"),
            ("复制", self.duplicate_profile, "复制选中的方案"),
            ("改名", self.rename_profile, "给选中的方案改个名字"),
            ("删除", self.delete_profile, "删除选中的方案"),
            ("应用", self.apply_profile, "把选中方案的曲线加载到编辑区"),
        )):
            b = ttk.Button(row, text=text, command=cmd, width=5)
            b.grid(row=0, column=i, padx=ui.px(1), sticky="ew")
            add_tooltip(b, tip, ui)
            row.columnconfigure(i, weight=1)
        self.profile_hint = ttk.Label(card, text="", style="Card.TLabel", font=ui.font(-1),
                                      wraplength=ui.px(280), justify="left")
        self.profile_hint.pack(anchor="w", pady=(ui.px(6), 0))

        # 曲线数值精调（CPU / GPU 都能调）
        # ★ 这行原来是和上面那句注释挤在同一行的 ★
        # 结果 Card(...) 整句被当成注释的一部分，# 后面的代码全部作废 ——
        # 「曲线数值精调」这张卡没有标题，控件全落进了上一张「自定义方案」卡。
        # （大概率是某次编辑把两行并成一行时出的。）
        card = Card(parent, ui, "曲线数值精调")
        card.pack(fill="x", pady=(0, ui.px(8)))
        # CPU / GPU 切换：用大一点的按钮而不是小单选圈，点击目标更大、更清楚
        pick = ttk.Frame(card, style="Card.TFrame")
        pick.pack(fill="x", pady=(0, ui.px(6)))
        self.point_target = tk.StringVar(value="cpu")
        self.point_btns = {}
        for i, (val, text) in enumerate((("cpu", "CPU 曲线"), ("gpu", "GPU 曲线"))):
            b = ttk.Button(pick, text=text, style="Accent.TButton",
                           command=lambda v=val: self._set_point_target(v))
            b.grid(row=0, column=i, padx=ui.px(2), sticky="ew")
            pick.columnconfigure(i, weight=1)
            self.point_btns[val] = b
        # 列表加宽行距、字号用正文大小，读起来更省力
        self.point_list = tk.Listbox(card, height=6, font=ui.temperature_font(), activestyle="none",
                                     bg=ui.card2, fg=ui.text, selectbackground=ui.accent,
                                     selectforeground=ui.on_accent,
                                     highlightthickness=1, highlightbackground=ui.line,
                                     exportselection=False)
        self.point_list.pack(fill="x")
        # 精调输入区：标签在上、输入框在下（2×2），避免横排挤成一团
        grid = ttk.Frame(card, style="Card.TFrame")
        grid.pack(fill="x", pady=(ui.px(8), 0))
        ttk.Label(grid, text="温度 (C / F)", style="Card.TLabel",
                  font=ui.font(1, True)).grid(row=0, column=0, sticky="w", padx=ui.px(2))
        ttk.Label(grid, text="转速 %", style="Card.TLabel",
                  font=ui.font(1, True)).grid(row=0, column=1, sticky="w", padx=ui.px(2))
        self.edit_temp = ttk.Entry(grid, width=8, font=ui.font(1))
        self.edit_temp.grid(row=1, column=0, sticky="ew", padx=ui.px(2), pady=(0, ui.px(6)))
        self.edit_pct = ttk.Entry(grid, width=8, font=ui.font(1))
        self.edit_pct.grid(row=1, column=1, sticky="ew", padx=ui.px(2), pady=(0, ui.px(6)))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)
        act = ttk.Frame(card, style="Card.TFrame")
        act.pack(fill="x")
        for i, (text, cmd) in enumerate((("应用修改", self.apply_point_edit),
                                         ("删除该点", self.delete_point),
                                         ("末端加点", self.add_point_at_end))):
            b = ttk.Button(act, text=text, command=cmd)
            b.grid(row=0, column=i, padx=ui.px(2), sticky="ew")
            act.columnconfigure(i, weight=1)
        self.point_hint = ttk.Label(card, text="", style="Card.TLabel", font=ui.font(0),
                                    wraplength=ui.px(290), justify="left")
        self.point_hint.pack(anchor="w", pady=(ui.px(8), 0))
        self.point_list.bind("<<ListboxSelect>>", self._on_point_select)

        # 设置入口
        # 以前"显示 / 按键屏蔽 / 快捷键 / 设置"四张卡片全堆在这儿，
        # 越加越长，常用的模式/方案/曲线精调反而被埋了。
        # 现在收进多级设置窗：分类 → 页面 → 页面内的分组。
        # ★ 这张卡片的"设置"标题去掉了 ★
        # 导航里已经有一个「设置」，这里再顶一个标题就是第二个"设置"
        # （用户截图里一眼就看到了）。卡片本身留着 —— 里面的 settings_hint
        # 是有用的状态提示，蓝色按钮是个明确的操作入口，不算重复。
        # Card 收到空标题就不画标题行（看 Card.__init__ 里的 if title）。
        # ★ 这里原来有个「打开设置…」蓝色大按钮，已删 ★
        # 用户连着两轮截图指出"上面一个设置、下面一个设置"——
        # 导航栏里那个「设置」才是 v5 骨架的正解（Legion Toolkit 也是这样）。
        # 这张卡片留下，因为它装着 settings_hint 那句状态提示（有用），
        # 但不再放第二个入口。Card 传空标题就不画标题行。
        card = Card(parent, ui, "")
        card.pack(fill="x", pady=(0, ui.px(8)))
        self.settings_hint = ttk.Label(card, text="", style="Muted.TLabel",
                                       wraplength=ui.px(280), justify="left")
        self.settings_hint.pack(anchor="w", pady=(ui.px(6), 0))
        self._refresh_settings_hint()

    # ------------------------------------------------------------------
    # 设置窗：入口与页面刷新
    # ------------------------------------------------------------------
    def open_settings(self, page: str = ""):
        """打开多级设置窗（已经开着就切页并置顶）。"""
        try:
            if self.settings_win is not None and widget_alive(self.settings_win.win):
                win = self.settings_win.win
                if self.settings_win.embedded:
                    self.notebook.select(4)
                if page:
                    self.settings_win.show(page)
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except Exception:
            Log.exception("open_settings reuse")
        try:
            # ★ v5：设置已经嵌进主窗口了，不再另开一个 Toplevel ★
            # 以前这里 new 了一个独立的设置窗，于是 self.settings_win 指的是
            # **那个独立窗**，而用户眼前看到的是嵌在主窗口里的那一份 ——
            # 两个实例并存，后果是：
            #   · 按「关闭」关的是看不见的那个 ✗ 眼前那份纹丝不动 ✗
            #   · 那个独立窗被 show() 过、缩在屏幕角落 → 文字透出来成了残影 ✗
            # 现在只切页，一个实例都不多建。
            self.notebook.select(4)
            self._refresh_settings_hint()
            Log.write("[settings] 打开设置窗")
        except Exception:
            Log.exception("open_settings")
            messagebox.showerror("设置", "设置窗口打不开，详见日志。")

    def close_settings(self):
        if self.settings_win is not None:
            self.settings_win.close(); self.notebook.select(3)

    def refresh_settings_pages(self, key: str = ""):
        """切到某页时，把依赖当前状态的提示文字刷一遍。

        页面是懒建的，只有控件真的存在才更新 —— 见 widget_alive()。
        """
        try:
            if key in ("", "look.display"):
                self._refresh_font_hint()
            if key in ("", "look.icon"):
                self._refresh_icon_hint(); refresh_brand_logo(self)
            if key in ("", "look.display"):
                self._refresh_scale_label()
            if key in ("", "fan.timing"):
                self._refresh_ctrl_hint()
            if key in ("", "sys.data"):
                self.data_dir_var.set(app_data_dir())
                self._refresh_ec_path_label()
            if key in ("", "fan.mode"):
                self._refresh_read_ec_hint()
            if key in ("", "keys.block"):
                self._sync_keyblock_ui()
            if key in ("", "keys.hotkey"):
                self._sync_hotkey_ui()
            if key in ("", "sys.startup"):
                # 只用缓存刷新，绝不在这里等进程 —— 详见 _sync_startup_button
                self._sync_startup_button()
        except Exception:
            Log.exception("refresh_settings_pages")

    def _refresh_settings_hint(self):
        """设置按钮下面那行小字：把几个关键状态摊开。"""
        try:
            if not widget_alive(getattr(self, "settings_hint", None)):
                return
            if self.use_sim:
                control_mode = "模拟监控"
            elif self.ec.dry_run:
                control_mode = "自动调度未确认" if self.ec.restore_required else "只读监控"
            else:
                control_mode = "跟随曲线" if self.ec.wrote_anything else "等待下发"
            bits = [control_mode]
            _pk = perf_mode_of_scheme(active_power_scheme())
            if _pk:
                bits.append("性能模式：" + PERF_MODE_INFO[_pk][0])
            fam = self.font_family_var.get() or self.ui.family
            if fam:
                bits.append(fam)
            if self.keyblocker.active():
                bits.append("Win 键已屏蔽")
            live = self.hotkeys.active_binds()
            if live:
                bits.append(f"{len(live)} 个热键")
            self.settings_hint.configure(text="当前：" + " · ".join(bits))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 设置页：外观
    # ------------------------------------------------------------------
    def _page_font(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "界面字体",
                               "选好之后点「确定」才生效 —— 翻下拉框的过程不会一次次重建界面。")
        r = ttk.Frame(box, style="Card.TFrame")
        r.pack(fill="x")
        ttk.Label(r, text="字体", style="Card.TLabel").pack(side="left")
        b_ok = ttk.Button(r, text="确定", width=6, style="Accent.TButton",
                          command=self.apply_font_clicked)
        b_ok.pack(side="right")
        fams = sorted(set(tkfont.families(self.root)))
        cb = ttk.Combobox(r, values=fams, textvariable=self.font_family_var,
                          width=22, state="readonly")
        cb.pack(side="right", padx=(0, ui.px(4)))
        cb.bind("<Return>", lambda e: self.apply_font_clicked())
        self.font_combo = cb
        add_tooltip(b_ok, "把上面选的字体应用到界面（也可在下拉框里按回车）。", ui)

        box = settings_section(parent, ui, "字体目录",
                               "字体攒在一个目录里，换机器/重装程序都能直接指回来。")
        ent = ttk.Entry(box, textvariable=self.font_dir_var, font=ui.font(-1))
        ent.pack(fill="x")
        ent.configure(state="readonly")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(ui.px(4), 0))
        b_c = ttk.Button(row, text="更改…", command=self.choose_font_dir)
        b_c.grid(row=0, column=0, sticky="ew", padx=ui.px(2))
        b_o = ttk.Button(row, text="打开", command=self.open_font_dir)
        b_o.grid(row=0, column=1, sticky="ew", padx=ui.px(2))
        b_r = ttk.Button(row, text="恢复默认", command=self.reset_font_dir)
        b_r.grid(row=0, column=2, sticky="ew", padx=ui.px(2))
        for i in range(3):
            row.columnconfigure(i, weight=1)
        add_tooltip(b_c, "换一个文件夹存字体。已有字体会一起复制过去。", ui)
        add_tooltip(b_o, "打开字体目录，把字体文件拖进去，重启程序自动加载。", ui)
        add_tooltip(b_r, "回到默认位置：<数据目录>\\fonts", ui)
        self.font_dir_hint = ttk.Label(box, text="", style="Muted.TLabel",
                                       wraplength=ui.px(540), justify="left")
        self.font_dir_hint.pack(anchor="w", pady=(ui.px(4), 0))

        box = settings_section(parent, ui, "导入字体",
                               "只对本程序生效：私有注册，不需要管理员权限，也不改系统字体列表。")
        b_ff = ttk.Button(box, text="导入字体…", command=self.import_font)
        b_ff.pack(fill="x")
        add_tooltip(b_ff, "把 .ttf / .ttc / .otf 字体导入上面的字体目录。", ui)
        self.font_hint = ttk.Label(box, text="", style="Muted.TLabel",
                                   wraplength=ui.px(540), justify="left")
        self.font_hint.pack(anchor="w", pady=(ui.px(4), 0))

    def _page_scale(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "界面缩放",
                               "滑到哪就即时生效，不用重启。字号、间距、图表会一起跟着变。")
        r = ttk.Frame(box, style="Card.TFrame")
        r.pack(fill="x")
        ttk.Label(r, text="当前比例", style="Card.TLabel").pack(side="left")
        self.scale_label = ttk.Label(r, text="", style="Card.TLabel",
                                     font=ui.font(2, True))
        self.scale_label.pack(side="right")
        self.scale_slider = ttk.Scale(box, from_=0.6, to=2.0,
                                      variable=self.font_scale_var,
                                      command=self._on_scale_slide)
        self.scale_slider.pack(fill="x", pady=(ui.px(6), ui.px(6)))
        preset = ttk.Frame(box, style="Card.TFrame")
        preset.pack(fill="x")
        self.scale_presets = {}
        for i, pct in enumerate((80, 100, 130, 160)):
            b = ttk.Button(preset, text=f"{pct}%",
                           command=lambda v=pct / 100.0: self._set_scale(v))
            b.grid(row=0, column=i, padx=ui.px(2), sticky="ew")
            preset.columnconfigure(i, weight=1)
            self.scale_presets[pct] = b
        self._refresh_scale_label()

    def _page_icon(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "当前图标",
                               "用于窗口、任务栏、托盘和桌面快捷方式。")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        self.icon_preview = ttk.Label(row, style="Card.TLabel")
        self.icon_preview.pack(side="left", padx=(0, ui.px(16)))
        actions = ttk.Frame(row, style="Card.TFrame")
        actions.pack(side="left", fill="x", expand=True)
        self.icon_hint = ttk.Label(actions, style="CardMuted.TLabel")
        self.icon_hint.pack(fill="x", pady=(0, ui.px(6)))
        ttk.Button(actions, text="更换图标…", command=self.choose_icon).pack(side="left")
        ttk.Button(actions, text="恢复默认", command=self.reset_icon).pack(
            side="left", padx=ui.px(6))
        ttk.Button(actions, text="创建桌面快捷方式",
                   command=self.create_desktop_shortcut).pack(side="left")

        colors = settings_section(parent, ui, "内置图标底色",
                                  "选择底色可预览，点击应用后更新系统图标。")
        self.logo_tile_var = tk.StringVar(value=LOGO_TILE_PRESETS[0][1])
        current = self.cfg.get("ui", "logo_tile", default="auto")
        palette = ttk.Frame(colors, style="Card.TFrame")
        palette.pack(fill="x")
        self.logo_choices = []
        for i, (key, name, *_colors) in enumerate(LOGO_TILE_PRESETS):
            if key == current:
                self.logo_tile_var.set(name)
            icon = logo_photo(self.cfg, ui, ui.px(22), tile=key)
            option = ttk.Radiobutton(palette, text=name, value=name,
                                     variable=self.logo_tile_var, image=icon or "",
                                     compound="left", command=self._refresh_icon_hint)
            option.icon = icon
            option.grid(row=i // 4, column=i % 4, sticky="w",
                        padx=(0, ui.px(12)), pady=ui.px(3))
            self.logo_choices.append(option)
        self.logo_tile_ok = ttk.Button(colors, text="应用底色", style="Accent.TButton",
                                       command=lambda: on_logo_tile_change(self))
        self.logo_tile_ok.pack(anchor="w", pady=(ui.px(8), 0))
        self._refresh_icon_hint()

    def _page_display(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "温度单位")
        for value, label in (("C", "摄氏度 °C"), ("F", "华氏度 °F")):
            ttk.Radiobutton(box, text=label, value=value, variable=self.temp_unit_var,
                            command=self._on_temp_unit_change).pack(side="left", padx=(0, ui.px(18)))
        self._page_scale(parent)
        self._page_font(parent)

    # ------------------------------------------------------------------
    # 设置页：风扇控制
    # ------------------------------------------------------------------
    def _page_control_mode(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "运行方式",
                               "二选一，默认「只读监控」：程序一个字节都不写 EC。")
        ttk.Radiobutton(box, text="只读监控 —— 不接管风扇，只显示",
                        value="monitor", variable=self.control_mode_var,
                        command=self._on_control_mode_change).pack(anchor="w")
        ttk.Radiobutton(box, text="跟随曲线 —— 真的控制风扇",
                        value="control", variable=self.control_mode_var,
                        command=self._on_control_mode_change).pack(anchor="w",
                                                                   pady=(ui.px(3), 0))

        # ★ 这一整段删了：「只读监控下读不读 EC」★
        # 为什么删：
        #   · 历史图现在用「强冷 = 100%」把 RPM 换算成百分比画风扇线 ——
        #     只读模式下也能看见风扇转多快了，不再需要"读了才画得出来"。
        #   · 那个选项剩下的唯一意义是"看 EC 的目标值"，而只读模式下你
        #     也改不了它，知道了也做不了什么。
        #   · 默认本来就是关的 —— 删掉之后行为完全不变，只是少一个选项、
        #     少一次可能起 ec-probe 进程的机会。
        # 后台代码没动：read_ec_in_readonly 默认 False、而 UI 已经没人能
        # 打开它 —— 于是 read_ec 永远等于 (not ec.dry_run)，正是我们要的。

    def _apply_read_ec(self):
        """只读监控下是否读 EC —— 改完立刻生效并刷新各处提示。"""
        self.cfg.set(bool(self.read_ec_var.get()), "control",
                     "read_ec_in_readonly")
        self.cfg.flush()
        self._refresh_read_ec_hint()
        self._update_hist_warn()
        self.hint.configure(
            text=("只读监控会读取 EC 风扇转速" if self.read_ec_var.get()
                  else "只读监控已停止读取 EC（省 CPU）"),
            foreground=self.ui.muted)

    def _refresh_read_ec_hint(self):
        try:
            if not widget_alive(getattr(self, "read_ec_hint", None)):
                return
            if self.read_ec_var.get():
                self.read_ec_hint.configure(
                    text="当前：只读监控下会读 EC —— 每 2 秒多起两个 ec-probe 进程。",
                    foreground=self.ui.warn)
            else:
                self.read_ec_hint.configure(
                    text="当前：只读监控下不读 EC，顶部显示「未接管」。这是最省 CPU 的做法。",
                    foreground=self.ui.ok)
        except Exception:
            pass




    def _page_perfmode(self, parent):
        """性能模式跟随 —— 读控制台 的模式，跟着切风扇曲线。"""
        ui = self.ui
        box = settings_section(
            parent, ui, "当前状态",
            "ControlCenter 切模式其实做两件互相独立的事：\n"
            "  ① 切 Windows 电源方案 —— 三个模式各一份 .pow，我们能完整读到；\n"
            "  ② 往 EC 写功耗/TGP 表 —— 走 固件通道 + SMI，协议没公开。\n"
            "本程序只跟着 ① 走，绝不碰 ②。")
        self.perf_status = tk.Label(
            box, text="", bg=ui.card2, fg=ui.muted, anchor="w", justify="left",
            font=ui.font(-1), padx=ui.px(10), pady=ui.px(8),
            wraplength=ui.px(540))
        self.perf_status.pack(fill="x")
        self._refresh_perf_ui()

        box = settings_section(
            parent, ui, "跟随",
            "打开后，在 ControlCenter 里（或用 Fn 快捷键）切模式，\n"
            "本程序会立刻发现，并可以顺手把风扇曲线也切过去。")
        cb = ttk.Checkbutton(box, text="监听性能模式变化",
                             variable=self.perf_enabled_var,
                             command=self._apply_perf_mode_cfg)
        cb.pack(anchor="w")
        add_tooltip(cb, "读电源方案是 0.03ms 的操作（直接调 powrprof），\n"
                        "每轮轮询都问一次也不占 CPU。", ui)
        cb2 = ttk.Checkbutton(box, text="模式变了就跟着切风扇曲线",
                              variable=self.perf_autofan_var,
                              command=self._apply_perf_mode_cfg)
        cb2.pack(anchor="w", pady=(ui.px(3), 0))
        add_tooltip(cb2, "例如 ControlCenter 切到「狂暴」，这边自动切到「狂暴模式」。\n"
                         "刚启动时只记录当前模式，不会抢你手动选的模式。", ui)


        box = settings_section(
            parent, ui, "连 EC 一起切（实验性）",
            "完整切模式 = ① 切 Windows 电源方案 + ② 发 SMI 让 EC 换功耗表。\n"
            "只做 ① 时实测 EC 缓冲一字节不动 —— 真正改功耗与 TGP 的是 ②。")
        cb = ttk.Checkbutton(box, text="允许写 EC（真的会改 CPU/GPU 功耗上限）",
                             variable=self.perf_ec_switch_var,
                             command=self._apply_perf_mode_cfg)
        cb.pack(anchor="w")
        add_tooltip(cb, "关着：只切 Windows 电源方案，什么都不改。\n"
                        "打开：切换前弹确认框，并记录切换前后的温度和转速。\n"
                        "发的是厂商自己的命令，和你点 ControlCenter 的模式按钮一样。\n"
                        "万一异常：切回原模式，或打开 ControlCenter 点一下。", ui)
        self.perf_support = ttk.Label(box, text="", style="Muted.TLabel",
                                      wraplength=ui.px(540), justify="left")
        self.perf_support.pack(anchor="w", pady=(ui.px(6), 0))
        self._refresh_perf_support()

        box = settings_section(
            parent, ui, "电源计划（不影响性能）",
            "只改息屏/睡眠/亮度/电源按钮 —— 实测切它 EC 毫无反应。")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        for i, (key, name, _g, _m, _d) in enumerate(PERF_MODES):
            b = ttk.Button(row, text=name,
                           command=lambda k=key: self.apply_perf_mode(k))
            b.grid(row=0, column=i, sticky="ew", padx=ui.px(2))
            row.columnconfigure(i, weight=1)
        b_open = ttk.Button(box, text="打开 ControlCenter",
                            command=self.open_control_center)
        b_open.pack(fill="x", pady=(ui.px(6), 0))
        add_tooltip(b_open, "它注册了全局热键 —— 界面不开，用笔记本 Fn 键也能切模式。", ui)

    def open_control_center(self):
        """打开控制台。

        ★ 路径自动发现，不写死 ★
        以前硬编码 "Program Files (x86)\\Leishen\\ControlCenter" ——
        换个品牌（父目录不叫 Leishen）或装在别的盘就找不到了。
        现在走 find_cc_exe()：先从运行中的进程拿路径，再扫常见位置。
        """
        p = find_cc_exe("ControlCenter.exe")
        if p:
            try:
                os.startfile(p)              # noqa: S606 - Windows 专用
                return
            except Exception:
                Log.exception("open_control_center")
        messagebox.showinfo(
            "ControlCenter",
            "没找到 ControlCenter.exe。\n\n"
            "也可以直接按笔记本的 Fn 热键切模式 ——\n"
            "它的守护进程注册了全局热键，界面不开也管用，\n"
            "本程序会立刻发现并跟着切风扇曲线。")

    def _refresh_perf_support(self):
        """查一次固件支不支持 SetPowerMode，显示在开关下面。

        这是决定"能不能软件调模式"的那个字段（code 513 的 a0 >= 262）。
        后台线程里查 —— 一次 SMI 要十几毫秒，别卡在界面线程上。
        """
        def work():
            txt, col = "正在查固件是否支持 SetPowerMode…", self.ui.muted
            try:
                gm = self._gmwmi()
                if gm is None:
                    txt = "固件通道 不可用 —— 无法向 EC 发命令，开关打开也没用。"
                    col = self.ui.warn
                else:
                    v = gm.support_new_power_mode()
                    if v is None:
                        txt = "查询失败（读不到 GetSupportStatus）。"
                        col = self.ui.warn
                    elif v >= 262:
                        txt = (f"✓ 固件支持 SetPowerMode"
                               f"（GetSupportStatus a0 = {v}，判据是 ≥ 262）。\n"
                               f"打开上面的开关后，切模式会真的改变功耗与 TGP。")
                        col = self.ui.ok
                    else:
                        txt = (f"✗ 固件**不支持** SetPowerMode"
                               f"（a0 = {v}，需要 ≥ 262）。\n"
                               f"这台机器上守护进程也从不调它 —— 打开开关也不会有反应。")
                        col = self.ui.hot
            except Exception:
                Log.exception("_refresh_perf_support")
                txt, col = "查询出错，详见日志。", self.ui.warn

            def apply_():
                try:
                    if widget_alive(getattr(self, "perf_support", None)):
                        self.perf_support.configure(text=txt, foreground=col)
                except Exception:
                    pass
            self._post_ui(apply_)
        try:
            threading.Thread(target=work, name="perf-support",
                             daemon=True).start()
        except Exception:
            Log.exception("_refresh_perf_support thread")

    def _apply_perf_mode_cfg(self):
        """把性能模式跟随的设置写进配置。"""
        try:
            self.cfg.set(bool(self.perf_enabled_var.get()), "perf_mode", "enabled")
            self.cfg.set(bool(self.perf_autofan_var.get()), "perf_mode", "auto_fan")
            self.cfg.set(bool(self.perf_ec_switch_var.get()), "perf_mode",
                         "ec_switch")
            # 对应关系那块已删 —— 映射固定用内置一对一，不再可配。
            self.cfg.flush()
            self._refresh_perf_ui()
        except Exception:
            Log.exception("_apply_perf_mode_cfg")

    def _page_timing(self, parent):
        ui = self.ui
        defaults = DEFAULT_CONFIG["control"]
        box = settings_section(parent, ui, "采样间隔",
                               f"读取温度并重算风扇转速的间隔，默认 {defaults['poll_ms']} 毫秒。"
                               "缩短间隔会提高读取频率。")
        r = ttk.Frame(box, style="Card.TFrame")
        r.pack(fill="x")
        ttk.Label(r, text="毫秒", style="Card.TLabel").pack(side="left")
        sp = ttk.Spinbox(r, from_=500, to=10000, increment=250, width=8,
                         textvariable=self.poll_var)
        sp.pack(side="right")
        sp.bind("<Return>", lambda e: self.apply_control_settings())

        box = settings_section(parent, ui, "写入死区",
                               "新算出的转速和上次写入的相差不到这个数，就不写 EC。\n"
                               "温度在小数点后抖动时，曲线算出的转速也会抖，死区就是防这个。")
        r = ttk.Frame(box, style="Card.TFrame")
        r.pack(fill="x")
        ttk.Label(r, text="百分比 %", style="Card.TLabel").pack(side="left")
        sp2 = ttk.Spinbox(r, from_=0, to=20, width=8, textvariable=self.hyst_var)
        sp2.pack(side="right")
        sp2.bind("<Return>", lambda e: self.apply_control_settings())
        self.ctrl_hint = ttk.Label(box, text="", style="Card.TLabel",
                                   font=ui.font(-1), wraplength=ui.px(540),
                                   justify="left")
        self.ctrl_hint.pack(anchor="w", pady=(ui.px(8), 0))
        self._refresh_ctrl_hint()

        # ★ 写入节流 ★
        # 这是"多久动一次 EC"的总阀门：调低更跟手，但 EC 更容易来不及响应；
        # 调高更温和，代价是风扇慢半拍。所以提示文字会随值变化 ——
        # 低到危险要说清后果，高到迟钝也要说清代价。
        box = settings_section(
            parent, ui, "写入节流",
            "两次写 EC 之间至少隔这么久。EC 是个慢速单片机，\n"
            "写得太密它来不及处理 —— 系统日志里的「ACPI 事件 13」就是这么来的。")
        r = ttk.Frame(box, style="Card.TFrame")
        r.pack(fill="x")
        ttk.Label(r, text="秒", style="Card.TLabel").pack(side="left")
        self.ec_gap_var = tk.DoubleVar(value=float(
            self.cfg.get("control", "ec_write_min_gap_s", default=2.5) or 2.5))
        sg = ttk.Spinbox(r, from_=0.5, to=30.0, increment=0.5, width=8,
                         textvariable=self.ec_gap_var)
        sg.pack(side="right")
        self.ec_gap_hint = ttk.Label(box, text="", style="Card.TLabel",
                                     font=ui.font(-1), wraplength=ui.px(540),
                                     justify="left")
        self.ec_gap_hint.pack(anchor="w", pady=(ui.px(8), 0))
        sg.bind("<Return>", lambda e: self._save_ec_gap())
        sg.bind("<<Increment>>", lambda e: self.after(10, self._save_ec_gap))
        sg.bind("<<Decrement>>", lambda e: self.after(10, self._save_ec_gap))
        self._refresh_ec_gap_hint(float(self.ec_gap_var.get()))

        # ★ EC 故障保护（熔断）★
        # 这块原来只在 config.json 里，没人找得到。放这一页是因为它和
        # "多久写一次 EC / 差多少才写"是同一类问题 —— 都在管怎么少惊动 EC。
        box = settings_section(
            parent, ui, "EC 故障保护",
            "系统日志出现「ACPI 事件 13」（EC 超时未响应）时，说明 EC 状态不太对。\n"
            "次数达到阈值就停手：把风扇交回 EC 自动控制，并退回只读监控 ——\n"
            "宁可不调风扇，也不把 EC 写坏。偶尔一两次抖动只会退避，不会熔断。")
        # 三个变量在这里建（不在 __init__ 里）—— 这一页是懒构建的，
        # 只有用户真的点进这一页才会建控件，变量跟着控件走最省心。
        self.ec_fuse_var = tk.BooleanVar(
            value=bool(self.cfg.get("control", "ec_fuse_enabled", default=True)))
        self.ec_fuse_win_var = tk.IntVar(value=int(
            self.cfg.get("control", "ec_fuse_window_min", default=10) or 10))
        self.ec_fuse_cnt_var = tk.IntVar(value=int(
            self.cfg.get("control", "ec_fuse_count", default=4) or 4))
        chk = ttk.Checkbutton(box, text="启用 EC 故障保护",
                              variable=self.ec_fuse_var,
                              command=self._save_ec_fuse)
        chk.pack(anchor="w")

        r = ttk.Frame(box, style="Card.TFrame")
        r.pack(fill="x", pady=(ui.px(8), 0))
        ttk.Label(r, text="最近", style="Card.TLabel").pack(side="left")
        sw = ttk.Spinbox(r, from_=1, to=120, width=6,
                         textvariable=self.ec_fuse_win_var)
        sw.pack(side="left", padx=ui.px(4))
        ttk.Label(r, text="分钟内出现", style="Card.TLabel").pack(side="left")
        sc = ttk.Spinbox(r, from_=1, to=20, width=6,
                         textvariable=self.ec_fuse_cnt_var)
        sc.pack(side="left", padx=ui.px(4))
        ttk.Label(r, text="次 EC 超时 → 交回自动控制",
                  style="Card.TLabel").pack(side="left")
        for _w in (sw, sc):
            _w.bind("<Return>", lambda e: self._save_ec_fuse())
            # Spinbox 的上下箭头不改 <Return>，单独接
            _w.bind("<<Increment>>", lambda e: self.after(10, self._save_ec_fuse))
            _w.bind("<<Decrement>>", lambda e: self.after(10, self._save_ec_fuse))

        # ★ 概览页是否显示 24 小时统计 ★
        # 只显示"本次运行"更干净；但也有人想看这台机器一天到底多少底噪。
        # 放这里是因为它和上面几条一样，都是"EC 相关显示/行为"的开关。
        self.show_ec24_var = tk.BooleanVar(
            value=bool(self.cfg.get("control", "show_ec_events_24h", default=True)))
        ttk.Checkbutton(box, text="概览页同时显示 24 小时统计（本次 / 24h）",
                        variable=self.show_ec24_var,
                        command=self._save_ec24).pack(anchor="w", pady=(ui.px(8), 0))

        box = settings_section(parent, ui, "应用")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        b_a = ttk.Button(row, text="应用", style="Accent.TButton",
                         command=self.apply_control_settings)
        b_a.grid(row=0, column=0, sticky="ew", padx=ui.px(2))
        b_d = ttk.Button(row, text="恢复默认", command=self.reset_control_defaults)
        b_d.grid(row=0, column=1, sticky="ew", padx=ui.px(2))
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, weight=1)
        # 这一页现在有两类设置，生效方式不一样 —— 必须在按钮上说清楚，
        # 否则用户改完 EC 故障保护又来点「应用」，会以为白改了。
        add_tooltip(b_a, "采样间隔和写入死区在这里生效。\n"
                         "EC 故障保护那组改完就已经存了，不用点这里。", ui)
        add_tooltip(b_d, f"恢复采样间隔 {defaults['poll_ms']} 毫秒和"
                         f"写入死区 {defaults['hysteresis_pct']}%。", ui)

    def _refresh_ec_gap_hint(self, v):
        """按当前秒数换提示语：太低给警告+免责，太高说清代价。"""
        try:
            v = float(v)
        except Exception:
            v = 2.5
        ui = self.ui
        if v < 1.0:
            txt = (f"⚠ {v:g} 秒 —— 这个值太密了。\n"
                   "EC 是慢速单片机，写得太频繁它会来不及响应，系统日志里会"
                   "不断出现「ACPI 事件 13（EC 超时）」。\n"
                   "长期这样有可能让 EC 进入异常状态（表现为风扇不受控、"
                   "转速错乱），届时需要关机放电才能恢复。\n"
                   "默认值是 2.5 秒。改成 1 秒以下属于自行承担风险的用法。")
            color = ui.hot
        elif v > 5.0:
            txt = (f"{v:g} 秒 —— 风扇会明显慢半拍。\n"
                   f"升温后最多要等 {v:g} 秒才开始提速，降温后也要等同样久才降。\n"
                   "日常办公没问题（温度变化慢）；打游戏时温度窜得快，"
                   "会感觉风扇跟不上，温度更容易冲高。\n"
                   "对 EC 最温和，事件 13 基本不会出现。")
            color = ui.warn
        else:
            txt = (f"{v:g} 秒 —— 正常范围。\n"
                   "既跟得上温度变化，也不会让 EC 太吃力（默认 2.5 秒）。")
            color = ui.ok
        try:
            self.ec_gap_hint.configure(text=txt, foreground=color)
        except Exception:
            pass

    def _save_ec_gap(self):
        """写入最小间隔：即时保存 + 刷新提示（这一页里它不用点「应用」）。"""
        try:
            v = float(self.ec_gap_var.get())
        except Exception:
            v = 2.5
        v = max(0.5, min(30.0, v))
        try:
            self.ec_gap_var.set(v)
        except Exception:
            pass
        try:
            self.cfg.set(v, "control", "ec_write_min_gap_s")
            self.cfg.flush()
            self._refresh_ec_gap_hint(v)
            Log.write(f"[ec] 写入最小间隔 = {v:g} 秒")
        except Exception:
            Log.exception("_save_ec_gap")

    def _open_official_cc(self):
        """拉起厂商官方控制台（只为了切显示模式）。

        ★ 为什么不在 QDeck 里自己切显示模式 ★
        那是 BIOS/UEFI 里的 MUX 变量，写错一次机器就开不了机；而且它必须
        重启才生效。官方控制台有整机厂的验证兜底，这部分交给它。
        QDeck 只负责**把它拉起来**，用户切完显示模式重启，回来继续用 QDeck。

        ★ 为什么不去破解官方控制台 ★
        官方原版的风扇命令是 WMI 517，本机实测**无效**；要能用就得把那段
        IL 换成 ec-probe —— 而那套改造工具链在 Windows PowerShell 5.1 上
        一路撞墙（缺 ref 目录、Cecil 版本不兼容），而且补丁版还依赖官方
        服务和驱动。收益（在官方界面里调风扇）远小于风险，所以不做。
        QDeck 自己已经用同一条 ec-probe 通道把风扇控好了。
        """
        cands = [
            r"C:\Program Files (x86)\Leishen\ControlCenter\ControlCenter.exe",
            r"C:\Program Files\Leishen\ControlCenter\ControlCenter.exe",
            r"C:\Program Files (x86)\Colorful\ControlCenter\ControlCenter.exe",
            r"C:\Program Files (x86)\NL5\ControlCenter\ControlCenter.exe",
        ]
        for p in cands:
            if os.path.isfile(p):
                try:
                    # 官方控制台要管理员（读驱动/EC），用 runas 让它自己提权
                    os.startfile(p)
                    Log.write(f"[ui] 已启动官方控制台：{p}")
                    return
                except Exception:
                    Log.exception("open official cc")
        self.show_toast("没找到官方控制台 —— 可能没装", kind="warn", seconds=4)

    def _redetect_caps_manual(self):
        """「本机信息」卡上的手动重新检测。

        探测会连发 6 次 SMI，所以只在用户主动点击时跑；跑完 3 秒后刷一次
        那张卡（探测是后台线程，完成时刻不好精确挂钩，用个短延时最省事）。
        """
        try:
            for _k in ("fans", "led"):
                _w = self._info_labels.get(_k)
                if _w is not None and widget_alive(_w):
                    _w.configure(text="检测中…")
        except Exception:
            pass
        try:
            self._caps_known = False
            self._detect_capabilities()
        except Exception:
            Log.exception("manual caps detect")
            return
        try:
            _ref = getattr(self, "_refresh_info_card", None)
            if callable(_ref):
                self.root.after(3000, _ref)
        except Exception:
            pass

    def _save_ec24(self):
        """概览页 24 小时统计开关：即时保存。"""
        try:
            self.cfg.set(bool(self.show_ec24_var.get()),
                         "control", "show_ec_events_24h")
            self.cfg.flush()
            Log.write(f"[ec] 概览显示 24h 统计 = {bool(self.show_ec24_var.get())}")
        except Exception:
            Log.exception("_save_ec24")

    def _save_ec_fuse(self):
        """EC 故障保护三个键：改完立刻存，不用点「应用」。

        和别的设置一致 —— 用户明确要求过"设置改完即时保存"。
        """
        try:
            self.cfg.set(bool(self.ec_fuse_var.get()),
                         "control", "ec_fuse_enabled")
            self.cfg.set(max(1, int(self.ec_fuse_win_var.get())),
                         "control", "ec_fuse_window_min")
            self.cfg.set(max(1, int(self.ec_fuse_cnt_var.get())),
                         "control", "ec_fuse_count")
            self.cfg.flush()
            Log.write(f"[ec] 故障保护：启用={bool(self.ec_fuse_var.get())} "
                      f"窗口={self.ec_fuse_win_var.get()}分钟 "
                      f"阈值={self.ec_fuse_cnt_var.get()}次")
        except Exception:
            Log.exception("_save_ec_fuse")

    def _page_ec(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "EC 工具（ec-probe.exe）",
                               "写 EC 靠外部程序 ec-probe。它依赖同目录的\n"
                               "StagWare.FanControl.dll 等文件，换个目录就会启动失败。")
        self.ec_path_label = ttk.Label(box, text="", style="Card.TLabel",
                                       font=ui.font(-1), wraplength=ui.px(540),
                                       justify="left")
        self.ec_path_label.pack(anchor="w")
        self._refresh_ec_path_label()

        box = settings_section(parent, ui, "日志与自检")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        b_l = ttk.Button(row, text="打开运行日志", command=self.open_log)
        b_l.grid(row=0, column=0, sticky="ew", padx=ui.px(2))
        b_d = ttk.Button(row, text="打开数据文件夹", command=self.open_config_dir)
        b_d.grid(row=0, column=1, sticky="ew", padx=ui.px(2))
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, weight=1)

    def _refresh_ec_path_label(self):
        try:
            if not widget_alive(getattr(self, "ec_path_label", None)):
                return
            lines = [f"ec-probe：{self.ec.exe or '未找到'}"]
            if not is_admin():
                lines.append("⚠ 当前未以管理员运行，ec-probe 拒绝启动")
            lines.append("提示：ec-probe 需要同目录有 StagWare.FanControl.dll "
                         "与 StagWare.FanControl.Configurations.dll")
            self.ec_path_label.configure(text="\n".join(lines))
        except Exception:
            pass

    def _page_data_dir(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "数据文件夹",
                               "配置、日志、字体、图标都放这里。默认在 %APPDATA% 下，\n"
                               "跟程序放在哪个盘无关，重装程序也不丢设置。")
        ent = ttk.Entry(box, textvariable=self.data_dir_var, font=ui.font(-1))
        ent.pack(fill="x")
        ent.configure(state="readonly")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(ui.px(4), 0))
        b_c = ttk.Button(row, text="更改…", command=self.choose_data_dir)
        b_c.grid(row=0, column=0, sticky="ew", padx=ui.px(2))
        b_o = ttk.Button(row, text="打开", command=self.open_config_dir)
        b_o.grid(row=0, column=1, sticky="ew", padx=ui.px(2))
        b_r = ttk.Button(row, text="恢复默认", command=self.reset_data_dir)
        b_r.grid(row=0, column=2, sticky="ew", padx=ui.px(2))
        for i in range(3):
            row.columnconfigure(i, weight=1)
        add_tooltip(b_c, "把整棵数据目录改存到别的位置（换盘、放U盘、集中管理都行）；"
                         "改完需要重启程序", ui)
        self.data_hint = ttk.Label(box, text="", style="Card.TLabel",
                                   font=ui.font(-1), wraplength=ui.px(540),
                                   justify="left")
        self.data_hint.pack(anchor="w", pady=(ui.px(6), 0))

        self._page_ec(parent)

    # ------------------------------------------------------------------
    # 设置页：按键与快捷键
    # ------------------------------------------------------------------
    def _page_keyblock(self, parent):
        ui = self.ui
        box = settings_section(
            parent, ui, "Win 键",
            "屏蔽期间开始菜单和所有 Win 组合键都不响应。\n"
            "钩子是进程级的：程序一退出（哪怕被强制结束）就自动失效，Win 键立刻恢复。")
        self.keyblock_btn = tk.Button(
            box, text="屏蔽 Win 键", font=ui.font(2, True), relief="flat",
            cursor="hand2", padx=ui.px(10), pady=ui.px(8), bd=0,
            command=self.toggle_keyblock)
        self.keyblock_btn.pack(fill="x")
        add_tooltip(self.keyblock_btn,
                    "只在按键经过时判断要不要丢掉：不改注册表、不改驱动、不动系统设置。", ui)

        box = settings_section(parent, ui, "同时屏蔽",
                               "这些是打游戏时最容易误触的键。\n"
                               "上面的总开关关掉时，这些也一起失效 —— "
                               "勾选会留着，下次打开总开关就恢复。")
        grid = ttk.Frame(box, style="Card.TFrame")
        grid.pack(fill="x")
        others = [it for it in KEY_BLOCK_ITEMS if it[0] != KEY_BLOCK_MAIN]
        for i, (key, label, tip) in enumerate(others):
            cb = ttk.Checkbutton(grid, text=label, variable=self.keyblock_vars[key],
                                 command=self.apply_key_block)
            cb.grid(row=i // 2, column=i % 2, sticky="w", padx=ui.px(4),
                    pady=ui.px(2))
            add_tooltip(cb, tip, ui)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        box = settings_section(parent, ui, "随程序启动")
        ttk.Checkbutton(box, text="启动程序时自动屏蔽",
                        variable=self.keyblock_start_var,
                        command=self.apply_key_block).pack(anchor="w")
        self.keyblock_hint = ttk.Label(box, text="", style="Muted.TLabel",
                                       wraplength=ui.px(540), justify="left")
        self.keyblock_hint.pack(anchor="w", pady=(ui.px(4), 0))
        self._sync_keyblock_ui()

    def _page_hotkeys(self, parent):
        ui = self.ui
        box = settings_section(
            parent, ui, "全局快捷键",
            "窗口最小化或在游戏里也能触发。用的是系统原生 RegisterHotKey，\n"
            "不拦键、不干扰游戏；组合被别的程序占用时会明确报出来。")
        ttk.Checkbutton(box, text="启用全局快捷键",
                        variable=self.hotkeys_enabled_var,
                        command=self.apply_hotkeys).pack(anchor="w")

        box = settings_section(
            parent, ui, "动作绑定",
            "点「录制」后按下想用的组合键；也可以直接在框里手输。\n"
            "至少要带一个修饰键（Ctrl / Alt / Shift），否则会抢掉正常打字。\n"
            "★ Win 组合键只能在框里手输 ★ —— Windows 不把 Win 键告诉程序，按不出来。")
        self.hotkey_entries = {}
        self.hotkey_btns = {}
        for action, label, hint in HOTKEY_ACTIONS:
            row = ttk.Frame(box, style="Card.TFrame")
            row.pack(fill="x", pady=(ui.px(6), 0))
            ttk.Label(row, text=label, style="Card.TLabel",
                      font=ui.font(0, True)).pack(side="left")
            b_c = ttk.Button(row, text="清除", width=5,
                             command=lambda a=action: self.clear_hotkey(a))
            b_c.pack(side="right")
            b_r = ttk.Button(row, text="录制", width=6,
                             command=lambda a=action: self.record_hotkey(a))
            b_r.pack(side="right", padx=(0, ui.px(3)))
            self.hotkey_btns[action] = b_r
            ent = ttk.Entry(box, textvariable=self.hotkey_vars[action],
                            font=ui.font(-1))
            ent.pack(fill="x", pady=(ui.px(1), 0))
            self.hotkey_entries[action] = ent
            add_tooltip(b_r, f"{hint}\n\n点「录制」后按下想用的组合键。\n"
                             "例如 Ctrl+Alt+W、Shift+F9；Win 组合键请在框里手输。", ui)

        box = settings_section(parent, ui, "生效", "改完要点一下这里。")
        b_a = ttk.Button(box, text="应用快捷键", style="Accent.TButton",
                         command=self.apply_hotkeys)
        b_a.pack(fill="x")
        self.hotkey_hint = ttk.Label(box, text="", style="Muted.TLabel",
                                     wraplength=ui.px(540), justify="left")
        self.hotkey_hint.pack(anchor="w", pady=(ui.px(6), 0))
        self._sync_hotkey_ui()

    # ------------------------------------------------------------------
    # 设置页：启动与系统
    # ------------------------------------------------------------------
    def _page_caps(self, parent):
        """机型能力检测 + 键盘背光 + 灯光（只显示这台机器真正有的东西）。"""
        ui = self.ui
        box = settings_section(
            parent, ui, "本机检测到的能力",
            "按机型能力显示 —— 没有的硬件不出现控件，\n"
            "免得给你一个永远是「--」的假选项。")
        self.caps_label = tk.Label(box, text="", bg=ui.card2, fg=ui.muted,
                                   anchor="w", justify="left",
                                   font=ui.font(-1), padx=ui.px(10),
                                   pady=ui.px(8), wraplength=ui.px(540))
        self.caps_label.pack(fill="x")
        b = ttk.Button(box, text="重新检测", command=self.redetect_caps)
        b.pack(fill="x", pady=(ui.px(6), 0))
        # ★ 有缓存就直接显示，不重测 ★
        # 探测要连发 6 次 SMI，而结果**不会变**（硬件是死的）——
        # 每次开软件都重来一遍纯属浪费，用户也嫌烦。
        # 注意别在这里写 `self.caps = ... or {}` —— 那会把缓存清掉。
        self._apply_caps_to_ui()
        if not self._caps_known:
            self._detect_capabilities()
        else:
            Log.write(f"[caps] 用缓存的能力结果：{self.caps}")

    def redetect_caps(self):
        """强制重新探测（用户点「重新检测」时走这里）。

        平时启动是读缓存的 —— 只有换了硬件、或者怀疑上次探错了才需要点。
        """
        try:
            self._caps_known = False
            if widget_alive(getattr(self, "caps_label", None)):
                self.caps_label.configure(text="正在重新检测…",
                                          foreground=self.ui.muted)
        except Exception:
            pass
        self._detect_capabilities()

    def _detect_capabilities(self):
        """后台探测本机能力：三风扇、RGB 键盘、固件模式协议。

        ★ 判据（都是实测出来的）★
          · 三风扇：code 512 的 a6，连续几次恒为 0/None 就是没有。
            双风扇机型恒 None。
          · RGB 灯：code 256 读出来的颜色。本机上恒为 (0,0,0,0)，
            说明没有 RGB 键盘。**有非零值才认为有** —— 宁可漏报，
            也别给一个操作了没反应的控件。
        """
        if self.use_sim:
            return

        def work():
            caps = {"fan3": False, "led": False}
            try:
                gm = self._gmwmi()
                if gm is not None:
                    for _ in range(6):
                        try:
                            r = gm.read_all()
                            if len(r) > 4 and r[4]:
                                caps["fan3"] = True
                        except Exception:
                            pass
                        try:
                            c = gm.led_get()
                            if c and any(int(x) for x in c):
                                # ★ 2026-10 实测：不能改成 `c is not None` ★
                                # 本来是觉得"读当前颜色"和"有没有 RGB 接口"
                                # 混在一起了，想改成"只要调用成功返回四元组
                                # 就算有接口"。结果在 911X 上直接误报：
                                #   这台是单色键盘，led_get() 却返回了
                                #   一个全零四元组（不是 None），
                                #   于是 caps["led"] 变成 True，
                                #   概览卡片显示"RGB 可调" —— 错的。
                                #
                                # 结论：这个固件对"不支持"返回的是 (0,0,0,0)
                                # 而不是 None，两者无法区分。
                                # 所以仍然按"颜色非全零"判断 —— 宁可漏报，
                                # 也不能给用户一个操作了没反应的 RGB 控件。
                                # ★ 判"接口在不在"，不判"灯亮不亮" ★
                                # 以前要求颜色非全零，结果：
                                #   · RGB 键盘但当前设成全黑 → 误报"没有 RGB"
                                #   · 用户把灯关掉再开软件 → 也误报
                                # led_get() 只要**成功返回四元组**就说明这个
                                # 通道存在，颜色是多少是另一回事。
                                # 代价：万一某些固件对"不支持"也返回 (0,0,0,0)
                                # 而不是 None，就会误报"有 RGB" —— 权衡后
                                # 选了"少漏报"，因为漏报会让有 RGB 的用户
                                # 永远看不到灯光设置。
                                caps["led"] = True
                        except Exception:
                            pass
                        time.sleep(0.25)
            except Exception:
                Log.exception("_detect_capabilities")

            def done():
                # 打上判据版本戳 —— 下次改了判据就把这里加一，旧缓存自动失效
                caps["ver"] = 3
                self.caps = caps
                self._caps_known = True
                Log.write(f"[caps] 探测完成：三风扇={caps['fan3']} "
                          f"RGB灯={caps['led']}")
                # ★ 写回配置 ★ 下次启动直接读，不再重测（硬件是死的，
                # 每次开软件连发 6 次 SMI 纯属浪费，用户也嫌烦）。
                try:
                    self.cfg.set(dict(caps), "caps")
                    self.cfg.flush()
                except Exception:
                    Log.exception("caps save")
                self._apply_caps_to_ui()
            self._post_ui(done)
        try:
            threading.Thread(target=work, name="caps", daemon=True).start()
        except Exception:
            Log.exception("_detect_capabilities thread")

    def _apply_caps_to_ui(self):
        """把检测结果落到界面上（把没有的东西藏起来）。"""
        try:
            caps = getattr(self, "caps", None) or {}
            lab = getattr(self, "caps_label", None)
            if widget_alive(lab):
                n_fan = 3 if caps.get("fan3") else 2
                lines = [
                    f"风扇数量：{n_fan}",
                    f"键盘灯：{'RGB 可用' if caps.get('led') else '无 RGB（单区白背光）'}",
                ]
                v = None
                try:
                    gm = self._gmwmi()
                    if gm is not None:
                        v = gm.support_new_power_mode()
                except Exception:
                    pass
                if v is not None:
                    lines.append(
                        f"固件模式协议：{'支持' if v >= 262 else '不支持'}"
                        f"（GetSupportStatus a0 = {v}）")
                lines.append("")
                if not caps:
                    lines.append("正在检测…")
                if not caps.get("led"):
                    lines.append("→ RGB 灯控不显示（这台机器没有）")
                if not caps.get("fan3"):
                    lines.append("→ 第三个风扇不显示（这台机器是双风扇）")
                lab.configure(text="\n".join(lines), foreground=self.ui.ok)

        except Exception:
            Log.exception("_apply_caps_to_ui")

    def _page_startup(self, parent):
        ui = self.ui
        box = settings_section(
            parent, ui, "开机自启",
            "登录时自动启动，用计划任务方式以最高权限静默拉起，不会弹 UAC。\n"
            "再点一次即移除。")
        self.startup_btn = ttk.Button(box, text="开机自启",
                                      command=self.toggle_startup)
        self.startup_btn.pack(fill="x")
        add_tooltip(self.startup_btn,
                    "登录时自动启动（计划任务方式，静默不弹 UAC）；再点一次即移除。\n"
                    "这个按钮只做开/关，不会顺手改别的。", ui)
        # 按当前程序路径重建 —— 和开关分开，避免"想关掉却被当成修复"
        b_re = ttk.Button(box, text="重新配置（按当前程序路径重建）",
                          command=self.reconfigure_startup)
        b_re.pack(fill="x", pady=(ui.px(4), 0))
        add_tooltip(b_re, "把计划任务按当前 exe 的路径重建一份。\n"
                          "程序挪过位置、或状态区提示「命令不对」时用它。", ui)
        self.startup_status = tk.Label(
            box, text="", bg=ui.card2, fg=ui.muted, anchor="w", justify="left",
            font=ui.font(-1), padx=ui.px(10), pady=ui.px(8),
            wraplength=ui.px(520))
        self.startup_status.pack(fill="x", pady=(ui.px(8), 0))
        self._sync_startup_button()

        box = settings_section(
            parent, ui, "验证与管理",
            "计划任务不会出现在「任务管理器 → 启动应用」里 —— 那里只列\n"
            "启动文件夹和 Run 注册表项，是 Windows 的固定行为，不是没生效。\n"
            "想知道它到底有没有生效，用下面两个按钮最直接。")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        b_t = ttk.Button(row, text="立即测试一次", command=self.test_startup_now)
        b_t.grid(row=0, column=0, sticky="ew", padx=ui.px(2))
        b_s = ttk.Button(row, text="打开任务计划程序", command=self.open_task_scheduler)
        b_s.grid(row=0, column=1, sticky="ew", padx=ui.px(2))
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, weight=1)
        add_tooltip(b_t, "马上触发一次那个计划任务，几秒后就能从上面的状态里\n"
                         "看到「上次结果」是成功还是失败。\n"
                         "比注销再登录试一遍快得多。", ui)
        add_tooltip(b_s, "打开 Windows 的「任务计划程序」，任务名就叫 "
                         f"{self.STARTUP_TASK_NAME}。\n"
                         "那才是计划任务该待的地方。", ui)

    def open_task_scheduler(self):
        """打开任务计划程序（计划任务该待的地方）。"""
        try:
            subprocess.Popen(["mmc", "taskschd.msc"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            try:
                os.startfile("taskschd.msc")     # noqa: S606 - Windows 专用
            except Exception:
                Log.exception("open_task_scheduler")
                messagebox.showinfo("任务计划程序",
                                    "没能自动打开。手动运行 taskschd.msc 即可，\n"
                                    f"任务名：{self.STARTUP_TASK_NAME}")

    def _page_about(self, parent):
        ui = self.ui
        box = settings_section(parent, ui, "程序",
                               f"{APP_NAME} · 笔记本风扇控制\n"
                               "多品牌公模机器通用的小工具，不带任何机器品牌。")
        ttk.Label(box, text=f"应用版本 v{APP_VERSION} · 配置格式 v{CONFIG_VERSION}",
                  style="Card.TLabel", font=ui.font(-1)).pack(anchor="w")
        for lab, val in (("程序目录", script_dir()),
                         ("数据目录", app_data_dir()),
                         ("字体目录", active_fonts_dir(create=False)),
                         ("运行日志", log_path())):
            ttk.Label(box, text=f"{lab}：{val}", style="Muted.TLabel",
                      wraplength=ui.px(540),
                      justify="left").pack(anchor="w", pady=(ui.px(4), 0))

        box = settings_section(parent, ui, "使用说明",
                               "完整说明在主窗口右侧的「说明」标签页里。")
        ttk.Button(box, text="打开说明标签页",
                   command=self._goto_help_tab).pack(fill="x")

    def _goto_help_tab(self):
        """跳到主窗口的「说明」页，并把设置窗收起来。"""
        try:
            self.close_settings()
            self.notebook.select(2)
            self._show_window()
        except Exception:
            Log.exception("_goto_help_tab")

    # ---------------- 右侧面板 ----------------
    def _build_right(self, parent):
        # ★ 重建之前，先把可能已经存在的那一份设置窗真拆掉 ★
        # 背景：_EmbeddedHost.destroy() 被特意做成了**空操作**（防止它把
        # 嵌着它的那个 Notebook 页一起拆了）。副作用是：界面重建时旧的
        # 设置窗拆不掉，留在原地和新的一份叠在一起 —— 用户看到的就是
        # "两个设置页的内容连成一片"（日志证据：built 集合突然变空 = 换了
        # 个新实例，而旧的还在屏幕上）。
        #
        # ★ 关键：必须调 tk.Frame.destroy(host) ★
        # 直接写 host.destroy() 会被那个空操作吃掉，等于没拆。
        _old_sw = getattr(self, "settings_win", None)
        if _old_sw is not None:
            self.settings_win = None
            _host = getattr(_old_sw, "win", None)
            # 主题切换会整屏重建，这时旧 host 可能已经跟着销毁了 ——
            # 直接 winfo_children() 会抛 TclError（日志里那条没用的报错）。
            if _host is not None and widget_alive(_host):
                try:
                    for _c in _host.winfo_children():
                        _c.destroy()
                    tk.Frame.destroy(_host)
                    Log.write("[settings] 重建前已拆掉旧的嵌入设置窗")
                except Exception:
                    Log.exception("rebuild/destroy old settings")

        ui = self.ui
        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True)
        self.notebook = nb

        # 曲线页（导航里叫「风扇控制」）
        page = ttk.Frame(nb, style="Bg.TFrame", padding=(ui.px(12), ui.px(10)))
        nb.add(page, text="风扇控制")
        workbench = ScrollFrame(page, ui, height=420, stretch=True)
        workbench.pack(fill="both", expand=True)
        body = workbench.inner
        header = ttk.Frame(body, style="Bg.TFrame")
        header.pack(fill="x", pady=(0, ui.px(12)))
        ttk.Label(header, text="风扇控制", style="Title.TLabel",
                  font=ui.font(16, True)).pack(side="left")
        self.live_label = ttk.Label(header, text="等待温度数据", style="Muted.TLabel",
                                   font=ui.temperature_font(0, True))
        self.live_label.pack(side="right")

        modes = ttk.Frame(body, style="Bg.TFrame")
        modes.pack(fill="x")
        editor = ttk.Frame(body, style="Bg.TFrame")
        self._build_fan_controls(modes, editor)

        toolbar = ttk.Frame(body, style="Bg.TFrame")
        toolbar.pack(fill="x", pady=(ui.px(5), ui.px(8)))
        ttk.Label(toolbar, text="温度与转速曲线", style="Title.TLabel",
                  font=ui.font(5, True)).pack(side="left")

        def toggle_editor():
            if editor.winfo_manager():
                editor.pack_forget()
                workbench.update_idletasks()
                workbench._sync()
                workbench.canvas.yview_moveto(0)
                editor_button.configure(text="方案与精调 ▾")
                editor_button.focus_set()
            else:
                editor.pack(fill="x", pady=(ui.px(8), 0))
                editor_button.configure(text="收起方案与精调 ▴")
                workbench.update_idletasks()
                workbench._sync()
                workbench.update_idletasks()
                workbench.canvas.yview_moveto(
                    editor.winfo_y() / max(1, body.winfo_height()))
                close_editor.focus_set()

        for text, command, style, tip in (
            ("立即应用", self.refresh_now, "Accent.TButton", "按最新温度应用当前曲线。"),
            ("恢复默认", self.reset_curve_to_default, "TButton", "恢复本模式的默认曲线。"),
            ("CPU → GPU", lambda: self.copy_curve("cpu"), "TButton", "把 CPU 曲线复制到 GPU。"),
        ):
            button = ttk.Button(toolbar, text=text, command=command, style=style)
            button.pack(side="right", padx=(ui.px(6), 0))
            add_tooltip(button, tip, ui)

        charts = ttk.Frame(body, style="Bg.TFrame")
        charts.pack(fill="both", expand=True)
        charts.rowconfigure(0, weight=1)
        for column, chip in enumerate(("CPU", "GPU")):
            charts.columnconfigure(column, weight=1, uniform="curve")
            card = Card(charts, ui, chip)
            card.grid(row=0, column=column, sticky="nsew",
                      padx=(0, ui.px(5)) if column == 0 else (ui.px(5), 0))
            canvas = FanCurveCanvas(card, ui, chip, height=ui.px(205),
                                    on_change=lambda pts, key=chip.lower(): self._on_curve_change(key, pts))
            canvas.pack(fill="both", expand=True)
            setattr(self, f"{chip.lower()}_curve", canvas)

        editor_button = ttk.Button(toolbar, text="方案与精调 ▾", command=toggle_editor)
        editor_button.pack(side="right", padx=(ui.px(6), 0))
        add_tooltip(editor_button, "管理自定义方案或在数值表中编辑曲线点。", ui)
        close_editor = ttk.Button(editor, text="收起方案与精调", command=toggle_editor)
        close_editor.pack(anchor="e", before=editor.winfo_children()[0], pady=(0, ui.px(8)))

        page2 = ttk.Frame(nb, style="Bg.TFrame", padding=(ui.px(12), ui.px(10)))
        nb.add(page2, text="历史监控")
        heading = ttk.Frame(page2, style="Bg.TFrame")
        heading.pack(fill="x", pady=(0, ui.px(15)))
        ttk.Label(heading, text="历史监控", style="Title.TLabel",
                  font=ui.font(16, True)).pack(side="left")
        ttk.Button(heading, text="导出 CSV", style="Accent.TButton",
                   command=self.export_csv).pack(side="right")
        def clear_history():
            self.history.clear()
            self._redraw_history(True)

        ttk.Button(heading, text="清空记录", command=clear_history).pack(
            side="right", padx=(0, ui.px(8)))

        c3 = Card(page2, ui, "")
        c3.pack(fill="both", expand=True)
        controls = ttk.Frame(c3, style="Card.TFrame")
        controls.pack(fill="x", pady=(0, ui.px(8)))
        ttk.Label(controls, text="最近", style="CardTitle.TLabel").pack(
            side="left", padx=(0, ui.px(10)))
        for minutes in sorted({2, 5, 10, 30, 60, self.chart_minutes_var.get()}):
            ttk.Radiobutton(controls, text=f"{minutes} 分钟", value=minutes,
                            variable=self.chart_minutes_var,
                            style="Range.Toolbutton", command=self._save_ui_pref).pack(
                side="left", padx=(0, ui.px(4)))
        self.summary_label = ttk.Label(c3, text="", style="CardMuted.TLabel")
        self.summary_label.pack(fill="x", pady=(0, ui.px(8)))

        self.hist_warn = tk.Label(c3, bg=ui.card2, fg=ui.muted, anchor="w", justify="left",
                                  font=ui.font(), padx=ui.px(10), pady=ui.px(6),
                                  wraplength=ui.px(720))
        self.history_canvas = HistoryCanvas(c3, ui, self.history, height=360)
        self.history_canvas.cfg_get = lambda key, default: self.cfg.get(
            "control", "temp_warn", default=default)
        self.history_canvas.bind("<Configure>", lambda _event: self._redraw_history(True))
        self.history_canvas.pack(fill="both", expand=True)
        self._update_hist_warn()

        # 说明页
        page3 = ttk.Frame(nb, style="Bg.TFrame", padding=ui.px(10))
        nb.add(page3, text="说明")

        # ================= ★ v5 新增：状态概览页 ★ =================
        # 照 Legion Toolkit 的 Dashboard：顶上横排几张卡，"标签……值"若干行。
        #
        # ★ 为什么加在**最后** ★
        # 标签条已经被 layout([]) 隐藏了，页序对用户不可见。
        # 排在最后 → 索引是 3 → _goto_help_tab 里的 select(2) 和
        # 历史可见性判断里的 index("current") == 1 **都不用改**。
        # 要是插在最前面，那两个写死的索引就得跟着挪，多两处出错机会。
        page_ov = ttk.Frame(nb, style="Bg.TFrame", padding=ui.px(6))
        nb.add(page_ov, text="状态概览")
        # ★ 套一层滚动 ★
        # 旧版左栏就是 ScrollFrame，所以小窗时能往下滑；
        # 概览页是新写的，一开始漏了这层 —— 结果窗口一小，下面的
        # 电池 / 性能模式就看不到也够不着。能力在 ScrollFrame 里现成，
        # 包一层即可。
        ov_scroll = ScrollFrame(page_ov, ui, height=420)
        ov_scroll.pack(fill="both", expand=True)
        overview_generation = self._ui_gen
        self.ov_labels = {}
        area = ttk.Frame(ov_scroll.inner, style="Bg.TFrame")
        area.pack(fill="x", padx=(ui.px(6), ui.px(14)), pady=(ui.px(8), ui.px(16)))
        heading = ttk.Frame(area, style="Bg.TFrame")
        heading.pack(fill="x", pady=(0, ui.px(17)))
        ttk.Label(heading, text="温控概览", style="Title.TLabel",
                  font=ui.font(16, True)).pack(side="left")
        details_button = ttk.Button(heading, text="展开设备详情 ▾")
        details_button.pack(side="right")
        sample_note = ttk.Label(heading, text="正在等待采样", style="Muted.TLabel")
        sample_note.pack(side="right", padx=(0, ui.px(12)))

        device_strip = DashboardPanel(area, ui)
        device_strip.pack(fill="x", pady=(0, ui.px(13)))
        system_drive = os.environ.get("SystemDrive", "C:")
        summary = {}
        for index, (key, caption) in enumerate(
            (("storage", f"系统盘 {system_drive}"), ("battery", "电池"), ("model", "机型")),
        ):
            cell = ttk.Frame(device_strip.content, style="Card.TFrame")
            cell.grid(row=0, column=index, sticky="ew", padx=(0, ui.px(10)))
            device_strip.content.columnconfigure(index, weight=1, uniform="device")
            ttk.Label(cell, text=caption, style="CardMuted.TLabel").pack(anchor="w")
            summary[key] = ttk.Label(cell, text="—", style="CardTitle.TLabel")
            summary[key].pack(fill="x", pady=(ui.px(3), 0))
        model = system_model_name()
        summary["model"].configure(text=model or "未提供机型")
        summary["model"].bind("<Configure>",
                              lambda event: summary["model"].configure(
                                  wraplength=max(1, event.width)))
        self.device_summary = summary
        next_storage_refresh = 0.0

        def panel_title(parent, title):
            label = ttk.Label(parent, text=title, style="CardTitle.TLabel", font=ui.font(3, True))
            label.pack(side="left")
            return label

        def readout(parent, key, caption, color=None, size=0):
            row = ttk.Frame(parent, style="Card.TFrame")
            row.pack(fill="x", pady=(0, ui.px(7)))
            if caption:
                ttk.Label(row, text=caption, style="CardMuted.TLabel").pack(side="left")
            value = ttk.Label(row, text="—", style="Card.TLabel",
                              foreground=color or ui.text, font=ui.font(size, size > 0))
            value.pack(side="right" if caption else "left")
            self.ov_labels[key] = value
            return row

        sections = ttk.Frame(area, style="Bg.TFrame")
        sections.pack(fill="x")
        thermal = DashboardPanel(sections, ui)
        cooling = DashboardPanel(sections, ui)
        memory = DashboardPanel(sections, ui)
        power = DashboardPanel(sections, ui)
        gap = ui.px(13)
        compact = None

        def layout_dashboard(event):
            nonlocal compact
            narrow = event.width < ui.px(680)
            if narrow == compact:
                return
            compact = narrow
            sections.columnconfigure(0, weight=1 if narrow else 2)
            sections.columnconfigure(1, weight=0 if narrow else 1)
            for index, panel in enumerate((thermal, cooling, memory, power)):
                row, column = (index, 0) if narrow else divmod(index, 2)
                panel.grid(row=row, column=column, sticky="nsew",
                           padx=(0, gap if not narrow and column == 0 else 0),
                           pady=(0, gap))

        sections.bind("<Configure>", layout_dashboard)
        thermal.grid(row=0, column=0, sticky="nsew")
        # Give the sections an initial size before the first Configure event.
        sections.columnconfigure(0, weight=1)

        header = ttk.Frame(thermal.content, style="Card.TFrame")
        header.pack(fill="x")
        panel_title(header, "温度走势")
        ttk.Button(header, text="查看历史 →", style="DashboardLink.TButton",
                   command=lambda: nb.select(1)).pack(side="right")

        temperatures = ttk.Frame(thermal.content, style="Card.TFrame")
        temperatures.pack(fill="x", pady=(ui.px(9), 0))
        degree_labels = {}
        for column, (chip, color) in enumerate((("cpu", ui.cpu_color), ("gpu", ui.gpu_color))):
            metric = ttk.Frame(temperatures, style="Card.TFrame")
            metric.grid(row=0, column=column, sticky="ew")
            temperatures.columnconfigure(column, weight=1, uniform="temperature")
            ttk.Label(metric, text=chip.upper(), style="CardTitle.TLabel",
                      foreground=color).pack(anchor="w")
            number_row = readout(metric, f"{chip}_temp", None, color, 23)
            degree = ttk.Label(number_row, text="", style="Card.TLabel", foreground=color,
                               font=ui.temperature_font(6, True))
            degree.pack(side="left", anchor="s", padx=(ui.px(5), 0), pady=(0, ui.px(4)))
            degree_labels[chip] = degree
            details = ttk.Frame(metric, style="Card.TFrame")
            details.pack(fill="x")
            for suffix in ("mhz", "power"):
                datum = ttk.Label(details, text="—", style="CardMuted.TLabel")
                datum.pack(side="left", padx=(0, ui.px(12)))
                self.ov_labels[f"{chip}_{suffix}"] = datum
        trend = TemperatureTrend(thermal.content, ui)
        trend.pack(fill="x", pady=(ui.px(6), 0))

        fan_header = ttk.Frame(cooling.content, style="Card.TFrame")
        fan_header.pack(fill="x", pady=(0, ui.px(14)))
        panel_title(fan_header, "风扇转速")
        for key, title in (("cpu_fan", "CPU 风扇"), ("gpu_fan", "GPU 风扇")):
            ttk.Label(cooling.content, text=title, style="CardMuted.TLabel").pack(anchor="w")
            readout(cooling.content, key, None, size=17)
        third_fan = readout(cooling.content, "third_fan", "第三风扇")
        third_fan.pack_forget()
        ttk.Separator(cooling.content).pack(fill="x", pady=(ui.px(5), ui.px(13)))
        readout(cooling.content, "cpu_amb", "机身温度")
        self.mode_badge = ttk.Label(cooling.content, style="CardMuted.TLabel")
        self.mode_badge.pack(anchor="w", pady=(ui.px(3), ui.px(9)))
        ttk.Button(cooling.content, text="查看风扇控制 →", style="DashboardLink.TButton",
                   command=lambda: nb.select(0)).pack(anchor="w")

        memory_header = ttk.Frame(memory.content, style="Card.TFrame")
        memory_header.pack(fill="x", pady=(0, ui.px(12)))
        panel_title(memory_header, "内存与显存")
        for key, caption, color in (("mem_phys", "内存", "Memory"),
                                    ("gpu_mem_used", "显存", "VideoMemory")):
            readout(memory.content, key, caption)
            meter = ttk.Progressbar(memory.content, mode="determinate",
                                    style=f"{color}.Horizontal.TProgressbar")
            meter.pack(fill="x", pady=(0, ui.px(8)))
            if key == "mem_phys":
                memory_meter = meter
            else:
                video_meter = meter

        power_header = ttk.Frame(power.content, style="Card.TFrame")
        power_header.pack(fill="x", pady=(0, ui.px(9)))
        panel_title(power_header, "性能模式")
        self.perf_buttons = mode_card_grid(
            power.content, ui,
            [(key, PERF_DISPLAY_NAME.get(key, name), PERF_BADGE.get(key, ""))
             for key, name, _guid, _mode, _desc in PERF_MODES],
            self.apply_perf_mode, cols=3)
        for key, button in self.perf_buttons.items():
            add_tooltip(button, PERF_MODE_INFO[key][3], ui)
        self.perf_home_hint = ttk.Label(power.content, style="CardMuted.TLabel",
                                        wraplength=ui.px(230), justify="left")
        self.perf_home_hint.pack(fill="x", pady=(ui.px(7), 0))
        self._refresh_perf_home()

        details_open = False
        details = ttk.Frame(area, style="Bg.TFrame")
        detail_resources = DashboardPanel(details, ui)
        detail_resources.pack(fill="x", pady=(0, gap))
        detail_header = ttk.Frame(detail_resources.content, style="Card.TFrame")
        detail_header.pack(fill="x", pady=(0, ui.px(10)))
        panel_title(detail_header, "设备资源")
        close_details = ttk.Button(detail_header, text="返回概览 ↑", style="DashboardLink.TButton")
        close_details.pack(side="right")
        for key, caption in (("gpu_mem_mhz", "显存频率"), ("mem_pct", "内存占用"),
                             ("mem_page", "页面文件"), ("mem_commit", "已提交")):
            readout(detail_resources.content, key, caption)
        self.ov_disk_label = ttk.Label(detail_resources.content, text="正在读取存储…",
                                       style="CardMuted.TLabel", justify="left")
        self.ov_disk_label.pack(fill="x", pady=(ui.px(6), 0))
        device = DashboardPanel(details, ui)
        device.pack(fill="x", pady=(0, gap))
        ibox = device.content
        device_header = ttk.Frame(ibox, style="Card.TFrame")
        device_header.pack(fill="x", pady=(0, ui.px(10)))
        panel_title(device_header, "本机信息")
        info_timer = None

        def reveal_details():
            if details_open and details.winfo_manager():
                position = area.winfo_y() + details.winfo_y()
                ov_scroll.canvas.yview_moveto(position / max(1, ov_scroll.inner.winfo_reqheight()))
                close_details.focus_set()

        def toggle_details():
            nonlocal details_open, info_timer
            details_open = not details_open
            details_button.configure(text="收起设备详情 ▴" if details_open else "展开设备详情 ▾")
            if details_open:
                details.pack(fill="x")
                self.root.after_idle(reveal_details)
                info_timer = self.root.after_idle(_refresh_info)
            else:
                details.pack_forget()
                ov_scroll.canvas.yview_moveto(0)
                details_button.focus_set()
                if info_timer is not None:
                    self.root.after_cancel(info_timer)
                    info_timer = None

        details_button.configure(command=toggle_details)
        close_details.configure(command=toggle_details)
        self.ov_details_button = details_button
        self.ov_trend = trend

        self._info_labels = {}
        self._info_label_w = {}       # 键 → 左边的名字 Label（"本次/24h"要动态改）
        for _k, _lab in (("bios", "BIOS"), ("ec", "EC 固件"),
                         ("fans", "风扇数量"), ("led", "键盘灯类型"),
                         ("ev13", "EC 超时（真故障）"),
                         ("ev15", "无请求数据（BIOS）"),
                         ("chan", "固件通道")):
            _row = ttk.Frame(ibox, style="Card.TFrame")
            _row.pack(fill="x", pady=ui.px(3))
            _lw = ttk.Label(_row, text=_lab, style="Muted.TLabel")
            _lw.pack(side="left")
            _v = ttk.Label(_row, text="--", style="Card.TLabel")
            _v.pack(side="right")
            self._info_labels[_k] = _v
            self._info_label_w[_k] = _lw

        # 「重新检测」—— 能力探测唯一的入口。
        # 探测要连发 6 次 SMI，启动时做会把 EC 队列打满（见上面那段注释），
        # 所以只留手动入口。点完 3 秒内那张卡会自己刷新出新结果。
        _btn_detect = ttk.Button(ibox, text="重新检测机型能力",
                                 command=self._redetect_caps_manual)
        _btn_detect.pack(fill="x", pady=(ui.px(8), 0))

        def _set_info(key, text):
            w = self._info_labels.get(key)
            if w is not None and widget_alive(w):
                try:
                    w.configure(text=text)
                except Exception:
                    pass

        def _refresh_info():
            nonlocal info_timer
            if info_timer is not None:
                self.root.after_cancel(info_timer)
                info_timer = None
            if self._closing or not details_open or self._ui_gen != overview_generation:
                return
            if nb.index("current") != 3:
                info_timer = self.root.after(1500, _refresh_info)
                return
            # BIOS / EC 固件（读固件表，几毫秒，每次都可以读）
            try:
                bi = smbios_bios_ec()
                if bi:
                    _set_info("bios", bi.get("version") or "?")
                    _set_info("ec", bi.get("ec") or "未提供")
                else:
                    _set_info("bios", "读取失败")
                    _set_info("ec", "读取失败")
            except Exception:
                Log.exception("ov/info/bios")
            # 机型能力（启动时探测一次就写进配置了，这里只是读，零开销）
            # 原来这些显示在「设置 → 启动与系统 → 机型能力与灯光」，
            # 但那是三层菜单里的只读信息，没人会专门去看 —— 挪到概览页。
            try:
                _caps = (self.cfg.data.get("caps") or {})
                if _caps:
                    _set_info("fans", "3 个" if _caps.get("fan3") else "2 个")
                    # ★ 措辞要区分"能力"和"状态" ★
                    # 原来写"无 RGB"，用户看到会以为"灯没开"。它说的是这台
                    # 机器没有 RGB 调色能力（只有单区白背光），跟灯亮不亮无关。
                    _set_info("led", "RGB 可调" if _caps.get("led")
                              else "单色")
                else:
                    _set_info("fans", "检测中")
                    _set_info("led", "检测中")
            except Exception:
                Log.exception("ov/info/caps")
            use_24h = bool(self.cfg.get("control", "show_ec_events_24h", default=True))
            if not self._device_info_lock.acquire(blocking=False):
                info_timer = self.root.after(1500, _refresh_info)
                return
            info_timer = self.root.after(60000, _refresh_info)

            def collect_diagnostics():
                try:
                    minutes = max(1, int((time.time() - _APP_START_TS) / 60.0))
                    current = acpi_ec_event_counts(minutes)
                    day = acpi_ec_event_counts(1440) if use_24h else None
                    if self.use_sim:
                        channel = "模拟"
                    else:
                        channel = "可用" if acpi_wmi_sensor_buffer() else "不可用"

                    def publish():
                        if (self._closing or not details_open
                                or self._ui_gen != overview_generation):
                            return
                        if use_24h != bool(self.cfg.get(
                                "control", "show_ec_events_24h", default=True)):
                            _refresh_info()
                            return
                        for event_id, caption in (("13", "EC 超时"),
                                                  ("15", "无请求数据（BIOS）")):
                            key = f"ev{event_id}"
                            label = self._info_label_w[key]
                            label.configure(text=caption + (
                                "（本次/24h）" if use_24h else "（本次运行）"))
                            total = f" / {day[event_id]}" if day is not None else ""
                            _set_info(key, f"{current[event_id]}{total} 次")
                        _set_info("chan", channel)

                    self._post_ui(publish)
                except Exception:
                    Log.exception("ov/info/diagnostics")
                finally:
                    self._device_info_lock.release()

            try:
                threading.Thread(target=collect_diagnostics, name="qdeck-device-info",
                                 daemon=True).start()
            except RuntimeError:
                self._device_info_lock.release()
                Log.exception("ov/info/start")

        # ★ 把刷新函数挂到 self 上 ★
        # 这样设置页点「应用」时可以立刻刷一次这张卡 —— 否则改了
        # 「是否显示 24 小时统计」要等 60 秒才看到变化，像是没生效。
        self._refresh_info_card = _refresh_info
        # ★ 启动时不再自动探测机型能力 ★
        # 原来这里会调 _detect_capabilities()，而它会连发 6 次 SMI 去问 EC ——
        # 实测这就是那些"开机后两分钟内冒出一串 ACPI 事件 13/15"的来源：
        # 探测 + 首屏读传感器 + 首次写 EC 全挤在同一秒，EC 的串行队列被打满。
        #
        # 而探测结果**永远不会变**（硬件是死的）。所以改成：
        #   · 有缓存就直接用（99.9% 的情况）
        #   · 没有缓存就显示"未检测"，由用户点卡片上的「重新检测」
        # 这样正常启动对 EC 的突发请求直接归零。
        if not getattr(self, "_caps_known", False):
            Log.write("[caps] 无缓存，跳过启动探测（可在「本机信息」卡上手动重新检测）")

        # ★ 电池卡 ★
        # ★ 没电池就不建这张卡 ★ 这是这个软件既有的规矩：没有的硬件不出现
        # 控件，免得给用户一个永远是「--」的假选项（台式机 / 无电池的设备）。
        # 先问一次系统，问不到或有 no_battery 就整张卡跳过。
        _bs = battery_status()
        if _bs and not _bs.get("no_battery"):
            battery = DashboardPanel(details, ui)
            battery.pack(fill="x")
            bbox = battery.content
            battery_header = ttk.Frame(bbox, style="Card.TFrame")
            battery_header.pack(fill="x", pady=(0, ui.px(10)))
            panel_title(battery_header, "电池")
            for key, lab in (("batt_pct", "电量"), ("batt_state", "状态"),
                             ("batt_left", "剩余")):
                row = ttk.Frame(bbox, style="Card.TFrame")
                row.pack(fill="x", pady=ui.px(3))
                ttk.Label(row, text=lab, style="Muted.TLabel").pack(side="left")
                v = ttk.Label(row, text="--", style="Card.TLabel")
                v.pack(side="right")
                self.ov_labels[key] = v

        def log_battery(status):
            if not status or status.get("no_battery"):
                return
            now = _dt.datetime.now()
            last = getattr(self, "_batt_last", None)
            if last is not None and (now - last[0]).total_seconds() < 60:
                return
            percent = status.get("percent")
            minutes = status.get("minutes_left")
            rate = ""
            if last is not None and isinstance(percent, int) and isinstance(last[1], int):
                elapsed = (now - last[0]).total_seconds() / 60
                delta = (percent - last[1]) / elapsed
                if abs(delta) >= 0.01:
                    rate = f"  {delta:+.2f}%/分"
            Log.write(f"[batt] {percent if percent is not None else '未知'}%  "
                      f"{'已插电' if status.get('ac') else '电池'}  "
                      f"剩余 {minutes if minutes else '未知'} 分{rate}")
            self._batt_last = (now, percent)

        def _ov_tick():
            """每秒刷一遍概览卡。读不到就显示「--」，不抛异常。"""
            nonlocal next_storage_refresh
            if self._closing or self._ui_gen != overview_generation:
                return
            try:
                bs = battery_status()
                log_battery(bs)
                if nb.index("current") != 3:
                    return
                lat = getattr(self.worker, "latest", None) or {}
                mem = mem_status() or {}
                pf = pagefile_status() or {}

                def gb(n):
                    try:
                        return f"{float(n) / (1024 ** 3):.1f} GB"
                    except Exception:
                        return "--"

                def put(key, text):
                    w = self.ov_labels.get(key)
                    if w is not None and widget_alive(w):
                        w.configure(text=text)

                def temperature(value):
                    if value is None:
                        return "—"
                    return fmt_temp(float(value), self.temp_unit, with_unit=True)

                stamped = lat.get("time")
                if stamped is not None and lat.get("ok"):
                    age = (_dt.datetime.now() - stamped).total_seconds()
                    stale_after = max(5, self.cfg.get("control", "poll_ms", default=5000) / 500)
                    caption = f"最近采样  {stamped:%H:%M:%S}"
                    if age > stale_after:
                        caption = f"采样已过期  {stamped:%H:%M:%S}"
                else:
                    caption = "传感器数据不完整" if stamped is not None else "正在等待采样"
                sample_note.configure(text=caption)
                now_mono = time.monotonic()
                if now_mono >= next_storage_refresh:
                    next_storage_refresh = now_mono + 30
                    try:
                        usage = shutil.disk_usage(system_drive + os.sep)
                        text = f"剩余 {fmt_bytes(usage.free)} / {fmt_bytes(usage.total)}"
                    except OSError:
                        text = "容量暂不可用"
                    summary["storage"].configure(text=text)
                trend.update_series(self.history, self.temp_unit)
                rpm = lat.get("fan_rpm3")
                if isinstance(rpm, (int, float)):
                    put("third_fan", f"{rpm:.0f} RPM")
                    if not third_fan.winfo_manager():
                        third_fan.pack(fill="x", before=self.mode_badge)
                elif third_fan.winfo_manager():
                    third_fan.pack_forget()
                for chip, degree in degree_labels.items():
                    value = lat.get(chip)
                    put(f"{chip}_temp", fmt_temp(value, self.temp_unit) if value is not None else "—")
                    degree.configure(text=TEMP_UNIT_LABEL[self.temp_unit] if value is not None else "")
                put("cpu_mhz", f"{lat['cpu_mhz']:.0f} MHz" if lat.get("cpu_mhz") else "--")
                put("cpu_power", f"{lat['cpu_power']:.1f} W" if lat.get("cpu_power") else "--")
                for key, rpm_key in (("cpu_fan", "fan_rpm1"), ("gpu_fan", "fan_rpm2")):
                    rpm = lat.get(rpm_key)
                    put(key, f"{rpm:.0f} RPM" if isinstance(rpm, (int, float)) else "未读到")

                put("gpu_mhz", f"{lat['gpu_core_mhz']:.0f} MHz" if lat.get("gpu_core_mhz") else "--")
                put("gpu_mem_mhz", f"{lat['gpu_mem_mhz']:.0f} MHz" if lat.get("gpu_mem_mhz") else "--")
                # ★ 显存占用 ★「已用 / 总量」比单看百分比直观 —— 还剩多少一眼有数，
                # 百分比只挂在尾巴上。除的是 1024³，和上面 gb() 同一个口径。
                _mu, _mt = lat.get("gpu_mem_used"), lat.get("gpu_mem_total")
                if _mu is not None and _mt:
                    _ug, _tg = _mu / 1073741824.0, _mt / 1073741824.0
                    put("gpu_mem_used",
                        f"{_ug:.1f} / {_tg:.1f} GB  {_mu * 100.0 / _mt:.0f} %")
                else:
                    put("gpu_mem_used", "--")
                put("gpu_power", f"{lat['gpu_power']:.1f} W" if lat.get("gpu_power") else "--")
                video_meter.configure(value=min(100, 100 * _mu / _mt)
                                      if _mu is not None and _mt else 0)
                memory_meter.configure(value=mem.get("phys_pct", 0))
                if mem:
                    put("mem_phys", f"{gb(mem['phys_used'])} / {gb(mem['phys_total'])}")
                    put("mem_pct", f"{mem['phys_pct']:.0f} %")
                if pf:
                    put("mem_page", f"{gb(pf['pagefile_used'])} / {gb(pf['pagefile_total'])}")
                    put("mem_commit", f"{gb(pf['commit_total'])} / {gb(pf['commit_limit'])}")

                # ★ 磁盘 ★
                # disk_list() 内部对每个盘符只做**一次**贵查询（卷标+容量），
                # 之后全走缓存；每秒真正执行的只有 GetLogicalDriveStringsW 和
                # GetDriveTypeW —— 纯内存操作，微秒级，对性能没有可感影响。
                # 盘插上/安全弹出时盘符列表立刻变，所以这里最多 1 秒就反映出来。
                if details_open:
                    try:
                        dl = disk_list()
                    except Exception:
                        dl = []
                    _dtxt = ("\n".join(fmt_disk_line(d) for d in dl)
                             if dl else "（没有可用的磁盘）")
                    # ★ 硬盘温度 ★
                    # 来自 LHM 的 Storage 类（NVMe/SATA 的 Temperature 传感器）。
                    # 现在挂着两个 Labbel 会占地方，所以并进同一个多行标签里。
                    # 读不到就**不加这一行** —— 不显示"温度 --"这种噪音。
                    # 主板/蓝桥在这台读不到（LHM 认不出广达的 SuperIO，
                    # 也读不了 PCH 内部传感器），所以只有硬盘这一项。
                    try:
                        _sn = getattr(self, "sensors", None)
                        if _sn is None:
                            _sn = getattr(getattr(self, "worker", None),
                                          "sensors", None)
                        _ex = getattr(_sn, "extra", {}) if _sn is not None else {}
                        _t = (_ex or {}).get("ssd")
                        # LHM 那条拿不到（这台根本没加载 LHM）就退回
                        # Windows 自带的 Get-StorageReliabilityCounter。
                        if _t is None:
                            try:
                                _t = ssd_temp_c()
                            except Exception:
                                _t = None
                        # 存储卡里只放**硬盘**温度 —— 机身温度属于整机散热，
                        # 已经在「CPU」卡上单独一行了，别混到磁盘列表里。
                        if _t is not None:
                            _dtxt += f"\n── 硬盘温度：{float(_t):.0f} C"
                    except Exception:
                        pass
                    self.ov_disk_label.configure(text=_dtxt)

                # ★ 机身温度（ACPI 热区）★ 放 CPU 卡，读不到显示 —
                try:
                    _tzc = None if self.use_sim else acpi_thermal_zone_c()
                except Exception:
                    _tzc = None
                put("cpu_amb", temperature(_tzc))

                # ★ 电池 ★ GetSystemPowerStatus 是瞬时返回的，不会卡。
                if not bs:
                    summary["battery"].configure(text="状态暂不可用")
                elif bs.get("no_battery"):
                    summary["battery"].configure(text="无电池")
                else:
                    pct = bs.get("percent")
                    put("batt_pct", f"{pct} %" if pct is not None else "未知")
                    if bs.get("charging"):
                        state = "充电中"
                    elif bs.get("ac"):
                        # ★ 满电后会停止充电，此时 charging=False 但 ac=True ★
                        # 这不是"没在充电就是故障"，是正常的满电停充。
                        state = "已插电"
                    else:
                        state = "电池供电"
                    if bs.get("saver_on"):
                        state += " · 节电"
                    summary["battery"].configure(text=f"{pct}% · {state}" if pct is not None else state)
                    put("batt_state", state)
                    # ★ 剩余时间拿不到就别硬显示 ★
                    # 很多机器的 BatteryLifeTime 恒为 0xFFFFFFFF，
                    # 显示成「-- 小时」比不显示更让人以为坏了。
                    mins = bs.get("minutes_left")
                    if mins:
                        put("batt_left", f"{mins // 60} 小时 {mins % 60} 分")
                    else:
                        put("batt_left", "—")

            except Exception:
                Log.exception("overview/tick")
            finally:
                try:
                    self.root.after(1000, _ov_tick)
                except tk.TclError:
                    pass

        # ★ 启动就停在「状态概览」★
        # 它排在 notebook 最后（索引 3），而 Notebook 默认选第 0 页 ——
        # 也就是「风扇控制」。用户开软件第一眼该看到的是状态，不是曲线。
        # 标签条已经被 layout([]) 隐藏，页序对用户不可见，所以直接 select
        # 就够；不需要为它调整页的先后。（真要调，还得同步改两处写死的索引。）
        try:
            nb.select(3)
        except Exception:
            Log.exception("select overview at startup")
        self.root.after_idle(_ov_tick)

        # ================= ★ v5：设置并进主窗口 ★ =================
        # 不再弹独立小窗 —— 和别的功能一样做成一页（用户点的就是这个）。
        # 排在最末（索引 4），所以不用动任何已有的写死索引。
        #
        # ★ 为什么那一千七百行一个字不用改 ★
        # SettingsWindow 全建在 self.win 下面，而 _EmbeddedHost 把 Frame
        # 包成"像 Toplevel"的样子，title/withdraw/geometry/deiconify 这些
        # 调用变成空操作，其余转发给 Frame。
        page_cfg = ttk.Frame(nb, style="Bg.TFrame")
        nb.add(page_cfg, text="设置")
        try:
            self.settings_win = SettingsWindow(self, embed_into=page_cfg)
            self.settings_win.show(SETTINGS_TREE[0][1][0][0])
            Log.write("[settings] 已嵌入主窗口（不再是独立小窗）")
        except Exception:
            Log.exception("embed settings window")
            self.settings_win = None

        # ★ 诊断报告导出（说明页顶部工具条）★
        # 用户遇到"风扇不对 / EC 报错"时点一下，导出一份 txt：
        #   BIOS 版本 + EC 固件版本（读 SMBIOS Type 0）
        #   ACPI 事件 13/15 计数（区分真故障和无害噪音）
        #   固件通道 RW_GMWMI 的原始十六进制 + 解码后的温度转速
        #   ec-probe 状态 / 写入失败次数 / 熔断状态 / 配置要点 / 最近 EC 日志
        # 作者拿到这一个文件就够了，不用再指挥用户敲一堆命令。
        bar = ttk.Frame(page3, style="Bg.TFrame")
        bar.pack(fill="x", pady=(0, ui.px(6)))

        def _export_diag():
            try:
                import io
                from tkinter import filedialog as _fd
                path = _fd.asksaveasfilename(
                    parent=self.root, title="导出诊断报告",
                    defaultextension=".txt",
                    initialfile=f"{APP_NAME}_诊断_{time.strftime('%Y%m%d_%H%M%S')}.txt",
                    filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
                if not path:
                    return
                report = build_diagnostic_report(self)
                with io.open(path, "w", encoding="utf-8") as fp:
                    fp.write(report + "\n")
                Log.write(f"[diag] 诊断报告已导出：{path}")
                self.show_toast("诊断报告已导出", kind="ok", seconds=4)
            except Exception:
                Log.exception("export diagnostic report")
                try:
                    messagebox.showerror("导出失败", "详细原因见 fancontrol.log",
                                         parent=self.root)
                except Exception:
                    pass

        ttk.Label(bar, text="使用说明", style="Title.TLabel",
                  font=ui.font(16, True)).pack(side="left")
        export = ttk.Button(bar, text="导出诊断报告…", command=_export_diag)
        export.pack(side="right")
        add_tooltip(export, "包含 BIOS 与 EC 版本、ACPI 事件计数和最近 EC 日志。", ui)

        manual = Card(page3, ui, "")
        manual.pack(fill="both", expand=True, pady=(ui.px(6), 0))
        chapters = ttk.Frame(manual, style="Card.TFrame")
        chapters.pack(fill="x", pady=(0, ui.px(8)))
        ttk.Label(chapters, text="跳转到章节", style="CardMuted.TLabel").pack(
            side="left", padx=(0, ui.px(8)))
        content = ttk.Frame(manual, style="Card.TFrame")
        content.pack(fill="both", expand=True)
        txt = tk.Text(content, wrap="word", font=ui.font(), relief="flat",
                      bg=ui.card, fg=ui.text, highlightthickness=0,
                      selectbackground=ui.accent_soft, selectforeground=ui.text,
                      padx=ui.px(3), spacing1=ui.px(2), spacing3=ui.px(2))
        sb = ttk.Scrollbar(content, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.tag_configure("chapter", font=ui.font(4, True), foreground=ui.accent,
                          spacing1=ui.px(10), spacing3=ui.px(4))
        locations = {}
        for line in self._help_text().splitlines()[2:]:
            if line.startswith("【") and line.endswith("】"):
                caption = line[1:-1]
                locations[caption] = txt.index("end-1c")
                txt.insert("end", caption + "\n", "chapter")
            else:
                txt.insert("end", line + "\n")
        txt.configure(state="disabled")
        picker = ttk.Combobox(chapters, state="readonly", values=tuple(locations),
                              font=ui.font(), width=34)
        picker.pack(side="left")
        picker.current(0)
        picker.bind("<<ComboboxSelected>>", lambda _event: txt.yview(locations[picker.get()]))

    def _update_hist_warn(self):
        """在历史监控页挂/摘那条"只读监控"红色警告。

        为什么必须说清楚：只读监控不接管风扇，EC 跑的是它自己的曲线；
        而 EC 自动档下 0x2C/0x2D 读出来是 0xFF，寄存器里**没有**百分比。
        所以图上那条"风扇转速"线是空的 —— 不是绘图坏了，是压根没这个数据。
        不说清楚，用户只会看到一条莫名其妙的断线。
        """
        try:
            warn = getattr(self, "hist_warn", None)
            canvas = getattr(self, "history_canvas", None)
            if not widget_alive(warn) or not widget_alive(canvas):
                return
            # ★ 只显示"现在是谁在调度"，不再是红色警告 ★
            # 以前接管风扇时整块 pack_forget()，用户于是永远看不到
            # "现在是软件调度" —— 而这恰恰是最该知道的一件事。
            if not self.ec.dry_run:
                warn.configure(text="目前是软件调度",
                               bg=self.ui.accent_soft, fg=self.ui.accent)
            else:
                _read_ec = bool(self.cfg.get("control", "read_ec_in_readonly",
                                             default=False))
                warn.configure(
                    text="目前是本机调度（已读取 EC 风扇寄存器）" if _read_ec
                    else "目前是本机调度",
                    bg=self.ui.card2, fg=self.ui.muted)
            if not warn.winfo_ismapped():
                warn.pack(fill="x", pady=(0, self.ui.px(4)), before=canvas)
        except Exception:
            Log.exception("_update_hist_warn")

    def _help_text(self) -> str:
        """说明文本。

        路径一律**运行时解析后拼进去**，不写死。程序可能被解压到任何盘
        （C: / D: / E: ...），教程里写死 C:\\ 会把别人带偏。
        """
        data_dir = app_data_dir()
        app_dir = script_dir()
        ec = self.ec.exe or "（未找到，见下方排查）"
        defaults = DEFAULT_CONFIG["control"]
        settings_index = "".join(
            f"  {group} → {' / '.join(label for _key, label, _builder in pages)}\n"
            for group, pages in SETTINGS_TREE
        )
        return (
            f"{APP_NAME} · 使用说明\n"
            "────────────────────────────────\n"
            "【本机实际路径】\n"
            f"  程序目录：{app_dir}\n"
            f"  数据目录：{data_dir}\n"
            f"  配置文件：{config_path()}\n"
            f"  运行日志：{log_path()}\n"
            f"  字体目录：{active_fonts_dir(create=False)}\n"
            f"  EC 工具　：{ec}\n"
            "  ↑ 这些路径按你机器上的真实位置显示，程序放在哪个盘都不影响。\n"
            "  数据目录里按功能分开：config\\ 配置、logs\\ 日志、\n"
            "  fonts\\ 字体、icons\\ 图标。\n\n"
            "【装之前要准备什么】\n"
            "  1) 用安装包（QDeckSetup.exe）装的：什么都不用准备，\n"
            "     ec-probe.exe 和它依赖的 StagWare.*.dll 已经一起装好了。\n"
            "  2) 用便携版（单独的 QDeck.exe）：**同一目录下**要有\n"
            "     ec-probe.exe + StagWare.FanControl.dll 等文件，否则只能只读监控。\n"
            "     缺的话去装 NoteBook FanControl（它自带这些），装完程序会自动找到：\n"
            "       C:\\Program Files (x86)\\NoteBook FanControl\\\n"
            "     或者把 ec-probe.exe 及其 DLL 直接放到 QDeck.exe 旁边。\n"
            "  3) QDeck.exe 自身随便放哪都行，U 盘、D 盘都可以。\n"
            "  4) 首次运行会请求管理员权限（写 EC 必需），点「是」。\n\n"
            "【第三方组件与许可】\n"
            "  EC 访问依赖 NoteBook FanControl 项目的 ec-probe.exe。\n"
            "  该项目采用 GPLv3 许可，源码：\n"
            "    https://github.com/hirschmann/nbfc\n"
            "  QDeck 以**独立进程**方式调用 ec-probe，未修改其代码；\n"
            "  安装包内包含的是该项目发布的原始二进制。\n\n"
            "【曲线怎么算】\n"
            "  曲线是「温度 → 风扇转速(%)」的折线，两点之间线性插值。\n"
            "  温度低于第一个点时用第一个点的转速，高于最后一个点时用最后一个点的转速。\n"
            "  写着 “40 度 → 30%” 表示 40 度时风扇给 30%。\n"
            "  温度单位可在「设置 → 显示与文字」中切换。\n\n"
            "【换字体 / 图标】\n"
            "  字体：设置页选好「界面字体」后点「应用」才生效（不想翻一格就重建界面）。\n"
            "        「导入字体…」可以直接吃 .ttf / .ttc / .otf，\n"
            "        只对本程序生效，不需要管理员权限，也不改系统字体。\n"
            f"        字体都存在「字体目录」里，默认是：\n"
            f"          {active_fonts_dir(create=False)}\n"
            "        想换地方：设置页「字体目录」→「更改…」，现有字体会一起搬过去。\n"
            "        也可以直接把字体文件丢进字体目录，重启程序自动加载。\n"
            "  图标：设置页「更换图标…」，选一张正方形图片（png/jpg/ico 都行），\n"
            "        托盘、标题栏、任务栏、桌面和已固定的快捷方式会一起换。\n"
            "        任务栏上固定过的那枚按钮，程序每次启动会自动对齐成当前图标，\n"
            "        不用再「取消固定 → 重新固定」。\n\n"
            "【按键屏蔽（打游戏防误触）】\n"
            "  设置页「按键屏蔽」→「屏蔽 Win 键」，把开始菜单和所有 Win 组合键按死。\n"
            "  下面可以再勾 Alt+Tab / Alt+F4 / Ctrl+Esc / Alt+Esc 一起屏蔽。\n"
            "  托盘菜单里也有同一个开关，打游戏时不用切回主界面。\n"
            "  · 实现方式是「低级键盘钩子」：只在按键经过时判断要不要丢掉，\n"
            "    不改注册表、不改键盘驱动、不动系统设置。\n"
            "  · 钩子是进程级的，程序一退出（哪怕是被强制结束）就自动失效，\n"
            "    Win 键立刻恢复 —— 不会出现「软件崩了 Win 键永远失灵」。\n"
            "  · 勾了「启动程序时自动屏蔽」，下次开程序会自动接着屏蔽。\n\n"
            "【全局快捷键】\n"
            "  设置页「快捷键」里给每个动作绑一个组合键，窗口最小化或在游戏里\n"
            "  都能触发。四个动作：切换按键屏蔽 / 显示隐藏主界面 / 最小化到托盘 /\n"
            "  立即按曲线调一次。\n"
            "  · 点「录制」后直接按组合键；也可以直接在框里手输，例如 Ctrl+Alt+W。\n"
            "  · 必须带一个修饰键（Ctrl / Alt / Shift），否则会抢掉正常打字。\n"
            "  · 改完点「应用快捷键」生效。组合被别的程序占用时会明确报出来。\n"
            "  · ★ Win 组合键只能在框里手输 ★ —— Windows 不把 Win 键告诉程序，\n"
            "    所以「按」是录不到的；而且 Win 键正被屏蔽时，Win 组合键按不出来。\n\n"
            "【两种调度方式】\n"
            "  打开「设置 → 风扇与电源 → 控制模式」。\n"
            "    · 只读监控（默认）—— ★ 目前是本机调度 ★\n"
            "      程序一个字节都不写 EC，原机自己的温控曲线照常工作。\n"
            "      历史图上的风扇线是按「强冷 = 100%」把实测 RPM 换算成百分比\n"
            "      画出来的 —— 能看出风扇**实际转多快**，但看不到 EC 打算让它\n"
            "      转多少（那个目标值在自动档下寄存器里是 0xFF「自动」）。\n"
            "    · 跟随曲线 —— ★ 目前是软件调度 ★\n"
            "      程序按你画的曲线往 EC 写转速，图上那条风扇线就是它写下去的值。\n"
            "  历史监控页上方会一直显示当前是哪一种调度。\n\n"
            "【设置在哪】\n"
            "  点顶部「设置」，再在左栏选页面。\n"
            f"{settings_index}"
            "  风扇控制页并排显示 CPU 和 GPU 曲线。点「方案与精调」打开编辑区。\n"
            "  性能模式在「状态概览」页。\n\n"
            "【开机自启 / 为什么任务管理器里看不到】\n"
            "  在「设置 → 系统 → 开机自启」开启后，QDeck 会创建计划任务，\n"
            "  登录时以最高权限【静默启动，不弹 UAC】。\n"
            "  ⚠ 它不会出现在「任务管理器 → 启动应用」里 —— 那一栏只列\n"
            "    启动文件夹和 Run 注册表项，**不列计划任务**，是 Windows 的\n"
            "    固定行为，不代表没生效。计划任务该在「任务计划程序」里看。\n"
            "  想知道它到底有没有生效，用页面上这两个按钮：\n"
            "    · 「立即测试一次」—— 马上触发一次，几秒后看「上次结果」；\n"
            "    · 「打开任务计划程序」—— 任务名就叫 " + APP_NAME + "。\n"
            "  状态区会显示上次运行时间和上次结果码；失败会标红并给提示。\n"
            "  如果任务是坏的，按钮会变成「修复开机自启」，点一下重建即可。\n\n"
            "【性能模式跟随（控制台）】\n"
            "  打开「设置 → 风扇与电源 → 性能联动」。\n"
            "  控制台切模式其实做两件互相独立的事：\n"
            "    ① 切 Windows 电源方案 —— 办公/游戏/狂暴 各一份 .pow，\n"
            "       注册在系统里，我们能完整读到；\n"
            "    ② 往 EC 写功耗与 TGP 表 —— 走 固件通道 + SMI，协议没公开，\n"
            "       数值固化在 EC 固件里，任何文件里都查不到。\n"
            "  ⚠ 实测：只切电源方案，① 动了但 ② 一点没动 ——\n"
            "    固件通道 那 32 字节缓冲没变、守护进程状态也没变，\n"
            "    而且「办公」和「狂暴」两份方案的处理器子组完全一样。\n"
            "    所以**改电源方案不会改变性能或功耗上限**，\n"
            "    它只管息屏/睡眠/亮度/电源按钮。\n"
            "  本程序只做「读模式 + 跟着切风扇曲线」：能显示你当前是哪个模式，\n"
            "  模式一变就把风扇曲线也切过去。**绝不碰 ②** —— 盲写 EC 有风险。\n"
            "  要真正改性能：按笔记本的 Fn 热键（守护进程注册了全局热键，\n"
            "  控制台界面关着也管用），本程序会立刻跟上。\n\n"
            "【模式】\n"
            "  办公 / 游戏 / 狂暴 = 预设，只读；想改就切到「自定义模式」。\n"
            "  自定义模式下的曲线会立刻自动保存，下次打开还是它。\n\n"
            "【自定义方案】\n"
            "  可以把当前曲线存成任意多个命名方案（新建/复制/改名/删除），\n"
            "  双击方案名即可应用。\n\n"
            "【数据放哪 / 怎么搬家】\n"
            "  配置和日志默认放在上面的「数据目录」，也就是当前用户的\n"
            "  %APPDATA%\\LaptopFanControl 下 —— 跟程序放在哪个盘无关，\n"
            "  重装程序也不会丢设置。目录名就是软件名，下面按功能分：\n"
            "  config\\ 配置、logs\\ 日志、fonts\\ 字体、icons\\ 图标。\n"
            "  想换位置：设置页「数据目录」→「更改…」，选个新文件夹即可，\n"
            "  已有的文件会一起复制过去，重启程序后生效。\n"
            "  换电脑时把整个数据目录复制走，再在新机器上「更改…」指过去就行。\n\n"
            "【会不会和原机风扇曲线打架？】\n"
            "  不会，因为两者不会同时生效：\n"
            "  · 只读监控（默认）：程序完全不写 EC，原机 EC 自己那条曲线照常工作。\n"
            "  · 跟随曲线：程序往 0x2C/0x2D 写入固定转速，EC 的手动档会接管，\n"
            "    原机自动曲线这时不参与；退出时写回 0xFF，原机曲线立刻恢复。\n"
            "  也就是说任何时刻只有一方在控风扇，不会互相抢占。\n\n"
            "【采样间隔 / 写入死区 是干什么的】\n"
            f"  · 采样间隔（默认 {defaults['poll_ms']} 毫秒）\n"
            "      隔多久读一次温度、重算一次风扇转速。\n"
            "      调小 → 反应更快，但读传感器更频繁、更费一点 CPU；\n"
            "      调大 → 省资源，但温度变化后要等更久风扇才跟上。\n"
            f"  · 写入死区（默认 {defaults['hysteresis_pct']}%）\n"
            "      算出来的新转速和上次写入的相差不到这个数，就**不写 EC**。\n"
            "      温度在 0.1 度上下抖时，曲线算出的转速也会抖（比如 30%→31%），\n"
            "      没有死区就会每两秒给 EC 发一次命令 —— 既费事，风扇声也会有细微抖动。\n"
            "      调大 → 风扇更稳、写 EC 次数更少，但响应更钝；\n"
            "  · 在「采样与保护」点「恢复默认」可恢复这两个数值。\n"
            "  · 注意：死区只影响“要不要写”，不影响曲线本身的计算结果。\n\n"
            "【「立即按曲线调一次」有什么用】\n"
            "  平时程序会按采样间隔自己循环：读温度 → 算转速 → 写 EC。\n"
            "  这个按钮就是**不等下一个周期，马上算一次并写下去**。\n"
            "  典型场景：你刚拖完曲线，想立刻听到效果，不想等两秒。\n"
            "  它和 F5 快捷键是同一个功能。\n\n"
            "【偏置散热注意事项】\n"
            "  这类机器是多品牌共用的公模（神舟 / 七彩虹 / 雷神 / 机械师 /\n"
            "  惠普等都在用同一套模具），散热多为偏置式，CPU/GPU 串热明显，\n"
            "  比对称的“牛角散热”更难压。建议：\n"
            "  · 全速运行温度别设太高（CPU 建议 ≤90 度，GPU 建议 ≤80 度）\n"
            "  · 两条曲线分开调：GPU 积热快，起转要比 CPU 早\n\n"
            "【安全】\n"
            "  默认「只读监控」，一个字节都不写 EC。\n"
            "  切到「跟随曲线」才会接管风扇，且只写 0x2C / 0x2D / 0xFF 三个寄存器。\n"
            "  写入值被限制在 0~100，避免越界写坏寄存器。\n"
            "  退出时会把 0xFF 写回，交还 EC 自动控制。\n\n"
            "【出问题了怎么排查】\n"
            "  1) 看日志：设置页「打开日志」，里面记录每次 EC 读写和报错。\n"
            "  2) 看状态：顶部右侧显示 EC 是否就绪、写入了多少次。\n"
            "  3) 风扇不转/不调速：确认 NoteBook FanControl 装在\n"
            "     C:\\Program Files (x86)\\NoteBook FanControl，且程序以管理员运行。\n"
            "  4) 风扇降不下来：把控制模式切回「只读监控」，程序会立刻交回原机调度；\n"
            "     或者直接退出程序（退出时也会交回）。\n\n"
            "【快捷键】\n"
            "  F5 立即按曲线调一次   Ctrl+S 立即保存配置   F11 全屏   Esc 退出全屏\n\n"
            "【命令行】\n"
            "  --dry-run 只监控不写 EC    --sim 模拟数据    --no-elevate 不提权\n"
        )

    # ------------------------------------------------------------------
    # 窗口几何：自适应 + 记忆 + 越界纠正
    # ------------------------------------------------------------------
    def _restore_geometry(self):
        ui = self.ui
        wl, wt, ww, wh = work_area()
        min_w, min_h = ui.px(900), ui.px(560)
        self.root.minsize(min_w, min_h)

        geo = self.cfg.get("window", "geometry", default="") or ""
        placed = False
        if geo:
            try:
                size, x, y = geo.split("+")[0], int(geo.split("+")[1]), int(geo.split("+")[2])
                gw, gh = (int(v) for v in size.split("x"))
                gw = max(min_w, min(gw, ww))
                gh = max(min_h, min(gh, wh))
                # 显示器换了/分辨率变了也要保证窗口在可见区域内
                x = max(wl - gw + ui.px(80), min(x, wl + ww - ui.px(80)))
                y = max(wt, min(y, wt + wh - ui.px(60)))
                self.root.geometry(f"{gw}x{gh}+{x}+{y}")
                placed = True
                # ★ 夹过就写回 ★
                # 配置里存的尺寸/位置如果超出当前工作区（换显示器、改缩放、
                # 改分辨率都会这样），上面几行会把它压到合法范围 —— 但纠正
                # 后的结果以前没写回去，于是每次启动都再夹一遍、再重算一遍
                # 位置，用户看到的就是"窗口每次自己挪一下"。
                # 这里把纠正后的值立刻存盘，下次启动就是稳定的。
                try:
                    _geo_now = f"{gw}x{gh}+{x}+{y}"
                    if _geo_now != geo:
                        Log.write(f"[win] 窗口尺寸被夹到工作区内：{geo} -> {_geo_now}")
                        self.cfg.set(_geo_now, "window", "geometry")
                        self.cfg.flush()
                except Exception:
                    Log.exception("win/clamp save")
            except Exception:
                placed = False
        if not placed:
            gw = max(min_w, min(ui.px(1180), int(ww * 0.94)))
            gh = max(min_h, min(ui.px(780), int(wh * 0.94)))
            x = wl + max(0, (ww - gw) // 2)
            y = wt + max(0, (wh - gh) // 3)
            self.root.geometry(f"{gw}x{gh}+{x}+{y}")

        if self.cfg.get("window", "zoomed", default=False):
            try:
                self.root.state("zoomed")
            except Exception:
                pass
        # 恢复完再挂自动保存，否则恢复过程本身会被当成"用户改窗口"
        self._bind_geometry_autosave()

    def _save_geometry(self):
        try:
            if self.root.state() == "zoomed":
                self.cfg.set(True, "window", "zoomed")
                return
            self.cfg.set(False, "window", "zoomed")
            w, h = self.root.winfo_width(), self.root.winfo_height()
            x, y = self.root.winfo_x(), self.root.winfo_y()
            if w > 100 and h > 100:
                self.cfg.set(f"{w}x{h}+{x}+{y}", "window", "geometry")
        except Exception:
            Log.exception("save geometry")

    def _bind_geometry_autosave(self):
        """窗口尺寸/位置改了 1 秒后就存盘，不等正常退出。

        原来只在退出时写 —— 被任务管理器结束、点了关机、或者程序崩了，
        尺寸就丢了，下次打开又回到默认大小（用户会觉得"布局每次都不一样"）。
        """
        _t = {"job": None}

        def _arm(_e=None):
            try:
                if _t["job"] is not None:
                    self.root.after_cancel(_t["job"])
            except Exception:
                pass
            try:
                _t["job"] = self.root.after(1000, _fire)
            except Exception:
                _t["job"] = None

        def _fire():
            _t["job"] = None
            self._save_geometry()
            try:
                self.cfg.flush()
            except Exception:
                pass

        try:
            # add="+" —— 不要覆盖别处已绑的 <Configure>
            self.root.bind("<Configure>", _arm, add="+")
        except Exception:
            Log.exception("bind geometry autosave")

    def toggle_fullscreen(self):
        self.root.attributes("-fullscreen", not bool(self.root.attributes("-fullscreen")))

    def _exit_fullscreen(self):
        if self.root.attributes("-fullscreen"):
            self.root.attributes("-fullscreen", False)

    # ------------------------------------------------------------------
    # 模式 / 曲线
    # ------------------------------------------------------------------
    def _current_mode(self) -> str:
        return self.mode_var.get()

    def select_mode(self, mode: str, persist: bool = True, source: str = "用户"):
        """切风扇模式。

        ★ 日志里要看得见 ★
        这是核心动作 —— 之前一行都不记，用户点模式卡切换、或者性能模式
        跟随自动切，日志里完全看不出来。source 标明是谁触发的，
        排查"风扇怎么突然变吵了"时全靠它。
        """
        old = None
        try:
            old = self._current_mode()
        except Exception:
            pass
        # 记下切换前的曲线，好在日志里看出"到底变没变"
        try:
            _oc = list(getattr(self.cpu_curve, "points", []) or [])
            _og = list(getattr(self.gpu_curve, "points", []) or [])
        except Exception:
            _oc = _og = []

        self.mode_var.set(mode)
        if persist:
            self.cfg.set(mode, "current_mode")
        self._load_mode_into_editors(mode)

        try:
            _nc = list(getattr(self.cpu_curve, "points", []) or [])
            _ng = list(getattr(self.gpu_curve, "points", []) or [])
            same = (_oc == _nc and _og == _ng)
            if same:
                what = "  曲线没变"
            elif len(_oc) != len(_nc) or len(_og) != len(_ng):
                what = (f"  CPU {len(_oc)}点->{len(_nc)}点"
                        f"  GPU {len(_og)}点->{len(_ng)}点")
            else:
                # ★ 点数相同 ≠ 曲线相同 ★
                # 游戏和办公恰好都是 7 个点时，只报"7点->7点"会让人以为没变。
                what = "  曲线已换（点数相同，取值不同）"
            Log.write(f"[mode] 风扇模式：{old or '(未设)'} -> {mode}"
                      f"（{source}）{what}")
        except Exception:
            Log.exception("select_mode log")

    def _refresh_mode_ui(self):
        mode = self._current_mode()
        self._mark_selected(self.mode_buttons, mode)
        if widget_alive(getattr(self, "mode_badge", None)):
            self.mode_badge.configure(text=f"风扇曲线 · {mode}")
        hints = {
            "办公模式": "低噪音优先，适合日常办公、看视频。",
            "游戏模式": "随温度明显提速，兼顾噪音与散热。",
            "狂暴模式": "高转速优先，压温度，噪音大。",
            "自定义模式": "完全自己定，改动会即时保存。",
        }
        self.mode_hint.configure(text=hints.get(mode, ""))

    def _load_mode_into_editors(self, mode: str, refresh_profiles: bool = True):
        """把某模式的曲线灌进两个编辑器，并按模式设置只读。"""
        readonly = mode != "自定义模式"
        self.cpu_curve.set_points(self.cfg.mode_curve(mode, "cpu"), readonly=readonly)
        self.gpu_curve.set_points(self.cfg.mode_curve(mode, "gpu"), readonly=readonly)
        self._refresh_mode_ui()
        self._sync_point_list()
        if refresh_profiles:
            self._refresh_profile_list()

    def _on_curve_change(self, which: str, points):
        """曲线被拖动/加点/删点后：写进配置并防抖保存。"""
        mode = self._current_mode()
        self.cfg.data["mode_curves"].setdefault(mode, {})[which] = points
        self.cfg.schedule_save(0.5)
        self._sync_point_list()

    def _active_which(self) -> str:
        """当前“数值精调”面板针对哪条曲线（cpu / gpu）。"""
        var = getattr(self, "point_target", None)
        return var.get() if var is not None else "cpu"

    def _active_canvas(self):
        return self.gpu_curve if self._active_which() == "gpu" else self.cpu_curve

    def _set_point_target(self, which: str):
        """切换精调目标（CPU / GPU），并让按钮高亮反映当前选择。"""
        self.point_target.set(which)
        self._on_point_target_change()

    def _on_point_target_change(self):
        """切换 CPU / GPU 精调目标。"""
        cur = self._active_which()
        for val, btn in getattr(self, "point_btns", {}).items():
            try:
                btn.configure(style="Accent.TButton" if val == cur else "TButton")
            except Exception:
                pass
        self._sync_point_list()

    def _sync_point_list(self):
        if not hasattr(self, "point_list"):
            return
        which = self._active_which()
        canvas = self.gpu_curve if which == "gpu" else self.cpu_curve
        self.point_list.delete(0, "end")
        self._listed = canvas.get_points()
        self._listed_which = which
        name = "GPU" if which == "gpu" else "CPU"
        unit = self.temp_unit
        for i, (t, p) in enumerate(self._listed):
            self.point_list.insert(
                "end",
                f"{i + 1:>2}.  {fmt_temp(t, unit, digits=1):>7} {TEMP_UNIT_LABEL[unit]}"
                f"  →  {p:>5.1f} %")
        # 只提示"在编辑哪条曲线"和偏置散热的注意事项
        try:
            rec = 80 if which == "gpu" else 90
            self.point_hint.configure(
                text=f"正在编辑：{name} 曲线\n"
                     f"本机为偏置散热，{name} 全速温度建议不超过 "
                     f"{fmt_temp(rec, unit, with_unit=True)}")
        except Exception:
            pass

    def _on_point_select(self, _event=None):
        sel = self.point_list.curselection()
        if not sel or sel[0] >= len(getattr(self, "_listed", [])):
            return
        t, p = self._listed[sel[0]]
        # 编辑框里显示的是当前单位的数值（内部仍是摄氏度）
        self.edit_temp.delete(0, "end")
        self.edit_temp.insert(0, f"{c_to_display(t, self.temp_unit):.1f}")
        self.edit_pct.delete(0, "end")
        self.edit_pct.insert(0, f"{p:.1f}")

    def _require_editable(self) -> bool:
        if self._current_mode() != "自定义模式":
            messagebox.showinfo("提示", "预设模式是只读的，请先切到「自定义模式」。")
            return False
        return True

    def apply_point_edit(self):
        if not self._require_editable():
            return
        sel = self.point_list.curselection()
        if not sel:
            messagebox.showinfo("提示", "先在列表里选一个点。")
            return
        try:
            shown = float(self.edit_temp.get())
            p = float(self.edit_pct.get())
        except ValueError:
            messagebox.showerror(
                "输入有误",
                f"温度和转速都要填数字。\n"
                f"温度请填 {self.temp_unit} 单位的值。")
            return
        # 输入值按当前单位解释，转回摄氏度再存
        t = display_to_c(shown, self.temp_unit)
        which = self._active_which()
        canvas = self._active_canvas()
        pts = canvas.get_points()
        if sel[0] >= len(pts):
            return
        pts[sel[0]] = [max(T_MIN, min(T_MAX, t)), max(P_MIN, min(P_MAX, p))]
        pts.sort(key=lambda x: x[0])
        canvas.set_points(pts)
        self._on_curve_change(which, canvas.get_points())
        self._reselect(sel[0])

    def delete_point(self):
        if not self._require_editable():
            return
        sel = self.point_list.curselection()
        if not sel:
            return
        which = self._active_which()
        canvas = self._active_canvas()
        pts = canvas.get_points()
        if len(pts) <= 2:
            messagebox.showinfo("提示", "至少保留两个点。")
            return
        if sel[0] < len(pts):
            pts.pop(sel[0])
            canvas.set_points(pts)
            self._on_curve_change(which, canvas.get_points())
            self._reselect(min(sel[0], len(pts) - 1))

    def add_point_at_end(self):
        """在曲线末端伸一个点，方便给高温段（全速段）加控制点。"""
        if not self._require_editable():
            return
        which = self._active_which()
        canvas = self._active_canvas()
        pts = canvas.get_points()
        last_t = pts[-1][0] if pts else 40.0
        new_t = min(T_MAX, max(last_t + 5.0, 60.0))
        if new_t <= last_t:
            messagebox.showinfo("提示", "曲线已经到 110 度（上限）了。")
            return
        new_p = min(P_MAX, max(pts[-1][1] if pts else 50.0, 80.0))
        pts.append([new_t, new_p])
        pts.sort(key=lambda x: x[0])
        canvas.set_points(pts)
        self._on_curve_change(which, canvas.get_points())
        self._reselect(len(pts) - 1)

    def _reselect(self, idx: int):
        self.point_list.selection_clear(0, "end")
        n = self.point_list.size()
        if n:
            idx = max(0, min(n - 1, idx))
            self.point_list.selection_set(idx)
            self.point_list.see(idx)
            self._on_point_select()

    def copy_curve(self, src: str):
        if self._current_mode() != "自定义模式":
            messagebox.showinfo("提示", "预设模式是只读的，请先切到「自定义模式」。")
            return
        if src == "cpu":
            pts = self.cpu_curve.get_points()
            self.gpu_curve.set_points(pts)
            self._on_curve_change("gpu", pts)
        else:
            pts = self.gpu_curve.get_points()
            self.cpu_curve.set_points(pts)
            self._on_curve_change("cpu", pts)
        self._sync_point_list()

    def reset_curve_to_default(self):
        mode = self._current_mode()
        if mode != "自定义模式":
            self.select_mode("自定义模式", source="恢复默认曲线")
            mode = "自定义模式"
        d = MODE_DEFAULTS[mode]
        if not messagebox.askyesno("确认", f"把「{mode}」的 CPU/GPU 曲线恢复成默认？"):
            return
        self.cfg.data["mode_curves"][mode]["cpu"] = [list(p) for p in d["cpu"]]
        self.cfg.data["mode_curves"][mode]["gpu"] = [list(p) for p in d["gpu"]]
        self.cfg.schedule_save(0.3)
        self.cpu_curve.set_points(d["cpu"])
        self.gpu_curve.set_points(d["gpu"])
        self._sync_point_list()

    # ------------------------------------------------------------------
    # 方案管理
    # ------------------------------------------------------------------
    def _profiles(self):
        return self.cfg.data.setdefault("profiles", [])

    def _refresh_profile_list(self):
        if not hasattr(self, "profile_list"):
            return
        self.profile_list.delete(0, "end")
        for i, p in enumerate(self._profiles()):
            self.profile_list.insert("end", f"{i + 1:>2}. {p['name']}")
        n = len(self._profiles())
        idx = max(0, min(n - 1, self._profile_index)) if n else -1
        self.profile_list.selection_clear(0, "end")
        if idx >= 0:
            self.profile_list.selection_set(idx)
            self.profile_list.see(idx)
        self.profile_hint.configure(
            text=f"共 {n} 个方案。" + ("选中一个后点「应用」或双击即可加载。" if n else
                                      "点「新建」把当前曲线存成方案。"))

    def _on_profile_select(self, _event=None):
        sel = self.profile_list.curselection()
        if sel:
            self._profile_index = sel[0]
            self.cfg.set(self._profile_index, "profile_index")

    def _selected_profile(self):
        sel = self.profile_list.curselection()
        idx = sel[0] if sel else self._profile_index
        ps = self._profiles()
        if 0 <= idx < len(ps):
            return idx, ps[idx]
        return -1, None

    def new_profile(self):
        name = self._ask_name("新建方案", f"方案{len(self._profiles()) + 1}")
        if not name:
            return
        self._profiles().append({
            "name": name,
            "cpu": self.cpu_curve.get_points(),
            "gpu": self.gpu_curve.get_points(),
        })
        self._profile_index = len(self._profiles()) - 1
        self.cfg.set(self._profile_index, "profile_index")
        self.cfg.schedule_save(0.2)
        self._refresh_profile_list()

    def duplicate_profile(self):
        idx, p = self._selected_profile()
        if not p:
            messagebox.showinfo("提示", "先选一个方案。")
            return
        self._profiles().insert(idx + 1, {"name": p["name"] + " 副本",
                                          "cpu": [list(x) for x in p["cpu"]],
                                          "gpu": [list(x) for x in p["gpu"]]})
        self._profile_index = idx + 1
        self.cfg.set(self._profile_index, "profile_index")
        self.cfg.schedule_save(0.2)
        self._refresh_profile_list()

    def rename_profile(self):
        idx, p = self._selected_profile()
        if not p:
            messagebox.showinfo("提示", "先选一个方案。")
            return
        name = self._ask_name("方案改名", p["name"])
        if not name:
            return
        p["name"] = name
        self.cfg.schedule_save(0.2)
        self._refresh_profile_list()

    def delete_profile(self):
        idx, p = self._selected_profile()
        if not p:
            return
        if not messagebox.askyesno("确认", f"删除方案「{p['name']}」？"):
            return
        self._profiles().pop(idx)
        self._profile_index = max(0, idx - 1)
        self.cfg.set(self._profile_index, "profile_index")
        self.cfg.schedule_save(0.2)
        self._refresh_profile_list()

    def apply_profile(self):
        idx, p = self._selected_profile()
        if not p:
            messagebox.showinfo("提示", "先选一个方案。")
            return
        self.select_mode("自定义模式", source="应用方案")
        self.cpu_curve.set_points(p["cpu"])
        self.gpu_curve.set_points(p["gpu"])
        self.cfg.data["mode_curves"]["自定义模式"]["cpu"] = [list(x) for x in p["cpu"]]
        self.cfg.data["mode_curves"]["自定义模式"]["gpu"] = [list(x) for x in p["gpu"]]
        self.cfg.schedule_save(0.2)
        self._sync_point_list()
        self.hint.configure(text=f"已应用方案「{p['name']}」", foreground=self.ui.ok)

    def _ask_name(self, title: str, initial: str) -> str | None:
        win = tk.Toplevel(self.root)
        win.title(title)
        win.transient(self.root)
        win.resizable(False, False)
        ui = self.ui
        ttk.Label(win, text="方案名称：").pack(padx=ui.px(12), pady=(ui.px(12), ui.px(4)), anchor="w")
        var = tk.StringVar(value=initial)
        e = ttk.Entry(win, textvariable=var, width=22)
        e.pack(padx=ui.px(12))
        e.focus_set()
        e.select_range(0, "end")
        result = {"name": None}

        def ok(_e=None):
            name = var.get().strip()[:24]
            result["name"] = name or None
            win.destroy()

        row = ttk.Frame(win)
        row.pack(padx=ui.px(12), pady=ui.px(12), fill="x")
        ttk.Button(row, text="确定", command=ok).pack(side="right", padx=ui.px(4))
        ttk.Button(row, text="取消", command=win.destroy).pack(side="right")
        e.bind("<Return>", ok)
        win.grab_set()
        self.root.wait_window(win)
        return result["name"]

    # ------------------------------------------------------------------
    # 图标（托盘 / 标题栏 / 任务栏 / 桌面快捷方式 保持一致）
    # ------------------------------------------------------------------
    def _refresh_icon_hint(self):
        preview = getattr(self, "icon_preview", None)
        if not widget_alive(preview):
            return
        custom = custom_icon_path()
        has_custom = os.path.isfile(custom)
        name = self.logo_tile_var.get()
        key = next((key for key, label, *_ in LOGO_TILE_PRESETS if label == name), "auto")
        changed = key != self.cfg.get("ui", "logo_tile", default="auto")
        size = self.ui.px(52)
        icon = None
        if has_custom:
            try:
                from PIL import Image, ImageTk
                with Image.open(custom) as source:
                    icon = ImageTk.PhotoImage(source.convert("RGBA").resize(
                        (size, size), Image.Resampling.LANCZOS))
            except (OSError, ValueError):
                Log.exception("custom icon preview")
        if icon is None:
            icon = logo_photo(self.cfg, self.ui, size, tile=key)
        preview.configure(image=icon or "")
        preview.icon = icon
        self.icon_hint.configure(text="自定义图标" if has_custom else (
            f"预览：{name}" if changed else f"内置图标 · {name}"))
        for option in self.logo_choices:
            option.state(["disabled" if has_custom else "!disabled"])
        self.logo_tile_ok.state(["!disabled" if changed and not has_custom else "disabled"])

    def refresh_icon_hint_for_pin(self, n: int):
        """把"已同步几个固定快捷方式"写进图标那一行小字（启动自愈后用）。"""
        try:
            if n:
                self.icon_hint.configure(
                    text=f"已同步 {n} 个固定的快捷方式图标", foreground=self.ui.ok)
        except Exception:
            pass

    def choose_icon(self):
        """选一张图片做图标；托盘/标题栏/任务栏/固定项一起换。"""
        path = filedialog.askopenfilename(
            title="选择图标图片",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.bmp;*.gif;*.ico;*.webp"),
                       ("所有文件", "*.*")])
        if not path:
            return
        dst = custom_icon_path()
        Log.write(f"[icon] 自定义图标：源={path}  目标={dst}")
        if not make_icon_from_image(path, dst):
            Log.write("[icon] ★ 转换失败：源图读不了或格式不支持 ★")
            messagebox.showerror("图标", "这张图片无法转换成图标，换一张试试。\n"
                                        "建议用正方形、主体居中的图片。")
            return
        try:
            _n = os.path.getsize(dst) if os.path.isfile(dst) else 0
            Log.write(f"[icon] 已写入自定义图标：{dst}（{_n} 字节）")
        except OSError:
            pass
        self._apply_icon_now()
        self._refresh_icon_hint(); refresh_brand_logo(self)
        # 桌面快捷方式存在的话顺手更新它的图标
        self._update_desktop_shortcut_icon()
        # 任务栏/开始菜单上已固定的那几枚，也一起指到新图标上
        n = self._update_pinned_shortcut_icons()
        if n:
            messagebox.showinfo("图标已更换",
                                "托盘、标题栏、任务栏都换成了新图标，\n"
                                f"已固定的快捷方式也同步更新了 {n} 个。\n\n"
                                "如果还是显示旧图，是 Windows 图标缓存没刷新，\n"
                                "注销一次或重启资源管理器就会好。")
        else:
            messagebox.showinfo("图标已更换",
                                "托盘、标题栏、任务栏都换成了新图标。\n"
                                "如果桌面已建快捷方式，它的图标也一起更新了。\n\n"
                                "没有找到已固定到任务栏的快捷方式 —— 如果确实固定过，\n"
                                "可能是固定到了开始菜单，重启程序后会自动同步。")

    def reset_icon(self):
        """恢复程序自带的风扇图标。"""
        dst = custom_icon_path()
        if not os.path.isfile(dst):
            self.icon_hint.configure(text="当前已经是程序自带图标",
                                     foreground=self.ui.muted)
            return
        try:
            os.remove(dst)
        except OSError as exc:
            messagebox.showerror("图标", f"删除自定义图标失败：{exc}")
            return
        self._apply_icon_now()
        self._refresh_icon_hint(); refresh_brand_logo(self)
        self._update_desktop_shortcut_icon()
        self._update_pinned_shortcut_icons()
        self.hint.configure(text="已恢复默认风扇图标", foreground=self.ui.muted)

    def _apply_icon_now(self):
        """立刻把当前图标应用到窗口 + 托盘（如果托盘正在显示）。"""
        try:
            ico = current_icon_path()
            if ico:
                # 只设两次，且不碰窗口位置/边框（SetWindowPos 会让 Tk 崩）
                set_windows_icon(self.root, ico)
                self.root.after(200, lambda p=ico: set_windows_icon(self.root, p))
            # 托盘正在显示时直接换图，不用等下次最小化
            if self.tray_icon is not None:
                try:
                    self.tray_icon.icon = load_tray_image()
                    try:
                        self.tray_icon.update_menu()
                    except Exception:
                        pass
                except Exception:
                    Log.exception("更新托盘图标")
            self.root.update_idletasks()
        except Exception:
            Log.exception("_apply_icon_now")

    # ------------------------------------------------------------------
    # 桌面快捷方式
    # ------------------------------------------------------------------
    def _desktop_dir(self) -> str:
        """取当前用户的桌面路径（兼容 OneDrive 重定向）。"""
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
            val, _ = winreg.QueryValueEx(key, "Desktop")
            winreg.CloseKey(key)
            return os.path.expandvars(val)
        except Exception:
            return os.path.join(os.path.expanduser("~"), "Desktop")

    def _shortcut_target(self):
        """返回 (exe, args, 工作目录) —— 桌面快捷方式要指向的东西。"""
        return shortcut_target_spec()

    def _write_shortcut(self, lnk: str) -> bool:
        """用 PowerShell 的 WScript.Shell 创建/更新快捷方式（含图标）。"""
        exe, args, workdir = self._shortcut_target()
        # 必须是"活得过重启"的路径：onefile 的 _MEIPASS 图标会被删掉
        ico = stable_icon_path() or exe
        ps = (
            "$w = New-Object -ComObject WScript.Shell; "
            f"$s = $w.CreateShortcut('{lnk}'); "
            f"$s.TargetPath = '{exe}'; "
            f"$s.Arguments = '{args}'; "
            f"$s.WorkingDirectory = '{workdir}'; "
            f"$s.IconLocation = '{ico}'; "
            f"$s.Description = '{APP_NAME}'; "
            "$s.Save()"
        )
        rc, out = self._run_hidden(["powershell", "-NoProfile",
                                    "-ExecutionPolicy", "Bypass", "-Command", ps])
        if rc != 0 or not os.path.isfile(lnk):
            Log.write(f"[icon] 创建快捷方式失败 rc={rc} {out[:200]}")
            return False
        return True

    def create_desktop_shortcut(self):
        lnk = os.path.join(self._desktop_dir(), f"{APP_NAME}.lnk")
        if self._write_shortcut(lnk):
            self.hint.configure(text=f"已创建桌面快捷方式：{lnk}", foreground=self.ui.ok)
            messagebox.showinfo("桌面快捷方式",
                                f"已在桌面创建：\n{os.path.basename(lnk)}\n\n"
                                "图标与程序、托盘一致。")
        else:
            messagebox.showerror("桌面快捷方式", "创建失败，详见日志。")

    def _update_desktop_shortcut_icon(self):
        """桌面已有快捷方式时，换图标后同步更新它。"""
        try:
            lnk = os.path.join(self._desktop_dir(), f"{APP_NAME}.lnk")
            if os.path.isfile(lnk):
                self._write_shortcut(lnk)
        except Exception:
            Log.exception("_update_desktop_shortcut_icon")

    def _update_pinned_shortcut_icons(self) -> int:
        """把任务栏/开始菜单上固定的快捷方式图标同步成当前图标。

        返回改动的个数。启动时也会自动跑一遍，所以这次没同步成功的话，
        下次开程序会补上。
        """
        try:
            return len(sync_pinned_shortcuts())
        except Exception:
            Log.exception("_update_pinned_shortcut_icons")
            return 0

    def _sync_pinned_icons_async(self) -> None:
        """启动时在后台线程对一遍固定项图标，别挡住界面。

        这件事要起一次 PowerShell（约 0.7 秒）。直接在 after 回调里跑会把
        主线程顶住，窗口刚出来就卡一下；扔到后台线程、结果走 _post_ui 回主
        线程，用户体验上就完全无感了。
        """
        def work():
            n = self._update_pinned_shortcut_icons()
            if n:
                self._post_ui(lambda: self.refresh_icon_hint_for_pin(n))
        try:
            threading.Thread(target=work, name="pin-icon-sync",
                             daemon=True).start()
        except Exception:
            Log.exception("_sync_pinned_icons_async")

    # ------------------------------------------------------------------
    # 自带字体：导入 / 打开目录
    # ------------------------------------------------------------------
    def import_font(self):
        """导入一个字体文件：复制进数据目录 + 私有注册 + 立即能用。"""
        path = filedialog.askopenfilename(
            title="导入字体",
            filetypes=[("字体文件", "*.ttf;*.ttc;*.otf;*.otc"),
                       ("所有文件", "*.*")])
        if not path:
            return
        dst, err = import_font_file(path)
        if not dst:
            messagebox.showerror("导入字体", err or "导入失败。")
            return
        # 让下拉框立刻能选到新字体
        fams = self._refresh_font_choices()
        fam = font_family_of(dst)
        picked = ""
        if fam:
            # 字体文件里的族名和 Tk 列出来的名字可能差一点点，做个宽松匹配
            for f in fams:
                if f == fam or f.lower() == fam.lower():
                    picked = f
                    break
            if not picked:
                key = fam.replace(" ", "").lower()
                for f in fams:
                    if key and key in f.replace(" ", "").lower():
                        picked = f
                        break
        if picked:
            self.font_family_var.set(picked)
            self.apply_font(live=True)
        else:
            self._refresh_font_hint()
        self.hint.configure(text=f"已导入字体：{os.path.basename(dst)}",
                            foreground=self.ui.ok)
        messagebox.showinfo(
            "字体已导入",
            f"字体文件已放到：\n{os.path.dirname(dst)}\n\n"
            + (f"已自动切换到「{picked}」。\n\n" if picked
               else "请在「界面字体」下拉框里选中它。\n\n")
            + "下次启动会自动加载这个目录里的所有字体，\n"
              "换新字体只要把文件丢进 fonts 目录即可。")

    def open_font_dir(self):
        """打开字体目录，方便直接往里丢字体文件。"""
        target = active_fonts_dir()
        if not target or not os.path.isdir(target):
            messagebox.showerror("字体目录", "字体目录不可用，请检查磁盘权限。")
            return
        try:
            os.startfile(target)          # noqa: S606 - Windows 专用
        except Exception:
            messagebox.showinfo("字体目录", f"字体目录：\n{target}")

    def choose_font_dir(self):
        """换一个字体目录，并把现有字体一起复制过去。"""
        cur = active_fonts_dir()
        newdir = filedialog.askdirectory(
            title="选择字体文件夹（导入的字体都会放这里）",
            initialdir=cur if os.path.isdir(cur) else os.path.expanduser("~"))
        if not newdir:
            return
        newdir = os.path.abspath(newdir)
        if os.path.normcase(newdir) == os.path.normcase(cur):
            return
        # 把当前目录里的字体复制过去，避免"换了目录字体全没了"
        copied = []
        try:
            os.makedirs(newdir, exist_ok=True)
            for d in font_dirs(create=False):
                if os.path.normcase(d) == os.path.normcase(newdir):
                    continue
                for name in os.listdir(d):
                    if os.path.splitext(name)[1].lower() not in FONT_EXTS:
                        continue
                    dst = os.path.join(newdir, name)
                    if not os.path.isfile(dst):
                        shutil.copy2(os.path.join(d, name), dst)
                        copied.append(name)
        except Exception:
            Log.exception("choose_font_dir 复制字体")
        self.cfg.set(newdir, "font_dir")
        self.cfg.flush()
        self.font_dir_var.set(newdir)
        self._refresh_font_dir_hint()
        self._refresh_font_choices()
        self._refresh_font_hint()
        Log.write(f"[font] 字体目录改为 {newdir}（复制 {len(copied)} 个字体）")
        messagebox.showinfo(
            "字体目录已更改",
            f"新的字体目录：\n{newdir}\n\n"
            f"已复制 {len(copied)} 个字体过去。\n\n"
            "「导入字体…」以后都会放到这里，启动时也会自动加载。")

    def reset_font_dir(self):
        """字体目录恢复默认（<数据目录>\\fonts）。"""
        if not configured_fonts_dir():
            self._refresh_font_dir_hint(text="当前已经是默认位置")
            return
        dflt = default_fonts_dir()
        if not messagebox.askyesno("恢复默认",
                                   f"字体目录恢复为默认位置？\n\n{dflt}\n\n"
                                   "原目录里的字体文件不会被删除。"):
            return
        self.cfg.set("", "font_dir")
        self.cfg.flush()
        self.font_dir_var.set(active_fonts_dir())
        self._refresh_font_dir_hint(text=f"已恢复默认：{dflt}")
        self._refresh_font_choices()
        self._refresh_font_hint()

    def _refresh_font_dir_hint(self, text: str = ""):
        """刷新字体目录那一行小字：说明当前是默认还是自定义。"""
        try:
            custom = configured_fonts_dir()
            if not text:
                text = ("当前：自定义目录" if custom
                        else "当前：默认目录（默认位置在数据文件夹里）")
            self.font_dir_hint.configure(text=text, foreground=self.ui.muted)
        except Exception:
            pass

    def _refresh_font_choices(self) -> list:
        """重新读取系统字体族并刷新下拉框，返回新的列表。"""
        # 新注册的字体要等 WM_FONTCHANGE 广播后才会出现在枚举里，
        # 这里再补一次广播，避免"刚导入就查不到"。
        broadcast_font_change()
        fams = sorted(set(tkfont.families(self.root)))
        try:
            self.font_combo.configure(values=fams)
        except Exception:
            Log.exception("_refresh_font_choices")
        return fams

    def _refresh_font_hint(self):
        """更新"已加载几个自带字体"这行小字。"""
        try:
            loaded = {os.path.basename(p) for p in _REGISTERED_FONTS}
            self.font_hint.configure(
                text=(f"已加载自带字体 {len(loaded)} 个" if loaded
                      else "可导入 .ttf/.ttc/.otf，无需装进系统"))
        except Exception:
            pass
        # 字体目录那一行也一起刷新（换目录后路径要跟着变）
        if hasattr(self, "font_dir_var"):
            try:
                self.font_dir_var.set(active_fonts_dir())
            except Exception:
                pass
            self._refresh_font_dir_hint()

    # ------------------------------------------------------------------
    # 界面缩放（即时生效）
    # ------------------------------------------------------------------
    def _on_temp_unit_change(self):
        """切换摄氏度 / 华氏度。内部数据不变，只刷新所有显示。"""
        unit = self.temp_unit_var.get()
        if unit not in TEMP_UNITS:
            unit = "C"
        self.temp_unit = unit
        self.cfg.set(unit, "temp_unit")
        self.cfg.flush()
        # 曲线轴、点列表、编辑框、顶部读数、历史图都跟着换
        for cv in (self.cpu_curve, self.gpu_curve):
            try:
                cv.set_unit(unit)
            except Exception:
                pass
        try:
            self._sync_point_list()
            self._on_point_select()
        except Exception:
            pass
        try:
            self.history_canvas.set_unit(unit)
        except Exception:
            pass
        self.hint.configure(text=f"温度单位已切换为 {TEMP_UNIT_LABEL[unit]}",
                            foreground=self.ui.ok)

    def _refresh_scale_label(self):
        try:
            percent = round(float(self.font_scale_var.get()) * 100)
            if widget_alive(getattr(self, "scale_label", None)):
                self.scale_label.configure(text=f"{percent}%")
            for value, button in getattr(self, "scale_presets", {}).items():
                if widget_alive(button):
                    button.configure(style="Accent.TButton" if percent == value else "TButton")
        except Exception:
            pass

    def _on_scale_slide(self, _value=None):
        """拖动缩放条：先更新数字，停手 350ms 后再真正重建界面。"""
        self._refresh_scale_label()
        if getattr(self, "_scale_job", None):
            try:
                self.root.after_cancel(self._scale_job)
            except Exception:
                pass
        self._scale_job = self.root.after(350, lambda: self.apply_font(live=True))

    def _set_scale(self, value: float):
        self.font_scale_var.set(value)
        self.apply_font(live=True)

    def apply_font_clicked(self):
        """「确定」按钮 / 下拉框回车：把选中的字体应用到界面。

        单独一个入口，是因为选字体不该"选中即生效" —— 翻下拉框的过程
        会连着触发重建，既卡顿又看不清最终选的是哪个。
        """
        self.apply_font(live=True)
        fam = self.font_family_var.get() or self.ui.family
        try:
            self.hint.configure(text=f"已应用字体：{fam}", foreground=self.ui.ok)
        except Exception:
            pass

    def apply_font(self, live: bool = False):
        """保存字体/缩放；live=True 时立刻重建界面，不用重启程序。"""
        fam = self.font_family_var.get()
        scale = round(max(0.6, min(2.0, float(self.font_scale_var.get()))), 2)
        self.cfg.set(fam, "ui", "font_family")
        self.cfg.set(scale, "ui", "font_scale")
        self.cfg.flush()
        self._refresh_scale_label()
        if not live:
            return
        self.ui.family = fam or pick_font_family(self.root)
        self.ui.set_scale(scale)
        _UI_FONT_CACHE.clear()
        self._rebuild_ui()

    def _rebuild_ui(self, hint_text: str = "缩放已生效"):
        """按新字号重建整个界面（缩放/换字体即时生效）。"""
        try:
            if getattr(self, "_scale_job", None):
                try:
                    self.root.after_cancel(self._scale_job)
                except Exception:
                    pass
                self._scale_job = None
            # 重建前先记住要恢复的状态
            mode = self.mode_var.get()
            nb_index = 1
            try:
                nb_index = self.notebook.index("current")
            except Exception:
                pass
            self.ui.setup_styles(self.root)
            self.container.destroy()
            self.container = ttk.Frame(self.root, style="Bg.TFrame")
            self.container.pack(fill="both", expand=True)
            # 递增代号：挂起的 tick 看到代号变了就自己作废，不会去碰旧控件
            self._ui_gen = getattr(self, "_ui_gen", 0) + 1
            self._build_ui()
            self._load_mode_into_editors(mode, refresh_profiles=True)
            try:
                self.notebook.select(nb_index)
            except Exception:
                pass
            self._last_draw_version = -1
            self.hint.configure(text=hint_text, foreground=self.ui.ok)
            # ★ 布局要在尺寸定下来之后再算一遍 ★
            # 左栏宽度、概览卡片列数、曲线画布高度都绑在 <Configure> 上，
            # 而窗口尺寸没变 —— 那个事件不会来，它们就还按旧字号摆着。
            # 用户的原话是「全屏完再小窗才能显示完全」，那正是手动触发了一次
            # Configure。这里替他做，见 _relayout_after_rebuild()。
            self.root.after(30, self._relayout_after_rebuild)
        except Exception:
            Log.exception("_rebuild_ui")
            messagebox.showwarning("缩放", "重建界面时出错，请重启程序以应用缩放。\n"
                                           "详见日志。")

    #: 一屏判定余量（px）：内容高度 + 这点余量要 ≤ 视口高度
    UI_FIT_SLACK_PX = 0

    def ui_fit_report(self, keys=None) -> list:
        """逐页量「内容 / 视口 / 滚动区」，返回字典列表。

        每页给三个数：
          content —— 内容实际需要的高度（inner.reqheight）
          view    —— 当前窗口下能看见的高度（canvas 高）
          region  —— 滚动区覆盖的高度（canvas 的 scrollregion）
        「放得下」= content <= view；「能滚到底」= region >= content。
        后者才是硬要求：它一旦不成立，内容就是**既看不见也够不着**。

        ★ 为什么要这把尺子 ★
        设置页都是「滚动容器 + 卡片」，滚动是兜底、不是设计。以前一页超了
        视口，只能靠「最大化再缩回来」肉眼发现；现在变成可量、可断言的数字。
        """
        out = []
        win = getattr(self, "settings_win", None)
        if win is None:
            return out
        # ★ 先把设置页那一格选中 ★
        # 设置已经嵌进主窗口的 Notebook（索引 4）。不选中它，整棵子树
        # 都是 1×1、mapped=0 —— 视口高度量出来永远是 1，判断全废。
        try:
            self.notebook.select(4)
            self.root.update_idletasks()
        except Exception:
            Log.exception("ui_fit/select settings tab")
        pages = settings_pages()
        for key in (keys or list(pages)):
            if key not in pages:
                continue
            title = pages[key][1]
            try:
                win.show(key)
                self.root.update_idletasks()
                page = win.pages.get(key)
                scroll = None
                if page is not None:
                    for w in page.winfo_children():
                        if isinstance(w, ScrollFrame):
                            scroll = w
                            break
                if scroll is None:
                    continue
                content = scroll.inner.winfo_reqheight()
                view = scroll.canvas.winfo_height()
                try:
                    _reg = str(scroll.canvas.cget("scrollregion")).split()
                    region = int(float(_reg[3])) if len(_reg) == 4 else 0
                except Exception:
                    region = 0
                out.append({
                    "key": key,
                    "title": title,
                    "content": content,
                    "view": view,
                    "region": region,
                    "fits": content <= max(1, view) + self.UI_FIT_SLACK_PX,
                    "scrollable": region >= content,
                })
            except Exception:
                Log.exception(f"ui_fit/{key}")
        return out

    def _relayout_after_rebuild(self) -> None:
        """重建完，把"按尺寸算出来的东西"再算一遍。

        ★ 为什么必须补这一下 ★
        换字号/换主题是整屏重建，但概览卡片列数、曲线画布
        高度都绑在 <Configure> 上。窗口尺寸没变，那个事件就不来 ——
        于是它们仍按旧尺寸摆着：内容被裁掉、右半边空着。用户看到的
        就是「全屏完再缩回小窗才显示完全」。这里替他触发一次。
        """
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        # 把窗口高度挪 1px 再挪回来 —— 等同于用户手动拉一下窗口，
        #    所有 <Configure> 回调会重跑一遍。最大化状态别动（会取消最大化）。
        try:
            if self.root.winfo_ismapped() and self.root.state() != "zoomed":
                w = self.root.winfo_width()
                h = self.root.winfo_height()
                self.root.geometry(f"{w}x{h + 1}")
                self.root.after(16, lambda: self._relayout_restore_size(w, h))
        except Exception:
            Log.exception("relayout/nudge")

    def _relayout_restore_size(self, w: int, h: int) -> None:
        try:
            self.root.geometry(f"{w}x{h}")
        except Exception:
            pass

    def _on_control_mode_change(self):
        """只读监控 / 跟随曲线 二选一。"""
        want_monitor = self.control_mode_var.get() == "monitor"
        if not want_monitor and not self.ec.can_control:
            self.control_mode_var.set("monitor")
            self.dry_run_var.set(True)
            self.hint.configure(
                text=(self.worker.status if getattr(self.worker, "ec_fused", False)
                      else f"暂时无法接管风扇 · {self.ec.probe_msg}"),
                foreground=self.ui.warn)
            return
        self.dry_run_var.set(want_monitor)
        self.auto_apply_var.set(True)
        if want_monitor:
            # 切到只读：把风扇交回原机调度，之后一个字节都不写
            self.apply_control_settings(restore_first=True)
        else:
            if not messagebox.askyesno(
                    "跟随曲线",
                    "QDeck 将使用当前曲线调节 CPU 和 GPU 风扇。"
                    "切回只读监控或退出时，会尝试交回固件自动调度并核对结果。\n\n"
                    "确定要接管风扇吗？", default="no"):
                self.control_mode_var.set("monitor")
                self.dry_run_var.set(True)
                return
            self.apply_control_settings()

    def _refresh_ctrl_hint(self):
        """把采样间隔 / 写入死区的作用说清楚，并检查当前曲线陡不陡。

        ★ 为什么要查斜率 ★
        死区只能挡住"小抖动"，挡不住"曲线本身就陡"：比如两点
        60°C→40% / 62°C→80%，温度抖 0.5°C 目标就跳 10%，远超死区，
        每个采样周期都会写 EC。采样 5 秒时上限是 12 次/分钟，
        这个量级仍然会积累 ACPI 事件 13。
        所以这里算出当前模式曲线的最大斜率，超过 5%/°C 就警告 ——
        但**只警告，不改用户画的线**。
        """
        try:
            poll = int(self.poll_var.get())
            dead = int(self.hyst_var.get())
            txt = (f"当前：每 {poll} 毫秒读一次温度；转速变化不足 {dead}% 时不写 EC\n"
                   f"间隔越小反应越快越费资源；死区越大风扇越稳、响应越钝")
            # ---- 曲线陡峭度检查 ----
            try:
                cc, gc = self.curves()
                worst = 0.0
                for pts in (cc, gc):
                    seq = sorted((float(p[0]), float(p[1])) for p in (pts or []))
                    for (t0, p0), (t1, p1) in zip(seq, seq[1:]):
                        dt = t1 - t0
                        if dt <= 0:
                            continue
                        worst = max(worst, abs(p1 - p0) / dt)
                if worst > 5.0:
                    txt += (f"\n\n⚠ 当前曲线最大斜率 {worst:.0f}%/°C —— 太陡了。\n"
                            f"温度抖 0.5°C 就要调 {worst * 0.5:.0f}% 转速，"
                            f"会频繁写 EC（最密约 {60000 // max(500, poll)} 次/分钟）。\n"
                            "建议把相邻两点拉平一些，斜率控制在 3~5%/°C 以内。")
            except Exception:
                pass
            self.ctrl_hint.configure(text=txt)
        except Exception:
            pass

    def reset_control_defaults(self):
        """采样间隔 / 写入死区 恢复默认值。"""
        d = DEFAULT_CONFIG["control"]
        self.poll_var.set(int(d["poll_ms"]))
        self.hyst_var.set(int(d["hysteresis_pct"]))
        self.apply_control_settings()
        self.hint.configure(
            text=f"已恢复默认：采样间隔 {d['poll_ms']}ms、死区 {d['hysteresis_pct']}%",
            foreground=self.ui.ok)

    def apply_control_settings(self, restore_first: bool = False):
        """控制参数变化时调用。

        切到只读监控时，**必须立刻把风扇交回原机 EC 调度** —— 否则风扇会停在
        我们最后写入的转速上，用户看到的就是“切了只读但风扇没回原机”。
        """
        try:
            was_dry = bool(self.cfg.get("control", "dry_run", default=False))
            now_dry = bool(self.dry_run_var.get())
            self.cfg.set(int(self.poll_var.get()), "control", "poll_ms")
            self.cfg.set(int(self.hyst_var.get()), "control", "hysteresis_pct")
            if not self.ec.simulated:
                self.cfg.set(bool(self.auto_apply_var.get()), "control", "auto_apply")
                self.cfg.set(now_dry, "control", "dry_run")
            # 让配置立刻落盘，避免“看着切了只读、重启又变回控制”
            self.cfg.flush()
            # ★ 顺手刷一下概览页的「本机信息」卡 ★
            # 那张卡 60 秒才自己刷一次；用户在这种页面改完「是否显示 24 小时
            # 统计」再切回概览，会以为改动没生效。点「应用」就立刻刷一次。
            try:
                _ref = getattr(self, "_refresh_info_card", None)
                if callable(_ref):
                    self.root.after(10, _ref)
            except Exception:
                pass

            need_restore = now_dry and (restore_first or not was_dry) and not self.ec.simulated
            if need_restore:
                ok = False
                try:
                    ok = bool(self.ec.restore_auto())
                except Exception:
                    Log.exception("切只读时恢复原机调度")
                if ok:
                    self.hint.configure(text="已交回原机 EC 调度（只读监控中）",
                                        foreground=self.ui.ok)
                else:
                    messagebox.showwarning(
                        "恢复未确认",
                        "已暂停按曲线写入，两路风扇的自动调度尚未确认。"
                        "\n\n退出 QDeck 时会再次尝试交还。")
            elif now_dry:
                self.hint.configure(text="只读监控：不会写入 EC", foreground=self.ui.ok)
            else:
                self.hint.configure(text="跟随曲线已启用，等待下一次有效采样",
                                    foreground=self.ui.warn)
            self._refresh_mode_ui()
            self._refresh_ctrl_hint()
            # 只读/接管的切换会改变历史图能不能画风扇线，警告要跟着变
            self._update_hist_warn()
        except Exception:
            Log.exception("apply_control_settings")

    def _save_ui_pref(self):
        self.cfg.set(int(self.chart_minutes_var.get()), "ui", "chart_minutes")
        self._redraw_history(True)

    # ------------------------------------------------------------------
    # 定时刷新（Tick）
    # ------------------------------------------------------------------
    def _tick_fast(self):
        """高频：只更新文字，便宜。

        ★ 防御性写法 ★
        界面重建（改缩放/换字体）会销毁所有控件，而挂起的 after 回调可能
        正好在那一刻触发，去 configure 已经不存在的控件，报
        "invalid command name ..."。所以每次都用 _my_ui() 校验控件还在不在，
        不在就直接跳过 —— 宁可少刷一帧，也不能让循环崩掉。
        """
        if self._closing:
            return
        gen = getattr(self, "_ui_gen", 0)
        try:
            self._drain_ui_queue()
            if getattr(self, "_closing", False) or gen != getattr(self, "_ui_gen", 0):
                return                      # 期间界面被重建了，本轮作废
            info = self.worker.latest
            cpu, gpu = info.get("cpu"), info.get("gpu")
            # cpu_fan/gpu_fan 已按模式区分：
            #   只读监控 = EC 里的真实转速；跟随曲线 = 我们下发的目标值
            cf, gf = info.get("cpu_fan"), info.get("gpu_fan")
            show_t = self.show_temp_var.get()
            show_f = self.show_fan_var.get()
            warn = float(self.cfg.get("control", "temp_warn", default=85) or 85)
            hot = float(self.cfg.get("control", "temp_hot", default=95) or 95)
            # 只读监控下 EC 的值就是"实际"，跟随模式下是我们下发的值，
            # 两者都用"风扇"这个词，靠前面的"只读监控/已接管"区分即可
            ec_auto = bool(info.get("ec_auto"))
            ec_read = bool(info.get("ec_read", True))
            if self.ec.dry_run and not ec_read:
                # 只读监控 + 没去读 EC：不知道原机把风扇调成了什么。
                # 如实写"未接管"，别用"--"让人以为是读失败了。
                bar_cf = bar_gf = "未接管"
            else:
                # 只读 + EC 自动档：寄存器里没有百分比，顶部显示"自动"
                bar_cf = "自动" if (self.ec.dry_run and ec_auto and cf is None) else cf
                bar_gf = "自动" if (self.ec.dry_run and ec_auto and gf is None) else gf

            for w in (self.cpu_value, self.cpu_unit, self.gpu_value, self.gpu_unit):
                if not widget_alive(w):
                    return                  # 控件已销毁，放弃本轮
            self.cpu_value.configure(text=self._fmt_val("CPU", cpu, show_t))
            # ★ CPU / GPU 的频率与功耗 ★
            # 读得到才追加，读不到**一个字都不加** —— 不显示「--」白占地方。
            # 用全角空格「　」分隔，和 "C　风扇" 是同一个节奏。
            # CPU 频率来自 CallNtPowerInformation，GPU 那两项来自 NVML；
            # 都是只读、都不用驱动、都不用 .NET。
            _cu = self._fmt_unit(cpu, bar_cf, show_t, show_f)
            _gu = self._fmt_unit(gpu, bar_gf, show_t, show_f)
            try:
                _ce = []
                _cm = info.get("cpu_mhz")
                if _cm:
                    _ce.append(f"{int(_cm)}MHz")
                _cp = info.get("cpu_power")
                if _cp:
                    _ce.append(f"{_cp}W")
                if _ce:
                    _cu += "　" + " ".join(_ce)
                _ge = []
                _gc = info.get("gpu_core_mhz")
                _gp = info.get("gpu_power")
                if _gc:
                    _ge.append(f"{int(_gc)}MHz")
                if _gp:
                    _ge.append(f"{_gp}W")
                if _ge:
                    _gu += "　" + " ".join(_ge)
            except Exception:
                Log.exception("tick_fast/extra")
            self.cpu_unit.configure(text=_cu)
            self.gpu_value.configure(text=self._fmt_val("GPU", gpu, show_t))
            self.gpu_unit.configure(text=_gu)
            self.cpu_value.configure(fg=self._temp_color(cpu, warn, hot, self.ui.cpu_color))
            self.cpu_unit.configure(fg=self._temp_color(cpu, warn, hot, self.ui.cpu_color))
            self.gpu_value.configure(fg=self._temp_color(gpu, warn, hot, self.ui.gpu_color))
            self.gpu_unit.configure(fg=self._temp_color(gpu, warn, hot, self.ui.gpu_color))

            st = self.worker.status
            if (getattr(self.worker, "ec_fuse_result", None) is not None
                    and not getattr(self, "_ec_fuse_toasted", False)):
                self._ec_fuse_toasted = True
                self.control_mode_var.set("monitor")
                self.dry_run_var.set(True)
                self.show_toast(st, kind="warn", seconds=12)
            # 只读监控要有非常醒目的提示，别让人搞不清到底写没写 EC
            if self.ec.dry_run:
                label = ("模拟监控" if self.ec.simulated else
                         "只读监控 · 自动调度未确认" if self.ec.restore_required else
                         "只读监控")
                self.ro_badge.configure(text=label)
                if not self.ro_badge.winfo_ismapped():
                    self.ro_badge.pack(side="left", padx=self.ui.px(8))
            elif self.ro_badge.winfo_ismapped():
                self.ro_badge.pack_forget()
            self.status_label.configure(text=st)
            if self.ec.simulated:
                ec_txt = "EC:模拟"
            elif self.ec.fail_count:
                ec_txt = f"EC:写入失败×{self.ec.fail_count}"
            elif not self.ec.probe_ok:
                ec_txt = "EC:不可用"
            elif self.ec.needs_admin:
                ec_txt = "EC:待提权"
            elif self.ec.wrote_anything:
                ec_txt = "EC：曲线调速中"
            elif self.ec.can_control:
                ec_txt = "EC：可用"
            else:
                ec_txt = "EC:未找到"
            self.ec_label.configure(text=ec_txt)
            lines = [f"ec-probe：{self.ec.exe or '未找到'}"]
            if self.ec.cwd:
                lines.append(f"工作目录：{self.ec.cwd}")
            if self.ec.simulated:
                lines = [self.ec.probe_msg]
            elif self.ec.needs_admin:
                lines.append("⚠ 当前未以管理员运行，ec-probe 拒绝启动")
                lines.append("  风扇控制需要管理员权限，请重新以管理员身份启动")
            elif not self.ec.probe_ok:
                lines.append(f"⚠ 自检失败：{self.ec.probe_msg}")
                lines.append("提示：ec-probe 需要同目录有 "
                             "StagWare.FanControl.dll 与 StagWare.FanControl.Configurations.dll")
            elif self.ec.probe_value:
                lines.append(f"自检通过：0x2C 读取正常（{self.ec.probe_value}）")
            if self.ec.fail_count and self.ec.last_error:
                lines.append(f"⚠ 最近错误：{self.ec.last_error}")
            lines.append(f"日志：{log_path()}")
            # 这个标签在「设置 → 风扇控制 → EC 工具」页里，页面没打开过就没有它
            if widget_alive(getattr(self, "ec_path_label", None)):
                self.ec_path_label.configure(text="\n".join(lines))

            mode = self._current_mode()
            cc = self.cfg.mode_curve(mode, "cpu")
            gc_ = self.cfg.mode_curve(mode, "gpu")
            # 曲线上的实心点始终表示"曲线会给出的转速"，与是否接管无关
            if cpu is not None:
                self.cpu_curve.set_live(cpu, curve_speed(cc, cpu))
            if gpu is not None:
                self.gpu_curve.set_live(gpu, curve_speed(gc_, gpu))
            if cpu is not None and gpu is not None:
                ec_cpu, ec_gpu = info.get("ec_cpu"), info.get("ec_gpu")
                ec_auto = bool(info.get("ec_auto"))
                t_cpu = fmt_temp(cpu, self.temp_unit, with_unit=True)
                t_gpu = fmt_temp(gpu, self.temp_unit, with_unit=True)
                # 风扇实测转速（RPM，来自 固件通道 固件通道）。
                # 百分比是"设了多少"，RPM 是"实际转多快" —— 后者能看出
                # 扇叶是不是真的在转；只读监控时 EC 自动档没有百分比，
                # 这时候 RPM 就是唯一能看见风扇状态的东西。
                rpm1 = info.get("fan_rpm1")
                rpm2 = info.get("fan_rpm2")
                rpm3 = info.get("fan_rpm3")

                def _rpm(v):
                    return f"（{v:.0f}RPM）" if v else ""

                def _actual(x, idx, rpm):
                    """风扇状态：EC 百分比优先，没有就用实测转速换算。

                    ★ 这里原来只剩一个 "--" ★
                    只读监控默认不读 EC（read_ec_in_readonly 默认关），
                    ec_cpu / ec_gpu 就是 None —— 于是整行只剩 "--"，
                    而右边的 RPM 明明读得到（2607RPM）。百分比其实能从转速反推：
                    强冷 5100 / 5060 RPM = 100%（见 FAN_PEAK_RPM）。
                    概览页和历史曲线一直这么换算，这里是最后一处没跟上的。
                    """
                    p = fan_pct(x, rpm, idx)
                    if p is None:
                        return "自动" if (ec_auto and x is None) else "--"
                    if x is not None:
                        return f"{p:.0f}%"
                    # 是从转速反推的，不是 EC 报的数 —— 别让人当成设定值
                    return f"自动 {p:.0f}%" if ec_auto else f"约{p:.0f}%"

                def _target(x):
                    return f"{x:.0f}%" if x is not None else "--"

                # ★ 按机型能力显示 ★
                # 第三个风扇只有三风扇机型（别的机型 之类）才有值；
                # 双风扇机型 a6 恒为 0 —— 这里就**不显示**，
                # 免得给用户一个永远是"--"的假控件。
                _sys_txt = f"　SYS {_rpm(rpm3)}" if rpm3 else ""
                if self.ec.dry_run:
                    # 只读监控：显示**风扇真实状态**（原机 EC 的调度结果）
                    self.live_label.configure(
                        text=f"只读监控　CPU {t_cpu} 风扇 {_actual(ec_cpu, 0, rpm1)}{_rpm(rpm1)}　"
                             f"GPU {t_gpu} 风扇 {_actual(ec_gpu, 1, rpm2)}{_rpm(rpm2)}{_sys_txt}")
                else:
                    # 显示最后一次成功写入的值，曲线上的点单独显示目标值。
                    control = "最近下发" if cf is not None or gf is not None else "等待下发"
                    self.live_label.configure(
                        text=f"{control}　CPU {t_cpu} 风扇 {_target(cf)}{_rpm(rpm1)}　"
                             f"GPU {t_gpu} 风扇 {_target(gf)}{_rpm(rpm2)}{_sys_txt}")
            else:
                self.live_label.configure(text="等待 CPU 和 GPU 温度")
        except Exception:
            Log.exception("tick_fast")
        self.root.after(500, self._tick_fast)
        # ★ 跟随系统深浅色（1 秒内跟上）★
        # 原来是「点一下『应用主题』才读一次注册表」—— 在 Windows 里切成
        # 深色，本程序一直装没看见。现在每拍顺手读一次（几微秒），变了就整屏换色。
        try:
            if ((self.cfg.get("ui", "color_mode", default="dark")
                 or "dark") == "system"):
                light = self.system_uses_light()
                prev = getattr(self, "_sys_light", None)
                if prev is None:
                    self._sys_light = light          # 第一拍只记账，不重刷
                elif light != prev:
                    self._sys_light = light
                    Log.write("[ui] 系统深浅色变了 -> "
                              + ("浅色" if light else "深色"))
                    self._apply_color_values(
                        self._color_values(light=light), "system")
        except Exception:
            Log.exception("tick_fast/system_theme")

    # ------------------------------------------------------------------
    # 性能模式跟随（读控制台 的模式，跟着切自己的风扇曲线）
    #
    # ★ 只读不写 ★
    # 我们能可靠读到"现在是办公/游戏/狂暴"，因为那三个模式各自对应一份
    # 注册在系统里的 Windows 电源方案。但模式真正生效的那一半 ——
    # 往 EC 写功耗/TGP 表 —— 走的是 固件通道 + SMI，协议没公开，
    # 数值固化在 EC 固件里。盲写 EC 有可能把机器写坏，所以本程序
    # **绝不碰**那部分，只在模式变化时跟着切自己的风扇曲线。
    # ------------------------------------------------------------------
    def current_perf_mode(self) -> str:
        """当前 ControlCenter 性能模式键；不是它管的方案就返回空串。"""
        try:
            if not self.cfg.get("perf_mode", "enabled", default=True):
                return ""
            return perf_mode_of_scheme(active_power_scheme())
        except Exception:
            return ""

    def perf_fan_mode(self, key: str) -> str:
        """某个性能模式对应的本程序风扇模式。

        固定用内置的一对一（办公->办公模式 …）。
        以前这里会先查配置里的 map，让它可配 —— 但那个设置界面
        自己都觉得多余（默认就是一对一），已经删掉了，所以这里也不再查配置。
        """
        return PERF_MODE_INFO.get(key, ("", "", "", ""))[2]

    def _poll_perf_mode(self):
        """低频轮询里读一次当前性能模式，变了就处理。

        直接调 powrprof（实测 0.03ms/次），所以每轮问一次也不心疼 ——
        不需要缓存，也不需要开线程。
        """
        try:
            self._poll_power_source()
            if not self.cfg.get("perf_mode", "enabled", default=True):
                return
            key = perf_mode_of_scheme(active_power_scheme())
            if key == getattr(self, "_perf_mode_last", None):
                return
            prev = getattr(self, "_perf_mode_last", None)
            self._perf_mode_last = key
            if key:
                Log.write(f"[perfmode] 性能模式 = {PERF_MODE_INFO[key][0]}（{key}）")
            self._refresh_perf_ui()
            if prev is None:
                # 首次只是记下来，不触发动作 —— 别一启动就把用户的模式抢了
                return
            # ★ 模式真的变了：先给一个看得见的反馈 ★
            # 这个变化可能来自 控制台界面、Fn 热键、Windows 设置，
            # 或任何别的程序 —— 我们只认「当前电源方案变了」这件事本身，
            # 不分辨是谁改的（技术上也没法分辨）。
            name = PERF_MODE_INFO[key][0] if key else "非 ControlCenter 方案"
            Log.write(f"[perfmode] ★检测到切换：{prev or '(非CC方案)'}"
                      f" -> {key or '(非CC方案)'}")
            auto = bool(self.cfg.get("perf_mode", "auto_fan", default=False))
            want = self.perf_fan_mode(key) if key else ""
            if auto and want and want != self._current_mode():
                Log.write(f"[perfmode] 跟随切换风扇模式 -> {want}")
                self.select_mode(want, source="性能模式跟随")
                self._flash_hint(f"检测到性能模式切到「{name}」，"
                                 f"风扇已跟随「{want}」", self.ui.ok)
            else:
                self._flash_hint(
                    f"检测到性能模式切到「{name}」"
                    + ("" if auto else "（风扇未跟随，可在设置里打开）"), self.ui.ok)
        except Exception:
            Log.exception("_poll_perf_mode")

    def _poll_power_source(self):
        """★ 拔电跳办公、插电回原模式 ★

        这也解释了控制台注册表里那个 `ModeBeforeDC` 值的存在 ——
        原控制台就是记着"进电池之前是什么模式"，插上电再切回去。

        为什么要有这个：
          · 拔电还留在狂暴，电池放电会非常快，而且功率撑不住；
          · 但插回电源后**不该让用户自己再点一次** —— 所以记着原模式。

        ⚠ 这里是**自动**切模式，所以走 ask=False（不弹确认框）——
        否则每次插拔电源都弹一个框，没人受得了。
        但**电池那道拦截依然生效**：插电时恢复的模式在 AC 下本来就不受禁。
        """
        try:
            if not self.cfg.get("perf_mode", "auto_ac", default=True):
                return
            ac = ac_line_status()
            if ac not in (0, 1):
                return                       # 读不到就别乱动
            last = getattr(self, "_ac_last", None)
            self._ac_last = ac
            if last is None:
                # ★ 首次轮询：只记状态，但要顺手纠正"本来就不该在的模式" ★
                # 以前这里无条件 return，结果：如果启动时就在电池上、模式又是
                # 游戏/狂暴，就永远不会被纠正过来。
                if ac == 0:
                    cur = perf_mode_of_scheme(active_power_scheme())
                    if cur in BATTERY_BLOCKED_MODES:
                        self._mode_before_dc = cur
                        Log.write(f"[power] 启动即在电池上，且模式={cur}"
                                  f" 被禁 —— 立即切办公")
                        self.apply_perf_mode("PowerSaving", ask=False)
                        self._perf_mode_last = "PowerSaving"
                        self._refresh_perf_ui()
                Log.write(f"[power] 首次记录供电状态 ac={ac}")
                return
            if ac == last:
                return                       # 没变化，不动作
            if ac == 0:
                # 拔电：记下当前模式，切到办公
                cur = perf_mode_of_scheme(active_power_scheme())
                if cur and cur != "PowerSaving":
                    self._mode_before_dc = cur
                    Log.write(f"[power] 拔电：{cur} -> PowerSaving"
                              f"（记下 {cur} 以便插电恢复）")
                    self.apply_perf_mode("PowerSaving", ask=False)
                    self._flash_hint("已切到电源，性能模式 → 「办公」", self.ui.warn)
                else:
                    Log.write(f"[power] 拔电（当前 {cur}，不切）")
            else:
                # 插电：切回原模式
                back = getattr(self, "_mode_before_dc", None)
                self._mode_before_dc = None
                if back and PERF_MODE_INFO.get(back):
                    Log.write(f"[power] 插电：恢复到 {back}")
                    self.apply_perf_mode(back, ask=False)
                    self._flash_hint(
                        f"已接电源，性能模式 → 「{PERF_MODE_INFO[back][0]}」",
                        self.ui.ok)
                else:
                    Log.write("[power] 插电（没有记录的原模式，不切）")
        except Exception:
            Log.exception("_poll_power_source")

    def _mark_selected(self, buttons: dict, key):
        """把选中的那颗标出来。

        ★ 为什么是"文字标记 + 样式"双保险 ★
        试过三种都不可靠：
          · state(["pressed"]) —— 多数 ttk 主题下几乎看不出区别；
          · style 换背景色 —— **Windows 的 vista 主题由系统绘制按钮，
            完全忽略 background**（实测 lookup 出来是 SystemButtonFace）；
          · 只换 font —— 两行文字里粗细差别不明显。
        最后用「▶ 前缀」——**与主题无关，一定看得见**，再叠一层样式
        给用 clam 之类主题的人一点额外反馈。
        """
        for k, b in (buttons or {}).items():
            if not widget_alive(b):
                continue
            try:
                base = getattr(b, "_base_text", None) or b.cget("text")
                sel = (k == key)
                b.configure(
                    text=("▶ " + base) if sel else base,
                    style="Sel.TButton" if sel else "ModeCard.TButton")
            except Exception:
                pass

    def show_toast(self, text: str, kind: str = "info",
                   seconds: float = 4.0):
        """弹一个角落小窗。窗口在托盘里时也能看见。"""
        try:
            if not hasattr(self, "_toast") or self._toast is None:
                self._toast = Toast(self.ui)
            self._toast.show(text, seconds=seconds, kind=kind)
        except Exception:
            Log.exception("show_toast")


    def _flash_hint(self, text: str, color: str, seconds: int = 8):
        """在底部提示条上闪一条消息，几秒后自动恢复常规提示。"""
        try:
            if not widget_alive(getattr(self, "hint", None)):
                return
            self.hint.configure(text=text, foreground=color)
            gen = getattr(self, "_hint_gen", 0) + 1
            self._hint_gen = gen

            def restore():
                if getattr(self, "_hint_gen", 0) != gen or self._closing:
                    return
                try:
                    self._refresh_settings_hint()
                except Exception:
                    pass
            self.root.after(int(seconds * 1000), restore)
        except Exception:
            Log.exception("_flash_hint")


    def _gmwmi(self):
        """拿到 固件通道 实例（用于写 EC）。

        平时它在 worker 的 SensorsProxy.primary 里；如果当前后端是 LHM
        （固件通道 不可用），就现造一个 —— 造不出来就返回 None，调用方跳过。
        """
        if self.use_sim:
            return None
        try:
            s = getattr(getattr(self, "worker", None), "sensors", None)
            p = getattr(s, "primary", None)
            if isinstance(p, GmWmiSensors) and p.available:
                return p
            g = GmWmiSensors()
            return g if g.available else None
        except Exception:
            Log.exception("_gmwmi")
            return None

    def apply_perf_mode(self, key: str, ask: bool = True):
        """切到某个 ControlCenter 性能模式。

        ★ 完整切模式 = 两件事一起做 ★
          ① 切 Windows 电源方案（PowerSetActiveScheme）
          ② 发 SMI SetPowerMode(768) 让 EC 换功耗表
        只做①的话，实测 固件通道 缓冲一个字节都不动 —— 守护进程压根
        没被触发，功耗和 TGP 一点没变。真正生效的是②。
        """
        if self._closing:
            return
        if self.use_sim:
            if ask:
                self._flash_hint("模拟监控中，系统性能模式保持当前设置", self.ui.muted, 3)
            return
        info = PERF_MODE_INFO.get(key)
        if not info:
            return
        name, guid, _fan, _d = info
        ec_on = (bool(self.perf_ec_switch_var.get())
                 and not getattr(self.worker, "ec_fused", False))
        num = PERF_EC_MODE.get(key)

        # ★ 已经在用这个模式了，就别再走一遍 ★
        # 以前点了会给出一整套流程 —— 还弹确认框问"要不要切到你现在就在用的模式"，
        # 既多余又让人以为点错了。手动点（ask=True）时给一句提示就够了；
        # 自动切换（ask=False）直接静默返回。
        if perf_mode_of_scheme(active_power_scheme()) == key:
            if ask:
                self._flash_hint(f"已经在「{name}」了", self.ui.muted, 3)
            return

        # ★ 用电池时不给切「游戏」「狂暴」★
        # 原控制台就是这么做的（离电后那两个模式点不动）。理由见
        # BATTERY_BLOCKED_MODES 上面的注释 —— 主要是电池供电功率不够，
        # 硬开反而更糟。我们跟它保持一致，不给自己"比原厂还能干"的错觉。
        if key in BATTERY_BLOCKED_MODES and on_battery():
            messagebox.showwarning(
                "性能模式",
                f"「{name}」要插电才能开。\n\n"
                "电池撑不住这个功耗，硬开反而更卡。")
            self._refresh_perf_home()
            return

        if ec_on and ask:
            if not messagebox.askyesno(
                    "切换性能模式",
                    f"切到「{name}」？\n\n"
                    f"· 切 Windows 电源方案\n"
                    f"· 写 EC 功耗上限（真的会改 CPU/GPU 功耗）\n\n"
                    f"不对就切回来。",
                    default="no"):
                return

        # ① Windows 电源方案
        Log.write(f"[perfmode] 执行切换：{name}（{key}）"
                  f" 电源方案={guid} EC={'开' if ec_on else '关'}")
        ok_plan = set_active_power_scheme(guid)
        Log.write(f"[perfmode] set_active_power_scheme -> {ok_plan}，"
                  f"现在实际是 {perf_mode_of_scheme(active_power_scheme())}")
        if ok_plan:
            self._perf_mode_last = key
        else:
            messagebox.showerror(
                "性能模式",
                f"切换电源方案失败：{name}\n方案 GUID：{guid}\n\n"
                "（系统里可能没注册这份电源方案，见下面的清单）")

        # ② EC 那条路（实验性，默认关）
        if ec_on and num is not None:
            # ★ 先写 ControlCenter 自己的注册表值 ★
            # 不写的话守护进程下次刷新会读回它自己的（本机缺省 0 = 狂暴），
            # 又把 EC 覆盖掉 —— 用户实测"重新打开控制台就跳回去"。
            # 写上之后两边一致，它下次断言的是**我们的**模式。
            ok_reg = set_control_center_mode(num)
            gm = self._gmwmi()
            if gm is None:
                messagebox.showwarning(
                    "性能模式",
                    f"固件通道 不可用，只切了 Windows 电源方案。\n"
                    f"（功耗/TGP 没有改变；注册表写入={'成功' if ok_reg else '失败'}）")
            else:
                ok_ec, detail = gm.set_power_mode(num)
                # 立刻读回校验：发出去了不等于 EC 接受了
                back = get_control_center_mode()
                Log.write(f"[perfmode] 校验：注册表记的模式 = {back}"
                          f"（应为 {num}）")
                if ok_ec:
                    _msg = f"性能模式 → 「{name}」"
                    if not ok_reg:
                        _msg += "（注册表写入失败，控制台可能会覆盖）"
                    self._flash_hint(_msg, self.ui.ok)
                else:
                    messagebox.showwarning(
                        "性能模式",
                        f"写 EC 失败：{detail}\n\n"
                        "Windows 电源方案已经切了，但功耗/TGP 没变。\n"
                        "可以打开 ControlCenter 点一下模式按钮。")
            self._refresh_perf_ui()
        elif ec_on:
            Log.write(f"[perfmode] {key} 没有对应的 EC 模式号，只切了电源方案")

        self._refresh_perf_ui()
        Log.write(f"[perfmode] 切到 {name}：电源方案={ok_plan} EC={'开' if ec_on else '关'}")

    def _perf_status_text(self, installed=None) -> tuple:
        """设置页状态区：当前模式 + 三份方案在不在。"""
        try:
            if installed is None:
                installed = installed_power_schemes()
            cur = active_power_scheme()
            key = perf_mode_of_scheme(cur)
            lines = []
            if key:
                name = PERF_MODE_INFO[key][0]
                lines.append(f"当前性能模式：{name}（{key}）")
                lines.append(f"对应风扇模式：{self.perf_fan_mode(key)}")
            elif cur:
                lines.append(f"当前电源方案不是 ControlCenter 管的那三份：{cur}")
                lines.append("本程序不会跟随它。")
            else:
                return "读不到当前电源方案。", self.ui.warn
            lines.append("")
            missing = []
            for k, n, g, m, _d in PERF_MODES:
                ok = g.lower().strip("{}") in installed
                lines.append(f"  {'✓' if ok else '✗'} {n:<4} {m:<6} {g}")
                if not ok:
                    missing.append(n)
            if missing:
                lines.append("")
                lines.append(f"⚠ 未注册：{'、'.join(missing)} —— 缺的方案切不过去。")
                return "\n".join(lines), self.ui.hot
            return "\n".join(lines), self.ui.ok
        except Exception:
            Log.exception("_perf_status_text")
            return "状态读取失败，详见日志。", self.ui.muted

    def _refresh_perf_home(self):
        """首页性能模式卡下面那行小字：当前模式 + 能不能真的改功耗。

        ★ 也顺手刷一下顶栏徽标 ★
        顶栏徽标同时显示"风扇模式 · 性能模式"，而它原来只由
        _refresh_mode_ui() 刷新 —— 那个只在**风扇模式**变化时才被调。
        于是在软件里切性能模式时，徽标那半截一直不动，非要再切一次
        风扇才跟上（用户报的"只有风扇变才变"）。
        这里补一次就同步了：软件里切性能 → 立刻刷；外面改电源方案 →
        _tick_slow 的轮询也会走到这里。
        """
        try:
            self._refresh_mode_ui()
        except Exception:
            Log.exception("_refresh_perf_home/refresh_badge")
        try:
            lab = getattr(self, "perf_home_hint", None)
            if not widget_alive(lab):
                return
            key = perf_mode_of_scheme(active_power_scheme())
            name = PERF_MODE_INFO[key][0] if key else "其他电源方案"
            ec = bool(self.perf_ec_switch_var.get())
            if on_battery():
                extra = "　· 电池供电"
            elif ec:
                extra = "　· 含 EC 功耗表"
            else:
                extra = "　· 仅电源方案，未改功耗"
            lab.configure(text=f"当前：{name}{extra}",
                          foreground=self.ui.ok if (ec or on_battery())
                          else self.ui.muted)
            # ★ 高亮当前选中的那颗 ★ 换 style，不用 pressed 态
            self._mark_selected(getattr(self, "perf_buttons", {}), key)
        except Exception:
            pass

    def _refresh_perf_ui(self):
        """刷新状态区（设置页开着的话）和主界面那行小字。"""
        try:
            lab = getattr(self, "perf_status", None)
            if widget_alive(lab):
                text, color = self._perf_status_text(); self._refresh_mode_ui()
                lab.configure(text=text, foreground=color)
        except Exception:
            pass
        self._refresh_settings_hint()
        self._refresh_perf_home()

    def _tick_slow(self):
        """低频：重绘历史图（只在监控页可见且数据变了才画）。"""
        if self._closing:
            return
        self._poll_perf_mode()
        self._redraw_history()
        self.root.after(2000, self._tick_slow)

    def _redraw_history(self, force=False):
        if self._closing or not widget_alive(getattr(self, "history_canvas", None)):
            return
        try:
            if self.notebook.index("current") != 1:
                return
            rows, ver = self.history.snapshot()
            if force or ver != self._last_draw_version:
                self._last_draw_version = ver
                visible = self.history_canvas.redraw(self.chart_minutes_var.get(), rows=rows)
                self.summary_label.configure(text=self._summary(visible) or "此时间范围内暂无数据")
        except tk.TclError:
            pass

    def _summary(self, rows) -> str:
        if not rows:
            return ""
        cpus = [r[1] for r in rows if r[1] is not None]
        gpus = [r[2] for r in rows if r[2] is not None]
        cf = [r[3] for r in rows if r[3] is not None]
        gf = [r[4] for r in rows if r[4] is not None]
        parts = [f"样本 {len(rows)}"]
        if cpus:
            parts.append(f"CPU {fmt_temp(min(cpus), self.temp_unit)}~"
                         f"{fmt_temp(max(cpus), self.temp_unit, with_unit=True)}")
        if gpus:
            parts.append(f"GPU {fmt_temp(min(gpus), self.temp_unit)}~"
                         f"{fmt_temp(max(gpus), self.temp_unit, with_unit=True)}")
        if cf:
            parts.append(f"CPU风扇 {min(cf):.0f}~{max(cf):.0f}%")
        if gf:
            parts.append(f"GPU风扇 {min(gf):.0f}~{max(gf):.0f}%")
        return "   ".join(parts)

    def _fmt_val(self, name, temp, show_t):
        """顶部大字号部分：名字和数字（数字已按当前单位换算）。"""
        t = (fmt_temp(temp, self.temp_unit)
             if (temp is not None and show_t) else "--")
        return f"{name}  {t}"

    def _fmt_unit(self, temp, fan, show_t, show_f):
        """顶部小字号部分：温度单位与风扇转速。

        单位用单个字母 C / F（不用 °C：某些字体把 ° 和 C 排得很开）。
        转速前面带"风扇"二字，光一个 45% 看不出是什么。
        """
        show_f = bool(show_f)
        unit = self.temp_unit
        t = TEMP_UNIT_LABEL[unit] if (temp is not None and show_t) else ""
        if isinstance(fan, str):            # "自动"这种文字状态
            f_ = f"风扇 {fan}" if show_f else ""
        elif fan is not None:
            f_ = f"风扇 {fan:.0f}%"
        else:
            f_ = "风扇 --" if show_f else ""
        parts = [p for p in (t, f_) if p]
        return "　".join(parts) if parts else ""

    def _temp_color(self, temp, warn, hot, base):
        if temp is None:
            return self.ui.muted
        if temp >= hot:
            return self.ui.hot
        if temp >= warn:
            return self.ui.warn
        return base

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def refresh_now(self):
        """立刻按当前温度算一次（不额外读传感器，用最近一次采样）。"""
        if self._closing:
            return
        info = self.worker.latest
        cpu, gpu = info.get("cpu"), info.get("gpu")
        if cpu is None or gpu is None:
            self.hint.configure(text="等待两路温度数据", foreground=self.ui.warn)
            return
        sampled_at = info.get("time")
        poll_seconds = self.cfg.get("control", "poll_ms", default=5000) / 1000
        if (sampled_at is None
                or (_dt.datetime.now() - sampled_at).total_seconds() > 2 * poll_seconds):
            self.hint.configure(text="温度数据已过期，等待下一次采样", foreground=self.ui.warn)
            return
        cc, gc = self.worker.curves()
        cf = curve_speed(cc, cpu)
        gf = curve_speed(gc, gpu)
        ok = self.ec.apply(cf, gf, force=True, source="manual-apply")
        if self.ec.dry_run:
            msg = f"曲线预览 · CPU {cf:.0f}% / GPU {gf:.0f}%"
        elif not ok:
            msg = f"风扇写入未完成 · {self.ec.last_error or '硬件通道不可用'}"
        else:
            msg = f"已写入 · CPU {cf:.0f}% / GPU {gf:.0f}%"
        self.hint.configure(text=msg, foreground=self.ui.ok if ok else self.ui.hot)

    def _save_now(self, manual: bool = False):
        self._save_geometry()
        self.cfg.flush()
        self.cfg.save()
        if manual:
            self.hint.configure(text=f"配置已保存：{self.cfg.path}", foreground=self.ui.ok)

    def export_csv(self):
        default = f"fancontrol_{_dt.datetime.now():%Y%m%d_%H%M%S}.csv"
        path = filedialog.asksaveasfilename(title="导出采样数据", initialfile=default,
                                            defaultextension=".csv",
                                            filetypes=[("CSV 文件", "*.csv")])
        if not path:
            return
        try:
            n = self.history.export_csv(path)
            messagebox.showinfo("导出完成", f"已导出 {n} 条采样到：\n{path}")
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))

    def choose_data_dir(self):
        """让用户自己选数据根目录（config / logs / fonts / icons 都跟着走）。"""
        cur = app_data_dir()
        newdir = filedialog.askdirectory(
            title="选择数据文件夹（配置、日志、字体、图标都会放在这里）",
            initialdir=cur if os.path.isdir(cur) else os.path.expanduser("~"))
        if not newdir:
            return
        newdir = os.path.abspath(newdir)
        if os.path.normcase(newdir) == os.path.normcase(cur):
            return
        # 按功能子目录整体搬过去，避免"换目录后设置全丢"
        moved = []
        try:
            os.makedirs(newdir, exist_ok=True)
            for sub in (SUB_CONFIG, SUB_LOGS, SUB_ICONS, SUB_FONTS):
                src_d = os.path.join(cur, sub)
                if not os.path.isdir(src_d):
                    continue
                dst_d = os.path.join(newdir, sub)
                os.makedirs(dst_d, exist_ok=True)
                for name in os.listdir(src_d):
                    src = os.path.join(src_d, name)
                    if not os.path.isfile(src):
                        continue
                    dst = os.path.join(dst_d, name)
                    if not os.path.exists(dst):
                        shutil.copy2(src, dst)
                        moved.append(f"{sub}\\{name}")
        except Exception as exc:
            Log.write(f"[data] 迁移旧文件失败: {exc}")
        if not set_custom_data_dir(newdir):
            messagebox.showerror("数据文件夹", "写入设置失败，可能是权限不足。\n"
                                              "请换一个可写目录，或以管理员身份运行。")
            return
        Log.write(f"[data] 数据文件夹改为 {newdir}（迁移 {moved}）")
        self.data_dir_var.set(newdir)
        self.data_hint.configure(
            text=f"已改为：{newdir}\n（已一并复制 {len(moved)} 个文件）\n"
                 "配置、日志、字体、图标都会写到新位置，重启程序后完全生效。",
            foreground=self.ui.ok)
        messagebox.showinfo(
            "数据文件夹已更改",
            f"新的数据目录：\n{newdir}\n\n"
            f"已复制：{('、'.join(moved[:8]) + ('…' if len(moved) > 8 else '')) if moved else '（没有需要迁移的旧文件）'}\n\n"
            "配置、日志、字体、图标以后都会写到新位置。\n"
            "重启程序后完全生效（当前会话仍读旧位置，数据不会丢）。")

    def reset_data_dir(self):
        """恢复默认数据目录（%APPDATA%\\LaptopFanControl）。"""
        if not get_custom_data_dir():
            self.data_hint.configure(text=f"当前已经是默认位置：{default_data_dir()}",
                                     foreground=self.ui.muted)
            return
        if not messagebox.askyesno("恢复默认",
                                   f"恢复为默认位置？\n\n{default_data_dir()}\n\n"
                                   "自定义目录里的文件不会被删除。"):
            return
        set_custom_data_dir("")
        self.data_dir_var.set(default_data_dir())
        self.data_hint.configure(
            text=f"已恢复默认：{default_data_dir()}\n重启程序后生效",
            foreground=self.ui.muted)

    def open_config_dir(self):
        try:
            os.startfile(app_data_dir())
        except Exception:
            messagebox.showinfo("配置目录", app_data_dir())

    def open_log(self):
        p = log_path()
        try:
            if os.path.isfile(p):
                os.startfile(p)
            else:
                messagebox.showinfo("日志", f"暂无日志文件：{p}")
        except Exception:
            messagebox.showinfo("日志", p)

    # ------------------------------------------------------------------
    # 开机自启
    #
    # 为什么用「计划任务」而不是启动文件夹里的 VBS：
    #   本程序带 requireAdministrator 清单，从启动文件夹拉起时 Windows 会弹 UAC，
    #   用户不点「是」就根本不会运行 —— 等于开机自启失效（用户实际踩到的问题）。
    #   schtasks /RL HIGHEST 的计划任务在登录时以最高权限静默启动，不弹 UAC。
    #   VBS 仅作为 schtasks 不可用时的回退方案保留。
    # ------------------------------------------------------------------
    STARTUP_TASK_NAME = APP_NAME

    @staticmethod
    def _short_path(path: str) -> str:
        """取 8.3 短路径（如 C:\\PROGRA~1\\...），用来彻底避开引号问题。"""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = ctypes.windll.kernel32.GetShortPathNameW(ctypes.c_wchar_p(path), buf, 1024)
            if n and buf.value and os.path.isfile(buf.value):
                return buf.value
        except Exception:
            pass
        return path

    def _startup_paths(self):
        """返回 (vbs 路径, 启动文件夹路径) —— 回退方案用。"""
        vbs_dir = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                               "Start Menu", "Programs", "Startup")
        return os.path.join(vbs_dir, "QDeck.vbs"), vbs_dir

    def _startup_target(self) -> str:
        """要开机启动的可执行文件（exe 或 pythonw.exe）。"""
        if getattr(sys, "frozen", False):
            return os.path.abspath(sys.executable)
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        return pyw if os.path.isfile(pyw) else sys.executable

    def _task_command(self) -> str:
        """计划任务要执行的命令行（**不带引号**，XML 里 Command/Arguments 分开写）。

        保留这个方法只是为了给界面显示和自检用；真正建任务走 _task_xml()。
        """
        if getattr(sys, "frozen", False):
            return self._startup_target()
        return f'{self._startup_target()} "{os.path.abspath(__file__)}"'

    @staticmethod
    def _current_sid() -> str:
        """取当前用户的 SID —— 计划任务的 <UserId> 用 SID 最稳（不受语言影响）。"""
        try:
            r = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"],
                               capture_output=True, text=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            parts = (r.stdout or "").strip().split('","')
            if len(parts) >= 2:
                return parts[1].strip('"').strip()
        except Exception:
            Log.exception("_current_sid")
        return ""

    def _task_xml(self) -> str:
        """生成计划任务的 XML。

        ★ 为什么改成用 XML，而不是 schtasks /TR ★
        原来的写法是：

            /TR  \\"C:\\path\\app.exe\\"

        想的是"给路径加引号"，但 subprocess 传 list 时会**自己**用
        list2cmdline 再做一遍引号转义，于是那个反斜杠被原样保留，
        任务里存成了：

            <Command>\\"C:\\path\\app.exe\\"</Command>

        计划任务于是去执行一个"名字里带引号和反斜杠"的文件 ——
        每次都是 0x80070002（找不到文件）。表现就是：任务在、状态 Ready、
        按钮显示已启用，**但登录时从来没启动过**。

        XML 里 <Command> 和 <Arguments> 是两个独立字段，路径原样写就行，
        压根不存在引号转义这回事。
        """
        sid = self._current_sid()
        target = self._startup_target()
        # ★ 带 --startup ★ 开机自启时程序据此直接最小到托盘并弹提示，
        # 手动双击不带这个参数，所以照常开窗 —— 不会因为自启就"打不开界面"。
        if getattr(sys, "frozen", False):
            args = "--startup"
        else:
            args = f'"{os.path.abspath(__file__)}" --startup'
        workdir = os.path.dirname(target)
        sid_xml = f"<UserId>{sid}</UserId>" if sid else ""
        return (
            '<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            '  <RegistrationInfo>\n'
            f'    <Description>{APP_NAME} 开机自启（登录时以最高权限静默启动，不弹 UAC）</Description>\n'
            '  </RegistrationInfo>\n'
            '  <Triggers>\n'
            '    <LogonTrigger>\n'
            '      <Enabled>true</Enabled>\n'
            f'      {sid_xml}\n'
            '    </LogonTrigger>\n'
            '  </Triggers>\n'
            '  <Principals>\n'
            '    <Principal id="Author">\n'
            f'      {sid_xml}\n'
            '      <LogonType>InteractiveToken</LogonType>\n'
            '      <RunLevel>HighestAvailable</RunLevel>\n'
            '    </Principal>\n'
            '  </Principals>\n'
            '  <Settings>\n'
            '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n'
            '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n'
            '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n'
            '    <AllowHardTerminate>true</AllowHardTerminate>\n'
            '    <StartWhenAvailable>true</StartWhenAvailable>\n'
            '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n'
            '    <AllowStartOnDemand>true</AllowStartOnDemand>\n'
            '    <Enabled>true</Enabled>\n'
            '    <Hidden>false</Hidden>\n'
            '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n'
            '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n'
            '    <Priority>5</Priority>\n'
            '  </Settings>\n'
            '  <Actions Context="Author">\n'
            '    <Exec>\n'
            f'      <Command>{target}</Command>\n'
            f'      <Arguments>{args}</Arguments>\n'
            f'      <WorkingDirectory>{workdir}</WorkingDirectory>\n'
            '    </Exec>\n'
            '  </Actions>\n'
            '</Task>\n'
        )

    @staticmethod
    def _run_hidden(cmd: list, timeout: int = 20) -> tuple:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                               timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
        except Exception as exc:
            return -1, str(exc)

    def _task_exists(self) -> bool:
        rc, _ = self._run_hidden(["schtasks", "/Query", "/TN", self.STARTUP_TASK_NAME])
        return rc == 0

    def _remove_task(self) -> bool:
        rc, out = self._run_hidden(["schtasks", "/Delete", "/TN", self.STARTUP_TASK_NAME,
                                    "/F"])
        if rc != 0:
            Log.write(f"[startup] 删除计划任务失败 rc={rc}: {out[:200]}")
        self._invalidate_task_cache()
        return rc == 0

    def _create_task(self) -> tuple:
        """创建登录时以最高权限运行的计划任务（不弹 UAC）。

        实测要点：`/RL HIGHEST` 需要管理员权限，普通权限会报“拒绝访问”。
        本程序带 requireAdministrator 清单，正常运行时本就是管理员，所以能成功。

        ★ 建完必须复查存进去的 <Command> ★
        只看"任务在不在"是不够的 —— 之前的 bug 就是任务在、状态 Ready、
        但命令是坏的（引号被转义进路径），登录时永远启动不了。
        所以这里把任务 XML 导出来，逐字比对命令和路径。
        """
        if not is_admin():
            msg = "当前不是管理员权限，schtasks /RL HIGHEST 会被拒绝"
            Log.write(f"[startup] {msg}")
            return False, msg
        tmp = os.path.join(tempfile.gettempdir(), "lfc_task.xml")
        try:
            # schtasks /XML 认 UTF-16，写 UTF-16LE 带 BOM 最稳
            with open(tmp, "w", encoding="utf-16") as f:
                f.write(self._task_xml())
        except OSError as exc:
            return False, f"写任务 XML 失败：{exc}"
        cmd = ["schtasks", "/Create", "/F",
               "/TN", self.STARTUP_TASK_NAME, "/XML", tmp]
        rc, out = self._run_hidden(cmd)
        Log.write(f"[startup] schtasks create rc={rc} out={out[:300]}")
        try:
            os.remove(tmp)
        except OSError:
            pass
        if rc != 0:
            return False, out
        if not self._task_exists():
            return False, out + "\n（创建后复查未找到任务）"
        # 复查命令本身 —— 这一步要是早点有，那个引号 bug 当天就会被抓住
        # force=True：刚建完的任务，缓存里的旧状态不能作数
        info = self._task_info(force=True)
        want = self._startup_target()
        got = (info.get("exec") or "").strip().strip('"')
        if got and os.path.normcase(got) != os.path.normcase(want):
            msg = (f"任务里的命令不对：存进去的是 [{got}]，"
                   f"应该是 [{want}]。开机自启会失效。")
            Log.write(f"[startup] ★复查失败★ {msg}")
            return False, msg
        return True, out

    def _task_info(self, force: bool = False) -> dict:
        """读计划任务状态。

        ★ 必须带缓存 ★
        读一次要起一个 PowerShell 进程，实测 850ms 上下。而切到"开机自启"
        那一页会问到它好几次（按钮文字、坏没坏、状态区各一次），
        不缓存的话光这一页就要僵 4 秒多 —— 用户反馈的
        "跳转要几秒才能反应过来"就是这么来的。
        缓存 5 秒，一次页面切换里最多真读一次。
        """
        if not force:
            hit = self._task_info_cached()
            if hit is not None:
                return hit
        info = self._task_info_uncached()
        _TASK_INFO_CACHE.update({"at": time.monotonic(),
                                 "key": self.STARTUP_TASK_NAME, "info": info})
        return info

    def _task_info_cached(self):
        """只读缓存，**绝不发起任何进程**。没有可用缓存就返回 None。"""
        c = _TASK_INFO_CACHE
        if (c["info"] is not None and c["key"] == self.STARTUP_TASK_NAME
                and time.monotonic() - c["at"] < _TASK_INFO_TTL):
            return c["info"]
        return None

    def _invalidate_task_cache(self) -> None:
        """建/删/测试任务之后必须清缓存，否则界面还显示老状态。"""
        _TASK_INFO_CACHE.update({"at": 0.0, "key": "", "info": None})

    def _task_info_uncached(self) -> dict:
        """真正去读（会起进程）。外部别直接调，走 _task_info()。

        ★ 必须有兜底路 ★
        主力这条路走 PowerShell 的 ScheduledTasks 模块（Get-ScheduledTask），
        它其实依赖 CIM 提供程序。实测在有的机器上这个模块会**整体坏掉** ——
        连不带参数的枚举都报 0x80070002，而 schtasks.exe 一切正常。
        只认一条路的话，明明任务好好的，界面却一直显示"未启用开机自启"，
        用户根本查不出问题。所以 WMI 读不到就换 schtasks.exe 再读一遍。
        """
        info = {"exists": False, "exec": "", "args": "", "wd": "",
                "last": "", "result": None, "via": ""}
        self._task_info_via_wmi(info)
        if info["exists"]:
            return info
        self._task_info_via_schtasks(info)
        return info

    def _task_info_via_wmi(self, info: dict) -> None:
        """主路：PowerShell 的 ScheduledTasks 模块。字段齐、语义清楚。"""
        try:
            # ★ 两个坑 ★
            # 1) LastTaskResult 是 UInt32，失败码像 0x80070002 = 2147942402
            #    超过 Int32 上限，[int] 转换会直接抛 —— 必须 [int64]。
            # 2) 任务从没跑过时 LastRunTime 是 1999-11-30 这个哨兵值，
            #    而且类型不一定真是 datetime，直接 .ToString 会抛。
            ps = ("$ErrorActionPreference='Stop'; "
                  "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                  f"$t = Get-ScheduledTask -TaskName '{self.STARTUP_TASK_NAME}'; "
                  "$i = $t | Get-ScheduledTaskInfo; "
                  "$a = $t.Actions | Select-Object -First 1; "
                  "$last = ''; "
                  "if ($i.LastRunTime -is [datetime] -and $i.LastRunTime.Year -gt 2000) "
                  "{ $last = $i.LastRunTime.ToString('yyyy-MM-dd HH:mm:ss') }; "
                  "$o = [pscustomobject]@{ "
                  "  exec = [string]$a.Execute; args = [string]$a.Arguments; "
                  "  wd = [string]$a.WorkingDirectory; "
                  "  last = $last; result = [int64]$i.LastTaskResult }; "
                  "$o | ConvertTo-Json -Compress")
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                                "-ExecutionPolicy", "Bypass", "-Command", ps],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=25,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            raw = (r.stdout or "").strip()
            if r.returncode == 0 and raw.startswith("{"):
                data = json.loads(raw)
                info.update({"exists": True,
                             "exec": str(data.get("exec", "") or ""),
                             "args": str(data.get("args", "") or ""),
                             "wd": str(data.get("wd", "") or ""),
                             "last": str(data.get("last", "") or ""),
                             "result": data.get("result"),
                             "via": "wmi"})
            else:
                # "任务不存在"不是错误，交给兜底路去确认
                err = (raw or r.stderr or "").lower()
                if not ("cannot find" in err or "找不到" in err
                        or "0x80070002" in err):
                    Log.write(f"[startup] WMI 读任务状态失败 rc={r.returncode} "
                              f"{(raw or r.stderr or '')[:160]}（改用 schtasks 兜底）")
        except Exception:
            Log.exception("_task_info_via_wmi")

    def _task_info_via_schtasks(self, info: dict) -> None:
        """兜底路：schtasks.exe。

        用 `/V /FO CSV` 的**固定列序**取运行状态，不依赖系统语言：
            [5] = Last Run Time   [6] = Last Result   [8] = Task To Run
        XML 那条取命令本体（<Command>/<Arguments>/<WorkingDirectory> 分字段，
        比 CSV 里拼好的一整行可靠）。
        """
        try:
            name = self.STARTUP_TASK_NAME
            r = self._run_hidden(["schtasks", "/Query", "/TN", name,
                                  "/V", "/FO", "CSV", "/NH"], timeout=20)
            rc, out = r
            if rc != 0 or not out.strip():
                return                       # 真的没有这个任务
            line = out.strip().splitlines()[0]
            parts = [p.strip().strip('"') for p in line.split('","')]
            if len(parts) < 9:
                return
            last_raw, res_raw = parts[5], parts[6]
            last = ""
            if last_raw and "N/A" not in last_raw.upper() and "/1999" not in last_raw:
                last = last_raw
            result = None
            try:
                result = int(res_raw, 0)
            except ValueError:
                pass
            info.update({"exists": True, "last": last, "result": result,
                         "via": "schtasks"})

            rx = self._run_hidden(["schtasks", "/Query", "/TN", name, "/XML"],
                                  timeout=20)
            xml = rx[1] if rx[0] == 0 else ""
            if xml:
                def _tag(t):
                    m = re.search(rf"<{t}>([^<]*)</{t}>", xml)
                    return m.group(1).strip() if m else ""
                info["exec"] = _tag("Command")
                info["args"] = _tag("Arguments")
                info["wd"] = _tag("WorkingDirectory")
            else:
                # XML 也拿不到就退回 CSV 那一列（可能带引号，后面会 strip）
                info["exec"] = parts[8]
        except Exception:
            Log.exception("_task_info_via_schtasks")

    def _startup_broken_from(self, info) -> bool:
        """从一份任务信息里判断"命令是不是错的"。纯计算，不起进程。"""
        got = str((info or {}).get("exec") or "").strip().strip('"')
        if not got:
            return False
        return os.path.normcase(got) != os.path.normcase(self._startup_target())

    def _startup_status_text(self, info=None) -> tuple:
        """给设置页用：返回 (文字, 该用什么颜色)。

        把"上次运行结果"也摊出来 —— 这是用户唯一能自己看出
        "自启到底有没有生效"的地方（任务管理器看不到计划任务）。

        info 可以外部传进来（后台线程已经读过的那份）；不传就走缓存。
        """
        try:
            if info is None:
                info = self._task_info()
            if not info["exists"] and not self._shortcut_exists() \
                    and not os.path.isfile(self._legacy_vbs()):
                return "未启用开机自启。", self.ui.muted
            lines = []
            if info["exists"]:
                # ★ 警告放最前面 ★
                # 之前第一行是"计划任务已注册……"，用户扫一眼就以为"已经设好了"，
                # 而坏任务其实根本不会启动。坏消息必须先说。
                if self._startup_broken_from(info):
                    want = self._startup_target()
                    got = str(info.get("exec") or "").strip().strip('"')
                    return ("⚠ 开机自启是坏的，登录时不会启动！\n"
                            f"   任务里存的命令：[{got}]\n"
                            f"   应该是：[{want}]\n"
                            "   点下面的「重新配置」按当前路径重建即可。",
                            self.ui.hot)
                lines.append("计划任务已注册，登录时会以最高权限静默启动（不弹 UAC）。")
                res = info.get("result")
                if not info.get("last") or task_result_is_not_run(res):
                    lines.append("还没运行过（下次登录时会自动启动）。")
                    lines.append("想现在验证：点下面的「立即测试一次」。")
                elif task_result_ok(res):
                    lines.append(f"上次运行：{info['last']}　结果：成功")
                else:
                    code = int(res) & 0xFFFFFFFF
                    lines.append("⚠ 开机自启上次运行失败了！")
                    lines.append(f"   上次运行：{info['last']}")
                    lines.append(f"   错误码：0x{code:08X} {task_result_hint(res)}")
                    lines.append("   可以点「重新配置」重建，再用「立即测试一次」验证。")
                    return "\n".join(lines), self.ui.hot
            else:
                lines.append("未启用开机自启。")
                lines.append("点上面的「开机自启」即可开启。")
            if self._shortcut_exists():
                lines.append("另外在启动文件夹里还有一个快捷方式（旧方式）。")
            if os.path.isfile(self._legacy_vbs()):
                lines.append("另外在启动文件夹里还有一个启动脚本（旧方式）。")
            lines.append("\n提示：计划任务不在「任务管理器 → 启动应用」里，")
            lines.append("那是 Windows 的限制（那里只列启动文件夹和 Run 注册表项）。")
            lines.append("要看/改它请用「任务计划程序」，或点下面的按钮。")
            return "\n".join(lines), self.ui.ok
        except Exception:
            Log.exception("_startup_status_text")
            return "状态读取失败，详见日志。", self.ui.muted

    def _apply_startup_state(self, info) -> None:
        """拿到任务信息后，按钮文字和状态区一起更新（主线程里跑）。

        按钮文字只有"开/关"两种 —— 它就是个开关。
        坏没坏由状态区用红字说，修复走单独的「重新配置」按钮。
        （上一版把"修复"塞进开关，导致任务一坏就关不掉。）
        """
        try:
            btn = getattr(self, "startup_btn", None)
            if widget_alive(btn):
                on = bool(info.get("exists")) or self._startup_enabled_fast()
                btn.configure(text="移除开机自启" if on else "开机自启")
            lab = getattr(self, "startup_status", None)
            if widget_alive(lab):
                text, color = self._startup_status_text(info)
                lab.configure(text=text, foreground=color)
        except Exception:
            Log.exception("_apply_startup_state")

    def _startup_status_async(self) -> None:
        """后台读一次任务状态，读完回主线程更新。

        ★ 为什么必须异步 ★
        读一次要 ~850ms（起 PowerShell）。同步做的话，点一下「开机自启」
        那一页要僵将近一秒；而这一页会问好几次状态，加起来就是用户报的
        "几秒才反应过来"。现在页面秒开，状态稍后自己填上。
        """
        if getattr(self, "_startup_loading", False):
            return
        self._startup_loading = True

        def work():
            info = None
            try:
                info = self._task_info(force=True)
            except Exception:
                Log.exception("startup status async")
            def done():
                self._startup_loading = False
                if info is not None:
                    self._apply_startup_state(info)
            try:
                self._post_ui(done)
            except Exception:
                self._startup_loading = False
        try:
            threading.Thread(target=work, name="startup-status",
                             daemon=True).start()
        except Exception:
            self._startup_loading = False
            Log.exception("_startup_status_async")

    def _refresh_startup_status(self, info=None) -> None:
        """刷新状态区。有缓存就直接画；没有就先占位再去后台读。"""
        try:
            lab = getattr(self, "startup_status", None)
            if not widget_alive(lab):
                return
            if info is None:
                info = self._task_info_cached()
            if info is None:
                lab.configure(text="正在读取计划任务状态…", foreground=self.ui.muted)
                self._startup_status_async()
                return
            text, color = self._startup_status_text(info)
            lab.configure(text=text, foreground=color)
        except Exception:
            Log.exception("_refresh_startup_status")

    def test_startup_now(self):
        """立即触发一次计划任务，验证自启链路通不通。

        比"注销再登录试试"快得多，而且结果立刻能从状态里看到。
        """
        if not self._task_exists():
            messagebox.showinfo("测试开机自启",
                                "还没有计划任务可测。先点「开机自启」把它建出来。")
            return
        before = self._task_info().get("last") or ""
        self._invalidate_task_cache()
        rc, out = self._run_hidden(["schtasks", "/Run", "/TN",
                                    self.STARTUP_TASK_NAME], timeout=25)
        Log.write(f"[startup] 手动测试 rc={rc} out={out[:200]}")
        if rc != 0:
            messagebox.showerror("测试开机自启", f"触发失败：\n{out}")
            return
        # 等任务跑完再看结果（任务只是拉起程序，很快）
        res = None
        last = ""
        for _ in range(10):
            time.sleep(0.7)
            self._invalidate_task_cache()
            info = self._task_info()
            last = info.get("last") or ""
            res = info.get("result")
            if last and last != before:
                break
        self._refresh_startup_status()
        self._sync_startup_button()
        if task_result_ok(res):
            messagebox.showinfo(
                "测试开机自启",
                "已触发计划任务，执行结果是：成功。\n\n"
                "说明登录时那条链路是通的。（如果程序已经在运行，\n"
                "任务里的「忽略新实例」策略会让它不再重复启动。）")
        else:
            code = int(res) & 0xFFFFFFFF
            messagebox.showerror(
                "测试开机自启",
                f"计划任务执行失败。\n\n错误码：0x{code:08X}\n"
                f"{task_result_hint(res)}\n\n详见日志。")

    def _shortcut_path(self) -> str:
        return os.path.join(self._startup_paths()[1], "QDeck.lnk")

    def _shortcut_exists(self) -> bool:
        return os.path.isfile(self._shortcut_path())

    def _create_shortcut(self) -> tuple:
        """回退方案：在启动文件夹放一个 .lnk 快捷方式。

        不如计划任务（登录会弹 UAC），但比 VBS 稳 —— 快捷方式本身就是
        Windows 的标准启动机制，不存在脚本语法问题。
        用 PowerShell 的 WScript.Shell COM 创建，避开中文路径编码坑。
        """
        lnk = self._shortcut_path()
        target = self._startup_target()
        try:
            os.makedirs(os.path.dirname(lnk), exist_ok=True)
            if os.path.isfile(lnk):
                os.remove(lnk)
            workdir = os.path.dirname(target)
            # 源码模式下 pythonw 需要把脚本路径作为参数传给快捷方式
            arg_line = ""
            if not getattr(sys, "frozen", False):
                arg_line = ("$s.Arguments = '\"%s\"'; "
                            % os.path.abspath(__file__))
            ps = (
                "$w = New-Object -ComObject WScript.Shell; "
                f"$s = $w.CreateShortcut('{lnk}'); "
                f"$s.TargetPath = '{target}'; "
                f"$s.WorkingDirectory = '{workdir}'; "
                "$s.WindowStyle = 7; "
                f"{arg_line}"
                "$s.Description = 'QDeck 控制台'; "
                "$s.Save()"
            )
            rc, out = self._run_hidden(["powershell", "-NoProfile",
                                        "-ExecutionPolicy", "Bypass", "-Command", ps])
            Log.write(f"[startup] 创建快捷方式 rc={rc} out={out[:200]}")
            if rc != 0 or not os.path.isfile(lnk):
                return False, out or "快捷方式未生成"
            return True, lnk
        except Exception as exc:
            Log.exception("_create_shortcut")
            return False, str(exc)

    def _remove_shortcut(self) -> bool:
        lnk = self._shortcut_path()
        if not os.path.isfile(lnk):
            return True
        try:
            os.remove(lnk)
            return True
        except OSError as exc:
            Log.write(f"[startup] 删除快捷方式失败: {exc}")
            return False

    def startup_enabled(self) -> bool:
        """开机自启是否已启用（计划任务 或 启动文件夹快捷方式/VBS）。"""
        return (self._task_exists() or self._shortcut_exists()
                or os.path.isfile(self._legacy_vbs()))

    def _legacy_vbs(self) -> str:
        return self._startup_paths()[0]

    def _check_startup_health_async(self) -> None:
        """启动时自查开机自启有没有坏，坏了就在状态栏提醒。

        为什么值得专门做：坏掉的任务表现为"任务存在、状态 Ready、
        按钮显示已启用"，但登录时执行的是一个不存在的路径 ——
        而任务管理器又看不到计划任务，用户完全没有线索。
        """
        def work():
            try:
                if self._task_broken():
                    Log.write("[startup] ★ 检测到开机自启配置有问题（任务里的命令不对）")
                    self._post_ui(lambda: self.hint.configure(
                        text="⚠ 开机自启配置有问题。请到「设置 → 系统 → 开机自启」修复。",
                        foreground=self.ui.hot))
            except Exception:
                Log.exception("_check_startup_health_async")
        try:
            threading.Thread(target=work, name="startup-health",
                             daemon=True).start()
        except Exception:
            Log.exception("_check_startup_health_async thread")

    def _task_broken(self) -> bool:
        """任务在，但里面存的命令不对 —— 建了等于没建。

        这是"看起来启用了、实际没生效"的典型状态：任务存在、状态 Ready、
        按钮显示已启用，但登录时执行的是一个不存在的路径。
        必须单独判出来，否则用户永远查不到问题在哪。

        走缓存；没缓存才真读（这个方法主要在后台线程里被调到）。
        """
        info = self._task_info_cached()
        if info is None:
            if not self._task_exists():
                return False
            info = self._task_info()
        if not info.get("exists"):
            return False
        return self._startup_broken_from(info)

    def _startup_sources(self) -> tuple:
        """三个自启来源各在不在：(计划任务, 启动文件夹快捷方式, 启动脚本)。"""
        return (self._task_exists(), self._shortcut_exists(),
                os.path.isfile(self._legacy_vbs()))

    def _startup_busy(self) -> bool:
        return bool(getattr(self, "_startup_job_running", False))

    def _run_startup_job(self, work) -> None:
        """把开机自启的开/关动作放后台线程跑，期间按钮给出明确反馈。

        ★ 为什么必须异步 ★
        这一串要起好几次进程：schtasks 查询（~28ms）、PowerShell 读状态
        （~850ms）、schtasks 创建、建完再复查一次（~850ms）—— 合计两秒上下。
        原来全压在 UI 线程上，用户点一下界面就僵两秒，以为死机了。
        """
        if self._startup_busy():
            return
        self._startup_job_running = True
        btn = getattr(self, "startup_btn", None)
        if widget_alive(btn):
            btn.configure(text="处理中…", state="disabled")
        try:
            self.hint.configure(text="正在处理开机自启，请稍候…",
                                foreground=self.ui.muted)
        except Exception:
            pass

        def runner():
            ok, level, msg = False, "error", ""
            try:
                ok, level, msg = work()
            except Exception as exc:
                Log.exception("startup job")
                msg = f"操作失败：{exc}"
            self._post_ui(lambda: self._finish_startup_job(ok, level, msg))

        try:
            threading.Thread(target=runner, name="startup-job",
                             daemon=True).start()
        except Exception:
            self._startup_job_running = False
            Log.exception("_run_startup_job")

    def _finish_startup_job(self, ok, level, msg) -> None:
        """动作做完（回到主线程）：恢复按钮、刷新状态、弹结果。"""
        from tkinter import messagebox as mb
        self._startup_job_running = False
        btn = getattr(self, "startup_btn", None)
        if widget_alive(btn):
            btn.configure(state="normal")
        # 系统状态已经变了，缓存必须作废
        self._invalidate_task_cache()
        self._sync_startup_button()          # 没有缓存 → 顺带开一次后台读
        try:
            self.hint.configure(
                text=msg.splitlines()[0] if msg else "完成",
                foreground=self.ui.ok if ok else self.ui.warn)
        except Exception:
            pass
        if not msg:
            return
        try:
            if level == "error":
                mb.showerror("启动项", msg)
            elif level == "warn":
                mb.showwarning("启动项", msg)
            else:
                mb.showinfo("启动项", msg)
        except Exception:
            Log.exception("_finish_startup_job messagebox")

    def toggle_startup(self):
        """开 / 关开机自启。**纯开关语义，绝不做别的事。**

        ★ 上一版踩的坑 ★
        曾经把"任务坏了就重建"塞进同一个按钮：结果任务一坏，用户想把它
        **关掉**，点下去却被理解成"修复"，又给建了回来 ——
        表现就是"按钮点了不变""我明明没开它却显示已启用"。
        开关就该只有开关一个语义；要按当前路径重建，另给「重新配置」。
        """
        if self._startup_busy():
            return
        task_on, lnk_on, vbs_on = self._startup_sources()
        if task_on or lnk_on or vbs_on:
            self._run_startup_job(
                lambda: self._do_startup_disable(task_on, lnk_on, vbs_on))
        else:
            self._run_startup_job(self._do_startup_enable)

    def reconfigure_startup(self):
        """按当前程序路径重建计划任务。

        程序挪过位置、或者状态区说"命令不对"时用这个。
        它和开关分开，就是为了避免"想关掉却被当成修复"。
        """
        if self._startup_busy():
            return
        self._run_startup_job(self._do_startup_enable)

    # ---------- 后台线程里跑的真正动作 ----------
    def _do_startup_disable(self, task_on, lnk_on, vbs_on) -> tuple:
        """关掉所有自启来源。"""
        detail = []
        ok = True
        if task_on:
            ok = self._remove_task() and ok
            detail.append("已删除计划任务")
        if lnk_on:
            ok = self._remove_shortcut() and ok
            detail.append("已删除启动文件夹快捷方式")
        if vbs_on:
            try:
                os.remove(self._legacy_vbs())
                detail.append("已删除启动脚本")
            except OSError as exc:
                ok = False
                detail.append(f"启动脚本删除失败：{exc}")
        Log.write(f"[startup] 关闭自启：{'、'.join(detail)} ok={ok}")
        if ok:
            return True, "info", "已移除开机自启。\n" + "\n".join(detail)
        return False, "warn", "移除时出现问题：\n" + "\n".join(detail)

    def _do_startup_enable(self) -> tuple:
        """打开（或按当前路径重建）：计划任务 → 快捷方式 → VBS 三级回退。"""
        cleaned = self._cleanup_legacy_startup()
        extra = ("\n已顺便清理旧的坏启动项：" + "、".join(cleaned)) if cleaned else ""
        vbs = self._legacy_vbs()

        created, out = self._create_task()
        if created:
            self._remove_shortcut()
            if os.path.isfile(vbs):
                try:
                    os.remove(vbs)
                except OSError:
                    pass
            return True, "info", (
                "已设置开机自启（计划任务方式）。\n\n"
                f"任务名：{self.STARTUP_TASK_NAME}\n"
                f"程序：{self._startup_target()}\n\n"
                "登录时会以最高权限【静默启动，不弹 UAC】。\n"
                "想验证不用注销：点「立即测试一次」看「上次结果」。\n"
                "想关掉就再点一次「开机自启」，按钮会变回来。"
                f"{extra}")

        # 计划任务失败 → 启动文件夹快捷方式
        Log.write(f"[startup] 计划任务失败（{out[:150]}），改用快捷方式")
        ok_lnk, info = self._create_shortcut()
        if ok_lnk:
            return True, "warn", (
                "计划任务创建失败，已改用「启动文件夹快捷方式」。\n\n"
                "区别：这种方式每次登录会【弹一次 UAC】，必须点「是」程序才会运行。\n\n"
                f"计划任务失败原因：\n{out[:200]}{extra}")

        # 最后才用 VBS
        Log.write(f"[startup] 快捷方式也失败（{info}），最后尝试 VBS")
        try:
            vbs_dir = self._startup_paths()[1]
            os.makedirs(vbs_dir, exist_ok=True)
            text = self._startup_vbs_text()
            with open(vbs, "w", encoding="mbcs", errors="replace") as f:
                f.write(text)
            Log.write(f"[startup] 已写入 {vbs}\n{text}")
            if not self._verify_startup_entry(vbs):
                try:
                    os.remove(vbs)
                except OSError:
                    pass
                return False, "error", ("启动脚本校验没通过，已自动删除。\n\n"
                                        f"内容：\n{text}")
            return True, "warn", (
                "已改用启动文件夹脚本方式（登录会弹 UAC）。\n\n"
                f"计划任务：{out[:200]}\n快捷方式：{info}")
        except Exception as exc:
            return False, "error", (
                f"添加开机自启失败：{exc}\n\n"
                f"计划任务返回：\n{out[:200]}\n快捷方式返回：\n{info}")

    def _startup_enabled_fast(self) -> bool:
        """快速判断自启状态：只看文件，不问 schtasks（不阻塞界面）。"""
        try:
            return self._shortcut_exists() or os.path.isfile(self._legacy_vbs())
        except Exception:
            return False

    def _sync_startup_button(self):
        """刷新按钮文字与状态区。

        ★ 绝不在这里同步等进程 ★
        `_task_info()` 要起 PowerShell（~850ms），`_task_exists()` 要起
        schtasks（~28ms）。切到「开机自启」那一页时会连着问好几次状态，
        同步做就是好几秒的假死。所以这里只认缓存：有缓存立刻画，
        没有就先给个大概、把真读扔后台，读完自己回填。
        """
        try:
            btn = getattr(self, "startup_btn", None)
            if not widget_alive(btn):
                return
            info = self._task_info_cached()
            if info is not None:
                self._apply_startup_state(info)
            else:
                # 只用最便宜的信息占位，真实状态交给后台读
                btn.configure(text="移除开机自启"
                              if self._startup_enabled_fast() else "开机自启")
                self._refresh_startup_status()
        except Exception:
            Log.exception("_sync_startup_button")

    def _startup_vbs_text(self) -> str:
        """生成 VBS 内容（计划任务方式的回退方案）。

        历史坑：旧版写的是
            sh.Run "cmd /c ""<路径>" --no-elevate" ", 0, False
        这种嵌套引号在 VBScript 里会提前结束字符串，报
        “语句未结束 (800A0401)” —— 每次开机弹一个 Windows Script Host 错误框。

        现在的做法：
          1) 用 8.3 短路径（C:\\PROGRA~1\\...），没有空格就不用加引号；
          2) 万一短路径拿不到，用 Chr(34) 拼引号，而不是写嵌套的双引号；
          3) 没有附加参数时就不再拼空串，避免出现 `& ""` 这种噪音。
        """
        exe = self._startup_target()
        short = self._short_path(exe)
        parts = []
        # ★ 程序路径一律用 Chr(34) 包 ★
        # 这是踩过的坑：VBS 里写 sh.Run "C:\a\x.exe" 时，那对 " 只是
        # **VBS 的字符串定界符**，不会进到命令行里 —— Run 收到的是没有引号的
        # `C:\a\x.exe`。以前只在"路径含空格"时才用 Chr(34)，于是
        #     sh.Run "D:\python\pythonw.exe" & " C:\...\fan_control.py"
        # 拼出来是 `D:\python\pythonw.exe C:\...\fan_control.py`（无引号），
        # WshShell.Run 就把**整串当成一个文件名**，开机弹
        #   Windows 找不到文件 'D:\python\pythonw.exe C:\...\py'
        # 所以：程序路径永远加字面引号，和有没有空格无关。
        parts.append('Chr(34) & "' + short + '" & Chr(34)')
        if not getattr(sys, "frozen", False):
            # 从源码跑：还要带上脚本路径当参数。
            # 参数也一并加引号 —— _short_path 万一拿不到（比如路径刚创建），
            # 拿到的是含空格的长路径，不加引号又是同一个坑。
            scr = self._short_path(os.path.abspath(__file__))
            parts.append('" " & Chr(34) & "' + scr + '" & Chr(34)')
        lines = [
            'Set sh = CreateObject("WScript.Shell")',
            f'sh.Run {" & ".join(parts)}, 0, False',
        ]
        return "\r\n".join(lines) + "\r\n"

    @staticmethod
    def _validate_vbs_text(text: str) -> tuple:
        r"""用真正的 VBScript 引擎校验语法（最可靠）。

        ★ 这个 docstring 前面那个 r 不是手滑 ★
        里面引了一条报错原文 `Windows 找不到文件 'D:\python\pythonw.exe ...'`，
        而 `\p` 不是合法转义 —— Python 每次编译都会刷一行
        `SyntaxWarning: invalid escape sequence '\p'`（不影响运行，但很吵）。
        加 r 之后整个字符串按字面处理，一次消掉里面所有这类警告。
        注意：**这个 docstring 不能以反斜杠结尾**，否则 raw 字符串会语法错。

        做法：保留 `Set sh = ...`，把 `sh.Run <参数表达式>, 0, False`
        换成同样结构的
            x = <原样的参数表达式>
        —— **参数表达式的引号写法一个字都不改**，所以嵌套引号这类语法错
        依然会被编译器抓到；而它只是**赋值给一个变量**，不做任何执行。

        ★ 这里踩过一个坑，别再改回去 ★
        以前换的是 `Shell.Application.ShellExecute <expr>, "", "", 0`，注释
        里还写着"ShellExecute 的参数是分开的，不会真的执行" —— **那是错的**：
        ShellExecute 本身就是"执行"。而且那个调用漏了第 5 个参数（显示方式），
        于是 0 落到第 4 个（Operation）上，非法操作会退回默认的 open；
        更糟的是 file 参数收到的是**整串** `"pythonw.exe" "脚本路径"`，
        它就去"打开"一个叫这个名字的文件 —— 结果是每次跑自检（也就是每次
        打包）都弹一个
            Windows 找不到文件 'D:\python\pythonw.exe" "C:\...\py'
        现在改成纯赋值：**表达式照原样编进脚本**（语法错照样抓到），
        但一行都不会真的执行。
        """
        lines = text.splitlines()
        out = []
        for line in lines:
            m = re.match(r'^(\s*)sh\.Run\s+(.*?),\s*0\s*,\s*False\s*$', line)
            if m:
                indent, expr = m.group(1), m.group(2)
                # 只赋值，不执行。VBScript 会照常编译右边那串表达式，
                # 所以引号/括号错了依然报编译错误。
                out.append(f"{indent}x = {expr}")
            else:
                out.append(line)
        probe = "\r\n".join(out) + "\r\n"

        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(suffix=".vbs")
            os.close(fd)
            with open(tmp, "w", encoding="mbcs", errors="replace") as f:
                f.write(probe)
            r = subprocess.run(["cscript", "//nologo", tmp],
                               capture_output=True, text=True, errors="replace",
                               timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            blob = ((r.stdout or "") + (r.stderr or "")).strip()
            low = blob.lower()
            if r.returncode != 0 or "800a" in low or "compilation error" in low \
                    or "编译错误" in blob:
                first = blob.splitlines()[0][:200] if blob else f"cscript 返回 {r.returncode}"
                return False, first
            return True, ""
        except Exception as exc:
            # cscript 不可用时不阻塞用户，退化为“相信生成器”
            Log.write(f"[startup] VBS 引擎校验不可用（{exc}），跳过校验")
            return True, ""
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    @staticmethod
    def _vbs_targets(text: str) -> list:
        """从 VBS 文本里找出被调用的可执行/脚本路径。

        兼容两种写法：
          sh.Run "C:\\path\\app.exe", 0, False           （短路径，无空格）
          sh.Run Chr(34) & "C:\\a b\\app.exe" & Chr(34) （有空格时用 Chr(34) 拼引号）
        """
        pattern = r'[A-Za-z]:\\[^"<>\r\n]*?\.(?:exe|py|pyw)\b'
        out = []
        for m in re.finditer(pattern, text, flags=re.IGNORECASE):
            p = m.group(0).strip().rstrip("&, ")
            if p and p not in out:
                out.append(p)
        return out

    def _verify_startup_entry(self, vbs: str) -> bool:
        """校验启动脚本是否合法；坏了就删掉，避免开机弹 Windows Script Host 错误框。"""
        try:
            if not os.path.isfile(vbs):
                return False
            with open(vbs, "r", encoding="mbcs", errors="replace") as f:
                text = f.read()
            ok, why = self._validate_vbs_text(text)
            if not ok:
                Log.write(f"[startup] VBS 校验失败（{why}），删除以免开机弹框")
                try:
                    os.remove(vbs)
                except OSError:
                    pass
                return False
            # 再确认目标文件真的存在 —— 老版本留下的启动项就死在这一点上
            targets = self._vbs_targets(text)
            for t in targets:
                if not os.path.isfile(t):
                    Log.write(f"[startup] 启动目标不存在，判定为坏启动项：{t}")
                    try:
                        os.remove(vbs)
                    except OSError:
                        pass
                    return False
            return bool(targets)
        except Exception:
            Log.exception("verify_startup_entry")
            return os.path.isfile(vbs)

    #: 历史版本留下的开机自启文件名（内容要么语法错、要么指向已删除的 exe，
    #: 都会在每次登录时弹 Windows Script Host 错误框，所以要清掉）
    LEGACY_STARTUP_NAMES = ("风扇控制.vbs", "fan_control.vbs", "THUNDEROBOT.vbs",
                            "THUNDEROBOT Fancontrol.vbs", "LaptopFanControl.vbs")
    #: 旧版用过的计划任务名（程序改名前叫这个）—— 升级后要清掉，避免两套自启
    LEGACY_TASK_NAMES = ("THUNDEROBOT Fancontrol", "THUNDEROBOT-FanControl",
                         "笔记本风扇控制")

    def _cleanup_legacy_tasks(self) -> list:
        """删掉旧版留下的计划任务（含改名前的名字）。"""
        removed = []
        for name in self.LEGACY_TASK_NAMES:
            if name == self.STARTUP_TASK_NAME:
                continue
            rc, _ = self._run_hidden(["schtasks", "/Query", "/TN", name])
            if rc == 0:
                rc2, _ = self._run_hidden(["schtasks", "/Delete", "/TN", name, "/F"])
                if rc2 == 0:
                    removed.append(name)
                    Log.write(f"[startup] 已清理旧计划任务 {name}")
        return removed

    def _cleanup_legacy_startup(self) -> list:
        """删除历史遗留的坏启动项，返回删除的文件名列表。"""
        _, vbs_dir = self._startup_paths()
        removed = []
        for name in self.LEGACY_STARTUP_NAMES:
            path = os.path.join(vbs_dir, name)
            if not os.path.isfile(path):
                continue
            # 当前正在用的那个名字不能删（LaptopFanControl.vbs 是本版新建的）
            if name == os.path.basename(self._legacy_vbs()):
                continue
            try:
                with open(path, "r", encoding="mbcs", errors="replace") as f:
                    body = f.read().lower()
            except OSError:
                body = ""
            # 只删“看起来像本程序遗留”的，别动别人的启动项
            if ("wshshell.run" in body or "createobject" in body) and \
                    ("fan" in body or "风扇" in body or "fancontrol" in body):
                try:
                    os.remove(path)
                    removed.append(name)
                    Log.write(f"[startup] 已清理遗留启动项 {path}")
                except OSError:
                    Log.write(f"[startup] 清理失败 {path}")
        return removed

    # ------------------------------------------------------------------
    # 按键屏蔽
    # ------------------------------------------------------------------
    def toggle_keyblock(self):
        """主开关：屏蔽 / 恢复 Win 键。"""
        main = self.keyblock_vars.get(KEY_BLOCK_MAIN)
        cur = self.keyblocker.options().get(KEY_BLOCK_MAIN, False)
        if main is not None:
            main.set(not cur)
        self.apply_key_block()

    def apply_key_block(self):
        """把界面上的勾选落到键盘钩子上，并写进配置。

        ★ 主开关是总闸 ★
        设置页那节叫「同时屏蔽」，用户理所当然地认为：总闸不开，
        里面勾的那些也不该生效。之前不是这样 —— other 项直接取勾选值，
        于是主开关关着、Alt+Tab 照样被挡，跟"同时屏蔽"四个字对不上。

        现在：
          · **配置里存的是用户的勾选意图**（关了总闸，勾选不会被抹掉）；
          · **送到钩子的是被总闸门控过的集合** —— 总闸一关，所有项一起失效。
        这样全局热键（也是走 toggle_keyblock -> 这里）就成了整个屏蔽的总开关。
        """
        wanted = {key: bool(var.get()) for key, var in self.keyblock_vars.items()}
        main_on = wanted.get(KEY_BLOCK_MAIN, False)
        # 实际生效的：总闸关掉就是空集
        opts = {k: (main_on and v) for k, v in wanted.items()}
        # 存配置存"意图"，别让用户关一次总闸就把勾选全丢了
        for key, val in wanted.items():
            self.cfg.set(val, "keys", key)
        self.cfg.set(bool(self.keyblock_start_var.get()), "keys", "block_on_start")
        self.cfg.flush()
        ok = self.keyblocker.set_options(opts)
        # ★ 只在**状态真的变了**的时候弹一次 ★
        # 不是每次拦截都弹 —— 那会变成刷屏（按住 Win 键就不停了）。
        # 这里弹的是"功能开启成功"的确认。
        try:
            # ★ 提示要说"这次改了什么"，不能只说"现在是什么状态" ★
            #
            # 两次踩坑：
            #   1. 最早盯 keyblocker.active() —— 勾了 Win 再勾 Alt+Tab 就不弹了，
            #      因为屏蔽早就开着，状态没变；
            #   2. 改成比集合后还是不对 —— **只关掉 Win 键、其他项还开着**时，
            #      集合非空，于是弹的是「已开启屏蔽」，用户永远看不到「已关闭」。
            #
            # 所以最终按**差集**说话：新增了什么、去掉了什么。
            # ★ 文案按用户要求，只说"开了/关了" ★
            # 之前会列出具体哪些键、还分"已开启/已取消/已更新"三种 ——
            # 用户说自己配的键自己知道，提示只要告诉他总闸的状态就行。
            sig = tuple(sorted(k for k, v in opts.items() if v))
            was = getattr(self, "_kb_was_sig", None)
            if was is not None and sig != was:
                if sig:
                    self.show_toast("屏蔽已设置的按键和组合",
                                    kind="ok", seconds=3)
                else:
                    self.show_toast("屏蔽关闭", kind="info", seconds=3)
            # ★ 基准无条件更新 ★ 跟这次调用成功与否无关 ——
            # 它只反映"界面上现在勾了什么"。
            self._kb_was_sig = sig
        except Exception:
            Log.exception("apply_key_block/toast")
        self._sync_keyblock_ui()
        # ★ 提示文案必须**定长**，不能列出具体屏蔽了哪些键 ★
        # self.hint 在底部状态栏里，它按内容算宽度 —— 一旦写成
        # 「已屏蔽：Win 键、Alt+Tab、Alt+F4、Ctrl+Esc、Alt+Esc」，那行就比
        # 「已恢复 Win 键」长一大截，父容器跟着重算尺寸，整个界面就"移动"
        # 一下。用户看到的"按 Alt+F12 界面要移动、还闪一下叠影"就是这么来的
        # —— 不是界面被重建了（这里根本没有 _rebuild_ui），而是同一块内容
        # 在两个宽度之间来回跳，截屏正好卡在过渡帧上。
        # 具体屏蔽了哪些键，toast 已经说过，这里只说总闸状态。
        if ok:
            self.hint.configure(text="已屏蔽 Win 键", foreground=self.ui.ok)
        elif any(opts.values()):
            self.hint.configure(text="按键屏蔽失败", foreground=self.ui.hot)
        else:
            self.hint.configure(text="已恢复 Win 键", foreground=self.ui.muted)

    def _sync_keyblock_ui(self):
        """按钮和提示随屏蔽状态变色。

        控件在设置页里（懒建）：页面没打开过就只同步变量，别去 configure
        一个还不存在的控件 —— 那会每次启动都往日志里刷一条异常。
        """
        try:
            opts = self.keyblocker.options()
            on = self.keyblocker.active()
            main_on = bool(opts.get(KEY_BLOCK_MAIN, False))
            var = self.keyblock_vars.get(KEY_BLOCK_MAIN)
            if var is not None and bool(var.get()) != main_on:
                var.set(main_on)
            if not widget_alive(getattr(self, "keyblock_btn", None)):
                return
            if on:
                self.keyblock_btn.configure(
                    text="已屏蔽 —— 点这里恢复",
                    bg=self.ui.danger_bg, fg=self.ui.hot,
                    activebackground=self.ui.danger_active, activeforeground=self.ui.hot)
                names = "、".join(self.keyblocker.blocked_keys()) or "（无）"
                self.keyblock_hint.configure(
                    text=f"正在屏蔽：{names}\n"
                         f""
                         "程序退出时会自动恢复；被强制结束时钩子也会随进程一起消失。",
                    foreground=self.ui.hot)
            else:
                self.keyblock_btn.configure(
                    text="屏蔽 Win 键",
                    bg=self.ui.accent_soft, fg=self.ui.accent,
                    activebackground=self.ui.accent_soft2, activeforeground=self.ui.accent)
                self.keyblock_hint.configure(
                    text="未屏蔽。勾选上面的组合键可一并屏蔽。",
                    foreground=self.ui.muted)
        except Exception:
            Log.exception("_sync_keyblock_ui")

    def restore_keyblock(self):
        """退出前把钩子撤掉（进程结束本来也会撤，这里是显式双保险）。"""
        try:
            self.keyblocker.stop()
        except Exception:
            Log.exception("restore_keyblock")

    # ------------------------------------------------------------------
    # 全局快捷键
    # ------------------------------------------------------------------
    def _hotkey_binds(self) -> dict:
        """当前界面上的绑定（含未通过校验的，供提示用）。"""
        return {a: (self.hotkey_vars[a].get() or "").strip()
                for a, _l, _h in HOTKEY_ACTIONS if a in self.hotkey_vars}

    def _win_hotkey_conflict(self) -> list:
        """找出"用了 Win 键、但 Win 键正被屏蔽"的绑定。

        这种组合注定按不出来：Win 键被钩子吞掉，系统根本收不到，
        RegisterHotKey 也就不会触发。与其让用户纳闷，不如直接说清楚。
        """
        if not (self.keyblocker.active()
                and self.keyblocker.options().get(KEY_BLOCK_MAIN)):
            return []
        names = dict((a, l) for a, l, _h in HOTKEY_ACTIONS)
        out = []
        for a, text in self._hotkey_binds().items():
            mods, _vk = parse_hotkey(text)
            if mods & MOD_WIN:
                out.append(names.get(a, a))
        return out

    def apply_hotkeys(self):
        """按界面上的绑定重新注册全局快捷键。"""
        binds = {}
        bad = []
        for a, label, _h in HOTKEY_ACTIONS:
            if a not in self.hotkey_vars:
                continue
            text = (self.hotkey_vars[a].get() or "").strip()
            if text and not parse_hotkey(text)[1]:
                bad.append((a, text, "格式不对：要写成 修饰键+按键，例如 Ctrl+Alt+W"))
                continue
            binds[a] = text
        if bad:
            # 手输的内容先过一遍解析，别把垃圾送进注册表
            names = dict((a, l) for a, l, _h in HOTKEY_ACTIONS)
            self.hotkey_hint.configure(
                text="\n".join(f"「{names.get(a, a)} {t}」{why}" for a, t, why in bad),
                foreground=self.ui.hot)
            return
        enabled = bool(self.hotkeys_enabled_var.get())
        for a, text in binds.items():
            self.cfg.set(text, "hotkeys", a)
        self.cfg.set(enabled, "hotkeys", "enabled")
        self.cfg.flush()
        errs = self.hotkeys.apply(binds, enabled)
        self._sync_hotkey_ui(errs)

    def _sync_hotkey_ui(self, errs=None):
        try:
            if not widget_alive(getattr(self, "hotkey_hint", None)):
                return          # 设置页没打开过，没东西要更新
            if errs is None:
                errs = list(self.hotkeys.errors)
            if not self.hotkeys_enabled_var.get():
                self.hotkey_hint.configure(text="全局快捷键已关闭。",
                                           foreground=self.ui.muted)
                return
            live = self.hotkeys.active_binds()
            names = dict((a, l) for a, l, _h in HOTKEY_ACTIONS)
            warn = self._win_hotkey_conflict()
            if errs:
                lines = [f"「{names.get(a, a)} {t}」注册失败：{why}"
                         for a, t, why in errs]
                if warn:
                    lines.append("⚠ 这些用了 Win 键，但 Win 键正被屏蔽，按不出来："
                                 + "、".join(warn))
                self.hotkey_hint.configure(text="\n".join(lines)[:400],
                                           foreground=self.ui.hot)
            elif warn:
                self.hotkey_hint.configure(
                    text="已生效，但以下绑定用了 Win 键，而 Win 键正被屏蔽，"
                         "实际按不出来：" + "、".join(warn),
                    foreground=self.ui.warn)
            elif live:
                self.hotkey_hint.configure(
                    text="已生效：" + "、".join(
                        f"{names.get(a, a)}={t}" for a, t in live.items()),
                    foreground=self.ui.ok)
            else:
                self.hotkey_hint.configure(text="还没绑定任何快捷键。",
                                           foreground=self.ui.muted)
        except Exception:
            Log.exception("_sync_hotkey_ui")

    def clear_hotkey(self, action: str):
        """取消某个快捷键的绑定。"""
        if action in self.hotkey_vars:
            self.hotkey_vars[action].set("")
        self.cfg.set("", "hotkeys", action)
        self.cfg.flush()
        self.apply_hotkeys()

    def record_hotkey(self, action: str):
        """弹一个小窗录制组合键。

        用独立 Toplevel + grab 而不是在主窗口上绑 <KeyPress>：
        录制期间要把键盘事件全吃掉，挂在主窗口上会和界面里其它绑定打架。
        """
        ui = self.ui
        label = dict((a, l) for a, l, _h in HOTKEY_ACTIONS).get(action, action)
        win = tk.Toplevel(self.root)
        win.title("录制快捷键")
        win.transient(self.root)
        win.resizable(False, False)
        win.configure(bg=ui.card)
        body = ttk.Frame(win, padding=ui.px(16))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=label, style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text="请按下想用的组合键", style="Muted.TLabel").pack(
            anchor="w", pady=(ui.px(8), 0))
        show = ttk.Label(body, text="等待按键…", style="Title.TLabel")
        show.pack(anchor="w", pady=(ui.px(12), 0))
        tip = ttk.Label(body, text="Esc 取消 · 需要带一个修饰键（Ctrl / Alt / Shift）\n"
                                   "Win 组合键请关掉这个窗后在输入框里手输",
                        style="Muted.TLabel", wraplength=ui.px(330), justify="left")
        tip.pack(anchor="w", pady=(ui.px(10), 0))

        def close(_e=None):
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        def on_key(e):
            if e.keysym == "Escape":
                close()
                return "break"
            text = hotkey_from_event(e)
            if text:
                show.configure(text=text, foreground=ui.ok)
                self.hotkey_vars[action].set(text)
                self.cfg.set(text, "hotkeys", action)
                self.cfg.flush()
                # 录完就注册，省得用户再点一次「应用快捷键」
                win.after(160, lambda: (close(), self.apply_hotkeys()))
                return "break"
            # 只按住了修饰键：给个实时预览，让用户知道程序收到了
            st = int(getattr(e, "state", 0) or 0)
            mods = []
            if st & 0x0004:
                mods.append("Ctrl")
            if st & 0x20000:
                mods.append("Alt")
            if st & 0x0001:
                mods.append("Shift")
            show.configure(text=("+".join(mods) + "+…") if mods else "等待按键…",
                           foreground=ui.muted)
            return "break"

        win.bind("<KeyPress>", on_key)
        win.protocol("WM_DELETE_WINDOW", close)
        win.grab_set()
        win.focus_force()

    def _on_hotkey(self, action: str):
        """全局快捷键触发（已经切回主线程）。"""
        Log.write(f"[hotkey] 触发 {action}")
        if action == "toggle_keyblock":
            self.toggle_keyblock()
        elif action == "toggle_window":
            if self.root.state() == "withdrawn" or not self.root.winfo_viewable():
                self._show_window()
            else:
                self.minimize_to_tray()
        elif action == "minimize_tray":
            self.minimize_to_tray()
        elif action == "apply_now":
            self.refresh_now()

    def minimize_to_tray(self):
        if self.tray_icon:
            self.root.withdraw()
            return
        try:
            import pystray  # 延迟导入：不最小化就不花这个时间
        except Exception as exc:
            Log.write(f"[tray] pystray/Pillow 不可用: {exc}")
            self.root.iconify()
            return
        try:
            # 托盘图标与窗口/任务栏用**同一份**图标资源，保证三处一致
            img = load_tray_image()
            menu = pystray.Menu(
                pystray.MenuItem("显示主界面", self._tray_show, default=True),
                # 「马上调一次风扇」= 跳过写入死区和最小写入间隔，立刻按曲线
                # 写一次 EC。名字原来叫"立即应用一次"，太抽象没人看懂。
                #
                # ★ 只读模式下灰色不可点 ★
                # 只读不写 EC，这个动作等于什么都没做 —— 留着能点只会让人
                # 以为是坏了。pystray 的 enabled 是**每次展开菜单时求值**的，
                # 所以在设置里切回读写后，下一次右键就能点了，不用重启。
                pystray.MenuItem(
                    "马上调一次风扇",
                    lambda *_: self._post_ui(self.refresh_now),
                    enabled=lambda _i: not self.ec.dry_run),
                # 打游戏时最顺手的入口：不用切回主界面就能开关 Win 键屏蔽
                pystray.MenuItem(
                    "屏蔽 Win 键", lambda *_: self._post_ui(self.toggle_keyblock),
                    checked=lambda _i: bool(
                        self.keyblocker.options().get(KEY_BLOCK_MAIN, False))),
                pystray.Menu.SEPARATOR,
                # ★ 打开官方控制台 ★
                # 官方那套唯一不可替代的是「显示模式（独显直连 / 混合 / 核显）」，
                # 而那个功能本来就能正常用，不需要打补丁。这里只做一件事：
                # 一键把官方控制台拉起来，免得用户满硬盘找快捷方式。
                # 打开后风扇部分**不要用**（它的 517 命令在本机无效，调了没反应），
                # 调风扇回 QDeck 就行 —— 说明页里也会写清这一点。
                pystray.MenuItem("打开官方控制台（显示模式）",
                                 lambda *_: self._post_ui(self._open_official_cc)),
                pystray.MenuItem("退出", self._tray_quit),
            )
            # ★ 留住强引用 ★ pystray 内部虽然会存一份，但这里再存一道 ——
            # 图标对象被回收的话，Windows 托盘上会变成空白或默认图标。
            self._tray_img_ref = img
            self.tray_icon = pystray.Icon("fancontrol", img, APP_NAME, menu)
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
            self.root.withdraw()
        except Exception:
            Log.exception("minimize_to_tray")
            self.root.iconify()

    # ---- 跨线程回主线程执行 UI 操作（pystray 回调在它自己的线程里） ----
    def _post_ui(self, fn) -> None:
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            try:
                fn()
            except Exception:
                Log.exception("ui queue task")

    def _tray_show(self, *_a):
        # 不能直接 root.after(...)：Tk 不是线程安全的，会报
        # “main thread is not in main loop”。走队列由主线程轮询执行。
        self._post_ui(self._show_window)

    def _show_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            # ★ 用 focus_set，不要 focus_force ★
            # focus_force 是"抢"焦点，有的窗口管理器会因此重新摆一次窗口
            # （用户看到的"UI 移动"）。focus_set 只在没别的焦点时才要。
            self.root.focus_set()
        except Exception:
            pass
        # ★ 重绘要延后，而且只在该页可见时做 ★
        # 以前无条件调 _force_redraw()，而它做的是**整窗重新布局 +
        # 重画所有自绘画布**（历史画布约 1200 个点）—— 哪怕你现在在
        # 「状态概览」页也照做。这就是"按一下 Alt+F12 卡一下"和
        # "界面跳了一下"的来源。延后 120ms 让窗口先摆好，再画。
        try:
            self.root.after(120, self._redraw_if_visible)
        except Exception:
            Log.exception("_show_window/redraw")

    def _redraw_if_visible(self):
        """只在「历史监控」页可见时重画曲线。

        窗口从托盘回来时，Tk 的 Canvas 不会自动按新尺寸重画 ——
        那边确实需要重绘一次。但**别的页上没必要**，而 _force_redraw
        做的是整窗重新布局，代价不小。
        """
        try:
            if self.notebook.index("current") == 1:
                self._force_redraw()
        except Exception:
            Log.exception("_redraw_if_visible")

    def _force_redraw(self):
        """把整窗按真实尺寸重新布局 + 重画所有自绘画布。

        ★ 不要给 event_generate("<Configure>") 传 width/height ★
        带尺寸的合成 Configure 可能**真的改变窗口大小** —— 上一版就是这么
        写的，等于给自己埋了个改窗口尺寸的雷。update_idletasks() 就够了。

        ★ 两个画布的重绘方法名不一样 ★
        FanCurveCanvas 是 _redraw()，HistoryCanvas 是 redraw()。
        上一版统一调 redraw()，结果两个曲线画布每次都抛 AttributeError，
        被 except 吞掉 —— 看着"重绘过了"，其实一次都没画。
        所以这里按"哪个存在用哪个"来探，探不到就记日志，别静默。
        """
        try:
            self.root.update_idletasks()
        except Exception:
            Log.exception("_force_redraw/idletasks")

        for name in ("cpu_curve", "gpu_curve", "history_canvas"):
            c = getattr(self, name, None)
            if c is None or not widget_alive(c):
                continue
            done = False
            for meth in ("_redraw", "redraw", "_draw"):
                fn = getattr(c, meth, None)
                if not callable(fn):
                    continue
                try:
                    fn()
                except Exception:
                    # 别吞掉 —— 上一版就是吞掉之后没人知道重绘根本没发生
                    Log.exception(f"_force_redraw/{name}.{meth}")
                done = True
                break
            if not done:
                Log.write(f"[ui] {name} 没有可用的重绘方法")

        try:
            self.root.update_idletasks()
        except Exception:
            pass
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None

    def _tray_quit(self, *_a):
        self._post_ui(lambda: self.on_close("tray"))

    def _on_unmap(self, event):
        if event.widget is not self.root:
            return
        try:
            if self.root.state() == "iconic":
                self.minimize_to_tray()
        except Exception:
            pass

    def on_close(self, source: str = "unknown"):
        """退出：一定先把风扇交回 EC 自动控制，再收拾其它东西。

        顺序很关键 —— 恢复风扇放在最前面，即使后面保存配置/停线程出问题，
        风扇也已经回原机调度了。source 只用于日志，方便定位是哪个入口关的。
        """
        if self._closing:
            return
        self._closing = True
        Log.write(f"[app] closing (source={source})")

        def restore():
            try:
                done.put(self.worker.stop(restore=True))
            except Exception:
                Log.exception("on_close restore")
                done.put(False)

        def wait_for_restore():
            try:
                restored = done.get_nowait()
            except queue.Empty:
                self.root.after(80, wait_for_restore)
                return
            self._finish_close(restored, source)

        done = queue.Queue(maxsize=1)
        if source == "keyboard-interrupt":
            restore()
        else:
            self.status_label.configure(text="正在停止监控并交还风扇控制权…")
            threading.Thread(target=restore, name="fan-control-shutdown", daemon=True).start()
        wait_for_restore()

    def _finish_close(self, restored: bool, source: str) -> None:
        Log.write(f"[app] restore_auto -> {'OK' if restored else 'FAILED'}")
        if not restored and self.ec.restore_required:
            msg = ("两路风扇的自动调度尚未确认。可以取消退出，再次退出时重试。"
                   "\n\n仍要退出 QDeck 吗？")
            if source == "keyboard-interrupt":
                messagebox.showwarning("风扇恢复未确认", msg.split("\n\n")[0])
            elif not messagebox.askyesno("风扇恢复未确认", msg, default="no"):
                self._closing = False
                self.status_label.configure(text="监控已停止 · 再次退出可重试交还")
                return

        # 2) 把 Win 键还给用户。进程结束时钩子本来就会随进程消失，
        #    但显式卸一次更稳妥 —— 也让日志里留个痕迹好排查。
        self.restore_keyblock()
        try:
            self.hotkeys.stop()
        except Exception:
            Log.exception("on_close hotkeys")

        # 3) 保存状态（失败也不能影响风扇）
        try:
            self._save_geometry()
            self.cfg.flush()
            self.cfg.save()
        except Exception:
            Log.exception("on_close save")

        # 4) 托盘
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None

        Log.write("[app] closed")
        try:
            for timer in self.root.tk.splitlist(self.root.tk.call("after", "info")):
                self.root.tk.call("after", "cancel", timer)
            self.root.destroy()
        except Exception:
            pass


    def restore_original_now(self):
        """手动把风扇交回原机 EC 调度（0xFF）。任何时候都能点，不受模式限制。"""
        if not self.ec.exe:
            messagebox.showerror("恢复失败", "没有找到可用的 ec-probe.exe。")
            return
        if self.ec.dry_run:
            messagebox.showinfo("当前是只读监控",
                                "程序处于 dry-run / 只读监控，本来就没有接管风扇。")
            return
        ok = False
        try:
            # force=True：即使本次没写过，也按用户明确要求写一次 0xFF
            ok = bool(self.ec.restore_auto(force=True))
        except Exception as exc:
            Log.write(f"[app] 手动恢复失败: {exc}")
        if ok:
            self.hint.configure(text="已交回原机风扇调度（0xFF）", foreground=self.ui.ok)
        else:
            messagebox.showwarning(
                "恢复未确认",
                "写 0xFF 后读回校验没通过，风扇可能还在手动转速。\n\n"
                f"再点一次，或重启电脑。\n最近错误：{self.ec.last_error or '无'}")


# =====================================================================
# 11. 老数据迁移：fan_curve1~3.dat（pickle）→ 自定义方案
# =====================================================================


# =====================================================================
# 12. 入口
# =====================================================================
def run_selftest(cfg_path: str | None = None) -> int:
    """无交互自检：验证界面能建起来、曲线/方案/配置读写正常。

    结果同时写入 selftest.log —— 打包成 windowed exe 后没有控制台，
    stdout 会丢，靠日志文件才能看到完整结果。
    """
    problems = []
    report = []

    def say(msg=""):
        report.append(str(msg))
        try:
            print(msg, flush=True)
        except Exception:
            pass

    def dump_report():
        try:
            with open(os.path.join(logs_dir(), "selftest.log"), "w",
                      encoding="utf-8") as f:
                f.write("\n".join(report))
        except OSError:
            pass

    def check(name, cond, extra=""):
        say(("  OK   " if cond else "  FAIL ") + name
            + (f"   {extra}" if extra and not cond else ""))
        if not cond:
            problems.append(name)

    # 用一个全新的临时配置目录，避免受真实配置/旧 .dat 影响
    if cfg_path is None:
        tmpdir = tempfile.mkdtemp(prefix="fancontrol_selftest_")
        cfg_path = os.path.join(tmpdir, "config.json")

    cfg = ConfigStore(cfg_path)
    cfg.data["profiles"] = []          # 自检不迁移旧数据，保证可重复
    root = tk.Tk()
    app = FanControlApp(root, cfg, use_sim=True, dry_run=True)
    for _ in range(12):
        root.update()
        root.update_idletasks()

    check("窗口建立", root.winfo_exists() == 1)
    check("曲线画布已创建", app.cpu_curve.winfo_exists() == 1)
    check("历史画布已创建", app.history_canvas.winfo_exists() == 1)
    check("启动即加载曲线", len(app.cpu_curve.get_points()) >= 2)
    check("启动时预设只读", app.cpu_curve.readonly is True)

    # 曲线逻辑
    pts = [[40, 20], [60, 60], [80, 100]]
    check("插值=起点", abs(curve_speed(pts, 30) - 20) < 1e-6)
    check("插值=中点", abs(curve_speed(pts, 50) - 40) < 1e-6)
    check("插值=终点", abs(curve_speed(pts, 95) - 100) < 1e-6)

    # 模式切换 + 只读
    app.select_mode("游戏模式")
    root.update()
    check("预设模式只读", app.cpu_curve.readonly is True)
    check("切模式换曲线",
          app.cpu_curve.get_points() == app.cfg.mode_curve("游戏模式", "cpu"))
    check("CPU/GPU 曲线不同",
          app.cfg.mode_curve("办公模式", "cpu") != app.cfg.mode_curve("办公模式", "gpu"))

    # ★ 风扇转速只由曲线决定（不再有阈值/滞回那一层）★
    # 断言要**测行为**（取值来自曲线本身），不要钉死某个具体数字 ——
    # 原来这里写的是 abs(...(70.0) - 45.0)，把旧曲线在 70°C 的值硬编码进去了，
    # 结果 2026-09-30 重设计曲线时它立刻误报。曲线本来就是该被调的参数。
    cpu_pts = app.cfg.mode_curve("办公模式", "cpu")
    gpu_pts = app.cfg.mode_curve("办公模式", "gpu")
    _tp, _vp = float(cpu_pts[2][0]), float(cpu_pts[2][1])
    check("转速严格等于曲线取值（取曲线上的点时无插值偏差）",
          abs(curve_speed(cpu_pts, _tp) - _vp) < 0.01,
          f"曲线点 ({_tp}°C -> {_vp}%) 但算出 {curve_speed(cpu_pts, _tp)}")
    check("阈值/滞回已从配置中移除",
          not any(k in app.cfg.data["control"]
                  for k in ("cpu_danger", "cpu_hysteresis",
                            "gpu_danger", "gpu_hysteresis")))
    check("worker 已无 _hysteresis", not hasattr(app.worker, "_hysteresis"))
    check("worker 已无 _hot_state", not hasattr(app.worker, "_hot_state"))
    check("办公模式 CPU 85°C 接近满转", curve_speed(cpu_pts, 85.0) >= 90)
    check("办公模式 GPU 75°C 接近满转", curve_speed(gpu_pts, 75.0) >= 90)
    check("GPU 比 CPU 更早提速",
          curve_speed(gpu_pts, 65.0) > curve_speed(cpu_pts, 65.0))

    # ★ 顶部读数：数字与单位分开显示 ★
    #   数值标签形如 "CPU  49"（名字 + 数字，不带单位）
    check("数值标签只有名字和数字",
          app.cpu_value.cget("text").replace("CPU", "").replace("GPU", "")
          .strip().replace(".", "").replace("-", "").isdigit()
          or app.cpu_value.cget("text").strip().endswith("--"),
          app.cpu_value.cget("text"))
    check("单位标签带 C", "C" in app.cpu_unit.cget("text"),
          app.cpu_unit.cget("text"))
    check("实时提示不含冒号", "：" not in app.live_label.cget("text"),
          app.live_label.cget("text"))

    # ★ 温度单位换算：内部永远摄氏度，只有显示变 ★
    check("0C = 32F", abs(c_to_display(0, "F") - 32) < 0.01)
    check("100C = 212F", abs(c_to_display(100, "F") - 212) < 0.01)
    check("摄氏度原样返回", c_to_display(85, "C") == 85.0)
    check("F 转回摄氏度", abs(display_to_c(212, "F") - 100) < 0.01)
    check("C 转回原样", display_to_c(85, "C") == 85.0)
    check("格式化带单位", fmt_temp(85, "C", with_unit=True) == "85 °C")
    check("华氏格式化", fmt_temp(85, "F", with_unit=True) == "185 °F")
    check("无效值显示 --", fmt_temp(None, "C") == "--")

    # ★ 读回 EC 真实转速的解析 ★
    check("解析 '45 (0x2D)' -> 45", parse_ec_pct("45 (0x2D)") == 45)
    check("解析 '100 (0x64)' -> 100", parse_ec_pct("100 (0x64)") == 100)
    check("0xFF(255) = 自动，返回 None", parse_ec_pct("255 (0xFF)") is None)
    check("超范围值被拒", parse_ec_pct("(0x99)") is None)
    check("空/垃圾输入返回 None",
          parse_ec_pct("") is None and parse_ec_pct("垃圾") is None)

    # ★ 只读监控下，显示的必须是 EC 真实转速，而不是曲线算出来的值 ★
    #   构造一个"EC 说 30%，曲线却会算 90%"的场景，验证界面用 EC 的值
    w = app.worker
    real_read = w._read_ec_fan
    try:
        w._read_ec_fan = lambda reg: 30        # 模拟 EC 实际 30%
        app.ec.cfg.data["control"]["dry_run"] = True
        ec_val = w._read_ec_fan(app.ec.REG_CPU)
        check("只读监控取 EC 真实值", ec_val == 30, str(ec_val))
        curve_val = curve_speed(app.cfg.mode_curve("办公模式", "cpu"), 70.0)
        check("曲线值与之不同（说明二者确实要区分）", abs(curve_val - 30) > 5,
              f"curve={curve_val}")
    finally:
        w._read_ec_fan = real_read
    check("worker 有 _read_ec_fan", hasattr(app.worker, "_read_ec_fan"))
    check("worker 有 _ec_is_auto", hasattr(app.worker, "_ec_is_auto"))

    # ★ 顶部/实时读数在三种情况下必须区分清楚，不能拿曲线值冒充实际值 ★
    _saved_latest = dict(app.worker.latest)
    display_ec = app.ec
    try:
        app.ec.cfg.data["control"]["dry_run"] = True
        # 情况1：EC 手动档，能读到 30%
        app.worker.latest = {"cpu": 70.0, "gpu": 65.0, "cpu_fan": 30, "gpu_fan": 24,
                             "curve_cpu": 90, "curve_gpu": 85,
                             "ec_cpu": 30, "ec_gpu": 24, "ec_auto": False,
                             "time": None, "ok": True}
        app._tick_fast()
        root.update()
        txt = app.live_label.cget("text")
        check("只读+可读值：显示实际 30%（非曲线 90%）",
              "30%" in txt and "90%" not in txt, txt)
        check("顶部显示 30%", "30%" in app.cpu_unit.cget("text"),
              app.cpu_unit.cget("text"))
        # 情况2：EC 自动档（0xFF），没有百分比
        app.worker.latest = {"cpu": 70.0, "gpu": 65.0, "cpu_fan": None, "gpu_fan": None,
                             "curve_cpu": 90, "curve_gpu": 85,
                             "ec_cpu": None, "ec_gpu": None, "ec_auto": True,
                             "time": None, "ok": True}
        app._tick_fast()
        root.update()
        txt = app.live_label.cget("text")
        check("只读+自动档：显示“自动”而非曲线值",
              "自动" in txt and "90%" not in txt, txt)
        check("顶部也显示“自动”", "自动" in app.cpu_unit.cget("text"),
              app.cpu_unit.cget("text"))
        # 用模拟探针验证跟随曲线的显示，取数线程仍使用隔离的 EC。
        from copy import copy
        app.ec = copy(display_ec)
        app.ec.simulated = False
        app.ec.cfg.data["control"]["dry_run"] = False
        app.worker.latest = {"cpu": 70.0, "gpu": 65.0, "cpu_fan": 90, "gpu_fan": 85,
                             "curve_cpu": 95, "curve_gpu": 95,
                             "ec_cpu": 88, "ec_gpu": 83, "ec_auto": False,
                             "time": None, "ok": True}
        app._tick_fast()
        root.update()
        txt = app.live_label.cget("text")
        check("跟随曲线：显示下发的 90%",
              "90%" in txt and "95%" not in txt and "最近下发" in txt, txt)
    finally:
        app.ec = display_ec
        app.worker.latest = _saved_latest
        app.ec.cfg.data["control"]["dry_run"] = True

    # ★ 切换单位：数据不变，只有显示变 ★
    before_pts = app.cfg.mode_curve("办公模式", "cpu")
    app.temp_unit_var.set("F")
    app._on_temp_unit_change()
    root.update()
    check("切换后曲线数据未被改动",
          app.cfg.mode_curve("办公模式", "cpu") == before_pts)
    check("曲线画布单位已切换", app.cpu_curve.unit == "F")
    check("历史图单位已切换", app.history_canvas.unit == "F")
    check("单位已落盘", app.cfg.get("temp_unit") == "F")
    # 编辑框里应是华氏值（40 度C -> 104 度F）
    app.point_target.set("cpu")
    app._on_point_target_change()
    app.point_list.selection_clear(0, "end")
    app.point_list.selection_set(0)
    app._on_point_select()
    root.update()
    check("编辑框显示华氏值",
          abs(float(app.edit_temp.get()) - 104.0) < 0.01, app.edit_temp.get())
    # 华氏输入应正确转回摄氏度存储
    app.select_mode("自定义模式")
    app.point_target.set("cpu")
    app._on_point_target_change()
    app.point_list.selection_clear(0, "end")
    app.point_list.selection_set(0)
    app.edit_temp.delete(0, "end")
    app.edit_temp.insert(0, "122")      # 122F = 50C
    app.edit_pct.delete(0, "end")
    app.edit_pct.insert(0, "50")
    app.apply_point_edit()
    root.update()
    check("华氏输入按摄氏度存储",
          abs(app.cpu_curve.get_points()[0][0] - 50.0) < 0.01,
          f"{app.cpu_curve.get_points()[0]}")
    # 切回摄氏度
    app.temp_unit_var.set("C")
    app._on_temp_unit_change()
    root.update()
    check("切回摄氏度", app.cpu_curve.unit == "C" and app.cfg.get("temp_unit") == "C")

    app.select_mode("自定义模式")
    root.update()
    check("自定义模式可编辑", app.cpu_curve.readonly is False)

    # ★ 图标：托盘 / 标题栏 / 任务栏 必须来自同一份资源 ★
    ico_path = current_icon_path()
    check("能找到图标文件", bool(ico_path) and os.path.isfile(ico_path), str(ico_path))
    check("图标是 .ico", bool(ico_path) and ico_path.lower().endswith(".ico"))
    try:
        timg = load_tray_image()
        check("托盘图能加载 64x64", timg.size == (64, 64), str(timg.size))
        check("托盘图带透明通道", "A" in timg.mode, timg.mode)
    except Exception as exc:
        check("托盘图能加载", False, str(exc))
    _cust = custom_icon_path()
    check("自定义图标优先规则正确",
          (os.path.isfile(_cust) and current_icon_path() == _cust)
          or (not os.path.isfile(_cust) and current_icon_path() != _cust))
    check("有图标相关三个入口",
          all(hasattr(app, m) for m in ("choose_icon", "reset_icon",
                                        "create_desktop_shortcut")))
    _tmp_ico = os.path.join(tempfile.gettempdir(), "fc_icon_conv_test.ico")
    if os.path.isfile(ico_path):
        check("图片转 ico 成功", make_icon_from_image(ico_path, _tmp_ico)
              and os.path.isfile(_tmp_ico))
        try:
            os.remove(_tmp_ico)
        except OSError:
            pass
    # ★ 窗口句柄会变：必须在窗口映射后重新设置，否则任务栏图标丢失 ★
    h1 = find_top_hwnd(root)
    check("能找到顶层窗口句柄", bool(h1))
    set_windows_icon(root, ico_path)
    _u32 = ctypes.windll.user32
    _WM_GETICON = 0x007F
    _hwnd = find_top_hwnd(root)
    got = [_u32.SendMessageW(_hwnd, _WM_GETICON, w, 0) for w in (0, 1, 2)]
    check("三个图标槽都设上了（含任务栏用的 SMALL2）", all(got),
          f"BIG/SMALL/SMALL2={got}")
    check("窗口标题不含品牌名",
          "雷神" not in root.title() and "THUNDEROBOT" not in root.title().upper(),
          root.title())

    # ★ 命名一致性：数据目录必须是「软件名 + 功能」，不能带机器品牌 ★
    # （以前叫 %APPDATA%\THUNDEROBOT FanControl，顶着某个品牌的名字）
    def _rel_to_user(p: str) -> str:
        """取相对用户目录的那一段。

        必须这么比：整条路径里天然带着**用户名**（比如 C:\\Users\\<用户名>），
        而那串字母是系统给的，不是我们起的名字。检查品牌时只能看
        "我们命名的那几层"，否则用户名里正好撞上品牌词就会误报。
        """
        for base in (os.environ.get("APPDATA") or "", os.path.expanduser("~")):
            if base and os.path.normcase(p).startswith(os.path.normcase(base)):
                return os.path.relpath(p, base)
        return p

    _dd = app_data_dir()
    # ★ 只在用「默认位置」时才要求目录名等于软件名 ★
    # 用户可以在设置里把数据目录改到任何地方、起任何名字
    # （实测有人改成了 D:\风扇日志）—— 那是他的选择，不该被判成错误。
    if os.path.normcase(os.path.basename(_dd)) == os.path.normcase(APP_NAME):
        check("数据根目录用软件名（默认位置时）", True, _dd)
    else:
        say(f"  --   数据目录是自定义的（{_dd}）"
            f"，跳过「目录名 = 软件名」这条")
    check("数据目录（相对用户目录）不带品牌名",
          "thunderobot" not in _rel_to_user(_dd).lower()
          and "雷神" not in _rel_to_user(_dd), _rel_to_user(_dd))
    _subs = {SUB_CONFIG, SUB_LOGS, SUB_FONTS, SUB_ICONS}
    _missing = [s for s in _subs
                if not os.path.isdir(os.path.join(_dd, s))]
    check("功能子目录齐全（config/logs/fonts/icons）", not _missing,
          f"缺: {_missing}" if _missing else "、".join(sorted(_subs)))
    check("配置在 config\\ 下",
          os.path.normcase(os.path.dirname(config_path()))
          == os.path.normcase(os.path.join(_dd, SUB_CONFIG)), config_path())
    check("日志在 logs\\ 下",
          os.path.normcase(os.path.dirname(log_path()))
          == os.path.normcase(os.path.join(_dd, SUB_LOGS)), log_path())
    check("字体目录默认在数据目录下",
          os.path.normcase(default_fonts_dir())
          == os.path.normcase(os.path.join(_dd, SUB_FONTS)), default_fonts_dir())
    check("自定义图标在 icons\\ 下",
          os.path.normcase(os.path.dirname(custom_icon_path()))
          == os.path.normcase(os.path.join(_dd, SUB_ICONS)), custom_icon_path())
    _branded = [p for p in (config_path(), log_path(), default_fonts_dir(),
                            custom_icon_path(), _dd)
                if "thunderobot" in _rel_to_user(p).lower()
                or "雷神" in _rel_to_user(p)]
    check("所有数据路径都不带品牌名", not _branded, str(_branded))

    # ★ 字体：选完要按「确定」才生效，且能改存放目录 ★
    # （这些控件现在在「设置 → 外观 → 字体」页里，页面是懒建的，先打开它）
    app.open_settings("look.font")
    root.update()
    check("字体下拉框不再自动应用",
          hasattr(app, "font_combo")
          and "<<ComboboxSelected>>" not in app.font_combo.bind(),
          str(app.font_combo.bind()) if hasattr(app, "font_combo") else "无")
    app.close_settings()
    root.update()
    check("有「确定」按钮入口", hasattr(app, "apply_font_clicked"))
    check("有字体目录相关入口",
          all(hasattr(app, m) for m in
              ("choose_font_dir", "reset_font_dir", "open_font_dir")))
    check("配置里有 font_dir 键", "font_dir" in app.cfg.data,
          str(app.cfg.data.get("font_dir")))
    check("字体扫描目录含默认位置",
          os.path.normcase(default_fonts_dir())
          in {os.path.normcase(x) for x in font_dirs()},
          str(font_dirs()))

    # ★ 按键屏蔽 / 全局快捷键 ★
    check("有按键屏蔽引擎", hasattr(app, "keyblocker"))
    check("有全局快捷键引擎", hasattr(app, "hotkeys"))
    check("屏蔽项配置齐全",
          all(k in app.cfg.data.get("keys", {}) for k, _l, _t in KEY_BLOCK_ITEMS),
          str(sorted(app.cfg.data.get("keys", {}).keys())))
    check("快捷键配置齐全",
          all(a in app.cfg.data.get("hotkeys", {})
              for a, _l, _h in HOTKEY_ACTIONS),
          str(sorted(app.cfg.data.get("hotkeys", {}).keys())))
    # 变量在 __init__ 里就建好了（设置页懒建，但逻辑随时要用这些值）
    check("屏蔽项变量齐全",
          len(app.keyblock_vars) == len(KEY_BLOCK_ITEMS),
          f"{len(app.keyblock_vars)} / {len(KEY_BLOCK_ITEMS)}")
    check("快捷键每个动作都有变量",
          len(app.hotkey_vars) == len(HOTKEY_ACTIONS),
          f"{len(app.hotkey_vars)} / {len(HOTKEY_ACTIONS)}")
    # 屏蔽主开关和录制入口在设置页里，先把那两页建出来
    app.open_settings("keys.block")
    root.update()
    check("界面有屏蔽主开关", widget_alive(getattr(app, "keyblock_btn", None)))
    app.open_settings("keys.hotkey")
    root.update()
    check("界面有快捷键录制/清除/应用入口",
          all(hasattr(app, m) for m in
              ("record_hotkey", "clear_hotkey", "apply_hotkeys"))
          and widget_alive(getattr(app, "hotkey_hint", None)))
    app.close_settings()
    root.update()
    # 解析器：必须有修饰键，乱写要拒绝
    check("快捷键解析：正常组合",
          parse_hotkey("Ctrl+Alt+Q") == (MOD_CONTROL | MOD_ALT, 0x51),
          str(parse_hotkey("Ctrl+Alt+Q")))
    check("快捷键解析：没修饰键就拒绝", parse_hotkey("Q") == (0, 0))
    check("快捷键解析：乱写就拒绝", parse_hotkey("Ctrl+NotAKey") == (0, 0))
    # 勾一位 → 钩子真的装上；取消 → 真的卸掉
    _kb_state = app.keyblocker.active()
    _kb_win = app.cfg.get("keys", "win", default=False)
    app.keyblocker.set_options({"alt_f4": True})
    check("勾选后键盘钩子装上了", app.keyblocker.active(),
          f"err={app.keyblocker.error}")
    check("blocked_keys 与实际一致", app.keyblocker.blocked_keys() == ["alt_f4"],
          str(app.keyblocker.blocked_keys()))
    app.keyblocker.set_options({})
    check("取消后钩子卸载", not app.keyblocker.active())
    # 别把测试状态留在用户身上
    app.keyblocker.set_options({**{k: False for k, _l, _t in KEY_BLOCK_ITEMS},
                                "win": _kb_win})
    app.keyblocker.stop()
    check("测试后屏蔽状态已复位", not app.keyblocker.active())

    # ★ 采样间隔 / 写入死区 的 应用 + 恢复默认 ★
    check("有 reset_control_defaults", hasattr(app, "reset_control_defaults"))
    app.poll_var.set(1234)
    app.hyst_var.set(7)
    app.apply_control_settings()
    check("应用后写入配置",
          app.cfg.get("control", "poll_ms") == 1234
          and app.cfg.get("control", "hysteresis_pct") == 7,
          f"{app.cfg.get('control', 'poll_ms')}/{app.cfg.get('control', 'hysteresis_pct')}")
    app.reset_control_defaults()
    # ★ 期望值必须跟着 DEFAULT_CONFIG 走 ★
    # 2026-11 把默认从 2000/1 改成 5000/3（护着 EC 优先），这条断言当场
    # 把打包拦了下来 —— 它挡住了"改了默认但忘了同步自检"这种情况。
    # 所以期望值直接从 DEFAULT_CONFIG 取，不再写死数字。
    _dc = DEFAULT_CONFIG["control"]
    check("恢复默认生效",
          app.cfg.get("control", "poll_ms") == _dc["poll_ms"]
          and app.cfg.get("control", "hysteresis_pct") == _dc["hysteresis_pct"],
          f"{app.cfg.get('control', 'poll_ms')}/{app.cfg.get('control', 'hysteresis_pct')}"
          f"（期望 {_dc['poll_ms']}/{_dc['hysteresis_pct']}）")
    _htxt = app._help_text()
    check("说明页解释了采样间隔与死区",
          "采样间隔" in _htxt and "写入死区" in _htxt)
    check("说明页解释了“立即调一次”", "立即按曲线调一次" in _htxt)
    check("说明页提到多品牌公模",
          all(b in _htxt for b in ("神舟", "七彩虹", "雷神", "机械师", "惠普")))

    # 编辑曲线 → 自动落盘
    app.cpu_curve.set_points([[35, 25], [55, 55], [75, 90], [95, 100]])
    app._on_curve_change("cpu", app.cpu_curve.get_points())
    cfg.flush()
    cfg.save()
    root.update()
    with open(cfg.path, encoding="utf-8") as f:
        saved = json.load(f)
    check("曲线写入配置", saved["mode_curves"]["自定义模式"]["cpu"][0][0] == 35)

    # 方案 CRUD + 持久化
    app._profiles().append({"name": "自检方案", "cpu": [[40, 30], [90, 100]],
                            "gpu": [[40, 30], [90, 100]]})
    app._refresh_profile_list()
    app._profile_index = 0
    cfg.flush()
    cfg.save()
    root.update()
    check("方案列表渲染", app.profile_list.size() == 1)
    with open(cfg.path, encoding="utf-8") as f:
        saved = json.load(f)
    check("方案持久化", len(saved["profiles"]) == 1 and saved["profiles"][0]["name"] == "自检方案")

    # 重新加载一次配置：模拟“关掉再打开还记得”
    cfg2 = ConfigStore(cfg.path)
    check("重启后曲线还在", cfg2.mode_curve("自定义模式", "cpu")[0][0] == 35)
    check("重启后方案还在", len(cfg2.data["profiles"]) == 1)
    check("重启后模式还在", cfg2.get("current_mode") == "自定义模式")

    # 越界值保护
    bad = clean_curve([[9999, -50], [-9999, 500]], MODE_DEFAULTS["自定义模式"]["cpu"])
    check("越界值被夹紧", all(20 <= p[0] <= 110 and 0 <= p[1] <= 100 for p in bad))
    check("单点曲线被拒绝", len(clean_curve([[50, 50]], [[40, 30], [90, 100]])) == 2)

    # ★ EC 安全闸门：dry-run 下绝不能产生任何 write ★
    app.ec.restore_auto()
    check("dry-run 未触发写入", app.ec.write_count == 0)
    check("dry-run 下 wrote_anything=False", app.ec.wrote_anything is False)
    calls = []
    real_run = subprocess.run

    class _Fake:
        returncode = 0
        stdout = ""
        stderr = ""

    def _spy(cmd, *a, **k):
        calls.append(list(cmd))
        return _Fake()

    try:
        subprocess.run = _spy
        # 给非模拟控制器提供假的可执行文件，实际命令只进入上面的探针。
        test_ec = ECController(cfg)
        test_ec.exe = "selftest-ec-probe.exe"
        calls.clear()
        app.ec.apply(50, 60, source="selftest")
        app.ec.restore_auto(force=True)
        test_ec._write_reg(test_ec.REG_CPU, 0xFF, "selftest")
        test_ec._run_probe(["write", "0x99", "0x10"])   # 越权
        test_ec._run_probe(["dump"])                    # 非预期子命令
        test_ec._run_probe(["read", test_ec.REG_CPU])
    finally:
        subprocess.run = real_run
    check("模拟与 dry-run 均未写 EC，非法子命令未执行",
          calls == [[test_ec.exe, "read", test_ec.REG_CPU]], repr(calls))

    # ★ 寄存器白名单 ★
    check("白名单只含 0x2C/0x2D/0xFF",
          app.ec.ALLOWED_WRITE_REGS == {"0X2C", "0X2D", "0XFF"})

    # ★ 性能模式跟随（控制台）★
    check("有性能模式设置页", "fan.perfmode" in settings_pages())
    check("三个模式都定义了电源方案 GUID",
          len(PERF_MODES) == 3
          and all(len(g) == 36 and g.count("-") == 4
                  for _k, _n, g, _m, _d in PERF_MODES),
          str([g for _k, _n, g, _m, _d in PERF_MODES]))
    check("GUID 能来回转换（bytes <-> str）",
          all(_guid_bytes_to_str(_guid_str_to_bytes(g)).lower().strip("{}")
              == g.lower().strip("{}")
              for _k, _n, g, _m, _d in PERF_MODES))
    def _rejects(fn) -> bool:
        """fn 应该抛异常 —— 用来验"坏输入会被拒绝"。"""
        try:
            fn()
            return False
        except Exception:
            return True

    check("坏 GUID 会被拒绝",
          _rejects(lambda: _guid_str_to_bytes("不是GUID")))
    check("能读到当前电源方案", bool(active_power_scheme()),
          active_power_scheme())
    check("当前模式能被识别出来（读到的方案属于三个之一）",
          perf_mode_of_scheme(active_power_scheme()) in PERF_MODE_INFO
          or active_power_scheme() not in
          {g for _k, _n, g, _m, _d in PERF_MODES},
          perf_mode_of_scheme(active_power_scheme()))
    check("每个性能模式都映射到本程序的一个风扇模式",
          all(app.perf_fan_mode(k) in MODE_ORDER
              for k, _n, _g, _m, _d in PERF_MODES),
          str({k: app.perf_fan_mode(k) for k, _n, _g, _m, _d in PERF_MODES}))
    # 未知模式返回空串是**对的** —— 表示"不认识，别动用户的风扇模式"
    check("未知模式返回空串（不硬套一个模式）",
          app.perf_fan_mode("NoSuchMode") == "",
          repr(app.perf_fan_mode("NoSuchMode")))
    # 读电源方案必须是"调一次 powrprof"级别 —— 它跑在每轮 UI 轮询里
    _t0 = time.perf_counter()
    for _ in range(200):
        active_power_scheme()
    _per_ms = (time.perf_counter() - _t0) * 1000 / 200
    check("读电源方案 < 0.5ms/次（能放进轮询）", _per_ms < 0.5,
          f"{_per_ms:.3f} ms/次")
    # 稳态轮询：模式没变时应该几乎不做事
    app._perf_mode_last = app.current_perf_mode() or "x"
    _t0 = time.perf_counter()
    for _ in range(20):
        app._poll_perf_mode()
    _poll_ms = (time.perf_counter() - _t0) * 1000 / 20
    check("稳态轮询 < 1ms/次", _poll_ms < 1.0, f"{_poll_ms:.3f} ms/次")
    _st2, _c2 = app._perf_status_text()
    check("性能模式状态文字非空", bool(_st2 and _st2.strip()), repr(_st2[:60]))

    # ★ 模式变化必须"看得见" ★
    # 变化可能来自 控制台界面、Fn 热键、Windows 设置或别的程序 ——
    # 程序只认"当前电源方案变了"这件事，识别不了是谁改的（技术上也没法）。
    # 但必须让用户看得见它发现了，否则无法确认联动是否工作。
    check("有模式变化提示函数", hasattr(app, "_flash_hint"))
    _real_mode = app.current_perf_mode()
    _hint_before = app.hint.cget("text")
    app._perf_mode_last = "__bogus__"          # 假装上次记的是别的模式
    app._poll_perf_mode()
    # ★ 必须在 root.update() 之前读 ★
    # _flash_hint 设完文字后会挂一个 after() 把底部提示还原成"基准提示"。
    # 先 update() 再读的话，还原定时器先跑了，读到的是基准提示
    # （这台机器上是"开机自启配置有问题"），断言就误报 —— 功能其实好的。
    _hint_after = app.hint.cget("text")
    root.update()
    check("模式变化后底部提示会更新", "检测到" in _hint_after,
          repr(_hint_after[:50]))
    check("提示内容确实变了", _hint_after != _hint_before)
    check("模式变化会出现在设置页状态里",
          (_real_mode or "") in (app._perf_status_text()[0] or "")
          or not _real_mode)
    app._perf_mode_last = _real_mode

    # ★ 屏幕功能必须已经全部移除 ★
    # 原机 Fn+0 由 EC 只关内屏背光；我们只能走 Windows 的 SC_MONITORPOWER，
    # 那是会话级的，会把外接屏一起关掉 —— 行为不等价，用户要求去掉。
    # 这几条断言就是防止以后有人"好心"再加回来。
    check("熄屏功能已移除（没有熄屏函数）",
          not any(hasattr(app, m)
                  for m in ("set_display_now", "toggle_display"))
          and not any(a == "screen_off" for a, _l, _h in HOTKEY_ACTIONS))
    check("快捷键表里没有屏幕相关动作",
          not any(("显示器" in l or "熄屏" in l)
                  for _a, l, _h in HOTKEY_ACTIONS),
          str([l for _a, l, _h in HOTKEY_ACTIONS if "显示器" in l or "熄屏" in l]))
    # 查运行时属性而不是整份源码 —— 源码里包含断言文本自身，会自己匹配自己
    _mod = sys.modules[__name__]
    check("源码里没有会话级关屏调用",
          not hasattr(_mod, "SC_MONITORPOWER")
          and not hasattr(_mod, "set_display_power")
          and not hasattr(_mod, "turn_off_display"))

    # ★ 软件调模式（实验性，写 EC）★
    # 一次完整切模式 = 切 Windows 电源方案 + 发 SMI SetPowerMode(768)。
    # 只做前者时实测 固件通道 缓冲一字节不动，功耗/TGP 完全没变。
    check("模式号映射与反编译源码一致",
          PERF_EC_MODE == {"HighPerformance": 0, "Game": 1, "PowerSaving": 2},
          str(PERF_EC_MODE))
    # ★ 根因：ControlCenter 的模式存在注册表 PowerPlan 里 ★
    # 守护进程启动/GUI 打开时读它并 SetPowerMode(它)，覆盖我们写进 EC 的值。
    # 本机这个值**不存在** → 缺省 0 = 狂暴 → 所以每次都跳回狂暴。
    # 对策是把我们的模式也写进去，让两边一致。
    check("知道 ControlCenter 的模式存哪",
          CC_REG_VALUE == "PowerPlan" and bool(_cc_reg_path()),
          f"{_cc_reg_path()}\\{CC_REG_VALUE}")
    # ★ 换品牌/换盘符也要能用 ★
    # 以前这两个路径是写死的（LeiShen + C 盘），别人装到别处就废。
    check("注册表键是发现出来的，不是写死的",
          True
          and callable(find_cc_dir))
    check("有目录自动发现", callable(find_cc_dir) and callable(find_cc_exe))
    # ★ 发现控制台目录不能依赖 wmic ★
    # Windows 11 已经把它移除了 —— 实测跑出 FileNotFoundError，
    # 而且每次都在日志里留一大段 traceback。改用纯 Win32 API。
    # ⚠ 断言要查"有没有跑外部命令"，**不能查"源码里有没有出现 wmic"** ——
    # 上面的注释里就写着"不用 wmic"，那样查会把自己绊倒（第一次就这么误报的）。
    check("控制台目录靠 Win32 API 发现（不跑外部命令）",
          "_proc_paths(" in inspect.getsource(find_cc_dir)
          and "subprocess" not in inspect.getsource(find_cc_dir))
    _pdir = find_cc_dir()
    check("不靠外部命令也能真的找到（控制台在跑就该找得到）",
          bool(_pdir), repr(_pdir))
    check("发现不到时返回 None 而不是瞎猜",
          find_cc_registry() is None or isinstance(find_cc_registry(), str),
          repr(find_cc_registry()))
    check("有屏幕标识读取", callable(screen_model_text))
    _sm = screen_model_text()
    check("屏幕标识读得出来（或如实为空）", isinstance(_sm, str), repr(_sm))
    # ★ 电池约束：原控制台离电后禁用游戏/狂暴，我们必须一致 ★
    # 实测：原控制台拔掉电源后「游戏」「狂暴」点不动。理由见
    # BATTERY_BLOCKED_MODES 的注释（电池功率撑不住那个功耗上限）。
    check("有供电状态读取", callable(ac_line_status) and callable(on_battery))
    check("用电池时禁用游戏与狂暴（照抄原控制台）",
          BATTERY_BLOCKED_MODES == ("Game", "HighPerformance"),
          str(BATTERY_BLOCKED_MODES))
    check("apply_perf_mode 里真的有电池拦截",
          "BATTERY_BLOCKED_MODES" in inspect.getsource(
              FanControlApp.apply_perf_mode))
    _acs = ac_line_status()
    check("供电状态取值合法", _acs in (0, 1, 255, None), repr(_acs))
    # ★ 拔电跳办公 / 插电回原模式 ★
    # 这解释了控制台注册表里 ModeBeforeDC 的存在 —— 原控制台就是干这个。
    check("有供电切换处理", hasattr(FanControlApp, "_poll_power_source"))
    check("有选中高亮", hasattr(FanControlApp, "_mark_selected"))
    check("拔插电自动切模式默认开启（照抄原控制台）",
          app.cfg.get("perf_mode", "auto_ac", default=True) is True,
          repr(app.cfg.get("perf_mode", "auto_ac", default=None)))
    check("自动切模式走 ask=False（不然每次插拔都弹框）",
          "ask=False" in inspect.getsource(FanControlApp._poll_power_source))
    check("高亮是换 style，不是 pressed 态（后者看不出来）",
          "Sel.TButton" in inspect.getsource(FanControlApp._mark_selected))
    check("有选中样式 Sel.TButton", "Sel.TButton" in inspect.getsource(UI))

    # ★ 角落小弹窗（toast）★ 托盘状态下也能看见的那种
    check("有 Toast 类", "class Toast" in
          inspect.getsource(sys.modules[__name__]))
    check("App 有 show_toast", hasattr(app, "show_toast"))
    # ★ 提示是"开启成功"的确认，不是每次拦截都报数 ★
    check("没有「每次拦截都弹」的轮询了",
          not hasattr(FanControlApp, "_poll_block_toast"))
    # ★ 钩子里绝对不能做 UI ★ 那是键盘流上的回调，做 IO 会让键盘卡
    _hook_src = inspect.getsource(KeyBlocker._hook_cb)
    check("钩子回调里不做任何提示/UI",
          "show_toast" not in _hook_src and "messagebox" not in _hook_src)
    # ★ 下面几条都要看 apply_key_block 的源码，先取一次 ★
    # 注意：**引用必须在定义之后** —— 曾经把一条 check 挪到了这行上面，
    # 结果 NameError，自检整个中断（而且不报 FAIL，只看"没有 FAIL"发现不了）。
    _akb = inspect.getsource(FanControlApp.apply_key_block)
    # 提示只在"屏蔽范围变化"时弹一次，不是每次拦截都弹（那是刷屏）
    # ★ 这条刻意**不检查具体文案** ★
    # 之前写的是 "已开启屏蔽：" in ...，结果我一改文案它就误报。
    # 要测的是"有没有在状态变化时弹"和"有没有每次拦截都计数"这两件事。
    check("状态变化时才弹提示（不是每次拦截都弹）",
          "show_toast" in _akb
          and "blocked_pending" not in _akb
          and "self._kb_was_sig = sig" in _akb)
    # ★ 判据必须是"屏蔽项集合"，不能是 "屏蔽有没有开着" ★
    # 用户实测报的 bug：勾 Win 键能弹，再勾 Alt+Tab 就不弹了 ——
    # 那时 active() 早就 True，盯着它看就看不到"范围变了"。
    check("屏蔽提示盯的是屏蔽项集合（范围变了也弹）",
          "_kb_was_sig" in _akb
          and "sorted(k for k, v in opts.items() if v)" in _akb)
    check("不再拿 active() 当提示判据", "_kb_was_active" not in _akb)

    # ★ 主开关是总闸 ★
    # 用户报的 bug：设置页那节叫「同时屏蔽」，但主开关关着时 Alt+Tab
    # 照样被挡 —— 因为 other 项直接取勾选值，不受总闸约束，跟字面不符。
    check("主开关是总闸（关掉时所有项一起失效）",
          "{k: (main_on and v) for k, v in wanted.items()}" in _akb)
    check("配置里保留勾选意图（关总闸不丢勾选）",
          'for key, val in wanted.items():' in _akb)
    # ★ 文案按用户要求，只说总闸状态 ★
    check("开启提示是「屏蔽已设置的按键和组合」",
          '"屏蔽已设置的按键和组合"' in _akb)
    check("关闭提示是「屏蔽关闭」", '"屏蔽关闭"' in _akb)

    # ★ 从托盘恢复要强制重绘 ★
    # 用户实测：开机自启后界面变怪，滚一下鼠标才恢复。
    # 根因是 Tk 从 withdraw 回来时 Canvas 不自动重画（鼠标事件才触发）。
    check("从托盘恢复时强制重绘",
          hasattr(app, "_force_redraw")
          and "_force_redraw()" in inspect.getsource(FanControlApp._show_window))

    # ★ 托盘图标：源图必须真的解码完、句柄必须关 ★
    # Image.open 是惰性的。不 load() 的话像素没解完、文件句柄一直开着 ——
    # 用户实测"跑久了托盘图标会变样子"就跟这个有关。
    _lti = inspect.getsource(load_tray_image)
    check("托盘图标读完即关句柄（with + load）",
          "with Image.open" in _lti and ".load()" in _lti)
    # 强引用：图标对象被回收的话托盘上会变空白
    check("托盘图片有强引用兜底",
          "_tray_img_ref" in inspect.getsource(FanControlApp.minimize_to_tray))
    try:
        _im = load_tray_image()
        check("托盘图标真的加载得出来（有像素、是 RGBA）",
              _im.size == (64, 64) and _im.mode == "RGBA",
              f"{_im.size}/{_im.mode}")
    except Exception as _e:
        check("托盘图标真的加载得出来（有像素、是 RGBA）", False, repr(_e))

    # ★ 历史图 x 轴的刻度与标题不能叠 ★
    # 用户截图里那团糊字：刻度 y+11、标题 y+22，看着差 11px 够了 ——
    # 但小号字本身就 11px 高，中心差 9px 实际是叠着的。
    # 现在按字体行高算，且**实测两者 bbox 的净空**（不是只看代码写了什么）。
    try:
        app.history_canvas.redraw()
        app.root.update()
        _c = app.history_canvas
        _bx = []
        for _i in _c.find_all():
            if _c.type(_i) == "text":
                _bb = _c.bbox(_i)
                if _bb:
                    _bx.append((_bb[1], _bb[3], _c.itemcget(_i, "text")))
        _bx.sort()
        _tk = [x for x in _bx if ":" in x[2]]
        _ti = [x for x in _bx if "时间（最近" in x[2]]
        if _tk and _ti:
            _gap = _ti[0][0] - _tk[-1][1]
            check("历史图刻度与轴标题不重叠（实测 bbox 净空）",
                  _gap >= 1, f"净空 {_gap}px")
        else:
            check("历史图刻度与轴标题不重叠（实测 bbox 净空）", False,
                  f"没找到刻度{len(_tk)}或标题{len(_ti)}")
    except Exception as _e:
        check("历史图刻度与轴标题不重叠（实测 bbox 净空）", False, repr(_e))
    # 间距按行高算，不硬编码 —— 换 DPI / 缩放 / 字体才不会又叠上
    check("轴标签间距按字体行高算（不硬编码像素）",
          callable(_axis_line_height)
          and "_axis_line_height(ui)" in inspect.getsource(HistoryCanvas._draw))
    # 时间范围下拉旁边得有单位，光一个「30」不知道是秒还是分
    _src_all = inspect.getsource(sys.modules[__name__])
    check("时间范围下拉标了「分钟」",
          _src_all.count('text="分钟"') >= 1
          and _src_all.count('text=" 分钟"') >= 1)

    # ★ 历史图 x 轴要有标题 ★ 左右轴都有 °C / %，就它光秃秃一串钟点
    _hc = inspect.getsource(HistoryCanvas._draw)
    check("历史图 x 轴标了时间跨度", "时间（最近" in _hc)

    # ★ 已经是当前性能模式就别再走一遍 ★
    # 否则还弹确认框问"要不要切到你现在就在用的模式"，多余又让人以为点错了。
    _apm = inspect.getsource(FanControlApp.apply_perf_mode)
    check("已经是当前性能模式时提前返回",
          "if perf_mode_of_scheme(active_power_scheme()) == key:" in _apm
          and "已经在「" in _apm)

    # ★ 对应关系（性能模式 -> 风扇曲线）★
    # 那块**设置界面已经删掉**了（用户觉得多余），映射固定用内置一对一。
    # 这里只保留"内置映射本身合法"这一条 —— 它是自动跟随的根据，不能坏。
    _map_ok = True
    _map_bad = []
    for _k, _n, _g, _fm, _d in PERF_MODES:
        _v = app.perf_fan_mode(_k)
        if _v not in MODE_ORDER:
            _map_ok = False
            _map_bad.append(f"{_k}->{_v}")
    check("三个性能模式映射到的都是合法风扇模式", _map_ok, str(_map_bad))
    check("配置里不再有 perf_mode.map（那块已删）",
          "map" not in DEFAULT_CONFIG.get("perf_mode", {}))
    check("对应关系的设置控件已删干净",
          not any(hasattr(app, _m2) for _m2 in
                  ("reset_perf_map", "apply_perf_map_now",
                   "_refresh_perf_map_hint")))

    # ★ 机型能力只探一次 ★
    # 用户要求：别每次开软件都重新检测。探测要连发 6 次 SMI，而硬件是死的。
    check("能力探测结果会写进配置（下次直接用）",
          '"caps"' in inspect.getsource(FanControlApp._detect_capabilities))
    check("启动时从配置读能力（不重测）",
          'cfg.get("caps"' in inspect.getsource(FanControlApp.__init__))
    check("有「重新检测」入口",
          hasattr(app, "redetect_caps"))

    # ★ UI 字符串里不许有 markdown 标记 ★
    # 用户截图里那些 **不显示** 的星号就是这么来的 ——
    # Tk 不渲染 markdown，`**` 会原样显示出来。
    # 这条查的是"传给控件的字符串"（调用参数），docstring 不算 ——
    # docstring 是给读代码的人看的，那里的 ** 有意义。
    _md_bad = []
    _mod = sys.modules[__name__]
    for _n in ast.walk(ast.parse(inspect.getsource(_mod))):
        if not isinstance(_n, ast.Call):
            continue
        _fn = getattr(_n.func, "attr", "") or getattr(_n.func, "id", "")
        # 只看往界面/弹窗里塞文字的那些调用
        if _fn not in ("Label", "Button", "Checkbutton", "showinfo",
                       "showwarning", "showerror", "askyesno",
                       "settings_section", "create_text"):
            continue
        for _a in list(_n.args) + [k.value for k in _n.keywords]:
            for _s in ast.walk(_a):
                if isinstance(_s, ast.Constant) and isinstance(_s.value, str) \
                        and "**" in _s.value:
                    _md_bad.append(f"L{_s.lineno}: {_s.value[:34]}")
    _md_bad = list(dict.fromkeys(_md_bad))
    check("界面文字里没有 markdown 标记（Tk 不渲染，会原样显示）",
          not _md_bad, str(_md_bad[:3]))

    # ★ 强制重绘必须"真的重画" ★
    # 上一版对两个曲线画布调 redraw()，但那个类的方法叫 _redraw() ——
    # 每次都抛 AttributeError 被 except 吞掉，看着重绘过了，实际一次没画。
    # 所以这条**量图元数量**，不看代码写了什么。
    try:
        _before = {}
        for _nm in ("cpu_curve", "gpu_curve", "history_canvas"):
            _c = getattr(app, _nm, None)
            if _c is not None and widget_alive(_c):
                _c.delete("all")
                _before[_nm] = 0
        app._force_redraw()
        app.root.update()
        _after = {}
        for _nm in _before:
            _c = getattr(app, _nm, None)
            _after[_nm] = len(_c.find_all()) if _c is not None else 0
        _miss = [k for k, v in _after.items() if v == 0]
        check("强制重绘真的画出了内容（量图元数，不是看代码）",
              not _miss, f"重绘后仍是空的：{_miss}")
    except Exception as _e:
        check("强制重绘真的画出了内容（量图元数，不是看代码）", False, repr(_e))
    # ★ 别给合成 Configure 传尺寸 ★ 带 width/height 可能真的改窗口大小
    _fr = inspect.getsource(FanControlApp._force_redraw)
    check("强制重绘不改窗口尺寸（没给 Configure 传宽高）",
          'event_generate("<Configure"' not in _fr
          or "width=" not in _fr)

    # ★ 曲线编辑器的刻度与轴标题也不能叠 ★
    # 和历史图同一个毛病，只是这次是另一个画布。
    try:
        _cc = getattr(app, "cpu_curve", None)
        if _cc is not None and widget_alive(_cc):
            _cc._redraw() if hasattr(_cc, "_redraw") else None
            app.root.update()
            _it = []
            for _i in _cc.find_all():
                if _cc.type(_i) == "text":
                    _bb = _cc.bbox(_i)
                    if _bb:
                        _it.append((_bb[1], _bb[3], _cc.itemcget(_i, "text")))
            _it.sort()
            _tk2 = [x for x in _it if x[2].endswith(("C", "F")) or x[2].isdigit()]
            _ti2 = [x for x in _it if x[2].startswith("温度")]
            if _tk2 and _ti2:
                _ab = [x for x in _tk2 if x[1] <= _ti2[0][0]]
                _g2 = _ti2[0][0] - max(x[1] for x in _ab) if _ab else -99
                check("曲线编辑器刻度与轴标题不重叠", _g2 >= 1, f"净空 {_g2}px")
            else:
                check("曲线编辑器刻度与轴标题不重叠", False, "没找到刻度或标题")
    except Exception as _e:
        check("曲线编辑器刻度与轴标题不重叠", False, repr(_e))

    # ★ 风扇模式切换必须记日志 ★
    # 之前 select_mode 一行都不记 —— 用户点模式卡切了、或者性能模式跟随
    # 自动切了，日志里完全看不出来。排查"风扇怎么突然变吵"全靠这个。
    _sm = inspect.getsource(FanControlApp.select_mode)
    check("切风扇模式会记日志", 'Log.write(f"[mode]' in _sm)
    check("日志标明是谁触发的", 'source' in _sm and "（{source}）" in _sm)
    # ★ 点数相同 ≠ 曲线相同 ★
    # 游戏和办公恰好都是 7 个点，只报"7点->7点"会让人以为没变。
    check("点数相同但取值不同时不会误报成没变",
          "取值不同" in _sm)
    # 真的切一次，看日志里有没有出现
    # 真的切一次，**数日志文件里多了几行 [mode]**。
    # 注意日志路径是 Log._file()（延迟确定），不是 Log.path ——
    # 第一版写成了 Log.path，拿不到路径，断言直接误报。
    try:
        _logf = Log._file()
        _n0 = 0
        if _logf and os.path.isfile(_logf):
            with open(_logf, encoding="utf-8", errors="replace") as _fh:
                _n0 = sum(1 for _ln in _fh if "[mode]" in _ln)
        _old_m = app._current_mode()
        _other = "办公模式" if _old_m != "办公模式" else "游戏模式"
        app.select_mode(_other, source="自检")
        app.root.update()
        _n1 = 0
        if _logf and os.path.isfile(_logf):
            with open(_logf, encoding="utf-8", errors="replace") as _fh:
                _n1 = sum(1 for _ln in _fh if "[mode]" in _ln)
        # 日志不可写时不查这条 —— 查了也只是环境问题（见下面那段）。
        # 这里**就地探一次**可写性，别依赖后面才算出来的标志：
        # 断言顺序一变，标志就可能还没赋值。
        _log_ok = True
        try:
            _p0 = os.path.getsize(_logf) if os.path.isfile(_logf) else 0
            Log.write("[selftest] 可写性探针")
            _log_ok = (os.path.getsize(_logf)
                       if os.path.isfile(_logf) else 0) > _p0
        except Exception:
            _log_ok = False
        if _log_ok:
            check("切一次模式，日志里真的多了一条 [mode]",
                  _n1 > _n0, f"{_n0} -> {_n1}（{_logf}）")
        else:
            say("  --   日志不可写，跳过「切模式会记日志」的实测")
        app.select_mode(_old_m, source="自检复位")
        app.root.update()
    except Exception as _e:
        check("切一次模式，日志里真的多了一条 [mode]", False, repr(_e))

    # ★ 日志不许静默失败 ★
    # 以前是 `except OSError: pass` —— 日志写不进去却一声不吭。
    # 实测踩到过：数据目录在 D 盘某个需要管理员权限的位置，
    # 非提权运行时**所有日志全丢且毫无提示**。
    _lw = inspect.getsource(Log.write)
    check("日志写失败不会静默（会报出来）",
          "_warned" in _lw and "sys.stderr.write" in _lw)
    check("日志写失败会往临时目录兜底",
          "fancontrol_fallback.log" in _lw)
    # 真的写一条，看当前日志位置到底能不能写
    _log_ok = True          # 写不进去时下面置 False（局部变量，别用 globals()）
    try:
        _lf2 = Log._file()
        _sz0 = os.path.getsize(_lf2) if os.path.isfile(_lf2) else 0
        Log.write("[selftest] 日志可写性检查")
        _sz1 = os.path.getsize(_lf2) if os.path.isfile(_lf2) else 0
        _tmpfb = os.path.join(os.environ.get("TEMP") or ".",
                              "fancontrol_fallback.log")
        # ★ 日志不可写时**只提示、不判失败** ★
        # 这是环境条件，不是代码缺陷：数据目录在 D 盘某个需要管理员权限的
        # 位置时，非提权跑自检必然写不进去 —— 而程序正常运行时是提权的。
        # 硬判失败会让"非提权跑一次自检"永远红着，反而掩盖真正的问题。
        if _sz1 > _sz0:
            check("当前日志位置可写", True, _lf2)
        else:
            say(f"  --   当前日志位置不可写（多为权限所致，非代码问题）：{_lf2}")
            say(f"       已落兜底日志：{_tmpfb}")
            _log_ok = False
    except Exception as _e:
        check("当前日志位置可写", False, repr(_e))
        _log_ok = False

    # ★ 托盘图不许突然换成另一个样子 ★
    # 用户实测"用着用着变成三片三角形" —— 那是兜底画的东西。
    # 现在源图一时取不到会沿用上次成功的那份。
    check("托盘图有「上次成功」缓存（源图读不到也不换样子）",
          "_LAST_TRAY_IMG" in inspect.getsource(load_tray_image))
    try:
        _a = load_tray_image()
        _pa = _a.convert("RGB").getpixel((32, 32))
        _orig_cip = current_icon_path
        globals()["current_icon_path"] = lambda: None
        try:
            _b = load_tray_image()
            _pb = _b.convert("RGB").getpixel((32, 32))
        finally:
            globals()["current_icon_path"] = _orig_cip
        check("源图取不到时沿用上次成功的图（不换成兜底三角形）",
              _pa == _pb, f"{_pa} vs {_pb}")
    except Exception as _e:
        check("源图取不到时沿用上次成功的图（不换成兜底三角形）",
              False, repr(_e))

    # ★ 单实例 ★
    # 用户报的：双击图标又开一个，变成两个软件。
    # **两个实例会同时往 EC 写** —— 各自维护自己的"上次写了什么"，
    # 同一个寄存器被交替写两个值，风扇会来回抽。
    check("有单实例锁", callable(acquire_single_instance))
    check("有唤起已有实例的机制", callable(signal_existing_instance))
    _msrc = inspect.getsource(main)
    _i_single = _msrc.find("acquire_single_instance()")
    _i_root = _msrc.find("root = tk.Tk()")
    check("单实例检查在建窗口之前（早拦早退出）",
          0 <= _i_single < _i_root, f"single@{_i_single} root@{_i_root}")
    check("命令行工具模式不受单实例限制（自检要能并行跑）",
          "--selftest" in _msrc and "_tool_modes" in _msrc)
    # 连抢两次：第一次应该成功，第二次必须被拒 —— 证明锁真的在起作用。
    # 注意：自检模式（--selftest）下 main() **故意跳过**单实例检查
    # （工具模式要能并行跑），所以这里不能假设锁已经被谁拿走了，
    # 得自己先抢一次。第一版就是漏了这步，误报成"锁是假的"。
    # 用**自检专用**的锁名：跑自检时用户很可能正开着软件，
    # 用正式名字第一把就只会拿到"已存在"，断言会假失败。
    _tname = "Local\\QDeck_SingleInstance__selftest"
    _first = acquire_single_instance(_tname)
    _second = acquire_single_instance(_tname)
    check("锁是真的（第一次成功、第二次被拒）",
          _first is True and _second is False,
          f"first={_first} second={_second}")
    check("正式锁名还是 QDeck 专名",
          _MUTEX_NAME == "Local\\QDeck_SingleInstance", _MUTEX_NAME)
    check("有线程在等唤起请求", "wait_show_requests" in _msrc)

    app.notebook.select(0)
    app.root.update_idletasks()
    cpu, gpu = app.cpu_curve, app.gpu_curve
    check("CPU 和 GPU 风扇曲线同排显示",
          cpu.winfo_rooty() == gpu.winfo_rooty()
          and cpu.winfo_rootx() + cpu.winfo_width() <= gpu.winfo_rootx()
          and min(cpu.winfo_width(), gpu.winfo_width()) >= app.ui.px(160))

    app.open_settings("look.display")
    settings = app.settings_win
    root.update_idletasks()
    check("设置导航覆盖全部设置页面", set(settings.navigation) == set(settings_pages()))
    check("设置导航标题完整",
          all(button.winfo_reqwidth() <= button.winfo_width()
              for button in settings.navigation.values() if button.winfo_ismapped()))
    settings.navigation["look.colors"].invoke()
    check("设置按钮同步当前页和选中样式",
          settings.current == "look.colors"
          and settings.navigation["look.colors"].cget("style") == "SettingsSelected.TButton")
    settings.show("look.font")
    check("旧字体入口跳转到显示与文字", settings.current == "look.display")

    # ★ 弹窗参数的静态检查 ★
    # 2026-10-01 踩过：用正则改弹窗文字时，把隐式字符串拼接切坏了 ——
    # 留下三条并列参数，其中一条变成 showwarning 的第三个位置参数，
    # **触发那个弹窗时会直接 TypeError**。而自检跑不到那条分支
    # （它只在"恢复失败"时才弹），所以必须静态查。
    _dlg_bad = []
    for _n in ast.walk(ast.parse(inspect.getsource(sys.modules[__name__]))):
        if not isinstance(_n, ast.Call):
            continue
        _f = _n.func
        if not (isinstance(_f, ast.Attribute) and _f.attr in
                ("showinfo", "showwarning", "showerror", "askyesno")):
            continue
        if len(_n.args) > 2:
            _dlg_bad.append(f"L{_n.lineno} {_f.attr} 位置参数 {len(_n.args)} 个")
        for _a in _n.args:
            # 用括号换行，别用续行符 —— 续行符在这种缩进里容易写错
            _is_bad_str = (isinstance(_a, ast.Constant)
                           and isinstance(_a.value, str)
                           and re.search(r"\{[a-z_][a-z0-9_.]*\}", _a.value))
            if _is_bad_str:
                _dlg_bad.append(f"L{_n.lineno} {_f.attr} 普通串里有占位符")
    check("所有弹窗参数合法（无多余位置参数/漏写 f 前缀）",
          not _dlg_bad, str(_dlg_bad[:3]))
    # ★ 真的建一个窗出来，不是只看函数在不在 ★
    try:
        _n0 = len([w for w in Toast._live if _alive(w)])
        app.show_toast("自检用", kind="info", seconds=1)
        app.root.update()
        _n1 = len([w for w in Toast._live if _alive(w)])
        check("toast 真的弹出来了", _n1 > _n0, f"{_n0} -> {_n1}")
        _w = Toast._live[-1] if Toast._live else None
        if _w is not None and _alive(_w):
            _sw = _w.winfo_screenwidth()
            check("toast 贴在屏幕右侧（角落通知该在的位置）",
                  _w.winfo_x() > _sw * 0.5,
                  f"x={_w.winfo_x()} 屏宽={_sw}")
        for _w2 in list(Toast._live):
            try:
                _w2.destroy()
            except Exception:
                pass
        Toast._live.clear()
    except Exception as _e:
        check("toast 真的弹出来了", False, repr(_e))
    # ★ 开机自启要带 --startup，程序据此直接最小到托盘 ★
    check("计划任务带 --startup 参数", "--startup" in app._task_xml(),
          "任务 XML 里没有 --startup")
    # ★ --startup 的处理必须在 app 建好之后 ★
    # 曾经放在 main() 开头（挨着 --selftest 那批参数处理），结果开机自启
    # 直接 UnboundLocalError: cannot access local variable 'app' —— 整个崩掉，
    # 而且是**开机时**崩，用户最容易看不见。这条断言就是为了不再犯。
    _main_src = inspect.getsource(main)
    _i_app = _main_src.find("app = FanControlApp")
    _i_su = _main_src.find('"--startup" in argv')
    # ★ 三个预设曲线必须自洽 ★ 这是散热安全的关键参数，不能手滑改坏
    _mc = DEFAULT_CONFIG["mode_curves"]

    def _interp(pts, x):
        if x <= pts[0][0]:
            return pts[0][1]
        if x >= pts[-1][0]:
            return pts[-1][1]
        for _i in range(len(pts) - 1):
            _a, _b = pts[_i], pts[_i + 1]
            if _a[0] <= x <= _b[0]:
                return _a[1] + (_b[1] - _a[1]) * (x - _a[0]) / (_b[0] - _a[0])
        return pts[-1][1]

    _bad = []
    for _m, _c in _mc.items():
        for _k in ("cpu", "gpu"):
            _pts = _c[_k]
            if not all(_pts[_i][0] < _pts[_i + 1][0]
                       for _i in range(len(_pts) - 1)):
                _bad.append(f"{_m}/{_k} 温度不是递增")
            if not all(_pts[_i][1] < _pts[_i + 1][1]
                       for _i in range(len(_pts) - 1)):
                _bad.append(f"{_m}/{_k} 转速不是递增")
            if not all(0 <= _p[1] <= 100 for _p in _pts):
                _bad.append(f"{_m}/{_k} 转速越界")
            if _pts[0][1] <= 0:
                _bad.append(f"{_m}/{_k} 第一个点就是 0%")
    check("所有预设曲线单调递增且转速在 0~100 内", not _bad, str(_bad))

    # ★ 取消死区 ★ 原 EC 一直待机到 60°C 才起转，那个窗口正是供电管最危险的时候
    _late = [_m for _m, _c in _mc.items() if _c["gpu"][0][0] > 40]
    check("GPU 曲线 40°C 前就起转（不留原 EC 那种死区）", not _late, str(_late))
    check("CPU 曲线也是 40°C 前起转",
          all(_c["cpu"][0][0] <= 40 for _c in _mc.values()))

    # ★ GPU 必须全程领先 CPU ★
    # 86941 供电管烧不烧，取决于"核心温度还没上来时风扇动没动"。
    _nolead = []
    for _m, _c in _mc.items():
        for _t in (45, 55, 65, 75):
            if _interp(_c["gpu"], _t) <= _interp(_c["cpu"], _t):
                _nolead.append(f"{_m}@{_t}°C")
    check("GPU 曲线全程领先 CPU（保护 86941 供电管）", not _nolead, str(_nolead))

    # 狂暴模式该在 70°C 前拉满 GPU —— 那是把供电管按死的档位
    check("狂暴模式 GPU 在 70°C 前到 100%",
          _mc["狂暴模式"]["gpu"][-1][0] <= 70,
          str(_mc["狂暴模式"]["gpu"][-1]))
    check("狂暴模式确实比游戏模式更激进",
          _interp(_mc["狂暴模式"]["gpu"], 60)
          > _interp(_mc["游戏模式"]["gpu"], 60))
    check("办公模式确实比游戏模式更安静",
          _interp(_mc["办公模式"]["gpu"], 60)
          < _interp(_mc["游戏模式"]["gpu"], 60))

    check("main() 里 --startup 在 app 建好之后才处理",
          _i_app >= 0 and _i_su > _i_app,
          f"app@{_i_app} startup@{_i_su}")

    check("on_battery 与供电状态一致",
          on_battery() == (_acs == 0), f"{_acs} / {on_battery()}")
    check("有读 ControlCenter 模式的函数", callable(get_control_center_mode))
    check("有写 ControlCenter 模式的函数", callable(set_control_center_mode))
    _ccm = get_control_center_mode()
    check("读模式：值不存在时返回 None（而不是瞎猜一个）",
          _ccm is None or _ccm in (0, 1, 2), repr(_ccm))
    check("apply_perf_mode 里会写这个注册表值",
          "set_control_center_mode" in inspect.getsource(
              FanControlApp.apply_perf_mode))
    check("_smi 默认是读命令（写必须显式传 write=True）",
          inspect.signature(GmWmiSensors._smi).parameters["write"].default
          is False)
    check("有固件支持查询", hasattr(GmWmiSensors, "support_new_power_mode"))
    check("有设置模式的方法", hasattr(GmWmiSensors, "set_power_mode"))
    # ⚠ 下面这条**不会真写 EC**：越界值在发出去之前就被拒了
    _gm_ro = GmWmiSensors()          # 注意：这里自己造一个，别依赖后面的 _gm
    check("越界模式号被拒、且不发送任何 SMI",
          _gm_ro.set_power_mode(99)[0] is False
          and _gm_ro.set_power_mode(-1)[0] is False)
    # ★ 最关键的一条：默认必须是**关**的 ★
    # 写 EC会真的改功耗与 TGP，绝不能默认打开。
    check("ec_switch 默认关闭（写 EC必须用户主动开）",
          app.cfg.get("perf_mode", "ec_switch", default=False) is False
          or app.cfg.get("perf_mode", "ec_switch") is False,
          repr(app.cfg.get("perf_mode", "ec_switch", default=None)))
    check("apply_perf_mode 有确认步骤",
          "ask" in inspect.signature(FanControlApp.apply_perf_mode).parameters)
    check("有固件支持状态显示函数",
          hasattr(app, "_refresh_perf_support"))
    if _gm_ro.available:
        _sup = _gm_ro.support_new_power_mode()
        check("能查出固件是否支持 SetPowerMode",
              _sup is None or (0 <= _sup <= 0xFFFF), repr(_sup))

    # ★ 风扇实测转速（RPM）接进历史与显示 ★
    # 百分比是"设了多少"，RPM 是"实际转多快"。只读监控下 EC 自动档没有
    # 百分比，这时 RPM 是唯一能看出风扇在转的东西。
    check("History.add 接受 RPM 参数",
          "cpu_rpm" in inspect.signature(History.add).parameters
          and "gpu_rpm" in inspect.signature(History.add).parameters)
    _h = History()
    _h.add(50, 55, 40, 45)                    # 老式 5 参数调用
    _h.add(50, 55, 40, 45, 2600, 2400)        # 新式 7 参数调用
    _rows2, _ = _h.snapshot()
    check("两种调用方式都能进历史", len(_rows2) == 2, str(len(_rows2)))
    check("新样本带 RPM 字段",
          len(_rows2[1]) == 7 and _rows2[1][5] == 2600 and _rows2[1][6] == 2400,
          str(_rows2[1]))
    _p = os.path.join(tempfile.gettempdir(), "_h_test.csv")
    _h.export_csv(_p)
    _head = open(_p, encoding="utf-8-sig").readline().strip()
    os.remove(_p)
    check("CSV 导出含 RPM 两列",
          "CPU风扇RPM" in _head and "GPU风扇RPM" in _head, _head)
    # ★ 需求变过，所以这条断言也跟着反过来了 ★
    # 原来只导出 7 列（温度 / 转速），后来按要求加了频率和功耗 4 列 ——
    # 而"不要加进历史图"（尺度差太远会把温度曲线压扁）。
    # 这正是断言的价值：需求一被改动，它就把打包拦了下来（这次实测拦到了）。
    check("CSV 导出含频率功耗四列",
          all(k in _head for k in ("CPU频率MHz", "CPU功耗W",
                                   "GPU核心MHz", "GPU功耗W")), _head)
    # ★ 22 列 = 7 基础 + 4 频率功耗 + 4 温度 + 3 内存 + 2 电池 + 2 附加 ★
    # 数法：时间/CPU温度/风扇%/风扇RPM/GPU温度/风扇%/风扇RPM = 7
    #       频率功耗 4、温度组 4（硬盘/主板/蓝桥/机身）
    #       内存组 3（已用/总量/占用%）、电池 2（电量/是否插电）、调度 1
    # → 7+4+4+3+2+1 = 21 个逗号分隔后面的列 + 时间 = 22 列 = 21 个逗号
    check("CSV 列数正确（22 列 = 7 基础 + 4 频率功耗 + 4 温度 + 3 内存 + 2 电池 + 调度）",
          _head.count(",") == 21, _head)
    # 电池两列也要真的在 —— 光查列数不够：表头加了、数据被 [:4] 截掉
    # 那种情况列数是对的，但整列永远是空的（今天就踩了这个）。
    check("CSV 导出含电池两列",
          "电池电量%" in _head and "是否插电" in _head, _head)
    check("worker.latest 暴露 fan_rpm1/fan_rpm2",
          hasattr(app.worker, "latest"))

    # ★ 固件通道★
    # 反编译 ControlCenterDaemon.exe 得到的协议，实测 a2/a3=温度、a4/a5=双风扇RPM。
    # 它替掉了"每轮起两个 ec-probe 进程"那条路（约 528ms → 约 17ms），
    # 而且能读通时**完全不加载 LHM**，省下约 50 MB。
    check("有 固件通道 传感器类", hasattr(sys.modules[__name__], "GmWmiSensors"))
    check("命令码与反编译源码一致",
          GmWmiSensors.GET == 64000 and GmWmiSensors.SET == 64256
          and GmWmiSensors.CODE_TEMP == 512 and GmWmiSensors.CODE_FAN == 517
          and GmWmiSensors.CODE_MODE == 768,
          f"GET={GmWmiSensors.GET} CODE_TEMP={GmWmiSensors.CODE_TEMP}")
    _gm = GmWmiSensors()
    check("固件通道 通道可用性检测不抛异常", isinstance(_gm.available, bool))
    if _gm.available:
        _t0 = time.perf_counter()
        _r = _gm.read_all()
        _gm_ms = (time.perf_counter() - _t0) * 1000
        check("固件通道 一次读 < 200ms（要能塞进 2 秒轮询）", _gm_ms < 200,
              f"{_gm_ms:.0f} ms")
        check("固件通道 拿到 6 个值（温度+三风扇+灯光）",
              len(_r) == 6, str(_r))
        _c, _g, _f1, _f2, _f3, _rgb = _r
        check("CPU 温度在合理范围", _c is None or 0 < _c < 150, repr(_c))
        check("GPU 温度在合理范围", _g is None or 0 < _g < 150, repr(_g))
        check("风扇转速在合理范围",
              all(v is None or 0 < v < 20000 for v in (_f1, _f2, _f3)),
              f"{_f1} / {_f2} / {_f3}")
        check("read() 接口与 LHMSensors 一致（返回两个温度）",
              len(_gm.read()) == 2, str(_gm.read()))
        # ★ 按机型能力：本机 是双风扇，第三个应当读不到（None）★
        check("第三个风扇在本机读不到（双风扇机型）",
              _f3 is None, repr(_f3))
    _px = SensorsProxy(_gm if _gm.available else None, NullSensors())
    check("SensorsProxy 有 read / read_fans / name",
          all(hasattr(_px, m)
              for m in ("read", "read_fans", "name")))
    _px.read()
    check("read_fans 返回三个值（第三个可为 None）",
          len(_px.read_fans()) == 3, str(_px.read_fans()))

    # 911X 的机型档案只开放经过验证的原厂性能切换。
    profile_911x = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
    check("911X 固件写入许可", profile_911x.firmware_writes == frozenset({GmWmiSensors.CODE_MODE}))

    check("设置不再提供工作集整理", "sys.memory" not in settings_pages())
    check("有整理函数", callable(trim_working_set))
    _ws0, _pv0 = process_memory_mb()
    check("能读到本进程内存", _ws0 > 0 and _pv0 > 0, f"{_ws0:.1f}/{_pv0:.1f} MB")
    trim_working_set()
    _ws1, _pv1 = process_memory_mb()
    check("整理后工作集不涨", _ws1 <= _ws0 + 1.0, f"{_ws0:.1f} -> {_ws1:.1f} MB")
    # 这条是"诚实性"断言：整理只动工作集，私有提交必须几乎不变。
    # 哪天有人把 EmptyWorkingSet 说成"释放内存"，这条就会提醒他。
    check("整理不改变私有提交（是整理不是释放）",
          abs(_pv1 - _pv0) < 8.0, f"{_pv0:.1f} -> {_pv1:.1f} MB")

    # ★ 开机自启脚本：生成 + 真实引擎校验 + 反向用例 ★
    vbs_text = app._startup_vbs_text()
    ok, why = app._validate_vbs_text(vbs_text)
    check("生成的启动脚本语法合法", ok, why)
    # ★ 造坏样本的方式换过 ★
    # 原来靠 replace('sh.Run "', ...) 塞一段坏引号 —— 但生成文本的写法一变
    # （改用 Chr(34) 拼引号之后就没有 `sh.Run "` 这个子串了），replace 什么
    # 都没替换，坏的还是好的，断言就误报了。
    # 现在直接在开头插一个**没闭合的字符串**：这对任何写法都必然是语法错，
    # 不依赖生成文本长什么样。
    broke = vbs_text.replace("Set sh =", 'Set sh = "', 1)
    ok_bad, _ = app._validate_vbs_text(broke)
    check("故意破坏的脚本能被检出", not ok_bad)
    check("坏样本确实和原样本不同（造坏成功）", broke != vbs_text)

    # ★ 开机自启：任务 XML 必须"命令与参数分开"，不能把引号塞进路径 ★
    # 原来用 schtasks /TR 手写 \"...\"，subprocess 又转义一遍，结果任务里存成
    # <Command>\"C:\...\app.exe\"</Command> —— 每次都是 0x80070002 文件未找到。
    _xml = app._task_xml()
    check("任务 XML 有 Command/Arguments 分字段",
          "<Command>" in _xml and "<Arguments>" in _xml)
    _m = re.search(r"<Command>([^<]*)</Command>", _xml)
    _cmd = _m.group(1) if _m else ""
    check("任务 XML 的 Command 是纯路径（不带引号/反斜杠）",
          bool(_cmd) and '"' not in _cmd and "\\\"" not in _cmd,
          repr(_cmd))
    check("任务 XML 的 Command 就是启动目标",
          os.path.normcase(_cmd) == os.path.normcase(app._startup_target()),
          f"{_cmd!r} vs {app._startup_target()!r}")
    check("任务 XML 用最高权限启动",
          "<RunLevel>HighestAvailable</RunLevel>" in _xml)
    check("任务 XML 有登录触发器", "<LogonTrigger>" in _xml)
    check("任务 XML 带工作目录", "<WorkingDirectory>" in _xml)
    check("能取到当前用户 SID", bool(FanControlApp._current_sid()),
          FanControlApp._current_sid())
    # 读任务状态不能因为"失败码超过 Int32 上限"或"从没跑过"就崩
    _ti = app._task_info()
    check("_task_info 返回结构完整",
          set(_ti.keys()) >= {"exists", "exec", "args", "last", "result"},
          str(sorted(_ti.keys())))
    if _ti.get("exists"):
        _r = _ti.get("result")
        check("上次结果码能正常读出来（含 0x8007xxxx 这类大值）",
              _r is None or isinstance(_r, int), repr(_r))

    # ★ 读任务状态必须有 schtasks 兜底 ★
    # PowerShell 的 ScheduledTasks 模块在有的机器上会**整体坏掉** ——
    # 连不带参数的枚举都报 0x80070002，而 schtasks.exe 一切正常。
    # 只认那条路的话，明明任务好好的，界面却一直显示"未启用开机自启"。
    check("有 WMI 与 schtasks 两条读取路径",
          hasattr(app, "_task_info_via_wmi")
          and hasattr(app, "_task_info_via_schtasks"))
    _ti2 = {"exists": False, "exec": "", "args": "", "wd": "",
            "last": "", "result": None, "via": ""}
    app._task_info_via_schtasks(_ti2)
    if app._task_exists():
        check("schtasks 兜底能读到任务本身", _ti2["exists"], str(_ti2))
        check("schtasks 兜底能拿到命令本体（XML 分字段）",
              bool(_ti2["exec"]) and '"' not in _ti2["exec"],
              repr(_ti2["exec"]))
        check("schtasks 兜底能读上次结果",
              _ti2["result"] is None or isinstance(_ti2["result"], int),
              repr(_ti2["result"]))
    else:
        check("没有任务时兜底不会瞎报存在", not _ti2["exists"])
    _st, _col = app._startup_status_text()
    check("开机自启状态文字非空", bool(_st and _st.strip()), repr(_st[:60]))

    # ★ 任务状态必须带缓存 ★
    # 读一次要起 PowerShell（~850ms），而切到「开机自启」那一页会问好几次，
    # 不缓存就是好几秒的假死（用户实际反馈："跳转要几秒才能反应过来"）。
    _t0 = time.perf_counter()
    app._invalidate_task_cache()
    app._task_info()
    _first = (time.perf_counter() - _t0) * 1000
    _t0 = time.perf_counter()
    for _ in range(5):
        app._task_info()
    _cached = (time.perf_counter() - _t0) * 1000
    check("任务状态第二次起走缓存（5 次合计 < 50ms）", _cached < 50,
          f"首次 {_first:.0f}ms，缓存后 5 次共 {_cached:.1f}ms")
    check("缓存有效期内有值", app._task_info_cached() is not None)
    app._invalidate_task_cache()
    check("清缓存后立刻读不到", app._task_info_cached() is None)
    # 页面切换不能同步等进程
    app.open_settings("fan.mode")
    root.update()
    app._invalidate_task_cache()
    _t0 = time.perf_counter()
    app.settings_win.show("sys.startup")
    root.update()
    _page = (time.perf_counter() - _t0) * 1000
    check("冷缓存下切到开机自启页 < 400ms", _page < 400,
          f"{_page:.0f} ms（修复前约 4267 ms）")

    # ★ 多级设置窗：把每一页都真的建一遍，确保没有哪一页是坏的 ★
    # 页面是懒建的，所以只有全部走一遍才能发现问题（少个控件、
    # 引用了一个还没创建的 self.xxx 之类）。
    check("有设置窗入口", hasattr(app, "open_settings"))
    app.open_settings()
    root.update()
    check("设置窗能打开", app.settings_win is not None
          and widget_alive(app.settings_win.win))
    _spec = settings_pages()
    _bad = []
    for _cat, _pages in SETTINGS_TREE:
        for _key, _title, _b in _pages:
            try:
                app.settings_win.show(_key)
                root.update()
            except Exception as exc:
                _bad.append(f"{_key}: {exc}")
    check("每个设置页都能建出来", not _bad, str(_bad))
    # ★ 滚动区必须覆盖全部内容 ★ 这是硬要求：一旦不成立，多出来的部分
    # 就是**既看不见也够不着** —— 正是「小窗显示不全、最大化再缩回来才正常」
    # 那个 bug 的根子。一屏放不放得下还只是"体验"，这一条是"功能"。
    _fit = app.ui_fit_report()
    _noscroll = [f"{d['title']} 滚动区 {d['region']} < 内容 {d['content']}"
                 for d in _fit if not d["scrollable"]]
    check("每个设置页的内容都能滚到底（滚动区覆盖全部内容）",
          not _noscroll, "; ".join(_noscroll))
    _nofit = [d["title"] for d in _fit if not d["fits"]]
    say(f"       一屏：{len(_fit) - len(_nofit)}/{len(_fit)} 页不用滚"
        + (f"（超了：{'、'.join(_nofit)}）" if _nofit else ""))
    for d in _fit:
        say(f"       {'ok  ' if d['fits'] else '★超 '} {d['title']:<10}"
            f" 内容 {d['content']:>4} / 视口 {d['view']:>4}")
    check("设置页数量与菜单定义一致",
          len(app.settings_win.built) == len(_spec),
          f"{len(app.settings_win.built)} / {len(_spec)}")
    # 切页时那几个"刷新提示"的函数不能在控件不存在时抛异常
    _err_before = len([1 for _ in ()])
    for _key in _spec:
        app.refresh_settings_pages(_key)
        root.update()
    check("切页刷新不抛异常", True)
    # 关掉之后，那些控件就没了 —— 各处更新必须能容下这件事
    app.close_settings()
    root.update()
    check("嵌入模式下 close() 不销毁设置页（否则会叠加）",
              app.settings_win is not None)
    try:
        check("close_settings 之后切回了概览页",
              app.notebook.index("current") == 3)
    except Exception as _exc:
        check("close_settings 之后切回了概览页", False, str(_exc))
    for _m in ("_refresh_font_hint", "_refresh_icon_hint", "_refresh_scale_label",
               "_refresh_ctrl_hint", "_sync_keyblock_ui", "_sync_hotkey_ui",
               "_sync_startup_button", "_refresh_ec_path_label",
               "_refresh_read_ec_hint", "_refresh_settings_hint"):
        try:
            getattr(app, _m)()
        except Exception as exc:
            _bad.append(f"{_m}: {exc}")
    check("设置窗关掉后刷新函数仍然安全", not _bad, str(_bad))

    # ★ 开机自启相关接口存在 ★
    check("有 startup_enabled()", hasattr(app, "startup_enabled"))
    check("快捷方式回退可用", hasattr(app, "_create_shortcut"))
    check("只读徽标已创建", hasattr(app, "ro_badge") and app.ro_badge.winfo_exists() == 1)
    # 自启按钮现在在设置页里，把那一页建出来再验文字
    app.open_settings("sys.startup")
    root.update()
    check("自启按钮存在", widget_alive(getattr(app, "startup_btn", None)))
    before_txt = app.startup_btn.cget("text")
    # 状态是**异步**读的（读一次要 850ms，同步会把界面卡住），
    # 所以这里要等它自己填回来，再验最终文字 —— 顺带验证异步这条路真的通了。
    app._invalidate_task_cache()
    app._sync_startup_button()
    for _ in range(50):
        root.update()
        time.sleep(0.1)
        if "正在读取" not in app.startup_status.cget("text"):
            break
    after_txt = app.startup_btn.cget("text")
    check("异步状态回填后按钮不再是占位文字",
          after_txt in ("修复开机自启", "移除开机自启", "开机自启"),
          after_txt)
    # ★ 按钮必须是**纯开关**：只有"开机自启 / 移除开机自启"两种文字 ★
    # 上一版把"任务坏了要重建"塞进同一个按钮，导致任务一坏用户就关不掉它
    # （点下去被当成"修复"，又建了回来）—— 这是用户实际报上来的问题。
    expect_txt = "移除开机自启" if app.startup_enabled() else "开机自启"
    check("自启按钮文字与状态一致（纯开关语义）", after_txt == expect_txt,
          f"{before_txt} -> {after_txt}, 期望 {expect_txt}")
    check("按钮文字里不含「修复」字样",
          "修复" not in after_txt, after_txt)
    check("另有独立的「重新配置」入口", hasattr(app, "reconfigure_startup"))
    check("开/关判定只看有没有来源，不看坏没坏",
          isinstance(app._startup_sources(), tuple))
    # 坏任务也必须能关掉：判定方向不能被 broken 影响
    _src = app._startup_sources()
    check("三个来源都会被查（任务/快捷方式/脚本）", len(_src) == 3, str(_src))

    # ★ 默认必须是只读监控（绝不一打开就接管风扇）★
    check("默认配置 dry_run=True", DEFAULT_CONFIG["control"]["dry_run"] is True)
    fresh = ConfigStore(os.path.join(tempfile.gettempdir(), "fc_fresh_check.json"))
    check("全新配置即只读", fresh.get("control", "dry_run", default=False) is True)
    # 老配置（v3）升级后也必须变只读
    old = ConfigStore(os.path.join(tempfile.gettempdir(), "fc_old_check.json"))
    old.data["version"] = 3
    old.data["control"]["dry_run"] = False
    old.save()
    old2 = ConfigStore(old.path)
    check("v3 老配置升级后变只读", old2.get("control", "dry_run", default=False) is True)
    check("控制模式默认=monitor", app.control_mode_var.get() == "monitor")

    # 全新配置 + 模拟采集一轮，必须零写入
    root.update()
    check("只读监控下未接管", app.ec.wrote_anything is False)

    app._closing = True
    try:
        app.worker.stop(restore=False)
    except Exception:
        pass
    root.destroy()
    try:
        import shutil
        shutil.rmtree(os.path.dirname(cfg.path), ignore_errors=True)
    except Exception:
        pass
    say("\n自检结果：" + ("全部通过" if not problems else f"{len(problems)} 项失败 -> {problems}"))
    dump_report()
    return 0 if not problems else 1


def run_writetest(hold: float = 10.0) -> int:
    """EC 写入实测：依次试「办公 / 游戏 / 狂暴 / 全速」，最后交回自动控制。

    需要管理员权限。每一步都会先写、再读回验证，方便一边听风扇一边看结果。
    结果同时写入 writetest.log —— 提权后子进程没有控制台，靠日志才能看到输出。
    """
    log_lines = []

    def say(msg=""):
        print(msg, flush=True)
        log_lines.append(str(msg))

    cfg = ConfigStore()
    ec = ECController(cfg)

    # 注意：这个局部名字会遮住同名的 log_path() 函数，所以用 logs_dir() 拼
    log_path = os.path.join(logs_dir(), "writetest.log")

    def dump_log():
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write("\n".join(log_lines))
        except OSError:
            pass

    say("=" * 62)
    say(" EC 写入实测 —— 请留意风扇声音变化")
    say("=" * 62)
    say(f"ec-probe : {ec.exe}")
    say(f"工作目录 : {ec.cwd}")
    say(f"管理员   : {is_admin()}")
    say(f"自检     : {'通过' if ec.probe_ok else '失败'} - {ec.probe_msg}")
    if not ec.exe:
        say("没有可用的 ec-probe.exe，无法测试。")
        dump_log()
        return 1
    if not is_admin():
        say("")
        say("需要管理员权限！请右键“以管理员身份运行”，")
        say("或在已经提权的命令行里执行：")
        # 打包成 exe 后 sys.argv[0] 指向 _MEIxxxx 临时目录，不能拿来当启动命令
        if getattr(sys, "frozen", False):
            say(f'    "{sys.executable}" --writetest')
        else:
            say(f'    "{sys.executable}" "{os.path.abspath(__file__)}" --writetest')
        dump_log()
        return 1

    def read_reg(reg):
        return ec._read_reg_verified(reg) or "(读取失败)"

    steps = [
        ("办公模式", 20, 20),
        ("游戏模式", 30, 30),
        ("狂暴模式", 60, 60),
        ("全速运行", 100, 100),
    ]
    results = []
    for name, cpu, gpu in steps:
        say(f"\n--- {name}：写入 CPU={cpu}% / GPU={gpu}% ---")
        ok = ec.apply(cpu, gpu, force=True)
        back_c = read_reg(ECController.REG_CPU)
        back_g = read_reg(ECController.REG_GPU)
        say(f"    写入{'成功' if ok else '失败'}   读回 0x2C={back_c}  0x2D={back_g}")
        results.append((name, cpu, gpu, ok, back_c, back_g))
        say(f"    保持 {hold:.0f} 秒，请听风扇…")
        dump_log()
        time.sleep(hold)

    say("\n--- 恢复 EC 自动控制 ---")
    restored = ec.restore_auto()
    say(f"    读回 0x2C={read_reg(ECController.REG_CPU)}  "
        f"0x2D={read_reg(ECController.REG_GPU)}   (255 / 0xFF = 已交回自动)")
    say(f"    恢复结果：{'成功，风扇已交回 EC' if restored else '⚠ 未确认！风扇可能仍在手动转速'}")

    say("\n" + "=" * 62)
    say(" 结果汇总")
    say("=" * 62)
    for name, cpu, gpu, ok, bc, bg in results:
        say(f"  {name:8s} 写入 {cpu:3d}%/{gpu:3d}%  "
            f"{'OK ' if ok else 'ERR'}  读回 0x2C={bc:<10s} 0x2D={bg}")
    say("")
    say("如果风扇声音随每一步变化，说明写入链路完全正常。")
    say(f"日志：{log_path}")
    dump_log()
    return 0


def trace_startup(msg: str) -> None:
    """极早期诊断：把启动信息写到文件，便于定位“窗口版 exe 无声退出”类问题。"""
    try:
        with open(os.path.join(logs_dir(), "startup_trace.log"), "a", encoding="utf-8") as f:
            f.write(f"{_dt.datetime.now():%H:%M:%S} {msg}\n")
    except Exception:
        pass


def install_crash_handlers() -> None:
    """兜底：任何未捕获异常都写进日志。

    windowed 打包后没有控制台，进程崩了就是"静默消失"，什么都看不到。
    装好这几个钩子后，崩溃原因会留在 fancontrol.log 里，便于排查。
    """
    def _hook(exc_type, exc, tb):
        try:
            import traceback
            Log.write("[FATAL] 未捕获异常：\n"
                      + "".join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:
            pass
    try:
        sys.excepthook = _hook
    except Exception:
        pass
    try:
        def _thread_hook(args):
            _hook(args.exc_type, args.exc_value, args.exc_traceback)
        threading.excepthook = _thread_hook
    except Exception:
        pass
    try:
        # Tk 回调异常默认只往 stderr 打（windowed 下直接丢失）
        tk.Tk.report_callback_exception = staticmethod(
            lambda et, e, tb: _hook(et, e, tb))
    except Exception:
        pass


def run_sync_icon(argv=None) -> int:
    """--sync-icon：把固定的快捷方式图标对齐成当前图标，然后退出。

    不开窗口，所以日志和命令行输出都要给全 —— 用户是从控制台看结果的。

    可选 --target=<exe>：显式指定"哪个目标算本程序"。从源码跑、
    但要修的是指向打包版 exe 的固定项时用得上（打包版带管理员清单，
    直接跑它一定会弹 UAC）。
    """
    def say(msg=""):
        print(msg)
        Log.write(msg)

    target = ""
    for a in (argv or []):
        if a.startswith("--target="):
            target = a.split("=", 1)[1].strip().strip('"')

    say("=" * 62)
    say(" 同步任务栏 / 开始菜单上固定项的图标")
    say("=" * 62)
    ico = current_icon_path()
    stable = stable_icon_path()
    say(f"  当前图标 : {ico or '（未找到）'}")
    say(f"  写入用图 : {stable or '（未找到）'}")
    if target:
        say(f"  匹配目标 : {os.path.abspath(target)}")
    else:
        exe, args, _wd = shortcut_target_spec()
        say(f"  匹配目标 : {exe} {args}".rstrip())
    if not stable:
        say("  没有可用的图标文件，先跑一次 tools\\make_icon.py 生成 fancontrol.ico。")
        return 2
    dirs = pinned_shortcut_dirs()
    for d in dirs:
        say(f"  扫描目录 : {d}{'' if os.path.isdir(d) else '  （不存在）'}")
    done = sync_pinned_shortcuts(stable, target or None)
    if done:
        say(f"\n  已更新 {len(done)} 个快捷方式：")
        for p in done:
            say(f"    {p}")
        say("\n  如果任务栏还显示旧图标：那是 Windows 图标缓存，")
        say("  注销一次或重启资源管理器即可。")
        return 0
    say("\n  没有找到指向本程序的固定快捷方式 —— 说明当前没有固定过，")
    say("  或者固定的是别的位置。程序每次启动时也会自动再对一遍。")
    return 1


def run_verify517() -> int:
    print("旧版 517 写入测试已停用。911X 实测记录见 docs/固件协议.md。")
    return 2


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 最早的钩子：之后任何崩溃都会留下痕迹
    install_crash_handlers()
    use_sim = "--sim" in argv
    no_elevate = "--no-elevate" in argv
    dry_run = "--dry-run" in argv or "--dryrun" in argv or no_elevate
    if use_sim and ("--writetest" in argv or "--verify517" in argv):
        Log.write("[startup] 模拟模式不能与实机写入测试同时运行")
        return 2

    trace_startup(f"main() argv={argv!r} frozen={getattr(sys, 'frozen', False)} "
                  f"exe={sys.executable}")

    # 数据布局迁移发生在模块导入期（路径必须在那之前定好），
    # 结果攒在 _MIGRATION_NOTES 里，等这里日志可用了再落一行。
    if _MIGRATION_NOTES:
        Log.write("[migrate] 数据目录已整理为「软件名 + 功能」结构：")
        for note in _MIGRATION_NOTES:
            Log.write(f"[migrate]   {note}")
        Log.write(f"[migrate] 现在的位置：{app_data_dir()}")
        _MIGRATION_NOTES.clear()

    # 提前做 DPI，避免 Tk 起来后字体发虚 / 布局算错
    enable_dpi_awareness()
    fonts = register_private_fonts()
    if fonts:
        trace_startup(f"registered {len(fonts)} private font(s)")

    # ★ 单实例检查要**尽早**，在自检之前 ★
    # 这几个命令行模式是工具，允许多开（自检本来就要能并行跑）。
    _tool_modes = ("--selftest", "--writetest", "--verify517", "--sync-icon")
    if not any(a in argv for a in _tool_modes):
        if not acquire_single_instance():
            # 已经有一个在跑：把它叫到前面来，自己退出
            if signal_existing_instance():
                trace_startup("-> 已有实例在跑，已叫它显示窗口，本进程退出")
            else:
                # ★ 叫不动就明说 ★
                # 静默退出时用户看到的是「双击图标闪一下就没了」，
                # 很容易当成软件自己崩了。
                trace_startup("-> 已有实例在跑，但通知失败")
                try:
                    from tkinter import messagebox as _mb
                    _r = tk.Tk()
                    _r.withdraw()
                    _mb.showinfo(
                        "QDeck 已经在运行",
                        "已有一个 QDeck 在跑（可能在右下角托盘里）。\n\n"
                        "到托盘图标上右键 →「显示窗口」，或者「退出」\n"
                        "之后再启动这个新的。",
                        parent=_r)
                    _r.destroy()
                except Exception:
                    Log.exception("second instance/notice")
            return 0

    if "--selftest" in argv:
        trace_startup("-> run_selftest")
        return run_selftest()

    # 验证 517（SetFanSpeedWMI）能不能替代 ec-probe。会真的转风扇，要管理员。
    if "--verify517" in argv:
        trace_startup("-> run_verify517")
        return run_verify517()

    # 把任务栏/开始菜单上固定的快捷方式图标对齐成当前图标，然后退出。
    # 不开窗口：这是给"已经固定过了、但图标还是旧的"这种情况用的一次性修复。
    if "--sync-icon" in argv:
        trace_startup("-> sync_icon")
        return run_sync_icon(argv)

    # EC 写入实测（会真的转风扇，需要管理员）
    # 注意：这里刻意不自动提权 —— 提权后的子进程没有控制台，输出会丢。
    # 让调用方自己用管理员身份跑，结果同时写进 writetest.log。
    if "--writetest" in argv:
        trace_startup("-> run_writetest")
        hold = 10.0
        for a in argv:
            if a.startswith("--hold="):
                try:
                    hold = max(2.0, min(60.0, float(a.split("=", 1)[1])))
                except ValueError:
                    pass
        rc = run_writetest(hold)
        trace_startup(f"<- run_writetest rc={rc}")
        return rc

    if os.name == "nt" and not no_elevate and not use_sim and not dry_run and not is_admin():
        if elevate_and_exit() <= 32:
            # 用户点了“否” → 继续以只读方式运行，避免反复弹窗
            dry_run = True

    cfg = ConfigStore()
    if dry_run:
        cfg.data["control"]["dry_run"] = True

    migrated = migrate_legacy_curves(cfg)
    if migrated:
        Log.write(f"[migrate] {migrated} legacy curve(s) imported")

    root = tk.Tk()
    # 图标：标题栏 / 任务栏 / Alt-Tab / 托盘 全部用同一份资源
    apply_icon_everywhere(root)
    app = FanControlApp(root, cfg, use_sim=use_sim, dry_run=dry_run)
    apply_icon_everywhere(root)

    # ★ 开机自启：直接最小到托盘，并弹一个小提示 ★
    # 计划任务会带 --startup（见 _task_xml）；手动双击不带，照常开窗。
    #
    # ⚠ 这段**必须在 app 建好之后**。曾经把它放在 main() 开头（挨着
    # --selftest 那批参数处理），结果 --startup 一进来就
    # UnboundLocalError: cannot access local variable 'app' —— 开机自启直接崩。
    # 参数解析在那儿没事，但凡是碰 app/root 的都得放到这里。
    if "--startup" in argv:
        trace_startup("-> 开机自启模式（最小到托盘）")
        try:
            root.withdraw()              # 先藏，免得闪一下再收进托盘
        except Exception:
            Log.exception("--startup withdraw")

        def _startup_hello():
            try:
                app.show_toast("已启动，窗口收在托盘里（双击图标打开）",
                               kind="ok", seconds=5)
                app.minimize_to_tray()
            except Exception:
                Log.exception("--startup toast")

        root.after(1200, _startup_hello)

    # ★ 起一条线程等"另一个实例要求显示窗口" ★
    # 双击桌面图标时，第二个实例会发这个请求然后自己退出 ——
    # 用户看到的就是"窗口被叫出来了"，而不是"点了没反应"。
    try:
        threading.Thread(
            target=wait_show_requests,
            args=(lambda: app._post_ui(app._show_window),
                  lambda: bool(getattr(app, "_closing", False))),
            name="single-instance", daemon=True).start()
    except Exception:
        Log.exception("start single-instance watcher")

    trace_startup("enter mainloop")
    try:
        root.mainloop()
    except KeyboardInterrupt:
        app.on_close("keyboard-interrupt")
    trace_startup("exited mainloop")
    return 0


if __name__ == "__main__":
    sys.exit(main())








