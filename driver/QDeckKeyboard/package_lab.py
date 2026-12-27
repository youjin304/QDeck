"""Generate a local, unsigned, hardware-specific package. Never stages it in Windows."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def select(rows):
    group = set()
    ids = set()
    seen = set()
    for row in rows:
        parent = (row["parent"] or "").upper()
        if row["local"] is False and not parent.startswith("ACPI\\"):
            continue
        if (row["local"] is not True or not parent.startswith("ACPI\\")
                or row["policy"] != 1 or row["problem"] != 0 or row["count"] != 1):
            raise ValueError("Ambiguous keyboard topology, state or hardware ID")
        hwid = (row["primary"] or "").upper()
        if (not re.fullmatch(r"HID\\(?:VEN_[A-Z0-9]{3,8}&DEV_[A-Z0-9]{4}|VID_[A-F0-9]{4}&PID_[A-F0-9]{4})"
                             r"(?:&REV_[A-F0-9]{4})?(?:&MI_[A-F0-9]{2})?(?:&COL[A-F0-9]{2})?", hwid)
                or hwid in seen):
            raise ValueError("Missing, non-specific or duplicate hardware ID")
        seen.add(hwid)
        if row.get("role") == "typing":
            ids.add(hwid)
        elif row.get("role") != "special":
            raise ValueError("Unknown internal keyboard descriptor")
        group.add(parent)
    if len(group) != 1 or not ids:
        raise ValueError("Exactly one eligible internal group required")
    return sorted(ids)


def render(rows, date):
    models = "\n".join("%Display%=Board," + hwid for hwid in select(rows))
    return (HERE / "QDeckKeyboard.inx").read_text("ascii").replace("@MODELS@", models).replace("@DATE@", date)


def inventory():
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                             "Bypass", "-File", HERE/"inventory.ps1"], check=True, stdout=subprocess.PIPE,
                            timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(result.stdout)


def package(wdk, version, build, signer=None):
    rows = inventory()
    inf = render(rows, datetime.now(timezone.utc).strftime("%m/%d/%Y"))
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        stage = Path(tmp)
        target = stage / "QDeckKeyboard.inf"
        target.write_text(inf, encoding="utf-16", newline="\r\n")
        shutil.copyfile(build / "QDeckKeyboard.sys", stage / "QDeckKeyboard.sys")
        if signer:
            signer.sign(stage / "QDeckKeyboard.sys")
        for mode in ("/w", "/h"):
            subprocess.run([wdk/"tools"/version/"x64/infverif.exe", "/v", mode, target], check=True)
        subprocess.run([wdk/"bin"/version/"x86/Inf2Cat.exe", f"/driver:{stage}",
                        "/os:10_CO_X64,10_NI_X64,10_GE_X64"], check=True)
        if not (stage/"QDeckKeyboard.cat").is_file():
            raise RuntimeError("Catalog missing")
        if signer:
            signer.sign(stage / "QDeckKeyboard.cat")
        manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in stage.iterdir()}
        kind = "test-signed-untrusted" if signer else "unsigned"
        destination = Path(tempfile.mkdtemp(prefix=kind+"-", dir=build))
        if signer:
            signer.export(destination / "test-only.cer")
        shutil.copytree(stage, destination/"package")
        (destination/"audit.json").write_text(json.dumps({
            "stage": kind+"-lab", "hardware_ids": select(rows), "sha256": manifest,
        }, indent=2), encoding="utf8")
        print(destination, select(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wdk", type=Path, required=True)
    parser.add_argument("--version", default="10.0.28000.0")
    parser.add_argument("--build", type=Path, default=HERE/"build")
    parser.add_argument("--test-signtool", type=Path, help="Use an ephemeral untrusted lab certificate")
    args = parser.parse_args()
    signer = None
    if args.test_signtool:
        from sign_lab import TestSigner
        signer = TestSigner(args.test_signtool.resolve(strict=True))
    package(args.wdk.resolve(), args.version, args.build.resolve(), signer)
