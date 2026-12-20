"""Strategy lab engine (strategies/alpha/lab.py): exits, fills, fresh signals and sizing."""

import unittest
from datetime import date, datetime, timedelta

from strategies.alpha import lab


def rows_from(bars, ema50=100.0):
    """bars: (open, high, low, close, signal) per day."""
    out = []
    for i, (o, h, l, c, sig) in enumerate(bars):
        out.append({"timestamp": datetime(2026, 1, 1) + timedelta(days=i), "open": o, "high": h, "low": l, "close": c,
                    "ema50": ema50, "sig": sig})
    return out


SIGNAL = lab.Check("signal", lambda rows, k: rows[k]["sig"], lambda rows, k: str(rows[k]["sig"]))


def settings(fresh=False, compound=False, **exits):
    return lab.Settings([SIGNAL], lab.Exits(**{"ema_length": None, **exits}), date(2026, 1, 1), date(2026, 12, 31),
                        fresh_signal=fresh, capital=10000.0, costs=False, compound=compound)


class ExitTests(unittest.TestCase):
    def test_stop_loss_fills_at_the_stop_or_the_gap_open(self):
        rows = rows_from([(100, 100, 100, 100, True), (99, 99, 94, 96, True), (96, 96, 96, 96, False)])
        trades, _ = lab.run(rows, settings(stop_loss=5))
        self.assertEqual((trades[0].exit, trades[0].exit_price, trades[0].reason), (1, 95.0, "stop-loss"))
        gap = rows_from([(100, 100, 100, 100, True), (90, 92, 88, 91, False)])
        trades, _ = lab.run(gap, settings(stop_loss=5))
        self.assertEqual(trades[0].exit_price, 90.0)

    def test_target_and_trailing_stop(self):
        rows = rows_from([(100, 100, 100, 100, True), (101, 111, 100, 110, False)])
        trades, _ = lab.run(rows, settings(target=10))
        self.assertEqual((trades[0].exit_price, trades[0].reason), (110.0, "target"))
        rows = rows_from([(100, 100, 100, 100, True), (110, 120, 110, 119, True), (115, 115, 107, 108, False)])
        trades, _ = lab.run(rows, settings(trailing=10))
        self.assertEqual((trades[0].exit, trades[0].exit_price, trades[0].reason), (2, 108.0, "trailing stop"))

    def test_parabolic_sar_matches_the_tradingview_steps(self):
        # Up from bar 1: dot starts at the first low, then moves AF (0.02, +0.02 per new high) toward the highest high.
        highs, lows, closes = [10, 11, 12, 13], [9, 10, 11, 12], [9.5, 10.5, 11.5, 12.5]
        sar = lab.parabolic_sar(highs, lows, closes)
        self.assertEqual(sar[0], (None, None, None))
        self.assertAlmostEqual(sar[1][0], 9.0)                            # 9 + 0.02 × (11 − 9) = 9.04, capped at the previous low (9)
        self.assertAlmostEqual(sar[3][0], 9.0 + 0.04 * (12 - 9.0) + 0.0)  # af 0.04 after the new high 12: 9.12
        self.assertTrue(all(below for _, below, _ in sar[1:]))
        self.assertTrue(all(dot < low for (dot, _, _), low in zip(sar[1:], lows[1:])))
        # A drop through the dots flips them above the price and reports the stop level that was hit.
        dot, below, hit = lab.parabolic_sar(highs + [12.2], lows + [8.0], closes + [8.5])[4]
        self.assertFalse(below)
        self.assertIsNotNone(hit)
        self.assertGreater(hit, 8.0)
        self.assertEqual(dot, 13)                                        # new dot = the highest high of the up-run

    def test_parabolic_sar_stop_sells_at_the_dot_or_the_gap_open(self):
        up = [(100, 100, 99, 100, True), (100.5, 101, 100.5, 101, True), (101.5, 102, 101.5, 102, True), (102.5, 103, 102.5, 103, True)]
        rows = rows_from(up + [(102, 102.5, 95, 96, True)])
        lab.add_psar(rows, lab.Exits(psar=True))
        trades, _ = lab.run(rows, settings(psar=True))
        self.assertEqual((trades[0].exit, trades[0].reason), (4, "Parabolic SAR"))
        self.assertEqual(trades[0].exit_price, 99.35)                     # 99.12 + 0.06 × (103 − 99.12)
        gap = rows_from(up + [(90, 91, 89, 90, True)])
        lab.add_psar(gap, lab.Exits(psar=True))
        trades, _ = lab.run(gap, settings(psar=True))
        self.assertEqual(trades[0].exit_price, 90.0)                      # gapped below the dot: the open

    def test_psar_counts_as_an_exit_and_checks_its_settings(self):
        parsed = lab.parse({"entry": [{"type": "rsi_above"}], "exit": {"psar": True}})
        self.assertEqual((parsed.exits.psar, parsed.exits.psar_step, parsed.exits.psar_max), (True, 0.02, 0.2))
        with self.assertRaises(ValueError):
            lab.parse({"entry": [{"type": "rsi_above"}], "exit": {"psar": True, "psarStep": 0.3, "psarMax": 0.2}})

    def test_ema_exit_with_buffer(self):
        rows = rows_from([(100, 105, 100, 105, True), (100, 100, 99, 99.5, True), (98, 99, 98, 98.5, True)])
        trades, _ = lab.run(rows, settings(ema_length=50, ema_buffer=1))
        self.assertEqual(trades[0].exit, 2)

    def test_fresh_signal_waits_for_the_signal_to_reset(self):
        bars = [(100, 100, 100, 100, True), (99, 99, 90, 92, True), (92, 93, 92, 93, True), (93, 93, 93, 93, False), (94, 94, 94, 94, True)]
        plain, _ = lab.run(rows_from(bars), settings(stop_loss=5))
        fresh, _ = lab.run(rows_from(bars), settings(fresh=True, stop_loss=5))
        self.assertEqual([t.entry for t in plain], [0, 2])      # re-buys while the signal is still on
        self.assertEqual([t.entry for t in fresh], [0, 4])      # waits for off -> on

    def test_never_rebuys_on_the_exit_candle(self):
        rows = rows_from([(100, 100, 100, 100, True), (99, 99, 90, 92, True)])
        trades, _ = lab.run(rows, settings(stop_loss=5))
        self.assertEqual(len(trades), 1)


class SizingTests(unittest.TestCase):
    def test_compounding_invests_the_profit(self):
        bars = [(100, 100, 100, 100, True), (120, 120, 120, 120, False), (100, 100, 100, 100, True), (100, 100, 100, 100, True)]
        fixed, _ = lab.run(rows_from(bars), settings(on_entry_fail=True))
        grown, _ = lab.run(rows_from(bars), settings(compound=True, on_entry_fail=True))
        self.assertEqual([t.qty for t in fixed], [99, 99])
        self.assertEqual(grown[1].qty, 119)

    def test_settings_need_an_entry_and_an_exit(self):
        with self.assertRaises(ValueError):
            lab.parse({"entry": [], "exit": {"emaLength": 50}})
        with self.assertRaises(ValueError):
            lab.parse({"entry": [{"type": "rsi_above"}], "exit": {}})
        parsed = lab.parse({"entry": [{"type": "ema_above_ema", "fast": 20, "slow": 50}], "exit": {"emaLength": 20},
                            "start": "2024-01-01", "end": "2025-01-01"})
        self.assertEqual(parsed.emas, [20, 50])


if __name__ == "__main__":
    unittest.main()
