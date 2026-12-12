"""Check QDeck --sim --benchmark reports including process-tree CPU samples."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import time


def collect(directory, version, trial):
    import psutil
    folder = directory / f"{version}-{trial}"
    if folder.resolve().parent != directory.resolve():
        raise ValueError("Use a version label without path components")
    exe = Path(__file__).resolve().parents[1] / "dist" / ("v" + version) / "QDeck/QDeck.exe"
    if not exe.is_file():
        raise FileNotFoundError(exe)
    folder.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, APPDATA=str(folder), LOCALAPPDATA=str(folder), QT_QPA_PLATFORM="windows")
    env.pop("PYTHONPATH", None)
    report = folder / "report.json"
    command = [exe, "--sim", "--benchmark", "--config", folder / "config.json", "--memory-report", report]
    samples, workers = [], {}
    with subprocess.Popen(command, env=env) as child:
        try:
            proc = psutil.Process(child.pid)
            start = time.monotonic()
            while child.poll() is None:
                try:
                    cpu = proc.cpu_times()
                    for worker in proc.children(recursive=True):
                        try:
                            if worker.name().lower() != "qdeck.sampling.exe" or "--sim" not in worker.cmdline():
                                raise RuntimeError("Unexpected child in simulation")
                            ticks = worker.cpu_times()
                            workers[worker.pid] = ticks.user + ticks.system
                        except psutil.NoSuchProcess:
                            continue
                    elapsed = time.monotonic() - start
                    samples.append([elapsed, cpu.user + cpu.system + sum(workers.values())])
                    if elapsed > 50:
                        raise TimeoutError(version)
                except psutil.NoSuchProcess:
                    break
                time.sleep(.25)
            if child.wait(timeout=5):
                raise RuntimeError(f"Benchmark failed: {version}")
        finally:
            if child.poll() is None:
                child.terminate()
    data = json.loads(report.read_text(encoding="utf-8"))
    if data["version"].startswith("5.36") and len(workers) != 1:
        raise RuntimeError("Expected one sampling process")
    data.update(samples=samples, cores=os.cpu_count(), worker_cpu_seconds=workers)
    (folder / "metrics.json").write_text(json.dumps(data), encoding="utf-8")


def measure(path, cores):
    report = json.loads(path.read_text(encoding="utf-8"))
    if not report["sample_ok"] or report["sensor"] != "模拟数据":
        raise ValueError(f"Invalid simulated sensor run: {path}")
    rows = [r for r in report["samples"] if r[0] <= 24]
    if len(rows) < 2 or rows[-1][0] - rows[0][0] < 23 or cores <= 0 or report.get("cores", cores) != cores:
        raise ValueError(f"Missing CPU samples: {path}")
    elapsed = rows[-1][0] - rows[0][0]
    peaks = report["peaks_bytes"]
    return {
        "cpu_pct": 100 * (rows[-1][1] - rows[0][1]) / elapsed / cores,
        **{field: max(peaks[phase][field] for phase in ("window", "tray")) / 1048576
           for field in ("working_set", "private_working_set", "private_commit")},
    }


def compare(root, name, cores, runs):
    rows = [measure(root / f"{name}-{i}" / "metrics.json", cores) for i in range(1, runs + 1)]
    return {field: median(row[field] for row in rows) for field in rows[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("candidate")
    parser.add_argument("baselines", nargs="+")
    parser.add_argument("--cores", type=int, default=os.cpu_count())
    parser.add_argument("--collect", action="store_true", help="Run simulated builds in dist/v<version> (needs psutil)")
    parser.add_argument("--runs", type=int, default=3)
    options = parser.parse_args()
    if options.runs < 1:
        parser.error("runs must be positive")
    if options.collect:
        for trial in range(1, options.runs + 1):
            for name in [*options.baselines, options.candidate]:
                collect(options.directory.resolve(), name, trial)
    def read(name):
        return compare(options.directory, name, options.cores, options.runs)
    candidate = read(options.candidate)
    results = {}
    passed = True
    for version in options.baselines:
        base = read(version)
        metrics = {}
        for key, value in base.items():
            ok = value > 0 and candidate[key] <= value * .75
            passed &= ok
            metrics[key] = dict(baseline=value, candidate=candidate[key], passed=ok,
                                reduction_pct=(1 - candidate[key] / value) * 100 if value else None)
        results[version] = metrics
    print(json.dumps(dict(passed=passed, comparisons=results), indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
