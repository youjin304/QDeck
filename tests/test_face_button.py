import unittest
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication
from qdeck_widgets import PerformanceButton


class FaceButtonTests(unittest.TestCase):
    def test_pause_and_resume(self):
        app = QApplication.instance() or QApplication([])
        before = getattr(app, "state_icons", {})
        motion = app.property("qdeckMotion")
        app.setProperty("qdeckMotion", True)
        widget = PerformanceButton("Game","Game")
        widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        widget.setCheckable(True)
        try:
            pix = QPixmap(10,10)
            pix.fill(Qt.GlobalColor.red)
            app.state_icons = {"Game":[QIcon(pix)]}
            widget.show()
            widget.setChecked(True)
            self.assertIsNone(widget.face_timer)
            app.state_icons["Game"].append(QIcon(pix))
            widget.refresh_face()
            self.assertTrue(widget.face_timer.isActive())
            widget.hide()
            self.assertFalse(widget.face_timer.isActive())
            widget.show()
            self.assertTrue(widget.face_timer.isActive())
            widget.setChecked(False)
            self.assertFalse(widget.face_timer.isActive())
            self.assertTrue(widget.icon().isNull())
        finally:
            widget.close()
            app.state_icons = before
            app.setProperty("qdeckMotion", motion)
