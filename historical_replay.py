import json
import math
import tempfile

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path


VALIDATION_SIGNAL_FILE = Path(__file__).with_name(
    "validation_signals.json"
)

ENTRY_PLAN_MAX_WAIT_SESSIONS = 5
ENTRY_PLAN_MAX_HOLDING_SESSIONS = 20


class SignalHistoryError(Exception):
    """History cannot safely be loaded or replaced."""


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


TERMINAL_STATUSES = {
    "TARGET_2_REACHED", "STOP_REACHED", "TIME_EXIT", "ENTRY_EXPIRED", "FAILED_BEFORE_ENTRY"
}
MARKET_ZONE = ZoneInfo("America/New_York")


def _first_observable_date(signal, generated):
    # Actual trading dates come from the completed SPY sessions or supplied bars.
    earliest = generated + timedelta(days=1)
    stamp = signal.get("scan_as_of_utc")
    if stamp is None:
        return earliest
    observed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    if observed.tzinfo is None:
        raise ValueError("Replay requires a timezone-aware observation.")
    local = observed.astimezone(MARKET_ZONE)
    day = local.date()
    if local.time() >= time(9, 30):
        day += timedelta(days=1)
    return max(earliest, day)


def _observation_bars(signal, bars, generated, current, sessions, window):
    earliest = _first_observable_date(signal, generated)
    records = _records_from_bars(bars)
    future = [bar for bar in records if earliest <= bar["date"] <= current][:window]
    if earliest > current:
        return []
    while earliest.weekday() >= 5:
        earliest += timedelta(days=1)
    if sessions is not None:
        calendar = sorted({_normalize_date(day) for day in sessions})
        if not calendar or earliest < calendar[0]:
            return None
        expected = [day for day in calendar if earliest <= day <= current][:window]
        if [bar["date"] for bar in future] != expected:
            return None
    elif future:
        # Without the benchmark calendar, refuse a missing leading weekday.
        if future[0]["date"] != earliest:
            return None
    return future


def _stop_hit(direction, bar, stop):
    return bar["low"] <= stop if direction == "BULLISH" else bar["high"] >= stop


def _target_hit(direction, bar, target):
    return bar["high"] >= target if direction == "BULLISH" else bar["low"] <= target


def _range_hit(bar, low, high):
    return bar["high"] >= low and bar["low"] <= high


def _entry_bounds(signal):
    entry = float(signal["entry_reference"])
    low = float(signal.get("entry_range_low", entry))
    high = float(signal.get("entry_range_high", entry))
    if not all(math.isfinite(value) and value > 0 for value in (low, high)):
        raise ValueError("Replay requires finite positive entry bounds.")
    return sorted((low, high))


def _plan_levels(signal):
    direction = signal.get("trend")
    if direction not in {"BULLISH", "BEARISH"}:
        raise ValueError("Replay requires BULLISH or BEARISH direction.")
    entry = float(signal["entry_reference"])
    stop = float(signal["stop"])
    target_1 = float(signal["target_1"])
    target_2 = float(signal["target_2"])
    if (
        not all(math.isfinite(value) and value > 0 for value in (entry, stop, target_1, target_2))
        or (direction == "BULLISH" and not stop < entry < target_1 <= target_2)
        or (direction == "BEARISH" and not stop > entry > target_1 >= target_2)
    ):
        raise ValueError("Replay requires valid entry, stop, and target levels.")
    _entry_bounds(signal)
    return entry, stop, target_1, target_2


def _observe_entry(signal, bars, max_wait):
    """Share range-entry and expiry rules between lifecycle and replay."""

    low, high = _entry_bounds(signal)
    stop = float(signal["stop"])

    for index, bar in enumerate(bars[:max_wait]):
        if _range_hit(bar, low, high):
            return {"status": "ENTERED", "index": index, "wait_sessions": index + 1}
        if _stop_hit(signal["trend"], bar, stop):
            return {
                "status": "FAILED_BEFORE_ENTRY",
                "index": None,
                "wait_sessions": index + 1,
                "event_date": bar["date"].isoformat()
            }

    return {
        "status": "ENTRY_EXPIRED" if len(bars) >= max_wait else "WAITING",
        "index": None,
        "wait_sessions": min(len(bars), max_wait)
    }


def evaluate_saved_plan_lifecycle(
    signal,
    bars,
    current_session=None,
    max_entry_wait_sessions=ENTRY_PLAN_MAX_WAIT_SESSIONS,
    max_holding_sessions=ENTRY_PLAN_MAX_HOLDING_SESSIONS,
    session_dates=None
):
    """Evaluate a saved entry range against later completed daily bars."""

    try:
        generated_session = _normalize_date(
            signal.get("entry_plan_generated_session")
            or signal.get("market_session_date")
        )
        current_session = _normalize_date(
            current_session or datetime.now(timezone.utc)
        )
    except (TypeError, ValueError):
        return {
            "status": "INVALID",
            "entry_reached": False,
            "last_evaluated_session": None
        }

    try:
        _, stop, target_1, target_2 = _plan_levels(signal)
        if max_entry_wait_sessions < 1 or max_holding_sessions < 1:
            raise ValueError("Replay session limits must be positive.")
    except (KeyError, TypeError, ValueError):
        return {
            "status": "INVALID",
            "entry_reached": False,
            "last_evaluated_session": current_session.isoformat()
        }

    try:
        future_bars = _observation_bars(
            signal, bars, generated_session, current_session, session_dates,
            max_entry_wait_sessions + max_holding_sessions - 1
        )
    except (ValueError, TypeError, KeyError, OverflowError):
        future_bars = None
    if future_bars is None:
        return {"status": "INSUFFICIENT_HISTORY", "entry_reached": None,
                "last_evaluated_session": None}

    observation = _observe_entry(signal, future_bars, max_entry_wait_sessions)
    entry_index = observation["index"]

    if entry_index is None:
        result = {
            "status": observation["status"],
            "entry_reached": False,
            "entry_wait_sessions": observation["wait_sessions"],
            "last_evaluated_session": current_session.isoformat()
        }
        if "event_date" in observation:
            result["event_date"] = observation["event_date"]
        return result

    holding_bars = future_bars[
        entry_index:entry_index + max_holding_sessions
    ]
    entry_date = holding_bars[0]["date"].isoformat()
    target_1_date = None

    for holding_index, bar in enumerate(holding_bars):
        stop_hit = _stop_hit(signal["trend"], bar, stop)
        target_1_hit = _target_hit(signal["trend"], bar, target_1)
        target_2_hit = _target_hit(signal["trend"], bar, target_2)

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
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (UnicodeError, json.JSONDecodeError) as error:
        raise SignalHistoryError("VALIDATION_HISTORY_INVALID") from error
    except OSError as error:
        raise SignalHistoryError("VALIDATION_HISTORY_READ_FAILED") from error

    if not isinstance(loaded, dict):
        raise SignalHistoryError("VALIDATION_HISTORY_INVALID")
    for record in loaded.values():
        if not isinstance(record, dict):
            raise SignalHistoryError("VALIDATION_HISTORY_INVALID")
        if not isinstance(record.get("ticker"), str) or not record["ticker"]:
            raise SignalHistoryError("VALIDATION_HISTORY_INVALID")
        if not isinstance(record.get("lifecycle", {}), dict):
            raise SignalHistoryError("VALIDATION_HISTORY_INVALID")
        try:
            _normalize_date(
                record.get("entry_plan_generated_session")
                or record.get("market_session_date")
            )
        except (TypeError, ValueError) as error:
            raise SignalHistoryError("VALIDATION_HISTORY_INVALID") from error
    return loaded


def _save_signal_records(records, path):
    path = Path(path)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=path.name + ".", suffix=".tmp", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(records, temporary_file, indent=2, ensure_ascii=False, sort_keys=True)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def reconcile_saved_signals(
    bars_by_ticker,
    current_session,
    path=VALIDATION_SIGNAL_FILE,
    session_dates=None
):
    """Persist lifecycle changes for plans from earlier sessions."""

    try:
        records = _load_signal_records(path)
    except SignalHistoryError as error:
        return {
            "status": "UNAVAILABLE", "reason": str(error),
            "updates": [], "latest_by_ticker": {}, "total_count": None
        }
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
        if previous.get("status") in TERMINAL_STATUSES:
            lifecycle = previous
            # Preserve legacy outcomes but flag observations with partial first bars.
            try:
                earliest = _first_observable_date(signal, generated_session)
                observed = previous.get("entry_date") or previous.get("event_date")
                if observed and _normalize_date(observed) < earliest:
                    signal["history_warning"] = "EVENT_BEFORE_ELIGIBLE_SESSION"
                elif earliest > generated_session + timedelta(days=1):
                    stamp = datetime.fromisoformat(signal["scan_as_of_utc"].replace("Z", "+00:00"))
                    local = stamp.astimezone(MARKET_ZONE)
                    if local.weekday() < 5 and local.time() >= time(9, 30):
                        signal["history_warning"] = "REVIEW_INTRADAY_OBSERVATION"
            except (ValueError, TypeError, OverflowError):
                signal["history_warning"] = "INVALID_OBSERVATION_TIME"
        else:
            lifecycle = evaluate_saved_plan_lifecycle(
                signal, bars, current_session=current_session, session_dates=session_dates
            )
            if lifecycle["status"] == "INSUFFICIENT_HISTORY":
                signal["history_warning"] = "INSUFFICIENT_HISTORY"
            else:
                signal.pop("history_warning", None)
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
        try:
            _save_signal_records(records, path)
        except (OSError, UnicodeError):
            return {
                "status": "FAILED", "reason": "VALIDATION_HISTORY_WRITE_FAILED",
                "updates": updates, "latest_by_ticker": latest_by_ticker,
                "total_count": len(records)
            }

    return {
        "status": "UPDATED" if updates else "UNCHANGED",
        "warnings": [
            f"{record['ticker']} {plan_id} {record['history_warning']}"
            for plan_id, record in records.items() if record.get("history_warning")
        ],
        "updates": updates,
        "latest_by_ticker": latest_by_ticker,
        "total_count": len(records)
    }


def _target_result(direction, entry, stop, target, bars, max_holding_sessions):
    risk = abs(entry - stop)

    for offset, bar in enumerate(bars):
        stop_hit = _stop_hit(direction, bar, stop)
        target_hit = _target_hit(direction, bar, target)

        # Daily bars do not reveal intraday ordering. A same-bar
        # collision is therefore resolved stop-first to avoid an
        # optimistic validation result.
        if stop_hit:
            # Opening gaps only apply once the position existed on a prior bar.
            # The entry bar retains the conservative stop-first assumption.
            exit_price = stop
            if offset > 0:
                exit_price = (
                    min(stop, bar["open"])
                    if direction == "BULLISH"
                    else max(stop, bar["open"])
                )
            direction_multiplier = 1 if direction == "BULLISH" else -1
            return {
                "outcome": "STOP",
                "r_multiple": round((exit_price - entry) * direction_multiplier / risk, 2),
                "exit_price": exit_price,
                "gap_exit": exit_price != stop,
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

    if len(bars) < max_holding_sessions:
        return {
            "outcome": "OPEN", "r_multiple": None,
            "unrealized_r": round(open_r, 2),
            "sessions_after_entry": len(bars) - 1,
            "event_date": None,
            "as_of_session": last_bar["date"].isoformat(),
            "same_bar_collision": False
        }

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
    max_entry_wait_sessions=ENTRY_PLAN_MAX_WAIT_SESSIONS,
    max_holding_sessions=ENTRY_PLAN_MAX_HOLDING_SESSIONS,
    session_dates=None
):
    """
    Replay one saved trade plan without using its signal-day bar.

    T1 and T2 are evaluated independently against the same stop so
    no contract count or partial-exit assumption is introduced.
    Range overlap uses the saved risk reference as a conservative entry
    assumption. Gaps through stops use the adverse opening price; targets
    remain capped at the planned target price.
    """

    entry, stop, target_1, target_2 = _plan_levels(signal)
    direction = signal["trend"]

    generated_session = _normalize_date(
        signal.get("entry_plan_generated_session")
        or signal.get("market_session_date")
    )

    if max_entry_wait_sessions < 1 or max_holding_sessions < 1:
        raise ValueError("Replay session limits must be positive.")

    future_bars = _observation_bars(
        signal, bars, generated_session, date.max, session_dates,
        max_entry_wait_sessions + max_holding_sessions - 1
    )
    if future_bars is None:
        return {"status": "INSUFFICIENT_HISTORY", "generated_session": generated_session.isoformat(),
                "entry_date": None, "entry_wait_sessions": None, "target_1": None,
                "target_2": None, "scores": _score_snapshot(signal)}

    observation = _observe_entry(signal, future_bars, max_entry_wait_sessions)
    entry_offset = observation["index"]

    if entry_offset is None:
        return {
            "status": observation["status"],
            "generated_session": generated_session.isoformat(),
            "entry_date": None,
            "entry_wait_sessions": observation["wait_sessions"],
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
            direction, entry, stop, target_1, holding_bars, max_holding_sessions
        ),
        "target_2": _target_result(
            direction, entry, stop, target_2, holding_bars, max_holding_sessions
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
        "price": stock.get("price"),
        "entry_status": lifecycle.get("entry_status"),
        "entry_distance_pct": lifecycle.get("entry_distance_pct"),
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
    try:
        records = _load_signal_records(path)
    except SignalHistoryError as error:
        return {
            "status": "FAILED", "reason": str(error),
            "saved_count": 0, "total_count": None
        }

    original_count = len(records)

    saved_count = 0

    for stock in candidates:
        record = build_validation_signal(
            stock,
            scan_as_of_utc=scan_as_of_utc
        )
        plan_id = record.get("plan_id")

        if not plan_id or record.get("entry_reference") is None:
            continue

        if plan_id in records:
            continue

        records[plan_id] = record
        saved_count += 1

    try:
        _save_signal_records(records, path)
    except (OSError, UnicodeError):
        return {
            "status": "FAILED",
            "reason": "VALIDATION_HISTORY_WRITE_FAILED",
            "saved_count": 0,
            "total_count": original_count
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
        replay = replay_trade_plan(signal, bars, **kwargs)
        replay["actionability_status"] = signal.get("actionability_status")
        replay["integrity_status"] = signal.get("integrity_status")
        results.append(replay)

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
            if (result.get("status") == "INSUFFICIENT_HISTORY"
                    or result.get("integrity_status") == "FAIL"
                    or result.get("actionability_status") not in (None, "WATCH", "RECHECK_REQUIRED")):
                continue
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
                and result[target_key].get("outcome") in {"STOP", "TARGET", "TIME_EXIT"}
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
