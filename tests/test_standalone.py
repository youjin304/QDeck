import ctypes
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

import qdeck_windows as w
from qdeck_520 import Window
from qdeck_oem_profile import installed_brand


class BrandTests(unittest.TestCase):
    def test_no_console_ignores_leftover_flags_and_skips_sync(self):
        registry = MagicMock()
        with patch.dict("sys.modules", winreg=registry), patch.object(w, "find_official_cc_exe", return_value=None):
            for vendor, product, expected in [
                ("THUNDEROBOT", "ZERO", "other"), ("机械师", "", "other"),
                ("Hasee", "QNLXS", "standard"), ("Colorful", "G16 Pro", "standard"),
                ("", "EXCALIBUR G900", "casper"), ("Casper", "", "casper"),
                ("", "TYPE2PROJECTNAME", "standard"),
            ]:
                self.assertEqual(installed_brand(vendor, product), expected)
            self.assertTrue(w.set_control_center_mode(1))
            registry.OpenKey.assert_not_called()
            registry.CreateKey.assert_not_called()
            registry.SetValueEx.assert_not_called()

    def test_installed_flags_take_precedence_unless_missing(self):
        registry = MagicMock()
        with patch.dict("sys.modules", winreg=registry), patch.object(w, "find_official_cc_exe", return_value=r"C:\NL5\ControlCenter.exe"):
            registry.QueryValueEx.side_effect = [(1,), (0,), (1,), OSError(), OSError()]
            self.assertEqual(installed_brand("THUNDEROBOT"), "casper")
            self.assertEqual(installed_brand("THUNDEROBOT"), "standard")
            self.assertEqual(installed_brand("THUNDEROBOT"), "other")


class PowerTests(unittest.TestCase):
    def setUp(self):
        for name, value in [("power_scheme_guids", {w._BALANCED}), ("_powercfg", True),
                            ("set_active_power_scheme", True), ("active_power_scheme", ""),
                            ("on_battery", False)]:
            mock = patch.object(w, name, return_value=value)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)

    def test_create_one_missing_plan_then_reuse(self):
        for key, boost in [("PowerSaving", "3"), ("Game", "1"), ("HighPerformance", "2")]:
            guid = w.QDECK_POWER_GUIDS[key]
            self.active_power_scheme.return_value = "{" + guid.upper() + "}"
            self.assertEqual(w.activate_performance(key), (True, ""))
            self.assertEqual(self._powercfg.call_args_list, [
                call("/duplicatescheme", w._BALANCED, guid),
                call("/setacvalueindex", guid, "SUB_PROCESSOR", "PERFBOOSTMODE", boost),
                call("/setdcvalueindex", guid, "SUB_PROCESSOR", "PERFBOOSTMODE", "3"),
                call("/changename", guid, "QDeck · " + w.PERF_DISPLAY_NAME[key], "QDeck"),
            ])
            self.assertEqual(w.perf_mode_of_scheme(self.active_power_scheme()), key)
            self._powercfg.reset_mock()
            self.power_scheme_guids.return_value.add(guid)
            self.assertTrue(w.activate_performance(key)[0])
            self._powercfg.assert_not_called()

    def test_original_wins(self):
        guid = w.PERF_MODE_INFO["Game"][1]
        self.power_scheme_guids.return_value.update([guid, w.QDECK_POWER_GUIDS["Game"]])
        self.active_power_scheme.return_value = guid
        self.assertTrue(w.activate_performance("Game")[0])
        self.set_active_power_scheme.assert_called_once_with(guid)
        self._powercfg.assert_not_called()

    def test_failed_copy_never_deletes_existing_plan(self):
        self._powercfg.return_value = False
        self.assertFalse(w.activate_performance("Game")[0])
        self.assertEqual(self._powercfg.call_count, 1)
        self.set_active_power_scheme.assert_not_called()

    def test_incomplete_copy_removed(self):
        self._powercfg.side_effect = [True, True, False, True]
        self.assertFalse(w.activate_performance("Game")[0])
        self.assertEqual(self._powercfg.call_args, call("/delete", w.QDECK_POWER_GUIDS["Game"]))
        self.set_active_power_scheme.assert_not_called()

    def test_battery_before_and_during_creation(self):
        self.on_battery.side_effect = [True, False, True]
        self.assertFalse(w.activate_performance("Game")[0])
        self._powercfg.assert_not_called()
        self.assertFalse(w.activate_performance("Game")[0])
        self.set_active_power_scheme.assert_not_called()

    def test_unconfirmed_change_stops_before_firmware(self):
        window = SimpleNamespace(current_performance=Mock(return_value=""))
        source = Mock()
        self.active_power_scheme.return_value = w._BALANCED
        self.assertFalse(Window.switch_performance(window, "Game", source)[0])
        source.set_power_mode.assert_not_called()


class EnumerationTests(unittest.TestCase):
    def test_enumerate_without_registry(self):
        def enumerate_plan(root, scheme, subgroup, kind, index, buffer, size):
            self.assertEqual((root, scheme, subgroup, kind), (None, None, None, 16))
            if index:
                return 259
            ctypes.memmove(buffer, w._guid_str_to_bytes(w._BALANCED), 16)
            return 0

        with patch.object(w, "_powrprof", return_value=(SimpleNamespace(PowerEnumerate=enumerate_plan), None)), \
                patch.object(w, "installed_power_schemes") as fallback:
            self.assertEqual(w.power_scheme_guids(), {w._BALANCED})
            fallback.assert_not_called()
