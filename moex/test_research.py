import unittest
from unittest.mock import patch
from io import BytesIO
import datetime as dt
import json
from urllib.error import URLError

from moex import iss
from moex.research import analyze, backtest, candles


def page(*dates):
    rows = [[f"{day} 00:00:00", f"{day} 23:59:59", 100, 105, 95, 101, 100000, 1000] for day in dates]
    return BytesIO(json.dumps({"candles": {"columns": iss.BAR_FIELDS, "data": rows}}).encode())

def sample(prices):
    return [{"close":p,"begin":str(i).zfill(3)} for i,p in enumerate(prices)]

class ResearchTests(unittest.TestCase):
    def test_constant(self):
        rows=sample([100]*30)
        self.assertEqual(analyze(rows)["price_return"],0)
        self.assertEqual(backtest(rows)["net_price_return"],0)
    def test_next_close(self):
        rows=sample(list(range(100,122)))
        result=backtest(rows,0)
        self.assertAlmostEqual(result["net_price_return"],121/120-1)
        self.assertEqual(result["transactions"],1)
    def test_drawdown(self):
        self.assertAlmostEqual(analyze(sample([100]*20+[80]))["max_price_drawdown"],-.2)
    def test_short_history(self):
        with self.assertRaises(ValueError):
            analyze(sample([100]*20))
    def test_pagination(self):
        with patch("moex.research.urlopen", side_effect=[page("2024-01-03"), page("2024-01-04"), page()]) as mock:
            rows,_=candles("SBER","2024-01-01","2024-02-01")
            self.assertEqual(len(rows),2)
            self.assertIn("start=1",mock.call_args_list[1].args[0])

    def test_duplicates_inside_page_and_across_pages(self):
        for responses, offset in (
            ([page("2024-01-03", "2024-01-03")], 0),
            ([page("2024-01-03"), page("2024-01-03")], 1),
        ):
            with self.subTest(offset=offset), patch("moex.research.urlopen", side_effect=responses):
                with self.assertRaisesRegex(iss.ISSError, rf"start={offset}:.*Duplicate"):
                    candles("SBER", "2024-01-01", "2024-02-01")

    def test_malformed_table(self):
        with patch("moex.research.urlopen", return_value=BytesIO(json.dumps({
            "candles": {"columns": iss.BAR_FIELDS, "data": [["2024-01-03"]]},
        }).encode())):
            with self.assertRaisesRegex(iss.ISSError, "start=0: Invalid ISS table"):
                candles("SBER", "2024-01-01", "2024-02-01")

    def test_empty_range_is_explicit(self):
        with patch("moex.research.urlopen", return_value=page()):
            with self.assertRaisesRegex(iss.ISSError, "No candles returned"):
                candles("SBER", "2024-01-03", "2024-01-03")

    def test_retry_does_not_skip_page_or_return_partial_range(self):
        error = URLError(TimeoutError())
        with patch("moex.iss.time.sleep"), patch(
            "moex.research.urlopen", side_effect=[page("2024-01-03"), error, error, error]
        ) as mock:
            with self.assertRaisesRegex(iss.ISSError, "start=1: TimeoutError"):
                candles("SBER", "2024-01-01", "2024-02-01")
            self.assertTrue(all("start=1" in call.args[0] for call in mock.call_args_list[1:]))

    def test_date_range_checked_before_transport(self):
        today = dt.datetime.now(iss.MOSCOW).date()
        with patch("moex.research.urlopen") as mock:
            with self.assertRaisesRegex(ValueError, "past completed"):
                candles("SBER", "2024-01-01", today)
            mock.assert_not_called()

if __name__=="__main__":
    unittest.main()
