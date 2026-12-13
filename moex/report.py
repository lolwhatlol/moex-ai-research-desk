"""Versioned input snapshots and deterministic research reports."""

import datetime as dt
import hashlib
import json
import statistics
import tempfile
from pathlib import Path

from .backtest import WINDOW, analyze, backtest
from .coverage import USABLE_COVERAGE, compare
from .iss import validate_bars

VERSION = 1


def _digest(payload):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def read_calendar(path, request):
    calendar = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(calendar, dict) or not all(
        calendar.get(k) == request[k] for k in ("market", "board", "from", "till")
    ):
        raise ValueError("Calendar must match the requested market, board and date range")
    source, sessions = calendar.get("source"), calendar.get("sessions")
    if not isinstance(source, str) or not source.strip() or not isinstance(sessions, list) or not sessions:
        raise ValueError("Calendar must contain a source and a non-empty list of sessions")
    if not all(
        isinstance(day, str) and dt.date.fromisoformat(day).isoformat() == day
        and request["from"] <= day <= request["till"]
        for day in sessions
    ) or sessions != sorted(set(sessions)):
        raise ValueError("Calendar dates must be unique, sorted and inside the requested dates")
    return calendar


def snapshot(request, rows, source, instrument, history, calendar):
    payload = {
        "snapshot_version": VERSION,
        "request": request,
        "source": source,
        "retrieved_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "instrument": instrument,
        "history": history,
        "calendar": calendar,
        "candles": rows,
    }
    return {**payload, "sha256": _digest(payload)}


def save_snapshot(path, payload):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temp = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def load_snapshot(path, request):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Invalid snapshot")
    digest = data.pop("sha256", None)
    if data.get("snapshot_version") != VERSION or digest != _digest(data):
        raise ValueError("Invalid snapshot version or checksum")
    if data.get("request") != request:
        raise ValueError("Snapshot request does not match ticker, market, board or dates")
    if not data.get("candles"):
        raise ValueError("Empty snapshot")
    validate_bars(data["candles"], dt.date.fromisoformat(request["from"]), dt.date.fromisoformat(request["till"]))
    return {**data, "sha256": digest}


def build_report(data, cost, holdout_start):
    rows, request = data["candles"], data["request"]
    coverage = compare(rows, data["history"], data["calendar"])
    metrics = analyze(rows) if len(rows) > WINDOW else None
    if metrics is not None:
        metrics["median_turnover_20"] = statistics.median(row["value"] for row in rows[-WINDOW:])
    outcome = None
    if request["market"] == "bonds":
        backtest_status = "unsupported_market"
    elif coverage["status"] not in USABLE_COVERAGE:
        backtest_status = "unverified_coverage"
    elif metrics is None:
        backtest_status = "insufficient_data"
    else:
        outcome = backtest(rows, cost, holdout_start=holdout_start)
        backtest_status = outcome["holdout_status"]

    limitations = [
        "Свечи ISS содержат цены без поправок на корпоративные действия.",
        "Ценовая доходность учитывает изменение цены. Полная доходность также учитывает выплаты и корпоративные действия и здесь не рассчитывается.",
        "ISS history сверяется по дате торговых итогов для этой бумаги и режима. Бэктест использует календарную последовательность свечей.",
        "Волатильность рассчитана по соседним наблюдениям. При пропуске даты интервал может превышать одну сессию.",
        "Издержки условны. Налоги, лоты, проскальзывание и рыночное воздействие не смоделированы.",
    ]
    if request["market"] == "bonds":
        limitations.append("Единица котировки облигации требует проверки. Рублёвая стоимость, НКД, купоны и доходность не рассчитаны.")
    if holdout_start is None:
        limitations.append("Последние 30% периода выделены ретроспективно. Для заранее фиксируемой границы укажите --holdout-start.")
    if coverage.get("weekend_candle_dates_without_separate_history_rows"):
        limitations.append(
            "Свечи субботы и воскресенья с положительным объёмом выделены отдельно, если ISS history "
            "показывает более поздний торговый день и не содержит собственной строки для этой даты. "
            "Это согласуется с порядком учёта ДСВД. Точное расписание каждой такой сессии проверяется по календарю."
        )
    return {
        "schema_version": VERSION,
        "ticker": request["ticker"],
        "market": request["market"],
        "board": request["board"],
        "source": data["source"],
        "request": request,
        "requested_start": request["from"],
        "requested_end": request["till"],
        "retrieved_at_utc": data["retrieved_at_utc"],
        "snapshot_sha256": data["sha256"],
        "instrument": data["instrument"],
        "coverage": coverage,
        "metrics": metrics,
        "metrics_status": "available" if metrics is not None else "insufficient_data",
        "return_basis": {"price": "raw_unadjusted", "total": "unavailable"},
        "backtest": outcome,
        "backtest_status": backtest_status,
        "limitations": limitations,
        "research": {
            "evidence_status": "illustrative" if backtest_status == "available" else "insufficient_data",
            "observations": ["Идентичность бумаги и покрытие ряда приведены в полях instrument и coverage."],
            "calculations": [key for key, value in (("metrics", metrics), ("backtest", outcome)) if value is not None],
            "hypotheses": ["Проверяемая гипотеза — правило SMA20 long/flat улучшает ценовую доходность после издержек относительно покупки и удержания."] if request["market"] == "shares" else [],
            "counterarguments": ["Часть изменений сырых цен может объясняться корпоративными действиями."],
            "missing_evidence": ["Проверка корпоративных действий, полная доходность и анализ ликвидности с учётом размера сделки."],
        },
    }
