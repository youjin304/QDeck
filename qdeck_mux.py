"""Windows-managed internal panel switching. No EC commands are used here."""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


def _helper_path():
    root = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        return root / "data" / "QDeck.DisplayMux.exe"
    from native.build import build_mux
    return build_mux(root / "build")


@dataclass(frozen=True)
class MuxState:
    status: str
    targets: tuple[str, ...] = ()
    current: int = -1
    preferred: str = ""
    token: str = ""


def windows_mux(destination="", token=""):
    if os.name != "nt":
        return MuxState("unsupported")
    if destination and (destination not in {"0", "1", "auto"} or not token):
        return MuxState("changed")
    try:
        command = [str(_helper_path())]
        if destination:
            command.extend(["--apply", destination, token])
        process = subprocess.run(command, capture_output=True, timeout=20,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        if process.returncode != 0:
            return MuxState("failed")
        result = json.loads(process.stdout)
        status = result["status"]
        if status != "ready":
            return MuxState(status)
        targets = tuple(result["targets"])
        current, preferred, new_token = result["current"], result["preferred"], result["token"]
        if (not isinstance(new_token, str) or len(targets) != 2 or targets[0] == targets[1] or current not in (0, 1)
                or any(not re.fullmatch(r"[0-9A-F]{4}:[0-9A-F]{4}", pci) for pci in targets)
                or preferred not in {"0", "1", "auto"} or bool(destination) == bool(new_token)):
            return MuxState("ambiguous")
        return MuxState(status, targets, current, preferred, new_token)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return MuxState("failed")
