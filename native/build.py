"""Build the managed Windows components with the system .NET Framework compiler."""

import json
import os
import shutil
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def _compile(target, sources, references, force, *, kind="exe", icon=None, defines=()):
    inputs = [*sources, Path(__file__), *(path for path in references if isinstance(path, Path))]
    if icon:
        inputs.append(icon)
    if not force and target.is_file() and target.stat().st_mtime_ns >= max(path.stat().st_mtime_ns for path in inputs):
        return target
    windows = Path(os.environ["SystemRoot"])
    compiler = windows / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as staging:
        binary = Path(staging) / target.name
        subprocess.run([
            str(compiler), "/nologo", "/codepage:65001", "/optimize+", "/platform:x64", f"/target:{kind}",
            *(f"/define:{flag}" for flag in defines),
            f"/out:{binary}", *([f"/win32icon:{icon}"] if icon else []),
            *(f"/r:{path}" for path in references), *map(str, sources),
        ], check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        binary.replace(target)
    return target


def build_fan_host(output_dir, *, force=False):
    native = Path(__file__).resolve().parent
    files = ["FanExchange.cs", "FanProtocol.cs", "PawnIoFanLink.cs", "PawnIoModule.cs", "PawnIoSession.cs", "PawnIoHost.cs"]
    return _compile(Path(output_dir) / "QDeck.Fans.exe", [native / name for name in files],
                    ["System.Windows.Forms.dll"], force, kind="winexe")


def build_mux(output_dir, *, force=False):
    metadata = Path(os.environ["SystemRoot"]) / "System32/WinMetadata"
    references = ["System.Runtime.dll", "System.Web.Extensions.dll"]
    references.extend(metadata / f"Windows.{name}.winmd" for name in ("Foundation", "Devices", "Graphics"))
    return _compile(Path(output_dir) / "QDeck.DisplayMux.exe",
                    [Path(__file__).resolve().with_name("DisplayMux.cs")], references, force)


def keyboard_session_sources():
    folder = Path(__file__).resolve().parents[1] / "driver/QDeckKeyboard"
    return [Path(__file__).resolve().with_name("KeyboardPolicy.cs"),
            folder / "LabSession.cs", folder / "ExternalWatch.cs", folder / "KeyboardUsage.cs"]


def build_ps2_trial(output_dir, *, force=False):
    native = Path(__file__).resolve().parent
    return _compile(Path(output_dir) / "QDeck.Ps2Trial.exe",
                    [native / "KeyboardPolicy.cs", native / "Ps2Kb2Hid.cs", native / "Ps2Layout.cs",
                     native / "Ps2Protocol.cs", native.parent / "tests/Ps2Reports.cs",
                     native.parent / "tools/Ps2Trial.cs"], [], force)


def ps2_metadata_sources():
    native = Path(__file__).resolve().parent
    return [native / "Ps2Support.cs", native / "Ps2Layout.cs", native.parent / "tools/Ps2DescriptorCheck.cs"]


def build_keyboard_guard(output_dir, *, force=False, fault_lab=False):
    native = Path(__file__).resolve().parent
    if fault_lab and Path(output_dir).name != "ps2-bench":
        raise ValueError("Use a dedicated ps2-bench directory for fault injection")
    return _compile(Path(output_dir) / "QDeck.Keyboard.exe",
                    [native / "Keyboards.cs", native / "KeyboardLease.cs", native / "KeyboardFilter.cs", native / "KeyboardGuard.cs", native / "GuardSupervisor.cs", native / "F8Probe.cs", native / "F8Confirmation.cs",
                     *keyboard_session_sources(), *ps2_metadata_sources(), native / "Ps2Live.cs", native / "KeyboardDiagnostics.cs",
                     native / "Ps2Protocol.cs", native / "Ps2Kb2Hid.cs"],
                    ["System.Windows.Forms.dll"], force or fault_lab or Path(output_dir).name == "ps2-bench", kind="winexe",
                    defines=("QDECK_PS2", "QDECK_PS2_LAB") if fault_lab else ("QDECK_PS2",))


def build_keyboard_setup(output_dir, *, force=False):
    folder = Path(__file__).resolve().parent
    files = [folder / name for name in ("Keyboards.cs", "KeyboardFilter.cs", "KeyboardPackage.cs",
             "KeyboardInstall.cs", "KeyboardMachine.cs", "KeyboardSetup.cs")]
    return _compile(Path(output_dir) / "QDeck.KeyboardSetup.exe", [*files, *keyboard_session_sources()],
                    ["System.Windows.Forms.dll", "System.Drawing.dll", "System.IO.Compression.dll",
                     "System.ServiceProcess.dll"], force, kind="winexe",
                    icon=folder.parent / "data/qdeck-shell.ico")


def build_sampling(output_dir, *, force=False):
    native = Path(__file__).resolve().parent
    sources = [native / name for name in ("Sampling.cs", "CpuMetrics.cs", "GpuMetrics.cs", "HardwareMonitor.cs", "Chipset.cs",
                                          "SamplingHost.cs", "SamplingCurves.cs", "FanCurve.cs", "PeripheralShortcuts.cs", "Keyboards.cs", "KeyboardFilter.cs", "StartupTray.cs", "FirmwareReader.cs",
                                          "DisplaySwitch.cs", "WindowsDisplayIo.cs")]
    sources.extend(keyboard_session_sources())
    sources.extend(ps2_metadata_sources())
    references = ["System.Management.dll", native.parent / "data/LibreHardwareMonitorLib.dll"]
    # The parent supplies both pipes. Do not allocate a Windows console for them.
    target = Path(output_dir) / "QDeck.Sampling.exe"
    try:
        executable = _compile(target, sources, references, force, kind="winexe", defines=("QDECK_PS2",))
    except PermissionError as error:
        # A running source checkout can still own the prior pipe protocol.
        # Never replace its process, and never reuse the old binary for new code.
        if force or not target.is_file() or not error.filename2 or Path(error.filename2) != target:
            raise
        alternate = target.parent / "next" / target.name
        executable = _compile(alternate, sources, references, False, kind="winexe", defines=("QDECK_PS2",))
    dependency = executable.with_name(references[1].name)
    if not dependency.exists() or dependency.stat().st_mtime_ns != references[1].stat().st_mtime_ns:
        shutil.copy2(references[1], dependency)
    return executable


def _desktop_style(native, output_dir):
    """Share the Qt palette and page names without shipping a JSON runtime."""
    spec = json.loads((native.parent / "data/desktop.json").read_text(encoding="utf-8"))
    if spec["schema"] != 1:
        raise ValueError("Unsupported desktop schema")
    labels = {page["id"]: page["label"] for page in spec["pages"]}
    lines = ["using System.Drawing;", "namespace QDeck.Desktop { internal static class DesktopStyle {"]
    # Read the literal presets without importing the Windows control stack.
    import ast
    tree = ast.parse((native.parent / "qdeck_config.py").read_text(encoding="utf-8"))
    config = next(node.value for node in tree.body if isinstance(node, ast.AnnAssign)
                  and getattr(node.target, "id", None) == "DEFAULT_CONFIG")
    presets = ast.literal_eval(next(value for key, value in zip(config.keys, config.values)
                                    if isinstance(key, ast.Constant) and key.value == "mode_curves"))
    names = ast.literal_eval(next(node.value for node in tree.body if isinstance(node, ast.Assign)
                                  and getattr(node.targets[0], "id", None) == "MODE_ORDER"))
    lines.append("internal static readonly string[] Modes = {" + ", ".join(map(json.dumps, names)) + "};")
    lines.append("internal static readonly Point[][] Curves = {")
    for name in names:
        for chip in ("cpu", "gpu"):
            points = presets[name][chip]
            if not points or any(b[0] <= a[0] for a, b in zip(points, points[1:])):
                raise ValueError(f"Invalid curve: {name}/{chip}")
            lines.append("new Point[] {" + ", ".join(f"new Point({x}, {y})" for x, y in points) + "},")
    lines.append("};")
    for page in ("overview", "fans", "history"):
        lines.append(f"internal const string {page.title()} = {json.dumps(labels[page])};")
    for key in ("bg", "card", "text", "muted", "accent", "on_accent", "line", "cpu", "gpu"):
        name = key.title().replace("_", "")
        dark, light = (int(spec["themes"][mode][key][1:], 16) for mode in ("dark", "light"))
        lines.append(f"internal static Color {name}(bool dark) {{ return Color.FromArgb("
                     f"unchecked((int)0xff000000) | (dark ? 0x{dark:06x} : 0x{light:06x})); }}")
    path = Path(output_dir) / "DesktopStyle.g.cs"
    code = "\n".join([*lines, "} }", ""])
    if not path.exists() or path.read_text(encoding="utf-8") != code:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
    return path


def build_monitor(output_dir, *, force=False):
    """Standalone simulated desktop. Excludes the firmware and hardware controller."""
    native = Path(__file__).resolve().parent
    sources = [native / name for name in ("Sampling.cs", "CpuMetrics.cs", "GpuMetrics.cs",
                                          "StartupTray.cs", "Monitor.cs", "MonitorView.cs", "FanView.cs",
                                          "FanCurve.cs", "FanConfig.cs", "FanEditor.cs")]
    sources.append(_desktop_style(native, output_dir))
    icon = native.parent / "data/qdeck-shell.ico"
    return _compile(Path(output_dir) / "QDeck.Monitor.exe", sources,
                    ["System.Management.dll", "System.Drawing.dll", "System.Windows.Forms.dll", "System.Web.Extensions.dll"],
                    force, kind="winexe", icon=icon)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Build the standalone simulated C# monitor.")
    parser.add_argument("--monitor", type=Path, required=True, metavar="OUTPUT_DIR")
    parser.add_argument("--smoke", action="store_true", help="Exercise the simulated UI and export screenshots")
    options = parser.parse_args()
    executable = build_monitor(options.monitor.resolve(), force=True)
    print(executable, flush=True)
    if options.smoke:
        project = Path(__file__).resolve().parents[1]
        check = project / "build/5365/native-check"
        check.mkdir(parents=True, exist_ok=True)
        copy = check / executable.name
        if executable != copy:
            shutil.copy2(executable, copy)
        smoke = _compile(check / "Smoke.exe", [project / "tests/MonitorSmoke.cs"],
                         [copy, "System.Windows.Forms.dll", "System.Drawing.dll"], True)
        with TemporaryDirectory(dir=check) as user:
            subprocess.run([str(smoke)], cwd=check, check=True, timeout=55,
                           env=dict(os.environ, APPDATA=user, LOCALAPPDATA=user, TEMP=user, TMP=user))
