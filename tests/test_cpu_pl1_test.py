import unittest
from unittest.mock import Mock, patch

from qdeck_cpu_pl1_test import PACKAGE_LIMIT, POWER_UNIT, try_limit


ORIGINAL = 0x0042839800DF8208
LOWERED = 0x0042839800DF81E0


class Pl1Tests(unittest.TestCase):
    def test_restores_original_after_read_back(self):
        registers = {POWER_UNIT: 3, PACKAGE_LIMIT: ORIGINAL}
        writes = []

        def write(value):
            writes.append(value)
            registers[PACKAGE_LIMIT] = value

        def wait(verify):
            self.assertEqual(registers[PACKAGE_LIMIT], LOWERED)
            verify()

        final = try_limit(60, registers.__getitem__, write, Mock(), wait)
        self.assertEqual(writes, [LOWERED, ORIGINAL])
        self.assertEqual(final, "已恢复 PL1 65 W")

    def test_restores_only_pl1_when_unrelated_fields_change(self):
        registers = {POWER_UNIT: 3, PACKAGE_LIMIT: ORIGINAL}

        def write(value):
            registers[PACKAGE_LIMIT] = value

        def wait(verify):
            registers[PACKAGE_LIMIT] ^= 1 << 33
            verify()

        try_limit(60, registers.__getitem__, write, Mock(), wait)
        self.assertEqual(registers[PACKAGE_LIMIT], ORIGINAL ^ (1 << 33))

    def test_restores_after_an_exception(self):
        registers = {POWER_UNIT: 3, PACKAGE_LIMIT: ORIGINAL}

        def write(value):
            registers[PACKAGE_LIMIT] = value

        with self.assertRaises(OSError):
            try_limit(60, registers.__getitem__, write, Mock(), Mock(side_effect=OSError()))
        self.assertEqual(registers[PACKAGE_LIMIT], ORIGINAL)

    def test_locked_or_wrong_baseline_never_writes(self):
        for register in (ORIGINAL | (1 << 63), LOWERED):
            with self.subTest(register=register):
                write = Mock()
                read = {POWER_UNIT: 3, PACKAGE_LIMIT: register}.__getitem__
                with self.assertRaises(OSError):
                    try_limit(60, read, write, Mock(), Mock())
                write.assert_not_called()

    def test_s8_is_outside_the_test_profile(self):
        import qdeck_cpu_pl1_test as pl1

        with (patch.object(pl1.qdeck_hardware, "system_identity", return_value=("HASEE", "QNLXS", "TYPE2PROJECTNAME")),
              patch.object(pl1.qdeck_hardware, "smbios_bios_ec") as bios):
            self.assertFalse(pl1.supported_device())
        bios.assert_not_called()
