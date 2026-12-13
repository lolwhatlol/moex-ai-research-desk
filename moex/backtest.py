"""Price-only descriptions and a deterministic next-close SMA20 simulation."""

import math
import statistics
from math import prod

WINDOW = 20


def _closes(rows):
    closes = [float(row["close"]) for row in rows]
    if len(closes) <= WINDOW or any(not math.isfinite(x) or x <= 0 for x in closes):
        raise ValueError("Need at least 21 valid positive closing prices")
    return closes


def _drawdown(factors):
    equity, peak, worst = 1.0, 1.0, 0.0
    for factor in factors:
        equity *= factor
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1)
    return worst


def analyze(rows):
    closes = _closes(rows)
    factors = [b / a for a, b in zip(closes, closes[1:])]
    return {
        "last_close": closes[-1],
        "price_return": closes[-1] / closes[0] - 1,
        "daily_volatility_20": statistics.stdev(x - 1 for x in factors[-WINDOW:]),
        "sma_20": statistics.mean(closes[-WINDOW:]),
        "max_price_drawdown": _drawdown(factors),
        "observations": len(closes),
        "first_bar": rows[0]["begin"],
        "last_bar": rows[-1]["begin"],
    }


def validate_cost(cost_bps):
    if not math.isfinite(cost_bps) or not 0 <= cost_bps < 10000:
        raise ValueError("Cost must be at least 0 and below 10000 bps")


def _period(rows, closes, factors, turnover, start, end, cost_bps):
    gross = factors[start - WINDOW:end - WINDOW]
    changes = turnover[start - WINDOW:end - WINDOW]
    net = [factor * (1 - trade * cost_bps / 10000) for factor, trade in zip(gross, changes)]
    doubled = (
        prod(factor * (1 - trade * 2 * cost_bps / 10000) for factor, trade in zip(gross, changes)) - 1
        if 2 * cost_bps < 10000 else None
    )
    return {
        "evaluation_start": rows[start - 1]["begin"],
        "evaluation_end": rows[end - 1]["begin"],
        "observations": len(gross),
        "gross_price_return": prod(gross) - 1,
        "net_price_return": prod(net) - 1,
        "max_drawdown": _drawdown(net),
        "transactions": sum(changes),
        "turnover": sum(changes),
        "benchmark_price_return": closes[end - 1] / closes[start - 1] - 1,
        "net_price_return_double_cost": doubled,
    }


def backtest(rows, cost_bps=10, *, holdout_start=None):
    """Signal at close t, fill at close t+1, earn returns after that fill."""
    validate_cost(cost_bps)
    closes = _closes(rows)
    factors, turnover, position = [], [], 0
    for i in range(WINDOW, len(closes)):
        factors.append(1 + position * (closes[i] / closes[i - 1] - 1))
        target = int(closes[i - 1] > statistics.mean(closes[i - WINDOW:i]))
        turnover.append(abs(target - position))
        position = target

    start = WINDOW
    if holdout_start is None:
        split = start + len(factors) * 7 // 10
    else:
        boundary = holdout_start.isoformat()
        split = next((i for i in range(start, len(rows)) if rows[i]["begin"][:10] >= boundary), len(rows))
    full = _period(rows, closes, factors, turnover, start, len(rows), cost_bps)
    holdout = (
        _period(rows, closes, factors, turnover, split, len(rows), cost_bps)
        if start < split < len(rows) else None
    )
    return {
        **full,
        "strategy": "SMA20 long/flat",
        "variants_tested": 1,
        "execution_lag_bars": 1,
        "cost_bps_per_transaction": cost_bps,
        "open_position": position,
        "full": full,
        "holdout": holdout,
        "holdout_status": "available" if holdout else "insufficient_data",
        "holdout_first_result_date": rows[split]["begin"][:10] if holdout else None,
        "holdout_rule": holdout_start.isoformat() if holdout_start else "last_30_percent",
        "holdout_position_carry": True,
    }
