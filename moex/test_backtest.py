import datetime as dt
import unittest

from moex.backtest import backtest


class BacktestTests(unittest.TestCase):
    def setUp(self):
        first = dt.date(2024, 1, 1)
        prices = [100] * 19 + [110, 120, 90, 80]
        self.bars = [
            {"begin": (first + dt.timedelta(days=i)).isoformat(), "close": close}
            for i, close in enumerate(prices)
        ]

    def test_next_close_and_costs_match_direct_calculation(self):
        outcome = backtest(self.bars, 10, holdout_start=dt.date(2024, 1, 22))
        # Buy at 120 after the signal at 110; hold the 120 -> 90 -> 80 sequence.
        self.assertAlmostEqual(outcome["gross_price_return"], 80 / 120 - 1)
        self.assertAlmostEqual(outcome["net_price_return"], (80 / 120) * 0.999**2 - 1)
        self.assertAlmostEqual(outcome["net_price_return_double_cost"], (80 / 120) * 0.998**2 - 1)
        self.assertEqual(outcome["transactions"], 2)
        self.assertEqual(outcome["open_position"], 0)
        self.assertEqual(outcome["holdout_first_result_date"], "2024-01-22")
        self.assertEqual(outcome["holdout"]["evaluation_start"], "2024-01-21")
        self.assertAlmostEqual(outcome["holdout"]["net_price_return"], (80 / 120) * 0.999 - 1)
        self.assertAlmostEqual(outcome["holdout"]["benchmark_price_return"], 80 / 120 - 1)

    def test_invalid_cost_and_short_holdout(self):
        with self.assertRaises(ValueError):
            backtest(self.bars, 10000)
        outcome = backtest(self.bars[:21])
        self.assertEqual(outcome["holdout_status"], "insufficient_data")
        self.assertIsNone(outcome["holdout"])
