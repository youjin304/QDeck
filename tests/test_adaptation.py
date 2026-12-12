import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import qdeck_diagnostics
from qdeck_hardware import DeviceProfile, GmWmiSensors, demo_display_flow, match_device_profile


class AdaptationTests(unittest.TestCase):
    def test_chassis_model_aliases_only_identify_the_family(self):
        cases = (
            ("Hasee Computer", "战神 T10 Pro", "TYPE2PROJECTNAME", "广达 NL5（按机型匹配）"),
            ("COLORFUL", "G16 Pro 25", "G16 Pro", "广达 NL5（按机型匹配）"),
            ("HASEE", "T10 Pro", "NLZD", "广达 NLZD"),
            ("HASEE", "T10 Pro", "GM6PQ", ""),
            ("MECHREVO", "G16 Pro", "", ""),
        )
        for vendor, model, board, expected in cases:
            with self.subTest(vendor=vendor, model=model, board=board):
                profile = match_device_profile(vendor, model, board, "V1.01", "2.00")
                family, reason = profile.chassis_match(model, manufacturer=vendor)
                self.assertEqual(family, expected)
                self.assertTrue(reason)
                expected_reads = {GmWmiSensors.CODE_SUPPORT} if expected.startswith("广达 NL5") or board == "NLZD" else set()
                self.assertEqual(profile.firmware_reads, expected_reads)
                self.assertFalse(profile.firmware_writes)
                self.assertFalse(profile.has_fan_control)

    def test_board_family_can_probe_a_new_retail_name(self):
        profile = match_device_profile("Example OEM", "New model", "NL5", "X01", "1.00")
        self.assertTrue(profile.identity_only)
        self.assertEqual(profile.chassis_match("New model")[0], "广达 NL5")
        self.assertFalse(profile.has_fan_control)
        self.assertFalse(profile.firmware_writes)

    def test_identity_only_candidate_never_reads_temperature(self):
        profile = match_device_profile("HASEE", "T10 Pro", "TYPE2PROJECTNAME", "V1", "1.00")
        gm = object.__new__(GmWmiSensors)
        gm.profile, gm.available = profile, True
        frame = bytearray(32)
        frame[:2] = (0x0200).to_bytes(2, "little")
        frame[4] = 0x35
        gm._native_frame, gm.read_all = Mock(return_value=frame), Mock()
        gm.verify_native()
        gm._native_frame.assert_called_once_with(GmWmiSensors.CODE_SUPPORT, 8)
        gm.read_all.assert_not_called()
        self.assertFalse(gm.native_verified)
        self.assertTrue(demo_display_flow(gm))
        self.assertEqual(profile.chassis_match("T10 Pro", gm, manufacturer="HASEE")[0], "广达 NL5")
        gm.native_sku = 0x30
        self.assertFalse(demo_display_flow(gm))
        self.assertEqual(profile.chassis_match("T10 Pro", gm, manufacturer="HASEE")[0], "")

    def test_display_firmware_commands_are_blocked_even_if_listed(self):
        gm = object.__new__(GmWmiSensors)
        gm.available = True
        gm.profile = DeviceProfile("test", "NLXB", firmware_reads=frozenset({0x0202, 0x0203}),
                                   firmware_writes=frozenset({0x0202, 0x0203}))
        with patch("qdeck_hardware.sampler") as reader:
            for code in (0x0202, 0x0203):
                self.assertIsNone(gm._smi(code))
                self.assertIsNone(gm._smi(code, write=True))
            reader.assert_not_called()

    def test_nlx_sku_checks(self):
        s8 = match_device_profile("HASEE", "QNLXS", "TYPE2PROJECTNAME", "SP122", "5.27")
        self.assertIn("等待", s8.chassis_match("QNLXS")[1])
        wrong_reply = SimpleNamespace(native_sku=0x30, native_protocol=0x0200)
        self.assertEqual(s8.chassis_match("QNLXS", wrong_reply)[0], "")
        correct_reply = SimpleNamespace(native_sku=0x30, native_protocol=0x010D)
        self.assertEqual(s8.chassis_match("QNLXS", correct_reply)[0], "广达 NLX")
        thunderobot = match_device_profile("THUNDEROBOT", "911X", "NLXB", "TP122", "5.27")
        self.assertEqual(thunderobot.chassis_match("911X", correct_reply)[0], "广达 NLX")

    def test_adaptation_report_excludes_local_paths_and_logs(self):
        identity = ("HASEE", "QNLXS", "TYPE2PROJECTNAME")
        firmware = {"version": "SP122", "ec": "5.27"}
        profile = match_device_profile(*identity, firmware["version"], firmware["ec"])
        native = SimpleNamespace(native_sku=0x30, native_protocol=0x0200, native_verified=True)
        ec = SimpleNamespace(native=native, simulated=False, probe_ok=False, can_control=False,
                             last_error="PRIVATE_ERROR", exe="PRIVATE_PATH")
        app = SimpleNamespace(device_profile=profile, ec=ec, worker=SimpleNamespace(status="固件通道"))
        with (patch.object(qdeck_diagnostics, "system_identity", return_value=identity),
              patch.object(qdeck_diagnostics, "smbios_bios_ec", return_value=firmware),
              patch.object(qdeck_diagnostics, "diagnostic_hardware", return_value=("CPU", ["GPU"])),
              patch.object(qdeck_diagnostics, "acpi_wmi_sensor_buffer") as probe,
              patch.object(qdeck_diagnostics, "recent_ec_log") as logs):
            report = qdeck_diagnostics.build_adaptation_report(app, version="5.35.1")
        probe.assert_not_called()
        logs.assert_not_called()
        self.assertIsNone(report["chassis"]["family"])
        self.assertEqual(report["firmware"]["protocol"], "0x0200")
        self.assertEqual(report["control"]["check"], "固件身份与风扇寄存器档案不符")
        self.assertFalse(report["control"]["fan_ready"])
        self.assertNotIn("PRIVATE", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
