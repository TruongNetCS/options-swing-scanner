import os
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
import requests
import pandas as pd

from datetime import (
    datetime,
    timedelta,
    timezone
)

from zoneinfo import ZoneInfo
from dotenv import load_dotenv

from config import ALPACA_HISTORY_DELAY_MINUTES, DAILY_BATCH_SIZE
from scan_controls import alpaca_get, next_page
from options_chain import get_market_session_close, get_recent_market_sessions


# ==========================================
# ENVIRONMENT
# ==========================================

load_dotenv()


ALPACA_API_KEY = os.getenv(
    "ALPACA_API_KEY"
)

ALPACA_SECRET_KEY = os.getenv(
    "ALPACA_SECRET_KEY"
)


ALPACA_DATA_URL = (
    "https://data.alpaca.markets"
)

DAILY_ALIGNMENT_LOOKBACK_SESSIONS = 60


def _daily_session_dates(df):
    if df is None or df.empty or "date" not in df.columns:
        return []

    parsed = pd.to_datetime(
        df["date"],
        errors="coerce"
    )

    return [
        value.date()
        for value in parsed
        if not pd.isna(value)
    ]


def validate_daily_session_alignment(
    stock_df,
    benchmark_df,
    lookback_sessions=DAILY_ALIGNMENT_LOOKBACK_SESSIONS
):
    """
    Validate a recent sequence of stock sessions against SPY.

    A latest-date comparison alone cannot detect an internal missing
    session, which would shift indicator and relative-strength windows.
    """

    stock_dates = _daily_session_dates(stock_df)
    benchmark_dates = _daily_session_dates(benchmark_df)

    if not stock_dates or not benchmark_dates:
        return {
            "status": "INVALID",
            "reason": "DAILY_SESSION_HISTORY_UNAVAILABLE",
            "expected_session": (
                benchmark_dates[-1].isoformat()
                if benchmark_dates else None
            ),
            "actual_session": (
                stock_dates[-1].isoformat()
                if stock_dates else None
            ),
            "expected_session_count": 0,
            "aligned_session_count": 0,
            "missing_sessions": [],
            "unexpected_sessions": []
        }

    expected_dates = benchmark_dates[-lookback_sessions:]
    expected_set = set(expected_dates)
    first_expected = expected_dates[0]
    last_expected = expected_dates[-1]
    actual_dates = [
        value
        for value in stock_dates
        if first_expected <= value <= last_expected
    ]
    actual_set = set(actual_dates)

    missing = sorted(expected_set - actual_set)
    unexpected = sorted(actual_set - expected_set)
    aligned_count = len(expected_set & actual_set)

    if stock_dates[-1] != benchmark_dates[-1]:
        status = "REJECTED"
        reason = "DAILY_SESSION_MISMATCH"
    elif missing:
        status = "REJECTED"
        reason = "DAILY_SESSION_GAPS"
    elif unexpected:
        status = "REJECTED"
        reason = "DAILY_UNEXPECTED_SESSIONS"
    else:
        status = "ALIGNED"
        reason = None

    return {
        "status": status,
        "reason": reason,
        "expected_session": benchmark_dates[-1].isoformat(),
        "actual_session": stock_dates[-1].isoformat(),
        "first_validated_session": first_expected.isoformat(),
        "expected_session_count": len(expected_dates),
        "aligned_session_count": aligned_count,
        "missing_sessions": [
            value.isoformat() for value in missing
        ],
        "unexpected_sessions": [
            value.isoformat() for value in unexpected
        ]
    }


def expected_completed_session(now_utc):
    """Walk back over weekends, holidays and sessions still awaiting delayed bars."""
    today = now_utc.astimezone(ZoneInfo("America/New_York")).date()
    for offset in range(15):
        session = today - timedelta(days=offset)
        if session.weekday() < 5 and is_daily_bar_complete(session, now_utc=now_utc):
            return session
    raise RuntimeError("No completed Alpaca session found")


def is_daily_bar_complete(
    session_date,
    now_utc=None,
    market_session_close=None,
    delay_minutes=ALPACA_HISTORY_DELAY_MINUTES
):
    """Use the official session close, including early closes."""

    now_utc = now_utc or datetime.now(timezone.utc)

    if market_session_close is None:
        market_session_close = get_market_session_close(
            session_date,
            allow_missing=True
        )

    if market_session_close is None:
        return False

    return now_utc >= (
        market_session_close
        + timedelta(minutes=delay_minutes)
    )


# ==========================================
# GET DAILY STOCK BARS
# ==========================================

CACHE_DIR = Path(__file__).with_name("daily_cache")
EASTERN = ZoneInfo("America/New_York")


def _validated_rows(rows):
    by_day = {}
    for row in rows:
        stamp = datetime.fromisoformat(row["t"])
        if stamp.tzinfo is None:
            raise ValueError("Missing daily bar timezone")
        day = stamp.astimezone(EASTERN).date()
        prices = [row[k] for k in ("o", "h", "l", "c", "v")]
        if (not all(type(n) in (int, float) and math.isfinite(n) and n > 0 for n in prices)
                or row["l"] > min(row["o"], row["c"]) or row["h"] < max(row["o"], row["c"])
                or day in by_day):
            raise ValueError("Invalid daily bar")
        by_day[day] = row
    return by_day


def _cache_path(symbol, days):
    # Hex makes even punctuation and Windows reserved names safe as filenames.
    return CACHE_DIR / f"{symbol.encode().hex()}-{days}.json"


def _load_daily(symbol, days):
    try:
        data = json.loads(_cache_path(symbol, days).read_text(encoding="utf-8"))
        if data["key"] != [symbol, "sip", "split", "1Day"]:
            return {}
        rows = _validated_rows(data["bars"])
        if len(rows) == days and data["session"] == max(rows).isoformat():
            return rows
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        pass
    return {}


def _save_daily(symbol, rows):
    path = _cache_path(symbol, len(rows))
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        payload = {"key": [symbol, "sip", "split", "1Day"],
                   "session": max(rows).isoformat(), "bars": list(rows.values())}
        temp = path.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
        temp.replace(path)
    except (OSError, ValueError) as error:
        print(f"{symbol}: Daily cache write failed ({type(error).__name__})")


def _fetch_daily(symbols, start, end):
    params = {"symbols": ",".join(symbols), "timeframe": "1Day",
              "start": start.isoformat(), "end": end.isoformat(),
              "adjustment": "split", "feed": "sip", "sort": "asc", "limit": 10000}
    headers = {"APCA-API-KEY-ID": ALPACA_API_KEY, "APCA-API-SECRET-KEY": ALPACA_SECRET_KEY}
    pages = {s: [] for s in symbols}
    seen = set()
    while True:
        response = alpaca_get(f"{ALPACA_DATA_URL}/v2/stocks/bars", params=params.copy(),
                              headers=headers, timeout=30)
        response.raise_for_status()
        data = response.json()
        bars = data.get("bars") if isinstance(data, dict) else None
        if not isinstance(bars, dict) or (seen and not any(bars.values())):
            raise ValueError("Missing daily page")
        for symbol, rows in bars.items():
            if symbol in pages and isinstance(rows, list):
                pages[symbol].extend(rows)
        token = next_page(data, seen)
        if token is None:
            return pages
        params["page_token"] = token


def _daily_frame(rows, sessions):
    df = pd.DataFrame([rows[day] for day in sessions]).rename(columns={
        "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume",
        "t": "timestamp", "vw": "vwap", "n": "trade_count"})
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, format="ISO8601")
    df["date"] = df["timestamp"].dt.tz_convert(EASTERN).dt.tz_localize(None)
    return df


def get_daily_batch(symbols, expected, now_utc, days=120, stats=None):
    """Use only complete, calendar-verified SIP histories. Never promote partial pages."""
    if not is_daily_bar_complete(expected, now_utc=now_utc):
        raise ValueError("Daily session not complete")
    sessions = get_recent_market_sessions(expected, count=days)
    if len(sessions) != days or sessions[-1] != expected:
        raise ValueError("Incomplete daily calendar")
    end = min(now_utc - timedelta(minutes=ALPACA_HISTORY_DELAY_MINUTES),
              datetime.combine(expected, datetime.max.time(), tzinfo=EASTERN))
    frames, cached = {}, {}
    counts = stats.daily if stats is not None else Counter()
    groups = defaultdict(list)
    for symbol in dict.fromkeys(symbols):
        rows = _load_daily(symbol, days)
        if tuple(sorted(rows)) == sessions:
            frames[symbol] = _daily_frame(rows, sessions)
            counts["reused"] += 1
            continue
        # Re-fetch the last shared session to detect split adjustments.
        overlap = max(rows) if rows else None
        if overlap in sessions and overlap < expected and all(d in rows for d in sessions if d <= overlap):
            cached[symbol] = rows
            groups[overlap].append(symbol)
        else:
            groups[sessions[0]].append(symbol)

    def download(batch, start):
        try:
            pages = _fetch_daily(batch, start, end)
        except (requests.RequestException, ValueError) as error:
            print(f"Daily batch incomplete ({type(error).__name__}) | {', '.join(batch)}")
            counts["excluded"] += len(batch)
            return
        reload_symbols = []
        for symbol in batch:
            try:
                fresh = _validated_rows(pages[symbol])
                if sorted(fresh) != [day for day in sessions if day >= start]:
                    raise ValueError("Missing or unexpected sessions")
                if start != sessions[0]:
                    prior = cached[symbol]
                    if any(prior[start][key] != fresh[start][key] for key in ("o", "h", "l", "c", "v")):
                        reload_symbols.append(symbol)
                        continue
                    fresh = prior | fresh
                rows = {day: fresh[day] for day in sessions}
                frames[symbol] = _daily_frame(rows, sessions)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                print(f"{symbol}: Incomplete daily history, excluded")
                counts["excluded"] += 1
                continue
            counts["full" if start == sessions[0] else "updated"] += 1
            _save_daily(symbol, rows)
        if reload_symbols:
            download(reload_symbols, sessions[0])

    size = max(1, DAILY_BATCH_SIZE)
    for start, group in groups.items():
        for index in range(0, len(group), size):
            download(group[index:index + size], start)
    return frames


def get_daily_bars(ticker, days=120):
    """Standalone single-symbol entry point using the same session checks."""
    now = datetime.now(timezone.utc)
    return get_daily_batch([ticker], expected_completed_session(now), now, days).get(ticker)


if __name__ == "__main__":

    df = get_daily_bars(
        "NVDA"
    )


    if df is None:

        print(
            "No data returned."
        )


    else:

        print()
        print(
            df.tail()
        )
