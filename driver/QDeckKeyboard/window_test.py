"""No physical keyboard operations. Test queue backpressure and guard cancellation."""
import os
import threading
from queue import Queue
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QEventLoop, QTimer
from lab_window import LabWindow, QApplication

def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QApplication([])
window = LabWindow()
window.cancel = threading.Event()
window.pulses = Queue(maxsize=1)
window.guard = object()
window.beat()
window.beat()
assert window.cancel.is_set() and not window.timer.isActive()
window.reset()

# The offscreen window cannot be the foreground window for physical F8 validation.
for _ in range(3):
    window.action.click()
    wait(1200)
    assert window.guard and window.timer.isActive() and "F8" in window.info.text()
    window.action.click()
    for _ in range(30):
        wait(100)
        if window.guard is None:
            break
    assert not window.guard and not window.timer.isActive() and "cancelled" in window.info.text()
print("PASS: full pulse queue and three cancelled validations")
