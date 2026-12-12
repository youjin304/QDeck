"""ControlCenter capability rules and brand detection without firmware I/O."""
from dataclasses import dataclass
import re

from qdeck_demo_display import demo_vga_generation


@dataclass(frozen=True)
class OemCapabilities:
    sku: int
    protocol: int
    brand: str
    family: str
    fans: int
    custom_fan: bool
    keyboard_zones: int
    logo: bool
    tail: bool

    @property
    def graphics(self):
        return demo_vga_generation(self.sku)

    @property
    def zones(self):
        zones = []
        if self.keyboard_zones == 3:
            zones.extend(((3, "键盘左区"), (4, "键盘中区"), (5, "键盘右区")))
        elif self.keyboard_zones == 1:
            zones.append((3, "键盘背光"))
        if self.logo:
            zones.append((8, "Logo 灯"))
        if self.tail:
            zones.append((7, "尾灯"))
        return tuple(zones)


def capabilities(sku, protocol, brand):
    """The 16 cases of the 3.0.0.33 switch, including the non-RGB variants."""
    if (type(sku) is not int or sku not in range(0x30, 0x40)
            or type(protocol) is not int or not 0 < protocol < 0xFA00
            or brand not in ("standard", "casper", "other")):
        return None
    if sku in (0x30, 0x31, 0x3B):
        family = "NLX"
    elif sku in (0x32, 0x33, 0x36, 0x37):
        family = "NLZ"
    elif sku in (0x3C, 0x3D):
        family = "NLT"
    elif sku == 0x3A:
        family = "单色键盘"
    else:
        family = "NLY"
    # The LED page can remain visible for the lid/rear even without RGB keys.
    if sku in (0x30, 0x33, 0x35, 0x37, 0x39, 0x3A, 0x3F):
        keyboard = 0
    elif sku in (0x3C, 0x3D):
        keyboard = 1
    else:
        keyboard = 3
    tail = family == "NLZ"
    logo = (sku in (0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3E, 0x3F)
            and (brand == "other" or sku == 0x37 and brand == "casper"))
    return OemCapabilities(sku, protocol, brand, family, 3 if sku in (0x34, 0x35) else 2,
                           protocol >= 0x0200 and brand != "casper", keyboard, logo, tail)


def brand_from_smbios(manufacturer, model):
    """Infer the OEM UI variant, never the SKU or register layout."""
    vendor = manufacturer.strip().upper()
    product = model.strip().upper()
    if re.search(r"\bCASPER\b", vendor) or product.startswith(("CASPER ", "CASPER_", "EXCALIBUR ")):
        return "casper"
    if re.search(r"\b(HASEE|COLORFUL)\b|神舟|七彩虹", vendor) or product == "QNLXS":
        return "standard"
    if re.search(r"\b(THUNDEROBOT|LEISHEN|MACHENIKE|HAIER)\b|雷神|机械师|海尔", vendor):
        return "other"
    # No evidence of a branded lid. Do not add the optional logo zone.
    return "standard"


def installed_brand(manufacturer="", model=""):
    """Prefer explicit OEM flags when installed, otherwise use SMBIOS."""
    fallback = brand_from_smbios(manufacturer, model)
    try:
        import winreg
        from qdeck_windows import find_official_cc_exe
        path = (find_official_cc_exe() or "").casefold()
    except (ImportError, OSError):
        return fallback
    if not path:
        return fallback
    folder = "LeiShen" if "\\leishen\\" in path else "NL5"

    def flag(key, name):
        try:
            value = int(winreg.QueryValueEx(key, name)[0])
            return value if value in (0, 1) else None
        except (OSError, TypeError, ValueError):
            return None

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{folder}\ControlCenter") as key:
            if flag(key, "Casper"):
                return "casper"
            standard = flag(key, "NLW")
            if standard is not None:
                return "standard" if standard else "other"
    except OSError:
        pass
    return fallback
