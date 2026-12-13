"""Read-only MOEX research MVP. Python 3.11+, standard library."""
import argparse
import datetime as dt
import json
import math
import statistics
import re
from urllib.request import urlopen
from urllib.parse import urlencode

BASE = "https://iss.moex.com/iss"
def candles(ticker, start, end, market="shares", board="TQBR"):
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", x) for x in (ticker, market, board)):
        raise ValueError("Invalid identifier")
    path = f"{BASE}/engines/stock/markets/{market}/boards/{board}/securities/{ticker}/candles.json"
    rows = []
    offset = 0
    while True:
        url = path + "?" + urlencode({"from": start, "till": end, "interval": 24, "start": offset, "iss.meta": "off", "iss.only": "candles"})
        with urlopen(url, timeout=30) as response:
            block = json.load(response)["candles"]
        page = [dict(zip(block["columns"], row)) for row in block["data"]]
        if not page:
            break
        if rows and page[0]["begin"] <= rows[-1]["begin"]:
            raise ValueError("Overlapping or unordered pages")
        rows.extend(page)
        offset += len(page)
    if not rows:
        raise ValueError("No candles returned")
    return rows, path

def analyze(rows):
    closes = [float(r["close"]) for r in rows]
    if len(closes) < 21 or any(not math.isfinite(x) or x <= 0 for x in closes):
        raise ValueError("Need at least 21 valid positive closing prices")
    returns = [b/a-1 for a,b in zip(closes, closes[1:])]
    peak = closes[0]
    dd = 0.0
    for p in closes:
        peak = max(peak,p)
        dd = min(dd,p/peak-1)
    return {"last_close": closes[-1], "price_return": closes[-1]/closes[0]-1,
            "daily_volatility_20": statistics.stdev(returns[-20:]),
            "sma_20": statistics.mean(closes[-20:]),
            "max_price_drawdown": dd, "observations": len(closes),
            "first_bar": rows[0]["begin"], "last_bar": rows[-1]["begin"]}

def backtest(rows, cost_bps=10):
    """Long/flat SMA20; signal at close, fill at next close, price-only."""
    if not math.isfinite(cost_bps) or cost_bps < 0:
        raise ValueError("Invalid cost")
    analyze(rows)
    p = [float(r["close"]) for r in rows]
    equity, peak, dd, position, trades = 1.0, 1.0, 0.0, 0, 0
    for i in range(20,len(p)):
        equity *= 1 + position*(p[i]/p[i-1]-1)
        target = int(p[i-1] > statistics.mean(p[i-20:i]))
        if target != position:
            equity *= 1-cost_bps/10000
            trades += 1
        position = target
        peak = max(peak,equity)
        dd = min(dd,equity/peak-1)
    return {"net_price_return":equity-1,"max_drawdown":dd,"transactions":trades,
            "cost_bps_per_transaction":cost_bps,"open_position":position,
            "benchmark_price_return":p[-1]/p[19]-1,"evaluation_start":rows[19]["begin"]}

def main():
    parser = argparse.ArgumentParser(description="MOEX research, no orders")
    parser.add_argument("ticker")
    parser.add_argument("--start", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--end", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--market", choices=["shares","bonds"], default="shares")
    parser.add_argument("--board", default="TQBR")
    parser.add_argument("--cost-bps", type=float, default=10)
    args = parser.parse_args()
    if args.start >= args.end or args.end >= dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date():
        parser.error("Use a past completed date range")
    if args.market == "bonds" and args.board == "TQBR":
        parser.error("Specify the bond board explicitly")
    rows, source = candles(args.ticker.upper(), args.start, args.end, args.market, args.board)
    result = {"ticker":args.ticker.upper(),"market":args.market,"board":args.board,
              "source":source,"requested_start":str(args.start),"requested_end":str(args.end),
              "retrieved_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
              "metrics":analyze(rows),"backtest":backtest(rows,args.cost_bps) if args.market=="shares" else None,
              "limitations":["Raw prices; no dividends, splits, coupons or accrued interest adjustment",
                "Historical data may be incomplete; no live quotes or orders",
                "Backtest illustrative, no out-of-sample validation, liquidity or lot simulation",
                "Bond prices may be percentages of face value; not ruble valuations"]}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))

if __name__ == "__main__":
    main()
