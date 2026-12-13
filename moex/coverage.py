"""Reconcile candle sessions with the independent ISS history endpoint."""

import datetime as dt
from bisect import bisect_right

from .iss import BASE, ISSError, bar_date, pages, security_path

WEEKEND_SESSIONS_SOURCE = "https://www.moex.com/s3935"
USABLE_COVERAGE = {"matched", "matched_with_weekend_candles"}


def history_sessions(ticker, market, board, start, end):
    path = f"history/{security_path(ticker, market, board)}.json"
    days = []
    for offset, page in pages(
        path, "history", ("TRADEDATE", "NUMTRADES"),
        **{"from": start, "till": end, "history.columns": "TRADEDATE,NUMTRADES"},
    ):
        for row in page:
            try:
                date = dt.date.fromisoformat(row["TRADEDATE"])
                trades = row["NUMTRADES"]
                if not start <= date <= end or (days and date <= days[-1][0]):
                    raise ValueError("Unexpected or unordered trade date")
                if type(trades) is not int or trades < 0:
                    raise ValueError("Invalid NUMTRADES")
            except (TypeError, ValueError) as exc:
                raise ISSError(f"{path}, start={offset}: {exc}") from exc
            days.append((date, trades))
    return {
        "source": f"{BASE}/{path}",
        "traded_dates": [date.isoformat() for date, trades in days if trades > 0],
        "zero_trade_dates": [date.isoformat() for date, trades in days if trades == 0],
    }


def compare(rows, history, calendar=None):
    actual = [bar_date(bar).isoformat() for bar in rows]
    base = {
        "first_date": actual[0],
        "last_date": actual[-1],
        "observations": len(actual),
        "zero_volume_bars": sum(bar["volume"] == 0 for bar in rows),
        "calendar_day_gaps": sum(
            (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days > 1
            for a, b in zip(actual, actual[1:])
        ),
    }
    if "error" in history:
        base.update(status="unverified", history_error=history["error"])
    else:
        expected = set(history["traded_dates"])
        observed = set(actual)
        missing, extra = sorted(expected - observed), sorted(observed - expected)
        traded = sorted(expected)
        volumes = dict(zip(actual, (bar["volume"] for bar in rows)))
        weekend = [
            day for day in extra
            if dt.date.fromisoformat(day).weekday() >= 5
            and volumes[day] > 0 and bisect_right(traded, day) < len(traded)
        ]
        unexplained = sorted(set(extra) - set(weekend))
        if missing or unexplained:
            status = "mismatch"
        elif weekend:
            status = "matched_with_weekend_candles"
        else:
            status = "matched"
        base.update(
            status=status,
            history_source=history["source"],
            history_traded_sessions=len(expected),
            missing_candles=missing,
            candles_without_history_trades=extra,
            unexplained_candle_dates=unexplained,
            weekend_candle_dates_without_separate_history_rows=weekend,
            zero_trade_dates=history["zero_trade_dates"],
        )
        if weekend:
            base["weekend_sessions_source"] = WEEKEND_SESSIONS_SOURCE
    if calendar is not None:
        scheduled = set(calendar["sessions"])
        outside = sorted(set(actual) - scheduled)
        base["board_calendar"] = {
            "source": calendar["source"],
            "sessions_without_candle": sorted(scheduled - set(actual)),
            "candles_outside_calendar": outside,
        }
        if outside:
            base["status"] = "mismatch"
    return base
