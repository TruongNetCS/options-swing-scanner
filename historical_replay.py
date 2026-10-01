import json

from datetime import date, datetime, timezone
from pathlib import Path


VALIDATION_SIGNAL_FILE = Path(__file__).with_name(
    "validation_signals.json"
)

ENTRY_PLAN_MAX_WAIT_SESSIONS = 5
ENTRY_PLAN_MAX_HOLDING_SESSIONS = 20

TERMINAL_LIFECYCLE_STATUSES = {
    "FAILED_BEFORE_ENTRY",
    "ENTRY_EXPIRED",
    "STOP_REACHED",
    "TARGET_2_REACHED",
    "TIME_EXIT"
}


def _normalize_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _records_from_bars(bars):
    if hasattr(bars, "to_dict"):
        records = bars.to_dict("records")
    else:
        records = list(bars)

    normalized = []
    for record in records:
        normalized.append({
            "date": _normalize_date(
                record.get("date") or record.get("timestamp")
            ),
            "open": float(record["open"]),
            "high": float(record["high"]),
            "low": float(record["low"]),
            "close": float(record["close"])
        })

    return sorted(normalized, key=lambda item: item["date"])


def _level_hit(bar, level):
    return bar["low"] <= level <= bar["high"]


def _range_hit(bar, low, high):
    return bar["high"] >= low and bar["low"] <= high


def evaluate_saved_plan_lifecycle(
    signal,
    bars,
    current_session=None,
    max_entry_wait_sessions=ENTRY_PLAN_MAX_WAIT_SESSIONS,
    max_holding_sessions=ENTRY_PLAN_MAX_HOLDING_SESSIONS
):
    """Evaluate a saved entry range against later completed daily bars."""

    generated_session = _normalize_date(
        signal.get("entry_plan_generated_session")
        or signal.get("market_session_date")
    )
    current_session = _normalize_date(
        current_session or datetime.now(timezone.utc)
    )

    if generated_session is None or current_session is None:
        return {
            "status": "INVALID",
            "entry_reached": False,
            "last_evaluated_session": None
        }

    try:
        entry_reference = float(signal["entry_reference"])
        entry_low = float(
            signal.get("entry_range_low", entry_reference)
        )
        entry_high = float(
            signal.get("entry_range_high", entry_reference)
        )
        stop = float(signal["stop"])
        target_1 = float(signal["target_1"])
        target_2 = float(signal["target_2"])
    except (KeyError, TypeError, ValueError):
        return {
            "status": "INVALID",
            "entry_reached": False,
            "last_evaluated_session": current_session.isoformat()
        }

    if entry_low > entry_high:
        entry_low, entry_high = entry_high, entry_low

    future_bars = [
        bar
        for bar in _records_from_bars(bars)
        if generated_session < bar["date"] <= current_session
    ]

    entry_index = None

    for index, bar in enumerate(
        future_bars[:max_entry_wait_sessions]
    ):
        if _range_hit(bar, entry_low, entry_high):
            entry_index = index
            break

        invalidated_before_entry = (
            signal.get("trend") == "BULLISH"
            and bar["low"] <= stop
        ) or (
            signal.get("trend") == "BEARISH"
            and bar["high"] >= stop
        )

        if invalidated_before_entry:
            return {
                "status": "FAILED_BEFORE_ENTRY",
                "entry_reached": False,
                "event_date": bar["date"].isoformat(),
                "entry_wait_sessions": index + 1,
                "last_evaluated_session": current_session.isoformat()
            }

    if entry_index is None:
        status = (
            "ENTRY_EXPIRED"
            if len(future_bars) >= max_entry_wait_sessions
            else "WAITING"
        )
        return {
            "status": status,
            "entry_reached": False,
            "entry_wait_sessions": len(future_bars),
            "last_evaluated_session": current_session.isoformat()
        }

    holding_bars = future_bars[
        entry_index:entry_index + max_holding_sessions
    ]
    entry_date = holding_bars[0]["date"].isoformat()
    target_1_date = None

    for holding_index, bar in enumerate(holding_bars):
        stop_hit = _level_hit(bar, stop)
        target_1_hit = _level_hit(bar, target_1)
        target_2_hit = _level_hit(bar, target_2)

        if stop_hit:
            return {
                "status": "STOP_REACHED",
                "entry_reached": True,
                "entry_date": entry_date,
                "target_1_date": target_1_date,
                "event_date": bar["date"].isoformat(),
                "same_bar_collision": target_1_hit or target_2_hit,
                "holding_sessions": holding_index + 1,
                "last_evaluated_session": current_session.isoformat()
            }

        if target_1_hit and target_1_date is None:
            target_1_date = bar["date"].isoformat()

        if target_2_hit:
            return {
                "status": "TARGET_2_REACHED",
                "entry_reached": True,
                "entry_date": entry_date,
                "target_1_date": target_1_date,
                "event_date": bar["date"].isoformat(),
                "holding_sessions": holding_index + 1,
                "last_evaluated_session": current_session.isoformat()
            }

    if len(holding_bars) >= max_holding_sessions:
        status = "TIME_EXIT"
    elif target_1_date is not None:
        status = "TARGET_1_REACHED"
    else:
        status = "ENTRY_RANGE_REACHED"

    return {
        "status": status,
        "entry_reached": True,
        "entry_date": entry_date,
        "target_1_date": target_1_date,
        "holding_sessions": len(holding_bars),
        "last_evaluated_session": current_session.isoformat()
    }


def _load_signal_records(path):
    path = Path(path)
    if not path.exists():
        return {}

    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    return loaded if isinstance(loaded, dict) else {}


def _save_signal_records(records, path):
    path = Path(path)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(
            records,
            indent=2,
            ensure_ascii=False,
            sort_keys=True
        ),
        encoding="utf-8"
    )
    temporary_path.replace(path)


def reconcile_saved_signals(
    bars_by_ticker,
    current_session,
    path=VALIDATION_SIGNAL_FILE
):
    """Persist lifecycle changes for plans from earlier sessions."""

    records = _load_signal_records(path)
    updates = []
    latest_by_ticker = {}

    for plan_id, signal in records.items():
        ticker = signal.get("ticker")
        bars = bars_by_ticker.get(ticker)
        generated_session = _normalize_date(
            signal.get("entry_plan_generated_session")
            or signal.get("market_session_date")
        )

        if (
            bars is None
            or generated_session is None
            or generated_session >= _normalize_date(current_session)
        ):
            continue

        previous = signal.get("lifecycle", {}) or {}
        lifecycle = evaluate_saved_plan_lifecycle(
            signal,
            bars,
            current_session=current_session
        )
        signal["lifecycle"] = lifecycle

        if lifecycle.get("status") != previous.get("status", "WAITING"):
            updates.append({
                "plan_id": plan_id,
                "ticker": ticker,
                "generated_session": generated_session.isoformat(),
                **lifecycle
            })

        current_latest = latest_by_ticker.get(ticker)
        if (
            current_latest is None
            or generated_session
            > _normalize_date(current_latest["generated_session"])
        ):
            latest_by_ticker[ticker] = {
                "plan_id": plan_id,
                "generated_session": generated_session.isoformat(),
                **lifecycle
            }

    if records:
        _save_signal_records(records, path)

    return {
        "status": "UPDATED" if updates else "UNCHANGED",
        "updates": updates,
        "latest_by_ticker": latest_by_ticker,
        "total_count": len(records)
    }


def _target_result(direction, entry, stop, target, bars):
    risk = abs(entry - stop)

    for offset, bar in enumerate(bars):
        stop_hit = _level_hit(bar, stop)
        target_hit = _level_hit(bar, target)

        # Daily bars do not reveal intraday ordering. A same-bar
        # collision is therefore resolved stop-first to avoid an
        # optimistic validation result.
        if stop_hit:
            return {
                "outcome": "STOP",
                "r_multiple": -1.0,
                "sessions_after_entry": offset,
                "event_date": bar["date"].isoformat(),
                "same_bar_collision": target_hit
            }

        if target_hit:
            target_r = abs(target - entry) / risk
            return {
                "outcome": "TARGET",
                "r_multiple": round(target_r, 2),
                "sessions_after_entry": offset,
                "event_date": bar["date"].isoformat(),
                "same_bar_collision": False
            }

    last_bar = bars[-1]
    direction_multiplier = 1 if direction == "BULLISH" else -1
    open_r = (
        (last_bar["close"] - entry)
        * direction_multiplier
        / risk
    )

    return {
        "outcome": "TIME_EXIT",
        "r_multiple": round(open_r, 2),
        "sessions_after_entry": len(bars) - 1,
        "event_date": last_bar["date"].isoformat(),
        "same_bar_collision": False
    }


def replay_trade_plan(
    signal,
    bars,
    max_entry_wait_sessions=5,
    max_holding_sessions=20
):
    """
    Replay one saved trade plan without using its signal-day bar.

    T1 and T2 are evaluated independently against the same stop so
    no contract count or partial-exit assumption is introduced.
    """

    direction = signal.get("trend")
    if direction not in {"BULLISH", "BEARISH"}:
        raise ValueError("Replay requires BULLISH or BEARISH direction.")

    generated_session = _normalize_date(
        signal.get("entry_plan_generated_session")
        or signal.get("market_session_date")
    )

    entry = float(signal["entry_reference"])
    stop = float(signal["stop"])
    target_1 = float(signal["target_1"])
    target_2 = float(signal["target_2"])

    if entry <= 0 or abs(entry - stop) <= 0:
        raise ValueError("Replay requires valid entry and stop levels.")

    future_bars = [
        bar
        for bar in _records_from_bars(bars)
        if bar["date"] > generated_session
    ]

    entry_window = future_bars[:max_entry_wait_sessions]
    entry_offset = None

    for offset, bar in enumerate(entry_window):
        if _level_hit(bar, entry):
            entry_offset = offset
            break

        invalidated_before_entry = (
            direction == "BULLISH" and bar["low"] <= stop
        ) or (
            direction == "BEARISH" and bar["high"] >= stop
        )

        if invalidated_before_entry:
            return {
                "status": "FAILED_BEFORE_ENTRY",
                "generated_session": generated_session.isoformat(),
                "entry_date": None,
                "entry_wait_sessions": offset + 1,
                "target_1": None,
                "target_2": None,
                "scores": _score_snapshot(signal)
            }

    if entry_offset is None:
        return {
            "status": "ENTRY_EXPIRED",
            "generated_session": generated_session.isoformat(),
            "entry_date": None,
            "entry_wait_sessions": len(entry_window),
            "target_1": None,
            "target_2": None,
            "scores": _score_snapshot(signal)
        }

    holding_bars = future_bars[
        entry_offset:entry_offset + max_holding_sessions
    ]

    if not holding_bars:
        raise ValueError("No bars are available after the signal session.")

    return {
        "status": "ENTERED",
        "generated_session": generated_session.isoformat(),
        "entry_date": holding_bars[0]["date"].isoformat(),
        "entry_wait_sessions": entry_offset + 1,
        "entry_reference": entry,
        "stop": stop,
        "target_1": _target_result(
            direction, entry, stop, target_1, holding_bars
        ),
        "target_2": _target_result(
            direction, entry, stop, target_2, holding_bars
        ),
        "scores": _score_snapshot(signal)
    }


def _score_snapshot(signal):
    return {
        key: signal.get(key)
        for key in (
            "score",
            "catalyst_score",
            "final_score",
            "trade_quality"
        )
    }


def build_validation_signal(stock, scan_as_of_utc=None):
    """Create a small, analysis-only record suitable for later replay."""

    lifecycle = stock.get("entry_lifecycle", {}) or {}
    catalyst = stock.get("catalyst_analysis", {}) or {}
    market_regime = stock.get(
        "market_regime",
        {}
    ) or {}
    regime_benchmarks = market_regime.get(
        "benchmarks",
        {}
    ) or {}
    regime_volatility = market_regime.get(
        "volatility",
        {}
    ) or {}
    scan_as_of_utc = scan_as_of_utc or datetime.now(timezone.utc)

    if isinstance(scan_as_of_utc, datetime):
        if scan_as_of_utc.tzinfo is None:
            raise ValueError("scan_as_of_utc must be timezone-aware")
        scan_as_of = scan_as_of_utc.astimezone(
            timezone.utc
        ).isoformat().replace("+00:00", "Z")
    else:
        scan_as_of = str(scan_as_of_utc)

    return {
        "plan_id": lifecycle.get("plan_id"),
        "scan_as_of_utc": scan_as_of,
        "ticker": stock.get("ticker"),
        "trend": stock.get("trend"),
        "structure": stock.get("structure"),
        "market_session_date": str(
            stock.get("market_session_date")
        ),
        "entry_plan_generated_session": (
            lifecycle.get("generated_session")
            or str(stock.get("market_session_date"))
        ),
        "entry_method": stock.get("entry_method"),
        "entry_range_low": stock.get("entry_range_low"),
        "entry_range_high": stock.get("entry_range_high"),
        "entry_reference": stock.get("entry_reference"),
        "stop": stock.get("stop"),
        "target_1": stock.get("target_1"),
        "target_2": stock.get("target_2"),
        "score": stock.get("score"),
        "catalyst_score": catalyst.get("catalyst_score"),
        "final_score": stock.get("final_score"),
        "trade_quality": stock.get("trade_quality"),
        "market_regime_status":
            market_regime.get("status"),
        "market_regime":
            market_regime.get("regime"),
        "market_regime_confidence":
            market_regime.get("confidence"),
        "market_regime_score":
            market_regime.get("regime_score"),
        "market_regime_adjustment":
            stock.get(
                "market_regime_adjustment",
                0
            ),
        "market_regime_as_of_session":
            market_regime.get("as_of_session"),
        "market_regime_ruleset_version":
            market_regime.get(
                "ruleset_version"
            ),
        "market_volatility_context":
            regime_volatility.get("context"),
        "market_volatility_atr_pct":
            regime_volatility.get("atr_pct"),
        "market_volatility_percentile":
            regime_volatility.get(
                "atr_percentile"
            ),
        "market_regime_benchmarks": {
            symbol: (
                benchmark.get("vote")
                if isinstance(benchmark, dict)
                else None
            )
            for symbol, benchmark
            in regime_benchmarks.items()
        },
        "score_diagnostics": stock.get("score_diagnostics", {}),
        "integrity_status": (
            stock.get("data_integrity", {}) or {}
        ).get("status"),
        "actionability_status": (
            stock.get("actionability", {}) or {}
        ).get("status"),
        "lifecycle": {
            "status": "WAITING",
            "entry_reached": False,
            "last_evaluated_session": (
                lifecycle.get("generated_session")
                or str(stock.get("market_session_date"))
            )
        }
    }


def save_validation_signals(
    candidates,
    scan_as_of_utc=None,
    path=VALIDATION_SIGNAL_FILE
):
    """Atomically retain one latest record for each deterministic plan."""

    path = Path(path)
    records = _load_signal_records(path)

    saved_count = 0

    for stock in candidates:
        record = build_validation_signal(
            stock,
            scan_as_of_utc=scan_as_of_utc
        )
        plan_id = record.get("plan_id")

        if not plan_id or record.get("entry_reference") is None:
            continue

        existing_lifecycle = (
            records.get(plan_id, {}).get("lifecycle")
        )
        if existing_lifecycle:
            record["lifecycle"] = existing_lifecycle

        records[plan_id] = record
        saved_count += 1

    try:
        _save_signal_records(records, path)
    except OSError:
        try:
            path.with_suffix(".tmp").unlink(missing_ok=True)
        except OSError:
            pass
        return {
            "status": "FAILED",
            "saved_count": 0,
            "total_count": len(records)
        }

    return {
        "status": "SAVED",
        "saved_count": saved_count,
        "total_count": len(records)
    }


def replay_saved_signals(signal_records, bars_by_ticker, **kwargs):
    """Replay saved records when matching future bars are supplied."""

    if isinstance(signal_records, dict):
        signal_records = signal_records.values()

    results = []

    for signal in signal_records:
        ticker = signal.get("ticker")
        bars = bars_by_ticker.get(ticker)
        if bars is None:
            continue
        results.append(replay_trade_plan(signal, bars, **kwargs))

    return results


def summarize_replay_results(results, score_key="trade_quality"):
    """Compare score bands with deterministic T1/T2 replay outcomes."""

    bands = {
        "90-100": (90, 100),
        "80-89": (80, 89.9999),
        "70-79": (70, 79.9999),
        "BELOW_70": (float("-inf"), 69.9999)
    }

    summary = {}

    for label, (minimum, maximum) in bands.items():
        matching = []

        for result in results:
            score = (result.get("scores") or {}).get(score_key)
            if score is None:
                continue
            if minimum <= float(score) <= maximum:
                matching.append(result)

        entered = [
            result for result in matching
            if result.get("status") == "ENTERED"
        ]

        def target_stats(target_key):
            outcomes = [
                result[target_key]
                for result in entered
                if result.get(target_key)
            ]
            wins = sum(
                outcome["outcome"] == "TARGET"
                for outcome in outcomes
            )
            mean_r = (
                round(
                    sum(item["r_multiple"] for item in outcomes)
                    / len(outcomes),
                    2
                )
                if outcomes
                else None
            )
            return {
                "count": len(outcomes),
                "target_hit_rate_pct": (
                    round(wins / len(outcomes) * 100, 1)
                    if outcomes
                    else None
                ),
                "mean_r": mean_r
            }

        summary[label] = {
            "signals": len(matching),
            "entered": len(entered),
            "entry_rate_pct": (
                round(len(entered) / len(matching) * 100, 1)
                if matching
                else None
            ),
            "target_1": target_stats("target_1"),
            "target_2": target_stats("target_2")
        }

    return summary
