"""One private stdio channel to the Windows sampling process."""
from __future__ import annotations

import atexit
import base64
from dataclasses import dataclass
from pathlib import Path
import queue
import struct
import subprocess
import sys
import threading
import time
from typing import NamedTuple


class CurveResult(NamedTuple):
    curves: tuple
    temperatures: tuple
    targets: tuple


def _curve_packet(curves):
    def encode(points):
        raw = b"".join(struct.pack("<dd", x, y) for x, y in points)
        return base64.b64encode(raw).decode("ascii")
    return ".".join(map(encode, curves))


@dataclass
class Sample:
    Cpu: float | None = None
    Gpu: float | None = None
    CpuFan: int | None = None
    GpuFan: int | None = None
    SystemFan: int | None = None
    Ssd: float | None = None
    Board: float | None = None
    Bridge: float | None = None
    FirmwareReady: bool = False
    GpuDisabled: bool = False
    Computed: CurveResult | None = None

    def fill_missing(self, backup):
        if self.Cpu is None:
            self.Cpu = backup.Cpu
        if self.Gpu is None and not self.GpuDisabled:
            self.Gpu = backup.Gpu
        self.Ssd, self.Board, self.Bridge = backup.Ssd, backup.Board, backup.Bridge


_METRICS = ("CpuMhz", "CpuMaxMhz", "CpuPower", "GpuCoreMhz", "GpuMemoryMhz", "GpuPower",
            "GpuUsage", "GpuMemoryUsage", "GpuMemoryUsed", "GpuMemoryTotal",
            "RamUsed", "RamTotal", "RamPercent", "Battery", "Ac", "Zone", "Bridge")


def _number(value):
    if not value:
        return None
    return int(value) if value.isdecimal() else float(value)


def _program():
    root = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        return root / "data/QDeck.Sampling.exe"
    from native.build import build_sampling
    return build_sampling(root / "build" / "sampling")


def _options(profile):
    if profile is None:
        return ("--sim", "500")
    mode = "--native" if profile.uses_native_wmi else "--legacy"
    minimum = profile.minimum_poll_ms if profile.has_fan_control else 500
    def codes(values):
        return ",".join(map(str, sorted(values))) or "-"
    return (mode, str(minimum), codes(profile.firmware_reads),
            codes(profile.firmware_writes), codes(dict(profile.light_zones)))


class SamplingHost:
    def __init__(self, options):
        self.options = options
        self._lock = threading.Lock()
        self._curve_id = 0
        self._loaded_curves = None
        self._responses = queue.Queue()
        self.tray_events = queue.Queue()
        self.tick = threading.Event()
        self.process = subprocess.Popen(
            [str(_program()), *options], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        self._reader = threading.Thread(target=self._listen, name="sampling-pipe", daemon=True)
        self._reader.start()

    def _listen(self):
        try:
            with self.process.stdout as stream:
                for line in stream:
                    if line.rstrip() == b"tick":
                        self.tick.set()
                    elif line.startswith(b"tray "):
                        self.tray_events.put(line[5:].strip().decode("ascii"))
                    else:
                        self._responses.put(line.rstrip(b"\r\n"))
        finally:
            self._responses.put(None)
            self.tray_events.put("disconnected")
            self.tick.set()

    def request(self, command, *, curves=None):
        with self._lock:
            # Version assignment, command and acknowledgement share one lock.
            # A new host always starts with an empty cache.
            if curves is not None:
                if curves != self._loaded_curves:
                    self._curve_id += 1
                    self._loaded_curves = None
                    command += f" @{self._curve_id}:" + _curve_packet(curves)
                else:
                    command += f" @{self._curve_id}"
            if self.process.poll() is not None:
                raise BrokenPipeError("Sampling process exited")
            self.process.stdin.write(command.encode("ascii") + b"\n")
            self.process.stdin.flush()
            try:
                # A driver transition and its rollback may each wait for PnP.
                response = self._responses.get(timeout=90 if command.startswith("display ") else 10)
            except queue.Empty:
                self.process.kill()
                self.process.wait()
                raise TimeoutError("Sampling process timed out") from None
            if response is None:
                raise BrokenPipeError("Sampling process disconnected")
            status, _, data = response.decode("ascii").partition(" ")
            if status != "ok":
                raise OSError(f"Sampling {command.split()[0]} failed: {data}")
            if curves is not None:
                data, _, tag = data.rpartition(" ")
                if tag != f"@{self._curve_id}":
                    self._loaded_curves = None
                    raise ValueError("Mismatched fan curve revision")
                self._loaded_curves = curves
            return data

    def thermal(self, command, curves=None):
        compute = bool(curves and all(curves))
        data = self.request(command, curves=curves) if compute else self.request(command)
        values = data.split(" ")
        if len(values) != (10 if compute else 8):
            raise ValueError("Invalid temperature response")
        frame = Sample(*map(_number, values[:8]))
        if compute:
            if frame.Cpu is None or frame.Gpu is None:
                if values[8:] != ["-", "-"]:
                    raise ValueError("Fan targets without both temperatures")
            else:
                targets = tuple(map(float, values[8:]))
                if not all(0 <= value <= 100 for value in targets):
                    raise ValueError("Invalid fan targets")
                frame.Computed = CurveResult(curves, (frame.Cpu, frame.Gpu), targets)
        return frame

    def decode(self, buffer, system, curves=None):
        raw = base64.b64encode(bytes(buffer)).decode("ascii")
        extra = base64.b64encode(bytes(system)).decode("ascii") if system is not None else "-"
        frame = self.thermal(f"decode {raw} {extra}", curves)
        frame.FirmwareReady = frame.Cpu is not None and frame.Gpu is not None
        return frame

    def metrics(self, frame, *, history_only=False, skip_gpu_metrics=False, keep_pages=False):
        present = any(value is not None for value in
                      (frame.Cpu, frame.Gpu, frame.CpuFan, frame.GpuFan, frame.SystemFan))
        command = "metrics zone" if present else "metrics skip"
        if history_only:
            command += " history"
        if keep_pages:
            command += " keep-pages"
        if frame.GpuDisabled or skip_gpu_metrics:
            command += " no-gpu"
        values = self.request(command).split(" ")
        for key, value in zip(_METRICS, values, strict=True):
            if key == "Bridge" and frame.Bridge is not None:
                continue  # A named sensor from this frame takes priority over cached telemetry.
            setattr(frame, key, _number(value))
        return frame

    def exchange(self, packet):
        response = self.request("exchange " + base64.b64encode(packet).decode("ascii"))
        return None if response == "-" else base64.b64decode(response, validate=True)

    def close(self):
        with self._lock:
            try:
                self.process.stdin.close()
            except OSError:
                # Windows can invalidate the pipe before the child is reaped.
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self._reader.join(timeout=1)


_lock = threading.Lock()
_host = None


def sampler(profile=None):
    global _host
    options = _options(profile)
    with _lock:
        if _host is not None and _host.options != options:
            raise RuntimeError("Close the current sampling session before changing profiles")
        if _host is not None and _host.process.poll() is not None:
            _host.close()
            _host = None
        if _host is None:
            _host = SamplingHost(options)
        return _host


class KeyboardNames(dict):
    def __init__(self):
        super().__init__()
        self.kinds = {}


def parse_keyboards(response):
    inside, outside, ready, *entries = response.split()
    mode = ready if ready in ("filter", "setup", "qdeck", "oem") else None if ready == "unsupported" else ready == "yes"
    result = int(inside), int(outside), mode
    if not entries:
        return result
    names = KeyboardNames()
    for entry in entries:
        token, encoded = entry.split(":", 1)
        if len(token) != 64 or not all(c in "0123456789ABCDEF" for c in token) or token in names:
            return None
        if ":" in encoded:
            kind, encoded = encoded.split(":", 1)
            if kind not in ("mixed", "hid", "bt"):
                return None
            names.kinds[token] = kind
        name = base64.b64decode(encoded, validate=True).decode("utf8")
        names[token] = " ".join(name.split())[:80] or "HID"
    return (*result, names) if len(names) == int(outside) else None


def prepare_peripheral_shortcut(action, key, deadline):
    host = _host
    while host is not None and host.process.poll() is None and time.monotonic() < deadline:
        result = host.request(f"shortcut {action} {key}")
        if result != "wait":
            command, _, snapshot = result.partition(" ")
            return command, parse_keyboards(snapshot) if snapshot else None
        time.sleep(0.04)
    return None


def keyboard_groups():
    host = _host
    if host is not None and host.process.poll() is None:
        try:
            return parse_keyboards(host.request("keyboards"))
        except (OSError, ValueError):
            pass
    return None


def touchpad_state(fallback):
    """Reuse the active session only. Older hosts lack the touchpad command."""
    host = _host
    if host is not None and host.process.poll() is None:
        try:
            state = host.request("touchpad")
            if state in ("on", "off"):
                return state == "on"
            if state == "unknown":
                return None
        except (OSError, ValueError):
            pass
    return fallback()


def sampling_process():
    host = _host
    if host is not None and host.process.poll() is None:
        return host.process
    return None


@atexit.register
def close_sampler():
    global _host
    with _lock:
        if _host is not None:
            _host.close()
            _host = None
