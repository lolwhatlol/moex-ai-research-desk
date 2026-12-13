"""Read-only MOEX ISS transport and daily candle validation."""

import datetime as dt
import json
import math
import re
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

BASE = "https://iss.moex.com/iss"
MOSCOW = dt.timezone(dt.timedelta(hours=3))
PRICE_FIELDS = ("open", "high", "low", "close")
BAR_FIELDS = ("begin", "end", *PRICE_FIELDS, "value", "volume")


class ISSError(ValueError):
    """A request or a response from ISS could not be used."""


def completed_range(start, end):
    start, end = dt.date.fromisoformat(str(start)), dt.date.fromisoformat(str(end))
    if start > end or end >= dt.datetime.now(MOSCOW).date():
        raise ValueError("Use a past completed date range")
    return start, end


def security_path(ticker, market, board):
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", x) for x in (ticker, market, board)):
        raise ValueError("Invalid identifier")
    return f"engines/stock/markets/{market}/boards/{board}/securities/{ticker}"


def fetch(path, *, opener=urlopen, **params):
    url = f"{BASE}/{path}?" + urlencode({"iss.meta": "off", **params})
    for attempt in range(3):
        try:
            with opener(url, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            reason = f"HTTP {exc.code}"
            retry = exc.code in (408, 429, 500, 502, 503, 504)
        except (URLError, OSError) as exc:
            cause = getattr(exc, "reason", exc)
            reason = type(cause).__name__
            retry = not isinstance(cause, ssl.SSLCertVerificationError)
        except (ValueError, UnicodeError) as exc:
            raise ISSError(f"Invalid ISS JSON at {url}") from exc
        if not retry or attempt == 2:
            raise ISSError(f"{reason} at {url}")
        time.sleep(2**attempt)


def table(document, name, required=()):
    try:
        columns, rows = document[name]["columns"], document[name]["data"]
        if not isinstance(columns, list) or not all(isinstance(x, str) for x in columns):
            raise ValueError
        if len(set(columns)) != len(columns) or not set(required).issubset(columns):
            raise ValueError
        if not isinstance(rows, list) or any(
            not isinstance(row, list) or len(row) != len(columns) for row in rows
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ISSError(f"Invalid ISS table: {name}") from exc
    return [dict(zip(columns, row)) for row in rows]


def pages(path, name, required, *, opener=urlopen, **params):
    offset = 0
    while True:
        try:
            page = table(
                fetch(path, opener=opener, start=offset, **{"iss.only": name, **params}),
                name,
                required,
            )
        except ISSError as exc:
            raise ISSError(f"{path}, start={offset}: {exc}") from exc
        if not page:
            return
        yield offset, page
        offset += len(page)


def bar_date(row):
    return dt.datetime.fromisoformat(row["begin"]).date()


def validate_bars(rows, start, end, *, previous=None):
    for bar in rows:
        if not isinstance(bar, dict):
            raise ISSError("Invalid daily candle row")
        try:
            day = bar_date(bar)
            finish = dt.datetime.fromisoformat(bar["end"])
            if not start <= day <= end or finish.date() != day:
                raise ValueError("Candle outside requested dates or spanning multiple dates")
            if finish < dt.datetime.fromisoformat(bar["begin"]):
                raise ValueError("Candle ends before it begins")
            if previous is not None and day <= previous:
                raise ValueError("Duplicate or unordered daily candle")
            for key in (*PRICE_FIELDS, "value", "volume"):
                value = bar[key]
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError(f"Invalid {key}")
            if not 0 < bar["low"] <= min(bar["open"], bar["close"]):
                raise ValueError("Invalid candle low")
            if not max(bar["open"], bar["close"]) <= bar["high"]:
                raise ValueError("Invalid candle high")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ISSError(f"Invalid daily candle at {bar.get('begin')}: {exc}") from exc
        previous = day
    return previous


def candles(ticker, start, end, market="shares", board="TQBR", *, opener=urlopen):
    start, end = completed_range(start, end)
    path = security_path(ticker, market, board) + "/candles.json"
    rows = []
    previous = None
    for offset, page in pages(
        path, "candles", BAR_FIELDS, opener=opener,
        **{"from": start, "till": end, "interval": 24}
    ):
        try:
            previous = validate_bars(page, start, end, previous=previous)
        except ISSError as exc:
            raise ISSError(f"{path}, start={offset}: {exc}") from exc
        rows.extend(page)
    if not rows:
        raise ISSError(f"No candles returned for {ticker}/{board} on {start}..{end}")
    return rows, f"{BASE}/{path}"
