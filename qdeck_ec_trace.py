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


class ECActivity:
    def __init__(self):
        self._operations = deque(maxlen=256)
        self._lock = Lock()

    @contextmanager
    def track(self, label):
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

    def tail(self, limit=12):
        with self._lock:
            return [op.text() for op in list(self._operations)[-limit:]]

    def near(self, timestamp, tolerance=0.5):
        with self._lock:
            now = time()
            return [op.text() for op in self._operations
                    if op.start <= timestamp + tolerance
                    and (now if op.duration is None else op.start + op.duration) >= timestamp - tolerance]


ec_activity = ECActivity()
