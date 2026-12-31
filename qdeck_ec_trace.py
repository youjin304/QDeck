"""Bounded session history of QDeck's own EC operations."""

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from time import monotonic, time


@dataclass
class Operation:
    start: float
    label: str
    result: str = "未结束"
    duration: float | None = None

    def text(self):
        stamp = datetime.fromtimestamp(self.start).isoformat(sep=" ", timespec="milliseconds")
        elapsed = f" · {self.duration * 1000:.0f} ms" if self.duration is not None else ""
        return f"{stamp} · {self.label} · {self.result}{elapsed}"


@dataclass
class FanRequests:
    reads: int = 0
    writes: int = 0
    total: float = 0.0
    longest: float = 0.0

    def record(self, verb, seconds):
        if verb == "read":
            self.reads += 1
        else:
            self.writes += 1
        self.total += seconds
        self.longest = max(self.longest, seconds)

    def summary(self):
        mean = self.total / (self.reads + self.writes)
        return (f"读 {self.reads} 次，写 {self.writes} 次，"
                f"平均 {mean * 1000:.1f} ms，最长 {self.longest * 1000:.1f} ms")


class ECActivity:
    def __init__(self):
        self._operations = deque(maxlen=256)
        self._events = deque(maxlen=32)
        self._lock = Lock()
        self._requests = {"ec-probe": FanRequests(), "PawnIO": FanRequests()}

    @contextmanager
    def track(self, label, *, backend=None, verb=None):
        started = monotonic()
        op = Operation(time(), label)
        with self._lock:
            self._operations.append(op)
        try:
            yield op
        except Exception as error:
            op.result = type(error).__name__
            raise
        finally:
            with self._lock:
                op.duration = monotonic() - started
                if backend in self._requests and verb in ("read", "write"):
                    self._requests[backend].record(verb, op.duration)

    def fan_requests(self):
        """Requests at the tool boundary, including failures. Never poll the EC here."""
        with self._lock:
            return {name: stats.summary() for name, stats in self._requests.items()
                    if stats.reads or stats.writes}

    def tail(self, limit=12):
        with self._lock:
            return [op.text() for op in list(self._operations)[-limit:]]

    def event_context(self, event, *, remember=False):
        # Keep references, not formatted copies. A request may still be in progress.
        stamp, _, _ = event
        with self._lock:
            now = time()
            matches = tuple(op for op in self._operations
                            if op.start <= stamp + 5 and
                            (now if op.duration is None else op.start + op.duration) >= stamp - 5)[-8:]
            saved = next((ops for key, ops in reversed(self._events) if key == event), ())
            if remember and matches and not saved:
                self._events.append((event, matches))
            return [op.text() for op in (matches if len(matches) >= len(saved) else saved)]

    def near(self, timestamp, tolerance=0.5):
        with self._lock:
            now = time()
            return [op.text() for op in self._operations
                    if op.start <= timestamp + tolerance
                    and (now if op.duration is None else op.start + op.duration) >= timestamp - tolerance]


ec_activity = ECActivity()
