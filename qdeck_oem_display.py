"""QDeck's explicit, confirmed display-mode operation. No automatic probing."""
from dataclasses import dataclass
import re

from qdeck_demo_display import DemoDisplayState, DisplayMode
from qdeck_sampling import sampler
from qdeck_windows import is_admin

MODES = {"uma": "核显模式", "hybrid": "混合模式", "discrete": "独显直连"}
_ORDER = ("hybrid", "discrete", "uma")
_ENUM = dict(zip(_ORDER, (DisplayMode.HYBRID, DisplayMode.DISCRETE, DisplayMode.INTEGRATED)))


@dataclass(frozen=True)
class OemPage:
    status: str
    modes: tuple[str, ...] = ()
    token: str = ""
    current: str = ""
    restart: tuple[str, ...] = ()
    reason: str = ""


def parse_page(reply, sku, applying):
    fields = reply.split()
    if len(fields) == 1 and fields[0] != "ready":
        if not applying and fields[0] in ("verified", "restart"):
            return OemPage("failed")
        return OemPage(fields[0])
    if (applying or len(fields) != 5 or fields[0] != "ready"
            or not re.fullmatch("[a-f0-9]{32}", fields[1])
            or any(n not in ("1", "2", "3") for n in fields[2:4]) or fields[4] not in ("0", "1")):
        return OemPage("failed")
    current, boot = (_ORDER[int(n) - 1] for n in fields[2:4])
    state = DemoDisplayState(sku, 1, _ENUM[current], _ENUM[boot], fields[4] == "1")
    plans = {name: state.decide(mode) for name, mode in _ENUM.items()}
    return OemPage("ready", tuple(k for k, v in plans.items() if v.status == "ready"),
                   fields[1], current, tuple(k for k, v in plans.items() if v.restart),
                   plans["uma"].status)


def oem_display(ec, target="", token=""):
    if (target or token) and (target not in MODES or not re.fullmatch("[a-f0-9]{32}", token)):
        return OemPage("changed")
    if not ec or ec.simulated or not is_admin():
        return OemPage("blocked")
    with ec._control_lock, ec._io_lock:
        if not ec.dry_run or ec.restore_required or ec._stop_writes.is_set():
            return OemPage("busy")
        info, native = ec.profile.oem, ec.native
        # Integrated mode may leave the GPU temperature unavailable. The
        # session's identity pair is populated only after a matching reply.
        if (not info or not native or not native.available
                or (native.native_sku, native.native_protocol) != (info.sku, info.protocol)):
            return OemPage("identity")
        command = f"display {info.sku} {info.protocol}"
        if target:
            command += f" {target} {token}"
        try:
            reply = sampler(ec.profile).request(command)
            return parse_page(reply, info.sku, bool(target))
        except (OSError, RuntimeError):
            return OemPage("uncertain" if target else "failed")
