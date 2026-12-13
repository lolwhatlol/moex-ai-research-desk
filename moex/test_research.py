import unittest
from unittest.mock import patch
from io import BytesIO
import json
from research import analyze, backtest, candles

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
        def page(rows):
            return BytesIO(json.dumps({"candles":{"columns":["begin","close"],"data":rows}}).encode())
        with patch("research.urlopen",side_effect=[page([["a",100]]),page([["b",101]]),page([])]) as mock:
            rows,_=candles("SBER","2024-01-01","2024-02-01")
            self.assertEqual(len(rows),2)
            self.assertIn("start=1",mock.call_args_list[1].args[0])

if __name__=="__main__":
    unittest.main()
