"""Compare isolated simulated overviews, including startup, for 24 seconds on Windows."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import time

import psutil


ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024


def overview(label, work, steady=False):
    native = label == "5.36-native"
    program = ROOT / "dist" / ("v" + label) / "QDeck" / ("QDeck.Monitor.exe" if native else "QDeck.exe")
    args = [program, "--sim"]
    if not native:
        args.extend(["--benchmark", "--config", work / "config.json"])
    work.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, LOCALAPPDATA=str(work), APPDATA=str(work), QT_QPA_PLATFORM="windows")
    env.pop("PYTHONPATH", None)
    start = time.monotonic()
    with subprocess.Popen(args, env=env, cwd=work) as child:
        try:
            root = psutil.Process(child.pid)
            rows, ticks = [], {}
            count, delay, warmup = (61, 1, 10) if steady else (97, .25, 0)
            for i in range(count):
                time.sleep(max(0, start + warmup + i * delay - time.monotonic()))
                if child.poll() is not None:
                    raise RuntimeError(f"{label} exited before the test ended")
                group = [root, *root.children(recursive=True)]
                rss = private = 0
                for p in group:
                    if p != root and (p.name().lower() != "qdeck.sampling.exe" or "--sim" not in p.cmdline()):
                        raise RuntimeError("Unexpected child in simulation")
                    usage, cpu = p.memory_info(), p.cpu_times()
                    ticks[p.pid] = cpu.user + cpu.system
                    rss += usage.rss
                    private += usage.private
                rows.append([time.monotonic()-start, sum(ticks.values()), rss/MIB, private/MIB])
            if native and len(ticks) != 1:
                raise RuntimeError("Native preview launched another process")
            if label == "5.36-monitor" and len(ticks) != 2:
                raise RuntimeError("Missing sampling process")
        finally:
            if child.poll() is None:
                child.terminate()
    t0, cpu0 = rows[0][:2] if steady else (0, 0)
    summary = statistics.median if steady else max
    stats = dict(cpu_pct=100*(rows[-1][1]-cpu0)/(rows[-1][0]-t0)/os.cpu_count(),
                 working_set=summary(r[2] for r in rows), private_commit=summary(r[3] for r in rows))
    (work / "overview.json").write_text(json.dumps(dict(samples=rows, processes=len(ticks),
                                                        stats=stats, steady=steady)))
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("versions", nargs="+", choices=["5.35", "5.35.7", "5.35.9", "5.36-monitor", "5.36-native"])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--steady", action="store_true", help="Warm up 10 s, then measure 60 s of idle overview")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("runs must be positive")
    results = {name: [] for name in args.versions}
    for i in range(args.runs):
        for name, rows in results.items():
            folder = args.folder.resolve() / f"{name}-{i+1}"
            rows.append(overview(name, folder, args.steady))
            print(name, i+1, rows[-1], flush=True)
    medians = {name: {k:statistics.median(row[k] for row in rows) for k in rows[0]}
               for name, rows in results.items()}
    print(medians)
    (args.folder / "median.json").write_text(json.dumps(medians, indent=2))


if __name__ == "__main__":
    main()
