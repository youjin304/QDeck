"""No device access. Replay hardware identity and capture command intent."""
import unittest
from unittest.mock import Mock, patch

import qdeck_hardware as hw
from qdeck_ec import ECController, FanApplyResult


SQ = ("Hasee Computer", "QNLXS", "TYPE2PROJECTNAME", "SQ131", None)
DQ = ("COLORFUL", "G15 24", "G15 24", "DQ121", None)


def profile(identity=SQ, cpu="i7-12650H", gpu="NVIDIA GeForce RTX 4060 Laptop GPU"):
    return hw.match_device_profile(*identity, cpu=cpu, graphics=gpu)


class TrialIdentityTests(unittest.TestCase):
    def test_firmware_identity_separates_discovery_and_control(self):
        for base in (profile(), profile(DQ, "13th Gen Intel(R) Core(TM) i7-13620H")):
            self.assertTrue(base.identity_only)
            self.assertFalse(base.has_fan_control)
            actual = hw.firmware_profile(base, 48, 269, "standard")
            self.assertTrue(actual.fan_register_control)
            self.assertTrue(actual.requires_session_arm)
            self.assertEqual(actual.firmware_reads, {512, 513})
            self.assertEqual(actual.firmware_writes, set())
            self.assertFalse(actual.light_zones)
            self.assertEqual(actual.chassis_match("")[0], "广达 NLX")
            for sku, protocol, brand in [(49, 269, "standard"), (48, 268, "standard"),
                                         (48, 269, "casper"), (48, 0, "other")]:
                wrong = hw.firmware_profile(base, sku, protocol, brand)
                self.assertFalse(wrong.has_fan_control)
                self.assertFalse(wrong.firmware_writes)
            newer = hw.firmware_profile(base, 48, 512, "standard")
            self.assertTrue(newer.uses_native_fan_control)
            self.assertFalse(newer.fan_register_control)

    def test_model_aliases_are_not_authority(self):
        for base in [profile(cpu="i7-12650HX"), profile(gpu="RTX 4050"), profile(gpu=""),
                     profile(("Other", *SQ[1:])), profile((*SQ[:3], "SQ132", None)),
                     profile(DQ), profile(("COLORFUL", "G15 25", "", "DQ121", None), "13620H"),
                     profile(("THUNDEROBOT", "ZERO", "NLZD", "", ""))]:
            self.assertFalse(hw.firmware_profile(base, 48, 269, "standard").fan_register_control)

    def test_smbios_uses_gpu_evidence(self):
        hw._smbios_profile.cache_clear()
        self.addCleanup(hw._smbios_profile.cache_clear)
        with (patch.object(hw, "smbios_bios_ec", return_value={"version": "SQ131"}),
              patch.object(hw, "system_identity", return_value=SQ[:3]),
              patch.object(hw, "diagnostic_hardware", return_value=("i7-12650H", ["Intel UHD", "RTX 4060 Laptop GPU"]))):
            self.assertTrue(hw._smbios_profile().trial_registers)


class TrialControlTests(unittest.TestCase):
    def setUp(self):
        cfg = Mock(data={"control": {"dry_run": False}})
        cfg.get.side_effect = lambda *keys, default=None: default
        self.profile = hw.firmware_profile(profile(), 48, 269, "standard")
        self.enterContext(patch("qdeck_ec.device_profile", return_value=self.profile))
        self.enterContext(patch("qdeck_ec.is_admin", return_value=True))
        self.enterContext(patch("qdeck_ec._proc_paths", return_value=[]))
        self.enterContext(patch("qdeck_ec.Log.write"))
        self.enterContext(patch("qdeck_ec.time.sleep"))
        self.power = self.enterContext(patch("qdeck_ec.ac_line_status", return_value=1))
        self.enterContext(patch.object(ECController, "_sibling_report", return_value=[]))
        self.enterContext(patch.object(ECController, "_resolve_probe", lambda ec: setattr(ec, "exe", "mock")))
        native = self.enterContext(patch("qdeck_ec.GmWmiSensors")).return_value
        native.native_sku, native.native_protocol = 48, 269
        native.verify_native.return_value = (True, "ok")
        self.probe = self.enterContext(patch.object(ECController, "_run_probe"))
        self.ec = ECController(cfg, simulated=False)
        self.probe.assert_not_called()
        self.assertTrue(self.ec.dry_run)

    def test_saved_follow_never_writes_or_restores_before_confirmation(self):
        self.assertIs(self.ec.apply_result(50, 55), FanApplyResult.READ_ONLY)
        self.assertTrue(self.ec.restore_auto(force=True))
        self.probe.assert_not_called()

    def test_requires_both_channels_auto(self):
        self.assertTrue(self.ec.set_session_follow(True))
        self.probe.side_effect = [(True, "255"), (True, "0 (0x00)")]
        self.assertIs(self.ec.apply_result(40, 60), FanApplyResult.FAILED)
        self.assertEqual([c.args[0][0] for c in self.probe.call_args_list], ["read", "read"])
        self.assertTrue(self.ec.dry_run)

    def test_monitor_releases_when_no_auto_apply(self):
        from types import SimpleNamespace
        from qdeck_ec import ControlWorker
        worker = ControlWorker(self.ec.cfg, self.ec, Mock(), use_sim=False)
        worker._guarded = True
        worker.curves = Mock(return_value=([(50, 45)], [(50, 45)]))
        self.ec.session_armed = self.ec.wrote_anything = True
        self.power.return_value = None
        self.probe.side_effect = [(True, s) for s in ("", "", "255", "255")]
        worker._control(SimpleNamespace(Cpu=50, Gpu=50, GpuDisabled=False, FirmwareReady=True,
                                        CpuFan=1, GpuFan=1, SystemFan=None))
        self.assertFalse(self.ec.restore_required)
        self.assertTrue(self.ec.dry_run)

    def test_disconnect_before_first_write(self):
        self.assertTrue(self.ec.set_session_follow(True))
        self.power.side_effect = [1, None]
        self.probe.return_value = (True, "255")
        self.assertIs(self.ec.apply_result(45, 55), FanApplyResult.FAILED)
        self.assertEqual([c.args[0][0] for c in self.probe.call_args_list], ["read", "read"])

    def test_confirm_then_release_on_lost_power_even_if_target_unchanged(self):
        self.assertTrue(self.ec.set_session_follow(True))
        self.probe.side_effect = [(True, s) for s in ("255", "255", "", "", "30", "60",
                                                       "", "", "255", "255")]
        self.assertIs(self.ec.apply_result(10, 60), FanApplyResult.APPLIED)
        self.assertEqual(self.ec.last_written, (30, 60))
        self.power.return_value = 0
        self.assertIs(self.ec.apply_result(10, 60), FanApplyResult.FAILED)
        self.assertTrue(self.ec.dry_run)
        self.assertFalse(self.ec.restore_required)
        self.assertEqual([c.args[0] for c in self.probe.call_args_list if c.args[0][0] == "write"],
                         [["write", "0x2C", "0x1e"], ["write", "0x2D", "0x3c"],
                          ["write", "0x2C", "0xff"], ["write", "0x2D", "0xff"]])
