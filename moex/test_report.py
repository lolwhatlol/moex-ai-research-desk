import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from moex import report
from moex.coverage import compare
from moex.research import main


def fixture_bar(day):
    return {
        "begin": f"{day} 00:00:00", "end": f"{day} 23:59:59",
        "open": 100, "high": 105, "low": 95, "close": 101, "value": 100000, "volume": 1000,
    }


class CoverageTests(unittest.TestCase):
    def test_weekend_candles_are_reported_separately(self):
        days = ["2025-03-01", "2025-03-02", "2025-03-03"]
        rows = [fixture_bar(day) for day in days]
        history = {"traded_dates": [days[2]], "zero_trade_dates": [], "source": "ISS history"}
        coverage = compare(rows, history)
        self.assertEqual(coverage["status"], "matched_with_weekend_candles")
        self.assertEqual(coverage["weekend_candle_dates_without_separate_history_rows"], days[:2])
        self.assertEqual(coverage["unexplained_candle_dates"], [])

    def test_weekday_mismatch_is_not_treated_as_weekend_session(self):
        history = {"traded_dates": ["2025-03-03"], "zero_trade_dates": [], "source": "ISS history"}
        coverage = compare([fixture_bar("2025-03-04")], history)
        self.assertEqual(coverage["status"], "mismatch")
        self.assertEqual(coverage["missing_candles"], ["2025-03-03"])
        self.assertEqual(coverage["unexplained_candle_dates"], ["2025-03-04"])

    def test_board_calendar_contradiction_is_explicit(self):
        history = {"traded_dates": ["2025-03-03"], "zero_trade_dates": [], "source": "ISS history"}
        calendar = {"sessions": ["2025-03-04"], "source": "test calendar"}
        coverage = compare([fixture_bar("2025-03-03")], history, calendar)
        self.assertEqual(coverage["status"], "mismatch")
        self.assertEqual(coverage["board_calendar"]["candles_outside_calendar"], ["2025-03-03"])


class SnapshotTests(unittest.TestCase):
    def test_replay_read_only_and_tamper_detection(self):
        request = {
            "ticker": "SBER", "engine": "stock", "market": "shares", "board": "TQBR",
            "from": "2025-03-03", "till": "2025-03-03", "interval": 24,
        }
        data = report.snapshot(
            request, [fixture_bar("2025-03-03")], "ISS candles", {"isin": "RU0009029540"},
            {"traded_dates": ["2025-03-03"], "zero_trade_dates": [], "source": "ISS history"}, None,
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sber.json"
            report.save_snapshot(path, data)
            output = io.StringIO()
            with contextlib.redirect_stdout(output), patch("moex.research.candles") as candles:
                main(["SBER", "--start", request["from"], "--end", request["till"], "--snapshot-in", str(path)])
                candles.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())["backtest_status"], "insufficient_data")
            data["candles"][0]["close"] = 102
            report.save_snapshot(path, data)
            with self.assertRaisesRegex(ValueError, "checksum"):
                report.load_snapshot(path, request)
