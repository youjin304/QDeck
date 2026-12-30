# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import os
import re

from PyInstaller.utils.win32 import versioninfo
from native.build import build_mux, build_sampling, build_keyboard_guard, build_keyboard_setup, build_fan_host
from qdeck_probe_files import PROBE_ASSEMBLIES, PROBE_PLUGINS
from qdeck_updates import version_parts

root = Path(SPECPATH)
entry = root / "qdeck_520.py"
version = re.search(r'^APP_VERSION = "([^"]+)"$', entry.read_text(encoding="utf-8"), re.MULTILINE)[1]
file_version = (*version_parts(version), 0)
version_resource = versioninfo.VSVersionInfo(
    ffi=versioninfo.FixedFileInfo(filevers=file_version, prodvers=file_version),
    kids=[
        versioninfo.StringFileInfo([versioninfo.StringTable("040904B0", [
            versioninfo.StringStruct("FileDescription", "QDeck"),
            versioninfo.StringStruct("FileVersion", version),
            versioninfo.StringStruct("ProductName", "QDeck"),
            versioninfo.StringStruct("ProductVersion", version),
        ])]),
        versioninfo.VarFileInfo([versioninfo.VarStruct("Translation", [0x0409, 1200])]),
    ],
)
assets = root / "data"
resources = [(str(assets / name), "data") for name in
             ("qdeck-shell.ico", "qdeck-classic.ico",
              "fancontrol.ico", "LibreHardwareMonitorLib.dll", "nbfc.exe", "desktop.json")]
resources.append((str(build_mux(Path(workpath) / "native", force=True)), "data"))
resources.append((str(build_keyboard_setup(Path(workpath) / "native", force=True)), "data"))
resources.append((str(build_keyboard_guard(Path(workpath) / "native", force=True)), "data"))
resources.append((str(build_sampling(Path(workpath) / "native", force=True)), "data"))
probe_assets = root / "build_setup"
pawn = probe_assets / "pawnio"
if pawn.is_dir():
    import runpy
    module_info = runpy.run_path(str(root / "tools/prepare_pawnio.py"))
    verify = module_info["verify"]
    verify(pawn / "LpcACPIEC.bin", module_info["MODULE_SHA"])
    verify(pawn / "source.zip", module_info["ARCHIVES"]["source"][1])
    verify(pawn / "COPYING", "1e7e6bae5a5bde32f1ae5a7c37a082d1ab03cf89354f7f936ac40be9e39a6531")
    resources.append((str(build_fan_host(Path(workpath) / "native", force=True)), "data"))
    resources.append((str(pawn / "LpcACPIEC.bin"), "data"))
    resources.extend((str(pawn / name), "licenses/PawnIO.Modules") for name in ("COPYING", "source.zip"))
resources.extend((str(probe_assets / name), "data") for name in ("ec-probe.exe", *PROBE_ASSEMBLIES)
                 if name != "nbfc.exe")
resources.extend((str(probe_assets / name), "data/Plugins") for name in PROBE_PLUGINS)
resources.append((str(assets / "languages"), "data/languages"))
resources.append((str(root / "LICENSE"), "."))
resources.append((str(assets / "licenses"), "licenses"))
resources.append((str(assets / "icons" / "lucide"), "data/icons/lucide"))
if os.environ.get("QDECK_CPU_PL1_TEST") == "1":
    from qdeck_cpu_pl1_test import TEST_MARKER

    marker = root / "build" / "cpu-pl1-test" / TEST_MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    resources.append((str(marker), "data"))
lighting_assets = assets / "lighting"
if lighting_assets.is_dir():
    resources.append((str(lighting_assets), "data/lighting"))

if os.environ.get("QDECK_KEYBOARD_API"):
    import hashlib
    api = Path(os.environ["QDECK_KEYBOARD_API"]).resolve(strict=True)
    sources = root / "native" / "KeyboardApi"
    expected = re.search(r'LibraryHash="([0-9A-F]{64})"', (root / "native" / "KeyboardFilter.cs").read_text("utf-8"))[1]
    if api.name != "QDeck.KeyboardApi.dll" or hashlib.sha256(api.read_bytes()).hexdigest().upper() != expected:
        raise ValueError("Unexpected keyboard library")
    resources.append((str(api), "data"))
    resources.extend((str(sources / name), "licenses/Interception") for name in
                     ("interception.c", "interception.h", "LGPL 3.0.txt", "COPYING", "NOTICE.txt"))

if os.environ.get("QDECK_OFFLINE_TESTS"):
    lab = Path(os.environ["QDECK_OFFLINE_TESTS"]).resolve(strict=True)
    resources.extend((str(lab / item), "offline") for item in ("PolicyTest.dll", "GuardFixture.exe"))

preview_hooks = []
if os.environ.get("QDECK_PS2_PREVIEW") == "1":
    from native.build import build_ps2_trial
    resources.append((str(build_ps2_trial(Path(workpath) / "native", force=True)), "offline"))
    preview_hooks.append(str(root / "tools/ps2_preview.py"))

a = Analysis(
    [str(entry)], pathex=[str(root)], datas=resources,
    runtime_hooks=preview_hooks,
    hiddenimports=["PIL.IcoImagePlugin", "PIL.JpegImagePlugin"],
    excludes=["clr", "clr_loader", "pythonnet", "tkinter", "_tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "numpy", "scipy", "matplotlib", "pandas", "IPython", "pytest",
              "pkg_resources", "setuptools"],
    optimize=1,
)

plugins = {"qwindows.dll", "qico.dll", "qjpeg.dll", "qschannelbackend.dll"}
a.binaries = [(dest, source, kind) for dest, source, kind in a.binaries
              if "pyside6/plugins/" not in dest.replace("\\", "/").lower()
              or Path(dest).name.lower() in plugins]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="QDeck", console=False,
          icon=str(assets / "qdeck-shell.ico"), version=version_resource, upx=False)
bundle = COLLECT(exe, a.binaries, a.datas, name="QDeck", upx=False)
