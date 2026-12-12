import unittest
from unittest.mock import Mock, patch

import qdeck_hardware as hw
from qdeck_oem_profile import capabilities


def packet(sku, protocol):
    return protocol.to_bytes(4, "little") + sku.to_bytes(4, "little") + bytes(24)


class OemTests(unittest.TestCase):
    def test_oem_sku_matrix(self):
        for sku in range(0x30, 0x40):
            for protocol in (0x10D, 0x1FF, 0x200):
                for brand in ("other", "standard", "casper"):
                    with self.subTest(sku=sku, protocol=protocol, brand=brand):
                        info = capabilities(sku, protocol, brand)
                        self.assertEqual(info.graphics, "new" if sku >= 0x34 else "legacy")
                        self.assertEqual(info.fans, 3 if sku in (0x34, 0x35) else 2)
                        self.assertEqual(info.custom_fan, protocol >= 512 and brand != "casper")
                        self.assertEqual(info.tail, sku in (0x32, 0x33, 0x36, 0x37))
                        self.assertEqual(info.keyboard_zones,
                                         3 if sku in (49, 50, 52, 54, 56, 59, 62)
                                         else 1 if sku in (60, 61) else 0)
                        if brand == "standard":
                            self.assertFalse(info.logo)

    def test_brand_and_board_aliases_do_not_gate_firmware(self):
        for vendor, model, board in (("Example OEM", "T", "TYPE2PROJECTNAME"),
                                     ("", "", ""), ("HASEE", "T10 Pro", "NL5")):
            base = hw.match_device_profile(vendor, model, board, "X", "9")
            profile = hw.firmware_profile(base, 0x35, 512, "other")
            self.assertEqual(profile.fan_count, 3)
            self.assertTrue(profile.requires_session_arm)
            self.assertEqual(profile.light_zones, ((8, "Logo 灯"),))
            self.assertFalse(profile.fan_register_control)
            self.assertTrue({517, 518} <= profile.firmware_writes)
            self.assertFalse(profile.firmware_reads & {514, 515})
            self.assertFalse(profile.firmware_writes & {514, 515})
            for brand, version in (("casper", 512), ("other", 511)):
                self.assertFalse(hw.firmware_profile(base, 0x35, version, brand).has_fan_control)

    def test_no_generic_register_or_legacy_keyboard_access(self):
        base = hw.DeviceProfile("unknown", "")
        self.assertFalse(hw.firmware_profile(base, 48, 269, "other").has_fan_control)
        for values in (("THUNDEROBOT", "911X", "NLXB", "TP122"),
                       ("HASEE", "QNLXS", "TYPE2PROJECTNAME", "SP122")):
            base = hw.match_device_profile(*values, "5.27")
            self.assertTrue(hw.firmware_profile(base, 0x30, 269, "other").fan_register_control)
            for sku in range(48, 64):
                self.assertNotIn(256, hw.firmware_profile(base, sku, 512, "other").firmware_writes)

    def test_discovery_only_sends_identity_and_is_cached(self):
        reader = Mock()
        reader.request.return_value = "ready"
        reader.exchange.return_value = packet(52, 512)
        with (patch.object(hw, "_session_profile", None),
              patch.object(hw, "_smbios_profile", return_value=hw.DeviceProfile("Unknown", "")),
              patch.object(hw, "installed_brand", return_value="other"),
              patch.object(hw, "sampler", return_value=reader),
              patch("qdeck_sampling.close_sampler") as close):
            self.assertTrue(hw.identify_machine().uses_native_fan_control)
            self.assertIs(hw.identify_machine(), hw.device_profile())
            reader.exchange.assert_called_once_with(bytes.fromhex("00 fa 01 02") + bytes(28))
            close.assert_called_once()

    def test_mismatched_second_reply_never_reads_temperatures_or_writes(self):
        profile = hw.firmware_profile(hw.DeviceProfile("Unknown", ""), 52, 512, "other")
        with patch.object(hw, "sampler") as sampler:
            reader = sampler.return_value
            reader.request.return_value = "ready"
            for response in (packet(52, 511), packet(53, 512), bytes(32), None):
                reader.exchange.return_value = response
                gm = hw.GmWmiSensors(profile)
                self.assertFalse(gm.verify_native()[0])
                self.assertFalse(gm._can_write(518, 1))
                self.assertFalse(gm._can_write(256, 3))
                self.assertFalse(gm.can_set_power_mode)
            self.assertEqual(reader.exchange.call_count, 4)

    def test_disabled_gpu_allows_cpu_monitoring_without_authorizing_control(self):
        profile = hw.firmware_profile(hw.DeviceProfile("Unknown", ""), 52, 512, "other")
        with (patch.object(hw, "sampler") as host, patch.object(hw, "device_profile", return_value=profile),
              patch.object(hw, "nvidia_disabled", return_value=True)):
            host.return_value.request.return_value = "ready"
            host.return_value.exchange.return_value = packet(52, 512)
            gm = hw.GmWmiSensors(profile)
            gm.read_all = Mock(return_value=(43, None))
            self.assertFalse(gm.verify_native()[0])
            self.assertFalse(gm.native_verified)
            self.assertFalse(gm.can_set_power_mode)
            self.assertFalse(gm._can_write(518, 1))
            self.assertIs(hw.build_sensors(native=gm).primary, gm)

    def test_invalid_identity(self):
        for sku, protocol in ((47, 512), (64, 512), (48, 0), (50, 64000), (None, None)):
            self.assertIsNone(capabilities(sku, protocol, "other"))
