"""Command-line entry point for read-only MOEX research."""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from urllib.request import urlopen

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from moex import iss, report
from moex.backtest import analyze, backtest, validate_cost
from moex.coverage import history_sessions
from moex.instruments import instrument


def candles(ticker, start, end, market="shares", board="TQBR"):
    return iss.candles(ticker, start, end, market, board, opener=urlopen)


def main(argv=None):
    parser = argparse.ArgumentParser(description="MOEX research, no orders")
    parser.add_argument("ticker")
    parser.add_argument("--start", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--end", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--market", choices=["shares", "bonds"], default="shares")
    parser.add_argument("--board", default="TQBR")
    parser.add_argument("--cost-bps", type=float, default=10)
    parser.add_argument("--holdout-start", type=dt.date.fromisoformat)
    parser.add_argument("--calendar", type=Path, help="Optional sourced board trading calendar JSON")
    snapshots = parser.add_mutually_exclusive_group()
    snapshots.add_argument("--snapshot-out", type=Path, help="Save a reproducible input JSON")
    snapshots.add_argument("--snapshot-in", type=Path, help="Replay a previously saved input JSON")
    parser.add_argument("--committee-model", help="Opt in to three OpenAI Responses API calls with this model")
    args = parser.parse_args(argv)

    ticker, market, board = args.ticker.upper(), args.market, args.board.upper()
    try:
        start, end = iss.completed_range(args.start, args.end)
        iss.security_path(ticker, market, board)
        validate_cost(args.cost_bps)
        if market == "bonds" and board == "TQBR":
            raise ValueError("Specify the bond board explicitly")
        if args.holdout_start and not start < args.holdout_start <= end:
            raise ValueError("Holdout start must be after the start and within the requested date range")
        if args.snapshot_in and args.calendar:
            raise ValueError("Snapshot replay uses the calendar saved with the input data")
        request = {
            "ticker": ticker, "engine": "stock", "market": market, "board": board,
            "from": start.isoformat(), "till": end.isoformat(), "interval": 24,
        }
        if args.snapshot_in:
            data = report.load_snapshot(args.snapshot_in, request)
        else:
            calendar = report.read_calendar(args.calendar, request) if args.calendar else None
            rows, source = candles(ticker, start, end, market, board)
            metadata = instrument(ticker, market, board)
            try:
                history = history_sessions(ticker, market, board, start, end)
            except iss.ISSError as exc:
                history = {"error": str(exc)}
            data = report.snapshot(request, rows, source, metadata, history, calendar)
        result = report.build_report(data, args.cost_bps, args.holdout_start)
        if args.snapshot_out:
            report.save_snapshot(args.snapshot_out, data)
        if args.committee_model:
            from moex.committee import review

            result["committee"] = review(result, args.committee_model)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"MOEX research: {exc}\n")


if __name__ == "__main__":
    main()
