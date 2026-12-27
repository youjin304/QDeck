"""Read-only Windows 11 lab inventory. Never loads, installs or removes a driver."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import winreg

KEYBOARDS = "{4d36e96b-e325-11ce-bfc1-08002be10318}"
CONTROL = "{4b0f29eb-31ec-48e7-98d5-c550362a8031}"
EXTENSION = "{1946e2b2-23f3-441b-af8b-ae9b08183372}"
CCS = "SYSTEM\\CurrentControlSet\\"
SERVICE = "QDeckKeyboard"


def exists(path):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path):
            return True
    except FileNotFoundError:
        return False


def filters():
    result = {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CCS + "Control\\Class\\" + KEYBOARDS) as key:
        for name in ("UpperFilters", "LowerFilters"):
            try:
                values, kind = winreg.QueryValueEx(key, name)
                if kind != winreg.REG_MULTI_SZ:
                    raise ValueError("Unexpected filter type")
                result[name] = [s.lower() for s in values]
            except FileNotFoundError:
                result[name] = []
    return result


def published(directory):
    matches = []
    for path in directory.iterdir():
        if not re.fullmatch(r"oem\d+\.inf", path.name, re.I):
            continue
        data = path.read_bytes().lower()
        for encoding in ("ascii", "utf-16-le", "utf-16-be"):
            if EXTENSION.encode(encoding) in data or "qdeckkeyboard.sys".encode(encoding) in data:
                matches.append(path.name)
                break
    return sorted(matches)


def snapshot():
    system = Path(os.environ["SystemRoot"]) / "System32"
    store = system / "DriverStore/FileRepository"
    stack = subprocess.run([system / "pnputil.exe", "/enum-devices", "/connected", "/class",
                            KEYBOARDS, "/stack"], check=True, stdout=subprocess.PIPE, timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW).stdout.replace(b"\0", b"").lower()
    if b"kbdclass" not in stack:
        raise RuntimeError("Could not verify connected keyboard stacks")
    return {
        "filters": filters(),
        "service": exists(CCS + "Services\\" + SERVICE),
        "control_class": exists(CCS + "Control\\Class\\" + CONTROL),
        "system_driver": (system/"drivers/QDeckKeyboard.sys").exists(),
        "driver_store": sorted(p.name for p in store.iterdir() if p.name.lower().startswith("qdeckkeyboard.inf_")),
        "published_inf": published(system.parent/"INF"),
        "connected_stack": bool(re.search(rb"\bqdeckkeyboard\b", stack)),
    }


def issues(current, baseline=None):
    found = [k for k, value in current.items() if k != "filters" and value]
    if any(SERVICE.lower() in entries for entries in current["filters"].values()):
        found.append("class-wide QDeck filter")
    if baseline is not None and baseline["filters"] != current["filters"]:
        found.append("keyboard class filter list changed")
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    state = snapshot()
    print(json.dumps(state, indent=2))
    before = json.loads(args.compare.read_text("utf-8-sig")) if args.compare else None
    if before is not None and issues(before):
        sys.exit("Baseline already contains QDeck driver traces")
    errors = issues(state, before)
    if errors:
        sys.exit(", ".join(errors))
