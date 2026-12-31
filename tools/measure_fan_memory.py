"""Offline development measurements. No window, sampler, config file or EC controller."""
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ROUNDS = 10_000


def measure():
    import gc
    import tracemalloc

    sys.path.insert(0, str(ROOT))
    import qdeck_tray
    from qdeck_config import DEFAULT_CONFIG, MODE_ORDER, fan_targets
    from qdeck_diagnostics import process_memory_counts

    if "PySide6.QtWidgets" in sys.modules:
        raise RuntimeError("Tray already loaded Qt widgets. Cannot isolate deferred imports.")
    preset = DEFAULT_CONFIG["mode_curves"][MODE_ORDER[0]]
    curves = preset["cpu"], preset["gpu"]

    def exercise(count):
        for i in range(count):
            temperature = 30 + i % 65
            if fan_targets(curves, temperature, temperature + 1) is None:
                raise RuntimeError("Missing curve target")

    # Measure imports before enabling tracemalloc to avoid counting its tables.
    process_memory_counts()
    gc.collect()
    tray = process_memory_counts()["private_commit"]
    import qdeck_520
    gc.collect()
    desktop = process_memory_counts()["private_commit"]

    exercise(100)
    tracemalloc.start()
    try:
        gc.collect()
        baseline = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        exercise(ROUNDS)
        peak = tracemalloc.get_traced_memory()[1] - baseline
        gc.collect()
        retained = tracemalloc.get_traced_memory()[0] - baseline
    finally:
        tracemalloc.stop()
    return dict(desktop_import_delta_bytes=desktop - tray,
                fan_python_peak_bytes=peak, fan_python_retained_bytes=retained)


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"]:
        print(json.dumps(measure()))
    else:
        env = dict(os.environ, QDECK_OFFLINE_TESTS="1", QT_QPA_PLATFORM="offscreen")
        runs = [json.loads(subprocess.check_output(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--child"],
            env=env, cwd=ROOT, timeout=30, text=True)) for _ in range(5)]
        print(json.dumps(dict(pairs_per_run=ROUNDS, runs=runs,
                              medians={key: median(row[key] for row in runs) for key in runs[0]}),
                         indent=2))
