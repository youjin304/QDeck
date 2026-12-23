import unittest
from qdeck_theme_pack import default_layout, validate
from test_theme_pack import defaults


class DashboardTests(unittest.TestCase):
    def theme(self, **changes):
        return dict(defaults(), version=3, layers={}, layout=dict(default_layout(), **changes))

    def test_split_rows(self):
        theme = self.theme(rows=[["performance"],["gpu","memory"],["device"],["cpu"],["graphics"]])
        self.assertEqual(validate(theme), theme)

    def test_invalid_cards(self):
        for row in [["cpu","gpu"],["memory","gpu","gpu"],["cpu","gpu","script"],
                    ["cpu", "gpu", []],["device","gpu","memory"]]:
            with self.assertRaises(ValueError):
                validate(self.theme(rows=[["device"],row,["graphics"],["performance"]]))

    def test_header_modes(self):
        for n in range(6):
            theme = self.theme(headers=dict.fromkeys(("cpu","gpu","memory"),n),nav_icons=True)
            self.assertEqual(validate(theme),theme)
        for bad in [dict(headers={}),dict(headers=dict.fromkeys(("cpu","gpu","memory"),6)),
                    dict(nav_icons=1),dict(mode_icons="off")]:
            with self.assertRaises(ValueError):
                validate(self.theme(**bad))

    def test_unknown_parameters(self):
        for bad in [dict(switch=True),dict(marker=4),dict(gap=-1),dict(qss="x"),
                    dict(widths={"cpu":0}),dict(rows="cpu")]:
            with self.assertRaises(ValueError):
                validate(self.theme(**bad))

    def test_independent_copies(self):
        t = self.theme()
        validate(t)["layout"]["rows"].clear()
        self.assertEqual(t["layout"],default_layout())

    def test_reject_layout_in_v2(self):
        with self.assertRaises(ValueError):
            validate(dict(self.theme(), version=2))
