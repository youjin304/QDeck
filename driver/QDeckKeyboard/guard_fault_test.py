"""Offline only. Terminate only the disposable Python fixture created here."""
import ctypes
import subprocess
import sys
import time

ARM, RENEW, CLEANUP, WATCHDOG, ARMED, PAIR = range(6)
# The fixture has no device access. Stop producing messages but keep all pipes open.
FIXTURE = """
import sys, time
for msg in ("arm", "renew", "stall"):
    print(msg, flush=True)
    time.sleep(0.05)
time.sleep(12)
"""


def run(dll, fixture=None):
    step = dll.Simulate
    step.argtypes = (ctypes.c_uint, ctypes.c_uint, ctypes.c_ulonglong)
    step.restype = ctypes.c_int

    def both(operation, expected, stamp=None):
        if stamp is None:
            stamp = time.monotonic_ns() // 100
        actual = [step(i, operation, stamp) for i in range(2)]
        if actual != [expected, expected]:
            raise AssertionError((operation, expected, actual))
        return stamp

    for scenario in ("stall", "killed", "killed_no_cleanup", "delayed_timer"):
        with subprocess.Popen(fixture or [sys.executable, "-I", "-S", "-c", FIXTURE],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              text=True, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            try:
                for msg, op in (("arm", ARM), ("renew", RENEW), ("stall", ARMED)):
                    if child.stdout.readline().strip() != msg:
                        raise AssertionError("fixture failed")
                    stamp = both(op, 1)
                    if op == RENEW:
                        renewed = stamp
                both(PAIR, 1)  # only the key-up reached the synthetic sink
                if scenario.startswith("killed"):
                    child.kill()
                    child.wait(timeout=3)
                if scenario == "killed":
                    # Model the WDF cleanup event separately from process exit.
                    both(CLEANUP, 1)
                else:
                    # No cleanup signal. Even a silent keyboard must lose authorization.
                    time.sleep(max(0, (renewed + 15_000_000 - time.monotonic_ns() // 100) / 1e7))
                    if scenario != "delayed_timer":
                        both(WATCHDOG, 0)
                        both(ARMED, 0)
                    if not scenario.startswith("killed") and child.poll() is not None:
                        raise AssertionError("fixture exited before expiry")
                both(PAIR, 2)  # first make and release both passed
                both(ARMED, 0)
                both(RENEW, 0)  # a resumed guard cannot reactivate its old session
                both(PAIR, 2)
                print("PASS: two simulated keyboard interfaces,", scenario)
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=3)
