import ctypes
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import qdeck_windows as win
from native.build import _compile, keyboard_session_sources


class KeyboardTests(unittest.TestCase):
    def test_diagnostic_codes_and_rotation_without_devices(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            program = _compile(Path(tmp) / "Diagnostics.exe", [
                root / "native/KeyboardPolicy.cs", root / "native/KeyboardDiagnostics.cs",
                root / "tests/KeyboardDiagnosticsSmoke.cs"], [], True)
            subprocess.run([program], cwd=tmp, check=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_stop_cause_crosses_pipe_once_and_cannot_renew_lease(self):
        from queue import Queue
        from qdeck_keyboard import _GuardCancel, _send_pulses
        for cause in ("button", "shortcut", "auto_off", "ack_timeout", "queue_full", "shutdown"):
            cancel = _GuardCancel()
            cancel.note(cause)
            cancel.note("auto_off")
            cancel.set()
            read, write = os.pipe()
            with os.fdopen(read, "rb") as stream:
                _send_pulses(os.fdopen(write, "wb"), Queue(), cancel, Mock())
                self.assertEqual(stream.read(), f"stop:{cause}\n".encode("ascii"))

    def test_device_grouping_and_lease_recovery(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            # Compile the lease into a test harness without the live device operations.
            program = _compile(Path(tmp) / "Smoke.exe", [root / "native/Keyboards.cs",
                               root / "native/KeyboardLease.cs", root / "native/KeyboardFilter.cs",
                               root / "native/F8Probe.cs", root / "native/F8Confirmation.cs",
                               root / "native/PeripheralShortcuts.cs",
                               *keyboard_session_sources(), root / "tests/KeyboardSmoke.cs"], ["System.Windows.Forms.dll"], True)
            subprocess.run([program], check=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_killed_supervisor_closes_worker_pulse_pipe(self):
        import time
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            fixture = _compile(Path(tmp) / "Relay.exe", [root / "native/GuardSupervisor.cs",
                               root / "tests/GuardRelaySmoke.cs"], [], True)
            released = Path(tmp) / "released"
            with subprocess.Popen([fixture, "--auto", str(os.getpid()), "A"*64], cwd=tmp,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  creationflags=subprocess.CREATE_NO_WINDOW) as guard:
                guard.stdin.write(b"123\n")
                guard.stdin.flush()
                for _ in range(100):
                    if (Path(tmp) / "ready").exists():
                        break
                    time.sleep(.035)
                guard.kill()
                guard.wait(timeout=3)
                self.assertTrue((Path(tmp) / "ready").exists())
                for _ in range(100):
                    if released.exists():
                        break
                    time.sleep(.025)
                self.assertTrue(released.exists())
                for _ in range(80):
                    try:
                        fixture.unlink()
                        break
                    except PermissionError:
                        time.sleep(.025)

    def test_auto_only_for_saved_link_and_no_repeat_verification(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        owner.cfg = Mock()
        owner.cfg.get.return_value = {}
        owner.show_toast = owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        token = "B"*64
        panel.update_devices((1, 1, "filter", {token: "USB"}))
        panel.target.setCurrentIndex(1)
        self.assertFalse(panel.auto.isEnabled())
        panel.confirm_keyboard(token)
        self.assertTrue(panel.auto.isEnabled())
        with patch("qdeck_keyboard.threading.Thread") as worker:
            panel.auto.click()
            self.assertEqual((panel.guard_mode, panel.guard_target), ("auto", token))
            owner.cfg.set.assert_called_with(token, "keyboard_auto")
            panel.on_progress("standby")
            self.assertTrue(panel.heartbeat.isActive())
            for _ in range(2):
                panel.on_progress("pending")
                self.assertEqual(panel.phase, "pending")
                panel.on_progress("locked")
                self.assertTrue(panel.lock.isEnabled())
                panel.on_progress("standby")
                self.assertTrue(panel.auto.isChecked())
            worker.assert_called_once()
            panel.lock.click()
            self.assertFalse(panel.auto.isChecked())
            self.assertTrue(panel.cancel.is_set())
            owner.cfg.set.assert_called_with("", "keyboard_auto")
            panel.on_progress("unconfirmed")
            self.assertEqual(panel.phase, "")
        owner.close()

    def test_space_cannot_toggle_focused_keyboard_controls(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLineEdit
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        for automatic in (True, False):
            with self.subTest(automatic=automatic), patch("qdeck_keyboard.threading.Thread"):
                owner = QWidget()
                self.addCleanup(owner.close)
                owner.options = Mock(sim=False, benchmark=False, dry_run=False)
                owner.quitting = False
                owner.cfg = Mock()
                owner.cfg.get.return_value = {}
                box = QVBoxLayout(owner)
                panel = KeyboardPanel(owner, box)
                text = QLineEdit()
                box.addWidget(text)
                token = "D"*64
                panel.update_devices((1, 1, "oem", {token: "USB"}))
                panel.confirm_keyboard(token)
                owner.show()
                owner.activateWindow()
                app.processEvents()
                control = panel.auto if automatic else panel.lock
                QTest.mouseClick(control, Qt.LeftButton)
                panel.on_progress("standby" if automatic else "waiting")
                self.assertTrue(control.hasFocus())
                for status in (panel.phase, "locked"):
                    if status == "locked":
                        panel.on_progress(status)
                    for _ in range(2):
                        QTest.keyClick(control, Qt.Key_Space)
                    self.assertEqual(panel.phase, status)
                    self.assertEqual(panel.auto.isChecked(), automatic)
                    self.assertFalse(panel.cancel.is_set())
                text.setFocus()
                QTest.keyClick(text, Qt.Key_Space)
                self.assertEqual(text.text(), " ")
                QTest.mouseClick(control, Qt.LeftButton)
                self.assertTrue(panel.cancel.is_set())
                owner.close()

    def test_oem_link_manual_and_auto(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        from qdeck_sampling import parse_keyboards
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        owner.show_toast = owner.refresh_peripherals = Mock()
        owner.cfg = Mock()
        owner.cfg.get.return_value = {}
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        token = "E"*64
        panel.update_devices(parse_keyboards(f"1 1 oem {token}:mixed:VVNC"))
        self.assertEqual(panel.selected_mode(), "oem")
        self.assertFalse(panel.auto.isEnabled())
        panel.confirm_keyboard(token)
        with patch("qdeck_keyboard.threading.Thread"):
            panel.auto.click()
            self.assertTrue(panel.oem_session)
            owner.cfg.set.assert_called_with("oem:"+token, "keyboard_auto")
            for state in ("standby", "locked", "standby", "locked"):
                panel.on_progress(state)
                self.assertEqual(panel.phase, state)
            panel.stop_guard()
            self.assertTrue(panel.cancel.is_set())
            panel.on_progress("restored")
            panel.update_devices((1, 1, "oem", {token: "USB"}))
            panel.toggle_lock()
            self.assertEqual(panel.guard_mode, "oem")
            panel.on_progress("waiting")
            self.assertTrue(panel.heartbeat.isActive())
            panel.stop_guard()
        owner.close()

    def test_saved_auto_preserves_backend_on_startup_race(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        token = "C"*64
        for prefix in ("", "oem:"):
            owner = QWidget()
            owner.options = Mock(sim=False, benchmark=False, dry_run=False)
            owner.quitting = False
            owner.cfg = Mock()
            profile = {"keyboard_link": {"token": token}, "keyboard_auto": prefix + token}
            owner.cfg.get.side_effect = lambda key, default=None: profile.get(key, default)
            with patch("qdeck_keyboard.threading.Thread"):
                panel = KeyboardPanel(owner, QVBoxLayout(owner))
                panel.update_devices((1, 1, "oem", {token: "USB"}))
                app.processEvents()
                self.assertTrue(panel.auto.isChecked())
                self.assertEqual(panel.oem_session, bool(prefix))
                panel.shutdown()
                owner.cfg.set.assert_not_called()
            owner.close()

    def test_saved_auto_waits_in_tray_and_shutdown_preserves_opt_in(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        token = "C"*64
        for dry, saved in [(False, token), (True, token), (False, "D"*64)]:
            owner = QWidget()
            owner.options = Mock(sim=False, benchmark=False, dry_run=dry)
            owner.quitting = False
            owner.cfg = Mock()
            profile = {"keyboard_link": {"token": token}, "keyboard_auto": saved}
            owner.cfg.get.side_effect = lambda key, default=None: profile.get(key, default)
            with patch("qdeck_keyboard.threading.Thread") as start:
                panel = KeyboardPanel(owner, QVBoxLayout(owner))
                app.processEvents()
                expected = not dry and saved == token
                self.assertEqual(panel.auto.isChecked(), expected)
                self.assertEqual(start.call_count, int(expected))
                panel.shutdown()
                owner.cfg.set.assert_not_called()
            owner.close()

    def test_cleaning_deadline_is_independent_of_ui(self):
        keys = win.KeyBlocker()
        event = win._KBDLLHOOKSTRUCT()
        event.vkCode = 65
        with (patch.object(keys, "_ensure_running", return_value=True),
              patch.object(win.time, "monotonic", side_effect=[10, 70]),
              patch.object(ctypes.windll.user32, "CallNextHookEx", return_value=77)):
            self.assertTrue(keys.start_cleaning(70))
            self.assertEqual(keys._hook_cb(0, win.WM_KEYDOWN, ctypes.addressof(event)), 1)
            self.assertEqual(keys._hook_cb(0, win.WM_KEYDOWN, ctypes.addressof(event)), 77)

    def test_cleaning_releases_preheld_modifiers_even_with_win_blocked(self):
        keys = win.KeyBlocker()
        keys.clean_until = 100
        keys._opts = {"win": True, "alt_tab": True}
        event = win._KBDLLHOOKSTRUCT()
        with (patch.object(win.time, "monotonic", return_value=10),
              patch.object(ctypes.windll.user32, "CallNextHookEx", return_value=77) as forward):
            for vk in (win.VK_LCONTROL, win.VK_LMENU, win.VK_LWIN, win.VK_TAB, 65):
                event.vkCode = vk
                for down, up in ((win.WM_KEYDOWN, win.WM_KEYUP), (win.WM_SYSKEYDOWN, win.WM_SYSKEYUP)):
                    self.assertEqual(keys._hook_cb(0, down, ctypes.addressof(event)), 1)
                    self.assertEqual(keys._hook_cb(0, up, ctypes.addressof(event)), 77)
            self.assertEqual(forward.call_count, 10)

    def test_cleaning_preserves_shortcut_options(self):
        keys = win.KeyBlocker()
        with (patch.object(keys, "_ensure_running", return_value=True),
              patch.object(keys, "active", return_value=True), patch.object(keys, "stop") as stop):
            keys.set_options({"win": True})
            keys.start_cleaning(100)
            keys.end_cleaning()
            self.assertTrue(keys._opts["win"])
            stop.assert_not_called()

    def test_setup_only_starts_read_only_verification(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        import qdeck_sampling
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        with patch.object(qdeck_sampling, "_host") as host:
            host.process.poll.return_value = None
            host.request.return_value = "1 1 setup " + "A" * 64 + ":hid:SElE"
            panel.update_devices(qdeck_sampling.keyboard_groups())
        self.assertIn("过滤驱动", panel.hint.text())
        self.assertFalse(panel.lock.isHidden())
        self.assertFalse(panel.lock.isEnabled())
        with patch("qdeck_keyboard.threading.Thread") as worker:
            panel.toggle_lock()
            worker.assert_not_called()
            panel.identify.click()
            worker.return_value.start.assert_called_once()
            self.assertEqual(panel.guard_mode, "verify")
            panel.stop_guard()
            self.assertTrue(panel.cancel.is_set())
        owner.close()

    def test_read_only_countdown_and_failure_feedback(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=True)
        owner.quitting = False
        owner.show_toast = Mock()
        owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        panel.update_devices((1, 0, "qdeck"))
        self.assertFalse(panel.lock.isEnabled())
        for ready in (True, "filter", "qdeck", "setup", "oem", None):
            panel.update_devices((1, 1, ready, {"A"*64: "External"}))
            self.assertEqual(panel.selected_mode(), "verify")
        with patch("qdeck_keyboard.threading.Thread"), patch("qdeck_keyboard.time.monotonic", return_value=100) as now:
            panel.identify.click()
            self.assertEqual(panel.guard_mode, "verify")
            panel.on_progress("waiting")
            self.assertEqual(panel.countdown.text(), "20 s")
            self.assertFalse(panel.heartbeat.isActive())
            now.return_value = 119.9
            panel.render()
            self.assertEqual(panel.countdown.text(), "1 s")
            panel.stop_guard()
            self.assertTrue(panel.countdown.isHidden())
            self.assertFalse(panel.timer.isActive())
            panel.on_progress("unconfirmed")
            panel.update_devices((1, 1, True))
            self.assertIn("未能确认恢复", panel.hint.text())
        owner.close()

    def test_oem_locked_single_busy_tick_preserves_original_timestamp(self):
        from queue import Queue
        from qdeck_keyboard import KeyboardPanel, _GuardCancel
        panel = Mock(guard_mode="oem", phase="locked", cancel=_GuardCancel(),
                     pulses=Queue(maxsize=1), last_ack=1000, oem_session=True,
                     HEARTBEAT_MODES=KeyboardPanel.HEARTBEAT_MODES,
                     ACK_TIMEOUT_MS=KeyboardPanel.ACK_TIMEOUT_MS)
        with patch("qdeck_keyboard._ticks", side_effect=[1000, 1250, 1500, 1750, 2000]):
            KeyboardPanel.pulse(panel)
            KeyboardPanel.pulse(panel)
            panel.stop_guard.assert_not_called()
            self.assertEqual(panel.pulses.get_nowait(), 1000)
            KeyboardPanel.pulse(panel)
            KeyboardPanel.pulse(panel)
            panel.stop_guard.assert_not_called()
            KeyboardPanel.pulse(panel)
            panel.stop_guard.assert_called_once_with("queue_full")

    def test_oem_backpressure_does_not_hide_lost_ack_or_delay_arming_failure(self):
        from queue import Queue
        from qdeck_keyboard import KeyboardPanel, _GuardCancel
        for phase, now, reason in (("locked", 2500, "ack_timeout"), ("waiting", 1250, "queue_full")):
            panel = Mock(guard_mode="oem", phase=phase, cancel=_GuardCancel(),
                         pulses=Queue(maxsize=1), last_ack=1000, oem_session=True,
                         HEARTBEAT_MODES=KeyboardPanel.HEARTBEAT_MODES,
                         ACK_TIMEOUT_MS=KeyboardPanel.ACK_TIMEOUT_MS)
            panel.pulses.put_nowait(1000)
            with patch("qdeck_keyboard._ticks", return_value=now):
                KeyboardPanel.pulse(panel)
            panel.stop_guard.assert_called_once_with(reason)

    def test_filter_heartbeat_fails_closed_on_backpressure(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        panel.update_devices((1, 1, True))
        self.assertFalse(panel.lock.isEnabled())
        panel.update_devices((1, 1, "filter"))
        self.assertTrue(panel.lock.isEnabled())
        with patch("qdeck_keyboard.threading.Thread"):
            panel.lock.click()
            self.assertEqual(panel.guard_mode, "filter")
            panel.on_progress("waiting")
            self.assertTrue(panel.heartbeat.isActive())
            self.assertGreater(panel.pulses.get_nowait(), 0)
            panel.on_progress("trial")
            self.assertEqual(panel.phase, "waiting")
            self.assertTrue(panel.trial)
            self.assertIn("内置键盘", panel.hint.text())
            panel.on_progress("locked")
            panel.pulse()
            panel.pulse()
            self.assertTrue(panel.cancel.is_set())
            self.assertEqual(panel.cancel.reason, "queue_full")
            self.assertFalse(panel.heartbeat.isActive())
            self.assertEqual(panel.phase, "stopping")
        owner.close()

    def test_filter_shutdown_allows_orderly_cleanup_before_termination(self):
        from qdeck_keyboard import _finish_filter
        child = Mock()
        _finish_filter(child)
        child.terminate.assert_not_called()
        child.wait.side_effect = subprocess.TimeoutExpired("guard", 2)
        _finish_filter(child)
        child.terminate.assert_called_once_with()

    def test_abrupt_guard_exit_does_not_report_recovery(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        owner.show_toast = Mock()
        owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        for backend in ("qdeck", "filter"):
            with self.subTest(backend=backend):
                panel.update_devices((1, 1, backend))
                with patch("qdeck_keyboard.threading.Thread"), patch("qdeck_keyboard.guard_path", return_value="fixture"), \
                        patch("qdeck_keyboard.subprocess.Popen") as process:
                    child = process.return_value
                    reader, writer = os.pipe()
                    child.stdout = os.fdopen(reader, "rb")
                    with os.fdopen(writer, "wb") as stream:
                        stream.write(b"waiting\narming\nlocked\nrenewed\n")
                    child.wait.return_value = -1
                    panel.lock.click()
                    panel.guard()
                    self.assertEqual(process.call_args.args[0][1], "--" + backend)
                    self.assertEqual(panel.phase, "")
                    self.assertFalse(panel.heartbeat.isActive())
                    self.assertTrue(panel.cancel.is_set())
                    self.assertIn("未能确认恢复", panel.hint.text())
                    owner.show_toast.assert_called_once_with(panel.RESULTS["unconfirmed"], duration=6000)
                    owner.show_toast.reset_mock()
        owner.close()

    def test_filter_reports_result_without_eof_or_process_exit(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        owner.show_toast = Mock()
        owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        for result in ("filter_stopped", "filter_open", "filter_busy", "filter_map", "filter_verify"):
            panel.update_devices((1, 1, "filter"))
            reader, writer = os.pipe()
            with os.fdopen(writer, "wb", buffering=0) as stream, patch("qdeck_keyboard.threading.Thread"), \
                    patch("qdeck_keyboard.guard_path", return_value="fixture"), \
                    patch("qdeck_keyboard.subprocess.Popen") as process:
                child = process.return_value
                child.stdout = os.fdopen(reader, "rb")
                child.poll.return_value = None
                stream.write(b"waiting\r\narming\r\n" + result.encode() + b"\r\n")
                panel.lock.click()
                panel.guard()
                self.assertEqual(panel.phase, "")
                self.assertEqual(panel.notice, panel.RESULTS[result])
                self.assertTrue(panel.cancel.is_set())
                child.wait.assert_not_called()
        owner.close()

    def test_stalled_guard_cannot_keep_receiving_pulses(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        owner.show_toast = Mock()
        owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        for backend in ("qdeck", "filter"):
            with self.subTest(backend=backend):
                panel.update_devices((1, 1, backend))
                with patch("qdeck_keyboard.threading.Thread"), patch("qdeck_keyboard._ticks") as ticks:
                    panel.lock.click()
                    panel.on_progress("locked")
                    panel.last_ack = 100
                    ticks.return_value = 1599
                    panel.pulse()
                    self.assertEqual(panel.pulses.get_nowait(), 1599)
                    ticks.return_value = 1600
                    panel.pulse()
                    self.assertTrue(panel.guard_stalled)
                    self.assertEqual(panel.cancel.reason, "ack_timeout")
                    self.assertTrue(panel.cancel.is_set())
                    self.assertTrue(panel.pulses.empty())
                    self.assertEqual(panel.phase, "stopping")
                    self.assertIn("未能确认恢复", panel.hint.text())
                    panel.on_progress("locked")
                    self.assertEqual(panel.phase, "stopping")
                    panel.on_progress("unconfirmed")
                    self.assertEqual(panel.phase, "")
                    self.assertIsNone(panel.last_ack)
        owner.close()

    def test_qdeck_panel_heartbeat_and_restore(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        import qdeck_sampling
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=False)
        owner.quitting = False
        owner.show_toast = Mock()
        owner.refresh_peripherals = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        with patch.object(qdeck_sampling, "_host") as host:
            host.process.poll.return_value = None
            host.request.return_value = "1 2 qdeck"
            panel.update_devices(qdeck_sampling.keyboard_groups())
        self.assertIn("QDeck", panel.hint.text())
        with patch("qdeck_keyboard.threading.Thread"):
            panel.lock.click()
            self.assertEqual(panel.guard_mode, "qdeck")
            panel.on_progress("waiting")
            self.assertTrue(panel.heartbeat.isActive())
            self.assertGreater(panel.pulses.get_nowait(), 0)
            panel.on_progress("locked")
            panel.update_devices(None)
            self.assertTrue(panel.lock.isEnabled())
            panel.lock.click()
            self.assertFalse(panel.heartbeat.isActive())
            self.assertTrue(panel.cancel.is_set())
            panel.on_progress("device_changed")
            self.assertEqual(panel.phase, "")
            owner.refresh_peripherals.assert_called_once_with(force=True)
            panel.update_devices((1, 1, "qdeck"))
            panel.lock.click()
            panel.on_progress("waiting")
            panel.pulse()
            self.assertTrue(panel.cancel.is_set())
            self.assertFalse(panel.heartbeat.isActive())
        owner.close()

    def wireless_panel(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        self.app = QApplication.instance() or QApplication([])
        self.owner = QWidget()
        self.owner.options = Mock(sim=True, benchmark=False, dry_run=True, keyboard_demo=True)
        panel = KeyboardPanel(self.owner, QVBoxLayout(self.owner))
        self.addCleanup(self.owner.close)
        self.addCleanup(panel.shutdown)
        self.assertEqual(panel.selected, panel.RECEIVER)
        return panel

    @patch("qdeck_keyboard._ticks", return_value=1000)
    def test_wireless_silent_loss_and_idle(self, clock):
        panel = self.wireless_panel()
        with patch("qdeck_keyboard.subprocess.Popen") as spawn:
            panel.auto.click()
            for t in range(1500, 12001, 500):
                clock.return_value = t
                panel.radio_tick()
                self.assertTrue(panel.auto_locked)
            panel.battery.click()
            self.assertIn(panel.RECEIVER, panel.connected)
            clock.return_value = 16999
            panel.update_devices((1, 1, True, {panel.RECEIVER: "Studio"}))
            panel.radio_tick()
            self.assertTrue(panel.auto_locked)
            self.assertEqual(panel.countdown.text(), "1 s")
            clock.return_value = 17000
            panel.radio_tick()
            self.assertFalse(panel.auto_locked)
            self.assertEqual(panel.phase, "")
            self.assertFalse(panel.lock.isEnabled())
            self.assertTrue(panel.has_receiver())
            panel.plug.click()
            panel.plug.click()
            self.assertFalse(panel.auto_locked)
            panel.power.click()
            self.assertTrue(panel.auto_locked)
            panel.power.click()
            self.assertFalse(panel.auto_locked)
            self.assertTrue(panel.has_receiver())
            spawn.assert_not_called()

    @patch("qdeck_keyboard._ticks", return_value=1000)
    def test_wireless_manual_release_and_late_timer(self, clock):
        panel = self.wireless_panel()
        panel.auto.click()
        panel.battery.click()
        panel.lock.click()
        panel.auto.click()
        self.assertEqual(panel.phase, "")
        panel.power.click()
        self.assertTrue(panel.auto_locked)
        clock.return_value = 30000
        panel.radio_tick()
        self.assertFalse(panel.auto_locked)
        panel.auto.click()
        panel.power.click()
        panel.lock.click()
        self.assertEqual(panel.phase, "locked")
        panel.battery.click()
        clock.return_value += 5000
        panel.radio_tick()
        self.assertEqual(panel.phase, "")
        panel.power.click()
        panel.auto.click()
        panel.battery.click()
        panel.target.setCurrentIndex(1)
        self.assertFalse(panel.radio_timer.isActive())
        self.assertFalse(panel.auto.isChecked())
        self.assertEqual(panel.phase, "")

    def test_offline_pairing_reconnect_and_override(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=True, benchmark=False, dry_run=True)
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        self.assertFalse(panel.auto.isEnabled())
        with patch("qdeck_keyboard.subprocess.Popen") as spawn:
            panel.target.setCurrentIndex(1)
            selected = panel.selected
            panel.plug.click()
            panel.auto.click()
            self.assertEqual(panel.phase, "")
            panel.plug.click()
            self.assertTrue(panel.auto_locked)
            panel.update_devices((1, 1, True, {selected: "Studio 87"}))
            self.assertTrue(panel.auto_locked)
            panel.update_devices((1, 1, True, {"OTHER": "Studio 87"}))
            self.assertEqual(panel.phase, "")
            panel.update_devices((1, 1, True, {selected: "Studio 87"}))
            self.assertTrue(panel.auto_locked)
            panel.update_devices(None)
            self.assertFalse(panel.auto_locked)
            panel.update_devices((1, 1, True, {selected: "Studio 87"}))
            panel.lock.click()
            self.assertFalse(panel.auto.isChecked())
            panel.plug.click()
            panel.plug.click()
            self.assertEqual(panel.phase, "")
            panel.auto.click()
            panel.target.setCurrentIndex(2)
            self.assertFalse(panel.auto.isChecked())
            self.assertFalse(panel.auto_locked)
            panel.shutdown()
            spawn.assert_not_called()
        owner.close()

    def test_collection_summary_uses_capability_not_number(self):
        from qdeck_keyboard import KeyboardPanel
        describe = KeyboardPanel.collection_summary
        self.assertIn("常规输入 COL02", describe("roles special:COL01 typing:COL02"))
        self.assertIn("保留专用键 COL02", describe("roles special:COL02 typing:COL01"))
        self.assertEqual(describe("roles unknown:INVALID"), "")
        self.assertEqual(describe("roles"), "")

    def test_read_only_pairing_survives_restart_without_authorization(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_config import ConfigStore
        from qdeck_keyboard import KeyboardPanel
        from qdeck_sampling import parse_keyboards
        import tempfile
        self.app = QApplication.instance() or QApplication([])
        token, other = "B"*64, "C"*64
        devices = parse_keyboards(f"1 2 setup {token}:mixed:SElE {other}:hid:SElE")
        self.assertEqual(devices[3].kinds[token], "mixed")
        self.assertIsNone(parse_keyboards(f"1 1 setup {token}:bad:SElE"))
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "profile.json")
            def create():
                owner = QWidget()
                owner.options = Mock(sim=True, keyboard_check=True, benchmark=False, dry_run=True)
                owner.cfg = ConfigStore(path)
                owner.quitting = False
                panel = KeyboardPanel(owner, QVBoxLayout(owner))
                self.addCleanup(owner.close)
                panel.update_devices(devices)
                return panel
            panel = create()
            self.assertTrue(panel.lock.isHidden())
            self.assertTrue(panel.auto.isHidden())
            with patch.object(panel, "start_guard") as launch:
                panel.identify.click()
                launch.assert_called_once_with("verify")
            panel.guard_mode = "verify"
            panel.cancel.set()
            panel.on_progress("keyboard:" + token)
            self.assertIsNone(panel.saved)
            panel.cancel.clear()
            panel.on_progress("keyboard:" + token)
            with patch("qdeck_keyboard.QInputDialog.getText", return_value=("  My   Keyboard ", True)):
                panel.rename.click()
            panel.owner.cfg.flush()
            panel.shutdown()
            panel = create()
            self.assertEqual(panel.selected, token)
            with patch.object(panel, "start_guard") as launch:
                panel.compare.click()
                launch.assert_called_once_with("compare")
            panel.guard_mode = "compare"
            panel.on_progress("stats:2:2:1:1:2")
            self.assertIn("猜错 1", panel.compare_result.text())
            panel.on_progress("keyboard:" + other)
            self.assertEqual(panel.saved, token)
            self.assertIsNone(panel.verified)
            self.assertIn("My Keyboard", panel.target.currentText())
            self.assertEqual(panel.phase, "")
            self.assertEqual(panel.selected_mode(), "verify")
            panel.update_devices((1, 1, "qdeck", {other:"HID"}))
            self.assertIsNone(panel.selected_mode())
            self.assertFalse(panel.identify.isEnabled())
            panel.target.setCurrentIndex(0)
            panel.owner.cfg.flush()
            self.assertFalse(panel.owner.cfg.get("keyboard_link"))
            panel.shutdown()

    def test_named_targets_never_fall_back_to_another_keyboard(self):
        import base64
        import qdeck_sampling
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=False, benchmark=False, dry_run=True)
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        owner.quitting = False
        token, other = "A"*64, "B"*64
        name = base64.b64encode("机械键盘".encode()).decode()
        with patch.object(qdeck_sampling, "_host") as host:
            host.process.poll.return_value = None
            host.request.return_value = f"1 2 setup {token}:{name} {other}:{name}"
            panel.update_devices(qdeck_sampling.keyboard_groups())
            panel.guard_mode = "verify"
            panel.on_progress("keyboard:" + token)
            self.assertEqual(panel.selected, token)
            panel.guard_target = token
            panel.on_progress("keyboard:" + other)
            self.assertEqual(panel.selected, token)
            self.assertIn("机械键盘", panel.target.currentText())
            self.assertNotEqual(panel.target.itemText(1), panel.target.itemText(2))
            self.assertFalse(panel.auto.isEnabled())
            host.request.return_value = f"1 1 setup {other}:{name}"
            panel.update_devices(qdeck_sampling.keyboard_groups())
            self.assertEqual(panel.selected, token)
            self.assertFalse(panel.lock.isEnabled())
            host.request.return_value = f"1 2 setup {token}:{name} {token}:{name}"
            self.assertIsNone(qdeck_sampling.keyboard_groups())
        owner.close()

    def test_simulation_never_uses_devices(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from qdeck_keyboard import KeyboardPanel
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.options = Mock(sim=True, benchmark=False, dry_run=True)
        owner.keyboard = Mock()
        panel = KeyboardPanel(owner, QVBoxLayout(owner))
        panel.update_devices((1, 2, None))
        self.assertFalse(panel.lock.isEnabled())
        self.assertFalse(hasattr(panel, "clean"))
        self.assertIn("Windows", panel.hint.text())
        panel.update_devices((1, 2, "filter"))
        self.assertIn("Interception", panel.hint.text())
        panel.update_devices((1, 1, True))
        panel.toggle_lock()
        self.assertEqual(panel.phase, "locked")
        panel.toggle_lock()
        self.assertEqual(panel.phase, "")
        owner.keyboard.start_cleaning.assert_not_called()
        self.assertIsNone(panel.process)
        owner.close()
