"""Build the managed Windows components with the system .NET Framework compiler."""

import os
import shutil
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def _compile(target, sources, references, force, *, kind="exe", icon=None):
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
            f"/out:{binary}", *([f"/win32icon:{icon}"] if icon else []),
            *(f"/r:{path}" for path in references), *map(str, sources),
        ], check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        binary.replace(target)
    return target


def build_mux(output_dir, *, force=False):
    metadata = Path(os.environ["SystemRoot"]) / "System32/WinMetadata"
    references = ["System.Runtime.dll", "System.Web.Extensions.dll"]
    references.extend(metadata / f"Windows.{name}.winmd" for name in ("Foundation", "Devices", "Graphics"))
    return _compile(Path(output_dir) / "QDeck.DisplayMux.exe",
                    [Path(__file__).resolve().with_name("DisplayMux.cs")], references, force)


def build_sampling(output_dir, *, force=False):
    native = Path(__file__).resolve().parent
    sources = [native / name for name in ("Sampling.cs", "CpuMetrics.cs", "GpuMetrics.cs", "HardwareMonitor.cs",
                                          "SamplingHost.cs", "StartupTray.cs", "FirmwareReader.cs",
                                          "DisplaySwitch.cs", "WindowsDisplayIo.cs")]
    references = ["System.Management.dll", native.parent / "data/LibreHardwareMonitorLib.dll"]
    # The parent supplies both pipes. Do not allocate a Windows console for them.
    executable = _compile(Path(output_dir) / "QDeck.Sampling.exe", sources, references, force, kind="winexe")
    dependency = executable.with_name(references[1].name)
    if not dependency.exists() or dependency.stat().st_mtime_ns != references[1].stat().st_mtime_ns:
        shutil.copy2(references[1], dependency)
    return executable


def build_monitor(output_dir, *, force=False):
    """Standalone simulated desktop. Excludes the firmware and hardware controller."""
    native = Path(__file__).resolve().parent
    sources = [native / name for name in ("Sampling.cs", "CpuMetrics.cs", "GpuMetrics.cs",
                                          "StartupTray.cs", "Monitor.cs", "MonitorView.cs")]
    icon = native.parent / "data/qdeck-shell.ico"
    return _compile(Path(output_dir) / "QDeck.Monitor.exe", sources,
                    ["System.Management.dll", "System.Drawing.dll", "System.Windows.Forms.dll"],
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
        check = project / "build/536/native-check"
        check.mkdir(parents=True, exist_ok=True)
        copy = check / executable.name
        if executable != copy:
            shutil.copy2(executable, copy)
        smoke = _compile(check / "Smoke.exe", [project / "tests/MonitorSmoke.cs"],
                         [copy, "System.Windows.Forms.dll", "System.Drawing.dll"], True)
        subprocess.run([str(smoke)], cwd=check, check=True, timeout=55)
