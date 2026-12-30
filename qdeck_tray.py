"""Start the monitor before importing Qt on a read-only tray launch."""
import base64
import os
import queue
import threading
import time
import sys

import qdeck_config
import qdeck_data
import qdeck_diagnostics
import qdeck_ec
import qdeck_hardware
import qdeck_power
import qdeck_windows
from qdeck_sampling import sampler


def load_config(options):
    profile = qdeck_hardware.device_profile()
    cfg = qdeck_config.ConfigStore(str(options.config) if options.config else qdeck_data.config_path(),
                                 default_poll_ms=profile.default_poll_ms,
                                 reset_legacy_follow=profile.register_firmware_identity is not None)
    if options.dry_run:
        cfg.data["control"]["dry_run"] = True
        cfg.data["control"]["read_ec_in_readonly"] = False
    return cfg, profile


def prepare(options):
    if not options.tray or options.memory_report or options.cpu_pl1_worker:
        return None
    if options.benchmark and not options.config:
        return None
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    options.sim |= options.benchmark
    options.dry_run |= options.sim or options.no_elevate
    if not options.dry_run and not qdeck_windows.is_admin():
        return None
    cfg, profile = load_config(options)
    if not eligible(cfg):
        return None
    if not options.sim and not qdeck_windows.acquire_single_instance():
        qdeck_windows.signal_existing_instance()
        raise SystemExit(0)
    if not options.sim:
        qdeck_windows.recover_keyboard_driver(options)
        profile = qdeck_hardware.identify_machine()
    session = TraySession(cfg, profile, options.sim)
    try:
        session.wait()
    except Exception:
        qdeck_data.Log.exception("启动轻量托盘")
        session.action = "show"
    if session.worker and (session.action == "disconnected" or not session.worker.running):
        session.worker.stop(restore=False)
        session.worker = None
    return session


def icon_path(cfg):
    if cfg.get("ui", "classic_icon"):
        classic = qdeck_data.find_asset("qdeck-classic.ico")
        if classic:
            return classic
    for path in (qdeck_data.custom_icon_path(), qdeck_data.find_asset("qdeck-shell.ico", "fancontrol.ico")):
        if path and os.path.isfile(path):
            return path
    return ""


def eligible(cfg):
    # These features need the full controller from the start.
    hotkeys = cfg.get("hotkeys", default={})
    return (cfg.get("control", "dry_run", default=True)
            and not cfg.get("keyboard_auto", default="")
            and not cfg.get("keys", "block_on_start")
            and not (hotkeys.get("enabled", True) and any(hotkeys.get(name) for name, *_ in qdeck_windows.QT_HOTKEY_ACTIONS))
            and not cfg.get("perf_mode", "auto_fan"))


class TraySession:
    def __init__(self, cfg, profile, simulated):
        self.cfg = cfg
        self.profile = profile
        self.simulated = simulated
        self.worker = None
        self.record = None
        self.unexpected = 0
        self.action = "show"

    def wait(self):
        host = sampler(None if self.simulated else self.profile)
        stopped = threading.Event()
        path = base64.b64encode(icon_path(self.cfg).encode("utf8")).decode("ascii")
        try:
            state = host.request("tray " + path)
            if state != "ready":
                qdeck_data.Log.write(f"[tray] {state}，使用 Qt 托盘")
                return
            if not self.simulated:
                threading.Thread(target=qdeck_windows.wait_show_requests,
                                 args=(lambda: host.tray_events.put("show"), stopped.is_set),
                                 daemon=True, name="tray-activation").start()
            controller = qdeck_ec.ECController(self.cfg, simulated=self.simulated)
            if not controller.dry_run:
                return
            history = qdeck_ec.History(interval_s=self.cfg.get("control", "poll_ms") / 1000)
            worker = qdeck_ec.ControlWorker(self.cfg, controller, history, self.simulated)
            worker.history_only = True
            worker.start()
            self.worker = worker
            self.action = self._wait_for_event(host.tray_events)
        finally:
            stopped.set()
            if host.process.poll() is None:
                host.request("tray off")

    def _wait_for_event(self, events):
        next_log_check = 0
        while self.worker.running:
            if not self.simulated:
                if self.worker.ec.last_probe_failure:
                    return "show"
                if self.cfg.get("perf_mode", "auto_ac") and qdeck_power.ac_line_status() == 0:
                    # The desktop controller owns all power-plan changes.
                    return "background"
                if time.monotonic() >= next_log_check:
                    next_log_check = time.monotonic() + 60
                    logs = qdeck_diagnostics.recent_acpi_events(
                        minutes=None, limit=1 if self.record is None else 256)
                    if logs is not None:
                        if self.record is not None and any(
                                number == 13 and record > self.record for _, record, number in logs):
                            # Desktop records this entire batch once, using the old cursor.
                            return "background"
                        current, fresh = qdeck_diagnostics.new_acpi_events(logs, self.record)
                        self.unexpected += len(fresh)
                        self.record = current
            try:
                return events.get(timeout=5 if self.simulated else 3)
            except queue.Empty:
                pass
        return "show"
