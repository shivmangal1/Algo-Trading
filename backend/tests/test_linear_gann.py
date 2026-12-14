"""Linear GANN (indicator/linear_gann.py) against the level table of the Pine v6 script."""

import unittest

from indicator.linear_gann import LEVELS, crossed, gann_level, gann_zone

# The first 40, a stretch near NIFTY and the last 4 values copied from the Pine `levels` array.
PINE_HEAD = [
    1.0, 5.0, 9.0, 17.0, 25.0, 37.0, 49.0, 65.0, 81.0, 101.0, 121.0, 145.0, 169.0, 197.0, 225.0, 257.0, 289.0, 325.0, 361.0, 401.0,
    441.0, 485.0, 529.0, 577.0, 625.0, 677.0, 729.0, 785.0, 841.0, 901.0, 961.0, 1025.0, 1089.0, 1157.0, 1225.0, 1297.0, 1369.0, 1445.0, 1521.0, 1601.0,
]
PINE_NIFTY = [24025.0, 24337.0, 24649.0, 24965.0, 25281.0, 25601.0, 25921.0, 26245.0, 26569.0, 26897.0, 27225.0]
PINE_TAIL = [198025.0, 198917.0, 199809.0, 200705.0]


class LinearGannTests(unittest.TestCase):
    def test_levels_match_the_pine_table(self):
        self.assertEqual(len(LEVELS), 448)
        self.assertEqual(LEVELS[:40], PINE_HEAD)
        start = LEVELS.index(24025.0)
        self.assertEqual(LEVELS[start:start + len(PINE_NIFTY)], PINE_NIFTY)
        self.assertEqual(LEVELS[-4:], PINE_TAIL)
        self.assertEqual(LEVELS, sorted(set(LEVELS)))                 # strictly rising

    def test_rule(self):
        self.assertEqual(gann_level(99), 9801.0)                     # odd: square
        self.assertEqual(gann_level(100), 10001.0)                   # even: square + 1
        with self.assertRaises(ValueError):
            gann_level(0)

    def test_zone_around_nifty(self):
        zone = gann_zone(25706.8, count=2)
        self.assertEqual((zone["support"], zone["resistance"]), (25601.0, 25921.0))
        self.assertEqual(zone["below"], [25601.0, 25281.0])          # nearest first
        self.assertEqual(zone["above"], [25921.0, 26245.0])
        self.assertAlmostEqual(zone["to_support"], 105.8)
        self.assertAlmostEqual(zone["position_pct"], 105.8 / 320 * 100)

    def test_price_on_a_level_is_support(self):
        zone = gann_zone(25601.0)
        self.assertEqual(zone["support"], 25601.0)
        self.assertEqual(zone["resistance"], 25921.0)
        self.assertEqual(zone["position_pct"], 0)

    def test_edges_of_the_table(self):
        self.assertIsNone(gann_zone(0.5)["support"])
        self.assertEqual(gann_zone(0.5)["resistance"], 1.0)
        self.assertIsNone(gann_zone(300000)["resistance"])
        with self.assertRaises(ValueError):
            gann_zone(0)

    def test_crossed(self):
        self.assertEqual(crossed(25500, 25950), [(25601.0, "UP"), (25921.0, "UP")])
        self.assertEqual(crossed(25950, 25601), [(25921.0, "DOWN"), (25601.0, "DOWN")])
        self.assertEqual(crossed(25700, 25700), [])


if __name__ == "__main__":
    unittest.main()
