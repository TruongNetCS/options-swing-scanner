import os
import requests
import pandas as pd

from datetime import (
    datetime,
    timedelta,
    timezone
)

from zoneinfo import ZoneInfo
from dotenv import load_dotenv

from options_chain import get_market_session_close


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
DAILY_BAR_DELAY_MINUTES = 16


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


def is_daily_bar_complete(
    session_date,
    now_utc=None,
    market_session_close=None,
    delay_minutes=DAILY_BAR_DELAY_MINUTES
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

def get_daily_bars(
    ticker,
    days=120
):
    """
    Fetch split-adjusted daily stock bars
    from Alpaca's SIP historical feed.

    The scanner is designed to run after
    market close.

    On free Alpaca access, SIP historical
    data must be at least 15 minutes old,
    so the request ends 16 minutes before
    the current time.

    Returns the same main column names used
    by the rest of the scanner:
        open
        high
        low
        close
        volume
        timestamp
        date
    """

    # ======================================
    # VALIDATE API KEYS
    # ======================================

    if (
        not ALPACA_API_KEY
        or not ALPACA_SECRET_KEY
    ):

        raise RuntimeError(
            "Alpaca API keys not found "
            "in .env"
        )


    # ======================================
    # DATE RANGE
    # ======================================

    now_et = datetime.now(
        ZoneInfo(
            "America/New_York"
        )
    )


    # Go farther back than requested because
    # weekends and holidays do not have bars.
    start_date = (
        now_et.date()
        - timedelta(
            days=days * 2
        )
    )


    # Free historical SIP access is delayed.
    # End safely outside the 15-minute window.
    safe_end = (
        datetime.now(
            timezone.utc
        )
        - timedelta(
            minutes=16
        )
    )


    # ======================================
    # ALPACA REQUEST
    # ======================================

    url = (
        f"{ALPACA_DATA_URL}"
        f"/v2/stocks/{ticker}/bars"
    )


    headers = {

        "APCA-API-KEY-ID":
            ALPACA_API_KEY,

        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }


    params = {

        "timeframe":
            "1Day",

        "start":
            start_date.isoformat(),

        "end":
            safe_end.isoformat(),

        # Massive adjusted=true was being
        # used previously. Split adjustment
        # keeps historical prices useful for
        # technical analysis without dividend
        # back-adjustment.
        "adjustment":
            "split",

        # Consolidated US exchange data.
        "feed":
            "sip",

        "sort":
            "asc",

        "limit":
            10000
    }


    response = requests.get(
        url,
        params=params,
        headers=headers,
        timeout=30
    )


    # ======================================
    # HANDLE ERRORS
    # ======================================

    if response.status_code != 200:

        print(
            f"{ticker}: Alpaca daily-bar "
            f"request failed."
        )

        print(
            f"HTTP Status: "
            f"{response.status_code}"
        )

        try:

            print(
                "API Response:",
                response.json()
            )

        except Exception:

            print(
                "API Response:",
                response.text
            )


        response.raise_for_status()


    # ======================================
    # PARSE RESPONSE
    # ======================================

    data = response.json()


    results = data.get(
        "bars",
        []
    )


    if not results:

        print(
            f"{ticker}: "
            f"No Alpaca daily bars returned."
        )

        return None


    # ======================================
    # DATAFRAME
    # ======================================

    df = pd.DataFrame(
        results
    )


    # Alpaca uses short OHLCV field names,
    # just like Massive did.
    df = df.rename(
        columns={

            "o": "open",

            "h": "high",

            "l": "low",

            "c": "close",

            "v": "volume",

            "t": "timestamp",

            "vw": "vwap",

            "n": "trade_count"
        }
    )


    # ======================================
    # VALIDATE REQUIRED COLUMNS
    # ======================================

    required_columns = [

        "open",

        "high",

        "low",

        "close",

        "volume",

        "timestamp"
    ]


    for column in required_columns:

        if column not in df.columns:

            raise RuntimeError(
                f"{ticker}: "
                f"Missing Alpaca column "
                f"{column}"
            )


    # ======================================
    # TIMESTAMP / DATE
    # ======================================

    df["timestamp"] = (
        pd.to_datetime(
            df["timestamp"],
            utc=True
        )
    )


    df["date"] = (
        df["timestamp"]
        .dt.tz_convert(
            "America/New_York"
        )
        .dt.tz_localize(
            None
        )
    )


    # ======================================
    # REMOVE POSSIBLE DUPLICATES
    # ======================================

    df = (
        df
        .drop_duplicates(
            subset=[
                "date"
            ],
            keep="last"
        )
        .sort_values(
            "date"
        )
        .reset_index(
            drop=True
        )
    )


    # ======================================
    # PROTECT AGAINST PARTIAL DAILY BAR
    # ======================================

    latest_date = (
        df.iloc[-1]["date"].date()
    )

    market_data_safe = True

    if latest_date == now_et.date():
        try:
            market_data_safe = is_daily_bar_complete(
                latest_date
            )
        except Exception as error:
            market_data_safe = False
            print(
                f"{ticker}: Could not verify the official "
                "session close; treating the current daily bar "
                f"as incomplete ({type(error).__name__})."
            )


    if (
        latest_date
        == now_et.date()
        and not market_data_safe
    ):

        print(
            f"{ticker}: "
            f"Removing incomplete current-day "
            f"daily bar."
        )


        df = df[
            df["date"].dt.date
            < now_et.date()
        ].copy()


    if df.empty:

        return None


    # ======================================
    # KEEP REQUESTED HISTORY
    # ======================================

    df = (
        df.tail(
            days
        )
        .reset_index(
            drop=True
        )
    )


    # ======================================
    # DIAGNOSTIC CHECK
    # ======================================

    latest = df.iloc[-1]


    print(
        f"{ticker}: "
        f"Latest daily bar "
        f"{latest['date'].date()} | "
        f"Close "
        f"${latest['close']:.2f}"
    )


    return df


# ==========================================
# DIRECT TEST
# ==========================================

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
