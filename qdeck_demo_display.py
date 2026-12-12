"""Offline model of ControlCenter 3.0.0.33 display-mode selection."""

from dataclasses import dataclass, replace
from enum import StrEnum


class DisplayMode(StrEnum):
    HYBRID = "hybrid"
    DISCRETE = "discrete"
    INTEGRATED = "integrated"


def demo_vga_generation(sku: int | None) -> str | None:
    if type(sku) is not int:
        return None
    if sku in range(0x34, 0x40):
        return "new"
    if sku in range(0x30, 0x34):
        return "legacy"
    return None


@dataclass(frozen=True)
class DisplayDecision:
    status: str
    restart: bool = False
    gpu_action: str = ""


@dataclass(frozen=True)
class DemoDisplayState:
    sku: int | None
    dds: int | None
    current: DisplayMode | None
    boot: DisplayMode | None
    hdmi_connected: bool = False
    bitlocker_blocks: bool = False
    pending: DisplayMode | None = None

    @property
    def generation(self):
        return demo_vga_generation(self.sku)

    @property
    def can_use_demo_page(self):
        # TabSel_SelectionChanged skips Display_mode when IsSupportDDS is true.
        return self.generation is not None and type(self.dds) is int and self.dds == 1

    def decide(self, target: DisplayMode) -> DisplayDecision:
        if self.generation is None or type(self.dds) is not int or self.dds not in (1, 2):
            return DisplayDecision("unknown_capability")
        if not self.can_use_demo_page:
            return DisplayDecision("dynamic_display")
        if not all(isinstance(mode, DisplayMode) for mode in (target, self.current, self.boot)):
            return DisplayDecision("unknown_mode")
        if self.pending is not None:
            return DisplayDecision("restart_pending")
        if target == self.current:
            return DisplayDecision("already_active")
        if self.bitlocker_blocks and (target == DisplayMode.DISCRETE or self.boot == DisplayMode.DISCRETE):
            return DisplayDecision("bitlocker")
        if target == DisplayMode.INTEGRATED and self.hdmi_connected:
            return DisplayDecision("hdmi")

        legacy = self.generation == "legacy"
        if legacy and self.boot == DisplayMode.DISCRETE and target == DisplayMode.INTEGRATED:
            return DisplayDecision("hybrid_first")
        restart = not legacy or target == DisplayMode.DISCRETE or self.boot == DisplayMode.DISCRETE
        gpu_action = ""
        if legacy and target == DisplayMode.INTEGRATED:
            gpu_action = "disable"
        elif legacy and self.current == DisplayMode.INTEGRATED:
            gpu_action = "enable"
        return DisplayDecision("ready", restart, gpu_action)

    def simulate(self, target: DisplayMode) -> tuple["DemoDisplayState", DisplayDecision]:
        decision = self.decide(target)
        if decision.status != "ready":
            return self, decision
        if decision.restart:
            return replace(self, pending=target), decision
        return replace(self, current=target), decision

    def simulate_restart(self) -> "DemoDisplayState":
        if self.pending is None:
            return self
        return replace(self, current=self.pending, boot=self.pending, pending=None)
