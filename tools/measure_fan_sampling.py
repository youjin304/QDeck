"""Compare the two curve paths with a real --sim sampler and synthetic frames."""
import json
import os
from pathlib import Path
from statistics import median
import struct
import subprocess
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]


def measure(native):
    import gc
    from unittest.mock import patch

    sys.path.insert(0, str(ROOT))
    from qdeck_config import ConfigStore, fan_targets
    from qdeck_diagnostics import process_memory_counts
    from qdeck_sampling import close_sampler, sampler

    with patch.object(ConfigStore, "load"):
        cfg = ConfigStore("unused")
    frames = [struct.pack("<8I", 1, i, 123 - i, 2200, 2300, 0, 0, 0) for i in range(30, 90)]
    host = sampler()  # --sim, never gets a hardware profile
    pid = host.process.pid

    def batch():
        total = 0
        for raw in frames:
            if native:
                sample = host.decode(raw, None, cfg.fan_curve_snapshot())
                curves = cfg.fan_curve_snapshot()
                if sample.Computed is None:
                    raise RuntimeError("Missing native result")
            else:
                sample = host.decode(raw, None)
                mode = cfg.get("current_mode")
                curves = cfg.mode_curve(mode, "cpu"), cfg.mode_curve(mode, "gpu")
            cpu, gpu = fan_targets(curves, sample.Cpu, sample.Gpu, sample.Computed)
            total += cpu + gpu
        return total

    try:
        checksum = batch()
        gc.collect()
        commit = [process_memory_counts()["private_commit"]]
        times = []
        for _ in range(20):
            start = perf_counter_ns()
            result = batch()
            times.append((perf_counter_ns() - start) / len(frames) / 1000)
            if result != checksum or host.process.pid != pid:
                raise RuntimeError("Changed results or sampling process")
            commit.append(process_memory_counts()["private_commit"])
        return dict(checksum=checksum, us_per_frame=round(median(times), 2),
                    private_mib=round(median(commit) / 1048576, 3),
                    max_sampled_private_mib=round(max(commit) / 1048576, 3))
    finally:
        close_sampler()


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in ("python", "native"):
        print(json.dumps(measure(sys.argv[1] == "native")))
    else:
        runs = {"python": [], "native": []}
        for i in range(4):
            for key in (runs if i % 2 == 0 else reversed(runs)):
                output = subprocess.check_output(
                    [sys.executable, "-B", str(Path(__file__).resolve()), key], cwd=ROOT,
                    env=dict(os.environ, QDECK_OFFLINE_TESTS="1"), timeout=40)
                runs[key].append(json.loads(output))
        if len({row["checksum"] for group in runs.values() for row in group}) != 1:
            raise RuntimeError("Mismatched results")
        for key, group in runs.items():
            print(key, {field: median(row[field] for row in group) for field in group[0]})
