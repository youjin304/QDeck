"""QDeck Windows UI regression. No display changes or EC control. Run from repo root."""
import shutil
import sys
import tempfile
import traceback
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
import qdeck_520 as q


def verify(window, output):
    wait = QTest.qWait

    def capture(name):
        window.grab().scaledToWidth(840, q.Qt.TransformationMode.SmoothTransformation).save(
            str(output / (name + ".png")))

    def run():
        try:
            window.set_appearance("font_scale", 1.10)
            window.goto(q.OVERVIEW)
            for button, attr in [(window.details_button, "device_dialog"),
                                 (window.ec_button, "ec_dialog")]:
                button.click()
                wait(310)
                dialog = getattr(window, attr)
                assert dialog and dialog.isVisible(), attr
                assert dialog.screen().availableGeometry().contains(dialog.frameGeometry())
                dialog.grab().save(str(output / (attr + ".png")))
                dialog.reject()
                wait(200)
            window.goto(q.SETTINGS)
            wait(200)
            for width, height in ((1120, 670), (800, 540), (640, 420)):
                window.setFixedSize(width, height)
                window.select_setting(window.setting_ids["theme"])
                wait(300)
                for i in range(20):
                    left = i % 2 == 0
                    window.nav_position_group.buttons()[0 if left else 1].click()
                    wait(18)
                    dock = window.navigation
                    assert dock.isVisible() and dock.rail == left
                    assert dock.parentWidget() is (window.rail if left else window.bottom_dock)
                    assert window.bottom_dock.isVisible() != left
                wait(350)
                assert dock.indicator.geometry() == dock.selected.geometry()
                capture(f"theme-{width}")
                for i in range(len(window.setting_builders)):
                    window.select_setting(i)
                    wait(245)
                    tab = window.setting_nav.button(i)
                    section = window.sections[q.DESKTOP["settings"][i]["group"]]
                    assert section.items.isEnabled() and section.clip.height() >= section.items.height(), i
                    assert section.items.rect().contains(tab.geometry()), (i, tab.geometry())
                    assert window.setting_panel.isVisible()
                    if i == 0:
                        field = window.setting_panel.findChild(q.QWidget, "displaySize")
                        for _ in range(60):
                            if field.count():
                                break
                            wait(60)
                            time.sleep(.02)
                        assert field.count() > 0, (window.feedback.text(), [(f.done(),cb.__name__) for f,cb,_ in window.jobs])
                        for name in ("applyResolution", "applyRefreshRate"):
                            button = window.setting_panel.findChild(QPushButton, name)
                            assert button and button.isVisible()
                            window.setting_scroll.ensureWidgetVisible(button, 5, 5)
                            wait(30)
                            assert window.setting_scroll.viewport().rect().contains(
                                button.mapTo(window.setting_scroll.viewport(), button.rect().center()))
                        capture(f"display-{width}")
                print(width, height, "OK", flush=True)
        except Exception:
            traceback.print_exc()
            QApplication.exit(1)
        else:
            QApplication.exit(0)

    q.QTimer.singleShot(400, run)


if __name__ == "__main__":
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        config = Path(temp) / "test.json"
        if len(sys.argv) > 2:
            shutil.copyfile(sys.argv[2], config)
        q.benchmark = verify
        q.Window.build_tray = lambda w: None
        def hidden(w):
            w.setAttribute(q.Qt.WidgetAttribute.WA_DontShowOnScreen)
            q.QWidget.show(w)
        q.Window.show = hidden
        sys.exit(q.main(["--benchmark", "--sim", "--config", str(config), "--memory-report", str(output)]))
