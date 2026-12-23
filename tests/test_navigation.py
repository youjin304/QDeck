import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qdeck_desktop import DESKTOP, destinations

try:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QIcon, QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget
except ImportError:
    QApplication = None
else:
    from qdeck_navigation import CommandPanel, Dock, Section, ToolbarAction
    from qdeck_widgets import ActionButton, BatteryIcon, CurvePlot, LightingPreview, Navigation, colors
    from qdeck_520 import Window
    import qdeck_hardware


@unittest.skipIf(QApplication is None, "Requires PySide6")
class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(self.app.setProperty, "qdeckMotion", self.app.property("qdeckMotion"))
        self.app.setProperty("qdeckMotion", True)

    def test_memory_tooltips(self):
        from PySide6.QtWidgets import QVBoxLayout
        layout = QVBoxLayout()
        for kind in ("ram", "pagefile", "gpu"):
            group = Window.usage_meter(None, layout, kind, kind)
            Window.update_usage(group, 1 << 30, 4 << 30, 405 if kind == "gpu" else None)
            self.assertEqual(group[0].text(), "25%")
            for part in group:
                self.assertIn("剩余 3.0 GB", part.toolTip())
                self.assertEqual("405 MHz" in part.toolTip(), kind == "gpu")
            Window.update_usage(group, None, 0)
            self.assertNotIn("3.0 GB", group[1].toolTip())
            self.assertEqual("未启用页面文件" in group[1].toolTip(), kind == "pagefile")

    def test_default_palette_contrast(self):
        def luminance(rgb):
            values = [v / 255 for v in bytes.fromhex(rgb[1:])]
            return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055)**2.4)
                       for v, w in zip(values, (.2126, .7152, .0722)))
        for theme in DESKTOP["themes"].values():
            def contrast(a, b):
                lo, hi = sorted((luminance(theme[a]), luminance(theme[b])))
                return (hi + .05) / (lo + .05)
            for ink in ("text", "muted", "accent", "ram", "gpu", "pagefile", "warning"):
                self.assertGreaterEqual(contrast(ink, "card"), 4.5, ink)
            for ink in ("ram", "gpu", "pagefile"):
                self.assertGreaterEqual(contrast(ink, ink + "_track"), 3)
            self.assertGreaterEqual(contrast("accent", "on_accent"), 4.5)

    def test_dock_keeps_click_targets_and_retargets_highlight(self):
        dock = Dock(lambda: colors("light"))
        self.addCleanup(dock.close)
        tiles = [dock.add_tile(entry) for entry in DESKTOP["pages"]]
        dock.show()
        self.app.processEvents()
        before = [t.geometry() for t in tiles]
        dock.track(QPointF(before[2].center()))
        dock.approach.setCurrentTime(dock.approach.duration())
        self.assertAlmostEqual(tiles[2].zoom, 1)
        self.assertLess(tiles[1].shift, 0)
        self.assertGreater(tiles[3].shift, 0)
        self.assertEqual(before, [t.geometry() for t in tiles])
        dock.select(tiles[0])
        dock.select(tiles[4])
        dock.animation.setCurrentTime(50)
        position = dock.indicator.geometry()
        dock.select(tiles[1])
        self.assertEqual(dock.animation.startValue(), position)
        dock.animation.setCurrentTime(dock.animation.duration())
        self.assertEqual(dock.indicator.geometry(), before[1])
        dock.reset_zoom()
        self.assertFalse(any(t.zoom for t in tiles))

    def test_rail_uses_row_distance_and_resets_when_moved(self):
        dock = Dock(lambda: colors("light"), rail=True)
        self.addCleanup(dock.close)
        tiles = [dock.add_tile(entry) for entry in DESKTOP["pages"]]
        dock.resize(152, 262)
        dock.show()
        self.app.processEvents()
        before = [tile.geometry() for tile in tiles]
        for x in (12, 135):
            dock.track(QPointF(x, before[2].center().y()))
            dock.approach.setCurrentTime(dock.approach.duration())
            self.assertEqual(tiles[2].zoom, 1)
            self.assertLess(tiles[1].shift, 0)
            self.assertGreater(tiles[3].shift, 0)
            self.assertEqual(tiles[0].zoom, 0)
        self.assertEqual(before, [tile.geometry() for tile in tiles])
        dock.select(tiles[2])
        dock.set_rail(False)
        dock.adjustSize()
        self.app.processEvents()
        self.assertFalse(any(tile.zoom for tile in tiles))
        self.assertIs(dock.selected, tiles[2])
        self.assertGreater(tiles[1].x(), tiles[0].x())
        dock.set_rail(True)
        dock.adjustSize()
        self.app.processEvents()
        self.assertGreater(tiles[1].y(), tiles[0].y())
        dock.zoom_enabled = False
        dock.track(QPointF(20, 20))
        self.assertIsNone(dock.pointer)

    def test_toolbar_motion_and_opt_out(self):
        for kind, first, second in (("window", "全屏", "小窗"), ("theme", "深色", "浅色")):
            action = ToolbarAction(kind, lambda: None)
            self.addCleanup(action.close)
            action.show()
            self.app.setProperty("qdeckMotion", True)
            action.display(first, QIcon())
            action.display(second, QIcon())
            action.transition.setCurrentTime(80)
            self.assertTrue(0 < action.progress < 1)
            self.app.setProperty("qdeckMotion", False)
            action.display(first, QIcon())
            self.assertEqual(action.progress, 1)

    def test_performance_repeated_readback_and_cancel(self):
        track = Navigation(subtle=True)
        track.set_mode_track()
        self.addCleanup(track.close)
        buttons = {"PowerSaving": ActionButton("办公"), "Game": ActionButton("游戏")}
        for item in buttons.values():
            item.setCheckable(True)
            item.confirmed_only = True
            track.buttons.addWidget(item)
        owner = SimpleNamespace(performance_buttons=buttons, performance_navigation=track,
                                performance_text=QLabel(), options=SimpleNamespace(sim=False, benchmark=False))
        Window.show_performance(owner, "PowerSaving")
        track.show()
        self.app.processEvents()
        buttons["Game"].click()
        self.assertFalse(buttons["Game"].isChecked())
        self.assertIs(track.selected, buttons["PowerSaving"])
        Window.show_performance(owner, "Game")
        track.animation.setCurrentTime(track.animation.duration() // 2)
        mid = track.indicator.x()
        self.assertLess(buttons["PowerSaving"].x(), mid)
        self.assertLess(mid, buttons["Game"].x())
        Window.show_performance(owner, "Game")
        self.assertEqual(track.animation.currentTime(), track.animation.duration() // 2)
        Window.show_performance(owner, "")
        self.assertTrue(track.indicator.isHidden())

    def test_battery_percentage_and_power_flags_are_independent(self):
        icon = BatteryIcon(lambda: colors("light"))
        icon.show()
        self.addCleanup(icon.close)
        text = QLabel()
        owner = SimpleNamespace(battery_icon=icon, device_values={"battery": text})
        Window.update_battery(owner, {"percent": 0, "ac": True})
        self.assertEqual(icon.level, 0)
        self.assertEqual(text.text(), "0% · 已插电")
        self.assertEqual(icon.pulse.state(), icon.pulse.State.Stopped)
        Window.update_battery(owner, dict(percent=99, ac=True, charging=False))
        icon.settle()
        self.assertEqual(text.text(), "99% · 已插电")
        plugged = icon.grab().toImage()
        Window.update_battery(owner, dict(percent=99, ac=False, charging=False))
        self.assertNotEqual(plugged, icon.grab().toImage())
        self.assertEqual(text.text(), "99% · 电池供电")
        Window.update_battery(owner, dict(percent=0, ac=False, charging=False))
        icon.settle()
        data = dict(percent=63, ac=True, charging=True, saver_on=True)
        Window.update_battery(owner, data)
        self.assertEqual(text.text(), "63% · 充电中 · 省电模式")
        icon.fill.setCurrentTime(icon.fill.duration() // 2)
        self.assertAlmostEqual(icon.level, 31.5)
        icon.pulse.setCurrentTime(80)
        Window.update_battery(owner, dict(data, seconds_left=100))
        self.assertEqual(icon.pulse.currentTime(), 80)
        Window.update_battery(owner, dict(data, percent=79))
        self.assertAlmostEqual(icon.fill.startValue(), 31.5)
        icon.hide()
        self.assertEqual(icon.level, 79)
        self.assertEqual(icon.pulse.state(), icon.pulse.State.Stopped)
        icon.show()
        self.app.setProperty("qdeckMotion", False)
        Window.update_battery(owner, {"percent": 100, "charging": False, "ac": True})
        self.assertEqual(icon.level, 100)
        self.assertEqual(text.text(), "100% · 已插电")
        Window.update_battery(owner, {})
        self.assertIsNone(icon.level)
        self.assertEqual(text.text(), "电量未知")
        Window.update_battery(owner, dict(no_battery=True, percent=100))
        self.assertIsNone(icon.level)
        self.assertEqual(text.text(), "无电池")

    def test_curve_motion_keeps_true_values(self):
        plot = CurvePlot(lambda: colors("light"), lambda: "C", "cpu")
        self.addCleanup(plot.close)
        plot.load([[20, 15], [70, 100]], False)
        plot.show()
        points = [[25, 30], [60, 75], [80, 100]]
        plot.load(points, True)
        plot.markers.setCurrentTime(90)
        self.assertEqual(plot.points, points)
        self.assertEqual(plot.markers.state(), plot.markers.State.Running)
        plot.hide()
        self.assertEqual(plot.markers.state(), plot.markers.State.Stopped)

    def test_model_preview_tabs_use_the_same_animation(self):
        owner = SimpleNamespace(palette_colors=lambda: colors("dark"))
        for board, sku, expected in (("NLZD", 0x32, 7), ("NL5", 0x34, 8)):
            profile = qdeck_hardware.firmware_profile(qdeck_hardware.DeviceProfile(board, board),
                                                     sku, 0x0200, "other")
            widget = Window.light_settings(owner, preview_profile=profile)
            self.addCleanup(widget.close)
            widget.show()
            self.app.processEvents()
            nav = widget.findChild(Navigation)
            preview = widget.findChild(LightingPreview)
            preview.zone_clicked.emit(expected)
            self.assertEqual(preview.active_zone, expected)
            self.assertEqual(nav.animation.state(), nav.animation.State.Running)
            nav.animation.setCurrentTime(nav.animation.duration())
            self.assertEqual(nav.indicator.geometry(), nav.selected.geometry())
            self.app.setProperty("qdeckMotion", False)
            nav.buttons.itemAt(0).widget().click()
            self.assertEqual(nav.animation.state(), nav.animation.State.Stopped)
            self.assertEqual(nav.indicator.geometry(), nav.selected.geometry())
            self.app.setProperty("qdeckMotion", True)

    def test_collapsed_section_blocks_keyboard_and_resets_height(self):
        section = Section("系统", lambda: colors("dark"))
        self.addCleanup(section.close)
        section.items.buttons.addWidget(QPushButton("启动"))
        section.show()
        section.expand(True)
        section.slide.setCurrentTime(65)
        section.expand(False)
        section.slide.setCurrentTime(section.slide.duration())
        self.assertEqual(section.clip.height(), 0)
        self.assertFalse(section.items.isEnabled())

    def test_ime_confirmation_is_not_navigation(self):
        self.app.setProperty("qdeckMotion", False)
        owner = QWidget()
        panel = CommandPanel(owner)
        panel.show()
        panel.query.setText("dx")
        self.assertEqual(panel.results.count(), 1)
        panel.query.clear()
        self.app.sendEvent(panel.query, QInputMethodEvent("xian", []))
        QTest.keyClick(panel.query, Qt.Key.Key_Return)
        self.assertIsNone(panel.route)
        commit = QInputMethodEvent()
        commit.setCommitString("显卡")
        self.app.sendEvent(panel.query, commit)
        QTest.keyClick(panel.query, Qt.Key.Key_Return)
        self.assertIsNone(panel.route)
        self.app.processEvents()
        QTest.keyClick(panel.query, Qt.Key.Key_Return)
        self.assertEqual(panel.route, ("dialogs", "graphics"))

    def test_moved_controls_have_search_targets_outside_settings(self):
        for query, key, group in (("只读", "control", "风扇"), ("显卡", "graphics", "概览")):
            section, item = next(destinations(query))
            self.assertEqual((section, item["id"], item["group"]), ("dialogs", key, group))
            self.assertNotIn(key, {entry["id"] for entry in DESKTOP["settings"]})

    def test_fan_hover_tracks_curve_and_drag_without_editing_presets(self):
        plot = CurvePlot(lambda: colors("light"), lambda: "C", "cpu")
        plot.resize(400, 260)
        original = [[40, 20], [80, 90]]
        plot.load(original, False)
        r = plot.bounds()
        plot.hover = plot.point_at(60, 10)
        self.assertEqual(plot.hover_value(r), (60, 55))
        plot.hover = plot.point_at(40, 20)
        self.assertEqual(plot.hover_value(r), [40, 20])
        self.assertEqual(plot.points, original)
        plot.load(original, True)
        plot.drag = 1
        self.assertEqual(plot.hover_value(r), [80, 90])
        plot.deleteLater()

    def test_trend_shows_matching_temperature_and_measured_rpm(self):
        from qdeck_widgets import TemperatureTrend
        from qdeck_ec import History
        history = History()
        for i in range(52):
            history.add(i, i + 1, 25, 30, 2000 + i, 3000 + i)
        recent = history.recent(48)
        self.assertEqual(len(recent), 48)
        for chip, temp, rpm in (("CPU", "4 C", "2,004"), ("GPU", "5 C", "3,004")):
            trend = TemperatureTrend(chip, lambda: colors("dark"), lambda v: f"{v} C")
            trend.set_samples(recent)
            first, second = trend.readout(0)
            self.assertEqual(first, recent[0][0].strftime("%H:%M:%S") + "  " + temp)
            self.assertIn(rpm, second)
            trend.deleteLater()

    def test_shell_icons(self):
        assets = Path(__file__).resolve().parents[1] / "data"
        for name in ("qdeck-shell.ico", "qdeck-classic.ico"):
            icon = QIcon(str(assets / name))
            for size in (16, 20, 24, 32, 48, 256):
                self.assertFalse(icon.pixmap(size, size).isNull())
