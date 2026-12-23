"""Portable, data-only QDeck themes. The image reader is loaded on demand."""
import base64
import json
import re
from copy import deepcopy

from qdeck_desktop import DESKTOP

ROLES = {
    "popup_bg": "弹窗背景", "popup_line": "弹窗边框",
    "bg": "页面", "card": "卡片", "soft": "控件", "line": "分隔线",
    "text": "正文", "muted": "辅助文字", "accent": "强调色", "on_accent": "按钮文字",
    "selection": "选中背景", "warning": "警告", "cpu": "CPU 曲线", "gpu": "GPU 与显存",
    "ram": "物理内存", "pagefile": "虚拟内存", "ram_track": "内存底槽",
    "pagefile_track": "虚拟底槽", "gpu_track": "显存底槽",
}
ICONS = {item["icon"]: item["label"] for item in DESKTOP["pages"]}
ICONS.update(search="搜索", sun="切换到浅色", moon="切换到深色", fullscreen="全屏",
             compact="小窗", model="设备详情", ec="EC 诊断", disclosure="风扇方案",
             touchpad="触摸板", camera="摄像头")
ICON_SIZE = 48
STYLES = {
    "motion": ("动态", ("静态", "呼吸", "轻浮动")),
    "popup": ("弹窗", ("利落", "标准", "柔和")),
    "corners": ("圆角", ("利落", "标准", "柔和")),
    "density": ("间距", ("紧凑", "标准", "宽松")),
    "type": ("标题", ("轻巧", "标准", "醒目")),
}
MODES = ("light", "dark")


SLOTS = dict(rail="导航", cpu="处理器", gpu="显卡", memory="内存", fans="风扇", keyboard="键盘", history="历史", settings="设置水印", help="说明", popup="弹窗", tile="平铺纹理")
SIDE = 160


def picture(value):
    from PySide6.QtGui import QImage, QPixmap
    raw = base64.b64decode(value, validate=True)
    return QPixmap.fromImage(QImage(raw, SIDE, SIDE, QImage.Format.Format_RGBA8888).copy())


CARDS = dict(device="设备信息", cpu="CPU", gpu="GPU", memory="内存与显存",
             performance="性能模式", graphics="显卡与内屏")
METRICS = ("cpu", "gpu", "memory")
FACES = dict(PowerSaving="办公 · 选中", Game="游戏 · 选中", HighPerformance="狂暴 · 选中",
             fan_custom="自定义模式 · 选中", fan_read="只读监控 · 选中", fan_follow="跟随曲线 · 选中",
             switch_on="开关 · 开", switch_off="开关 · 关")


def default_layout():
    return dict(rows=[["device"], list(METRICS), ["performance"], ["graphics"]],
                widths=dict.fromkeys(METRICS, 3), gap=12, switch=0, marker=0, faces={},
                headers=dict.fromkeys(METRICS, 0), nav_icons=False, mode_icons=False)


def highlight_style(colors, variant, radius):
    # Color values pass the theme palette validator before rendering.
    border = "2px solid " + colors["accent"] if variant == 2 else "0"
    corner = 16 if variant == 3 else radius
    return f"background:{colors['selection']}; border:{border}; border-radius:{corner}px;"


def check_layout(layout):
    if not isinstance(layout, dict) or set(layout) - {"highlight"} != set(default_layout()):
        raise ValueError("排版字段无效")
    if type(layout.get("highlight", 0)) is not int or layout.get("highlight", 0) not in range(4):
        raise ValueError("高亮样式无效")
    rows, widths = layout["rows"], layout["widths"]
    if not isinstance(rows, list) or not 4 <= len(rows) <= 6:
        raise ValueError("行数无效")
    seen = []
    for row in rows:
        if not isinstance(row, list) or not 1 <= len(row) <= 3:
            raise ValueError("列数无效")
        if any(type(k) is not str or k not in (METRICS if len(row)>1 else CARDS) for k in row):
            raise ValueError("非监控卡片必须独占一行")
        seen.extend(row)
    if sorted(seen) != sorted(CARDS):
        raise ValueError("每张卡片必须且只能出现一次")
    if not isinstance(widths, dict) or set(widths) != set(METRICS) or any(
            type(n) is not int or not 2 <= n <= 5 for n in widths.values()):
        raise ValueError("卡片宽度无效")
    if any(type(layout[k]) is not bool for k in ("nav_icons", "mode_icons")):
        raise ValueError("图标模式无效")
    headers = layout["headers"]
    if not isinstance(headers, dict) or set(headers) != set(METRICS) or any(
            type(v) is not int or v not in range(6) for v in headers.values()):
        raise ValueError("卡片标题无效")
    faces = layout["faces"]
    if not isinstance(faces, dict) or not set(faces) <= set(FACES):
        raise ValueError("未知状态")
    for slot, frames in faces.items():
        limit = 1 if slot.startswith("switch") else 6
        if not isinstance(frames, list) or not 1 <= len(frames) <= limit:
            raise ValueError("状态图片帧数无效")
        for frame in frames:
            if not isinstance(frame, str) or len(frame) != ICON_SIZE**2 * 4 * 4 // 3:
                raise ValueError("状态图片尺寸无效")
            raw = base64.b64decode(frame, validate=True)
            if len(raw) != ICON_SIZE**2 * 4 or not any(raw[3::4]):
                raise ValueError("状态图片无效")
    for key, low, high in (("gap", 4, 22), ("switch", 0, 2), ("marker", 0, 3)):
        if type(layout[key]) is not int or not low <= layout[key] <= high:
            raise ValueError("排版参数超出范围")


def validate(data):
    if isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 3:
        common = dict(data, version=2)
        check_layout(common.pop("layout", None))
        validate(common)
        return deepcopy(data)

    if isinstance(data, dict) and data.get("version") == 2 and type(data["version"]) is int:
        common = dict(data, version=1)
        layers = common.pop("layers", None)
        if not isinstance(layers, dict) or not set(layers) <= set(SLOTS):
            raise ValueError("装饰位置无效")
        validate(common)
        for item in layers.values():
            if not isinstance(item,dict) or set(item) != {"image","size","opacity","align"}:
                raise ValueError("装饰字段错误")
            for key,lo,hi in (("size",20,200),("opacity",1,100),("align",0,2)):
                if type(item[key]) is not int or not lo <= item[key] <= hi:
                    raise ValueError("装饰参数超出范围")
            v=item["image"]
            if not isinstance(v,str) or len(v)!=136536:
                raise ValueError("装饰超出大小限制")
            raw=base64.b64decode(v,validate=True)
            if len(raw)!=SIDE*SIDE*4 or not any(raw[3::4]):
                raise ValueError("装饰像素无效")
        return deepcopy(data)

    if (not isinstance(data, dict) or set(data) != {"version", "name", "style", "icons", *MODES}
            or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError("请选择 QDeck 主题文件（版本 1）")
    name = data["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 24 or not name.isprintable():
        raise ValueError("请填写 1 至 24 个字符的主题名称")
    icons = data["icons"]
    if not isinstance(icons, dict) or not set(icons).issubset(ICONS):
        raise ValueError("未知图标")
    for value in icons.values():
        if not isinstance(value, str) or len(value) != ICON_SIZE**2 * 4 * 4 // 3:
            raise ValueError("图标尺寸无效")
        pixels = base64.b64decode(value, validate=True)
        if len(pixels) != ICON_SIZE**2 * 4 or not any(pixels[3::4]):
            raise ValueError("图标数据无效")
    style = data["style"]
    if (not isinstance(style, dict) or set(style) != set(STYLES)
            or any(type(v) is not int or v not in range(3) for v in style.values())):
        raise ValueError("主题样式不完整或超出范围")
    for mode in MODES:
        palette = data[mode]
        if (not isinstance(palette, dict) or set(palette) != set(ROLES)
                or any(not isinstance(v, str) or not re.fullmatch("#[0-9a-fA-F]{6}", v)
                       for v in palette.values())):
            raise ValueError("浅色与深色方案各需 19 项 #RRGGBB 颜色")
    return deepcopy(data)


def load_theme(path):
    with open(path, "rb") as stream:
        raw = stream.read(2097153)
    if len(raw) > 2097152:
        raise ValueError("主题文件不能超过 2 MiB")
    data = json.loads(raw.decode("utf-8-sig"))
    if len(raw)>262144 and isinstance(data,dict) and data.get("version")==1:
        raise ValueError("旧版主题超过 256 KiB")
    return validate(data)


def library(cfg):
    raw = cfg.get("ui", "themes", default=[])
    valid = {}
    if isinstance(raw, list):
        for theme in raw:
            try:
                item = validate(theme)
                valid[item["name"]] = item
            except ValueError:
                continue
    return valid


def linear(rgb):
    return [v / 12.92 if v <= .04045 else ((v + .055) / 1.055)**2.4 for v in rgb]


def low_contrast(palette):
    def luminance(role):
        rgb = linear([v/255 for v in bytes.fromhex(palette[role][1:])])
        return sum(x*y for x, y in zip(rgb, (.2126, .7152, .0722)))
    for fg, bg in (("text", "card"), ("text", "popup_bg"), ("text", "bg"), ("muted", "card"), ("muted", "soft"),
                   ("accent", "selection"), ("on_accent", "accent"), ("ram", "card"),
                   ("gpu", "card"), ("pagefile", "card"), ("warning", "card")):
        lo, hi = sorted((luminance(fg), luminance(bg)))
        if (hi+.05)/(lo+.05) < 4.5:
            return f"{ROLES[fg]}与{ROLES[bg]}对比度偏低"
    return ""


def decode_icon(value):
    from PySide6.QtGui import QIcon, QImage, QPixmap
    pixels = base64.b64decode(value, validate=True)
    image = QImage(pixels, ICON_SIZE, ICON_SIZE, QImage.Format.Format_RGBA8888)
    return QIcon(QPixmap.fromImage(image.copy()))
