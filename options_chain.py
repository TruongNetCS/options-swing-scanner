import math
from scan_controls import alpaca_get, next_page
import os
import requests

from datetime import (
    date,
    datetime,
    timedelta,
    timezone
)

from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from config import ALPACA_HISTORY_DELAY_MINUTES


load_dotenv()


ALPACA_API_KEY = os.getenv(
    "ALPACA_API_KEY"
)

ALPACA_SECRET_KEY = os.getenv(
    "ALPACA_SECRET_KEY"
)


# ==========================================
# OPTION FILTER SETTINGS
# ==========================================

MIN_DTE = 21
MAX_DTE = 60

MIN_DELTA = 0.40
MAX_DELTA = 0.70

MAX_SPREAD_PERCENT = 15

MIN_OPEN_INTEREST = 100

OPEN_INTEREST_VALID_SESSION_COUNT = 2

OPEN_INTEREST_DIAGNOSTIC_SESSION_COUNT = 10

MAX_OPTION_QUOTE_LAG_MINUTES = 30

MAX_OPTION_CHAIN_CLOSE_LAG_MINUTES = 30

OPTION_QUOTE_FUTURE_TOLERANCE_MINUTES = 5

MARKET_TIMEZONE = ZoneInfo(
    "America/New_York"
)

ALPACA_TRADING_URL = (
    "https://paper-api.alpaca.markets"
)

OPTION_DATA_SOURCE = "ALPACA_INDICATIVE"

_market_session_close_cache = {}

_recent_market_sessions_cache = {}


# ==========================================
# OPTION QUOTE FRESHNESS
# ==========================================

def parse_option_quote_timestamp(
    value
):
    """
    Parse an Alpaca RFC-3339 quote timestamp.

    Return a timezone-aware UTC datetime, or
    None when the value is missing, malformed,
    or has no timezone information.
    """

    if not value:
        return None

    try:
        parsed = datetime.fromisoformat(
            str(value).replace(
                "Z",
                "+00:00"
            )
        )

    except (
        TypeError,
        ValueError
    ):
        return None

    if parsed.tzinfo is None:
        return None

    return parsed.astimezone(
        timezone.utc
    )


def normalize_market_session_date(
    value
):
    """
    Normalize a scanner market-session value
    to a date.
    """

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return date.fromisoformat(
            str(value)
        )

    except (
        TypeError,
        ValueError
    ) as error:
        raise ValueError(
            "Invalid option market-session date: "
            f"{value}"
        ) from error


def parse_market_session_close(
    session_date,
    close_value
):
    """
    Convert an Alpaca calendar close value to
    a timezone-aware UTC datetime.

    Alpaca calendar responses normally provide
    the close as local exchange time, such as
    16:00 or 13:00 on an early-close day.
    """

    expected_session = (
        normalize_market_session_date(
            session_date
        )
    )

    if isinstance(
        close_value,
        datetime
    ):
        parsed_close = close_value

    else:
        close_text = str(
            close_value
        ).strip()

        parsed_close = None

        try:
            parsed_close = datetime.fromisoformat(
                close_text.replace(
                    "Z",
                    "+00:00"
                )
            )

        except (
            TypeError,
            ValueError
        ):
            pass

        if parsed_close is None:

            for time_format in (
                "%H:%M",
                "%H:%M:%S"
            ):

                try:
                    local_time = datetime.strptime(
                        close_text,
                        time_format
                    ).time()

                    parsed_close = datetime.combine(
                        expected_session,
                        local_time,
                        tzinfo=MARKET_TIMEZONE
                    )

                    break

                except ValueError:
                    continue

    if parsed_close is None:
        raise ValueError(
            "Invalid market-session close: "
            f"{close_value}"
        )

    if parsed_close.tzinfo is None:
        parsed_close = parsed_close.replace(
            tzinfo=MARKET_TIMEZONE
        )

    parsed_close = parsed_close.astimezone(
        timezone.utc
    )

    close_session = (
        parsed_close
        .astimezone(
            MARKET_TIMEZONE
        )
        .date()
    )

    if close_session != expected_session:
        raise ValueError(
            "Market-session close date mismatch | "
            f"Close {close_session} | "
            f"Expected {expected_session}"
        )

    return parsed_close


def get_market_session_close(
    market_session_date,
    allow_missing=False
):
    """
    Retrieve the official Alpaca close for one
    trading session, including early closes.

    The result is cached in memory so a scanner
    run makes at most one calendar request for
    a shared market session.
    """

    session_date = (
        normalize_market_session_date(
            market_session_date
        )
    )

    if session_date in _market_session_close_cache:
        return _market_session_close_cache[
            session_date
        ]

    if (
        not ALPACA_API_KEY
        or not ALPACA_SECRET_KEY
    ):
        raise RuntimeError(
            "Alpaca API keys not found in .env"
        )

    url = (
        f"{ALPACA_TRADING_URL}"
        "/v2/calendar"
    )

    headers = {
        "APCA-API-KEY-ID":
            ALPACA_API_KEY,
        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }

    session_string = session_date.isoformat()

    response = alpaca_get(
        url,
        headers=headers,
        params={
            "start": session_string,
            "end": session_string,
            "date_type": "TRADING"
        },
        timeout=30
    )

    response.raise_for_status()

    calendar = response.json()

    if not isinstance(calendar, list):
        raise RuntimeError(
            "Alpaca market calendar returned "
            "an invalid response."
        )

    calendar_day = next(
        (
            item
            for item in calendar
            if isinstance(item, dict)
            and item.get("date")
            == session_string
        ),
        None
    )

    if calendar_day is None:

        if allow_missing:
            _market_session_close_cache[
                session_date
            ] = None

            return None

        raise RuntimeError(
            "Alpaca market calendar has no "
            f"session for {session_string}."
        )

    close_value = calendar_day.get(
        "close"
    )

    if not close_value:
        raise RuntimeError(
            "Alpaca market calendar is missing "
            f"the close for {session_string}."
        )

    session_close = parse_market_session_close(
        session_date,
        close_value
    )

    _market_session_close_cache[
        session_date
    ] = session_close

    return session_close


def evaluate_option_quote_freshness(
    snapshots,
    market_session_date,
    now_utc=None,
    max_lag_minutes=
    MAX_OPTION_QUOTE_LAG_MINUTES,
    market_session_close=None,
    max_chain_close_lag_minutes=
    MAX_OPTION_CHAIN_CLOSE_LAG_MINUTES
):
    """
    Validate option quote timestamps against
    the expected stock market session, that
    session's official close, and the newest
    valid quote in the returned chain.

    Session-close validation catches a whole
    chain that is uniformly old. Chain-relative
    lag then rejects individual lagging quotes.

    This remains valid for weekend scans because
    quote recency is measured against the expected
    trading session's close, not wall-clock age.
    """

    expected_session = (
        normalize_market_session_date(
            market_session_date
        )
    )

    if market_session_close is None:
        market_session_close = (
            get_market_session_close(
                expected_session
            )
        )

    session_close_utc = (
        parse_market_session_close(
            expected_session,
            market_session_close
        )
    )

    if now_utc is None:
        now_utc = datetime.now(
            timezone.utc
        )

    elif now_utc.tzinfo is None:
        raise ValueError(
            "now_utc must be timezone-aware"
        )

    else:
        now_utc = now_utc.astimezone(
            timezone.utc
        )

    if max_lag_minutes < 0:
        raise ValueError(
            "max_lag_minutes cannot be negative"
        )

    if max_chain_close_lag_minutes < 0:
        raise ValueError(
            "max_chain_close_lag_minutes "
            "cannot be negative"
        )

    future_limit = (
        now_utc
        + timedelta(
            minutes=
            OPTION_QUOTE_FUTURE_TOLERANCE_MINUTES
        )
    )

    quote_metadata = {}
    usable_timestamps = []

    freshness_counts = {
        "FRESH": 0,
        "MISSING": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "SESSION_MISMATCH": 0,
        "STALE": 0
    }

    for symbol, snapshot in snapshots.items():

        quote = snapshot.get(
            "latestQuote",
            {}
        ) or {}

        raw_timestamp = quote.get(
            "t"
        )

        if not raw_timestamp:
            quote_metadata[symbol] = {
                "status": "MISSING"
            }
            continue

        parsed_timestamp = (
            parse_option_quote_timestamp(
                raw_timestamp
            )
        )

        if parsed_timestamp is None:
            quote_metadata[symbol] = {
                "status": "MALFORMED",
                "quote_timestamp":
                    raw_timestamp
            }
            continue

        if parsed_timestamp > future_limit:
            quote_metadata[symbol] = {
                "status": "FUTURE",
                "quote_timestamp":
                    raw_timestamp
            }
            continue

        quote_metadata[symbol] = {
            "status": "PENDING",
            "quote_timestamp":
                raw_timestamp,
            "parsed_timestamp":
                parsed_timestamp
        }

        usable_timestamps.append(
            parsed_timestamp
        )

    if not usable_timestamps:

        for metadata in quote_metadata.values():
            freshness_counts[
                metadata["status"]
            ] += 1

        summary = {
            "status": "REJECTED",
            "reason": "NO_VALID_QUOTE_TIMESTAMPS",
            "source": OPTION_DATA_SOURCE,
            "expected_session":
                expected_session.isoformat(),
            "market_session_close":
                session_close_utc.isoformat(),
            "chain_latest_timestamp": None,
            "chain_close_lag_minutes": None,
            "max_chain_close_lag_minutes":
                max_chain_close_lag_minutes,
            "max_contract_lag_minutes":
                max_lag_minutes,
            "counts": freshness_counts
        }

        return (
            quote_metadata,
            freshness_counts,
            None,
            summary
        )

    chain_latest_timestamp = max(
        usable_timestamps
    )

    chain_session = (
        chain_latest_timestamp
        .astimezone(
            MARKET_TIMEZONE
        )
        .date()
    )

    raw_chain_close_lag_minutes = (
        (
            session_close_utc
            - chain_latest_timestamp
        ).total_seconds()
        / 60
    )

    chain_close_lag_minutes = max(
        raw_chain_close_lag_minutes,
        0
    )

    chain_session_mismatch = (
        chain_session
        != expected_session
    )

    chain_stale = (
        not chain_session_mismatch
        and chain_close_lag_minutes
        > max_chain_close_lag_minutes
    )

    for metadata in quote_metadata.values():

        status = metadata[
            "status"
        ]

        if status != "PENDING":
            freshness_counts[status] += 1
            continue

        parsed_timestamp = metadata.pop(
            "parsed_timestamp"
        )

        quote_session = (
            parsed_timestamp
            .astimezone(
                MARKET_TIMEZONE
            )
            .date()
        )

        quote_lag_minutes = (
            (
                chain_latest_timestamp
                - parsed_timestamp
            ).total_seconds()
            / 60
        )

        quote_close_lag_minutes = max(
            (
                (
                    session_close_utc
                    - parsed_timestamp
                ).total_seconds()
                / 60
            ),
            0
        )

        metadata[
            "quote_session_date"
        ] = quote_session.isoformat()

        metadata[
            "quote_lag_minutes"
        ] = round(
            quote_lag_minutes,
            2
        )

        metadata[
            "quote_close_lag_minutes"
        ] = round(
            quote_close_lag_minutes,
            2
        )

        if quote_session != expected_session:
            status = "SESSION_MISMATCH"

        elif chain_stale:
            status = "STALE"

        elif (
            quote_close_lag_minutes
            > max_chain_close_lag_minutes
        ):
            status = "STALE"

        elif quote_lag_minutes > max_lag_minutes:
            status = "STALE"

        else:
            status = "FRESH"

        metadata[
            "status"
        ] = status

        freshness_counts[status] += 1

    if chain_session_mismatch:
        overall_status = "REJECTED"
        reason = "CHAIN_SESSION_MISMATCH"

    elif chain_stale:
        overall_status = "REJECTED"
        reason = "CHAIN_STALE"

    elif freshness_counts["FRESH"] <= 0:
        overall_status = "REJECTED"
        reason = "NO_FRESH_QUOTES"

    else:
        overall_status = "FRESH"
        reason = None

    summary = {
        "status": overall_status,
        "reason": reason,
        "source": OPTION_DATA_SOURCE,
        "expected_session":
            expected_session.isoformat(),
        "market_session_close":
            session_close_utc.isoformat(),
        "chain_latest_timestamp":
            chain_latest_timestamp.isoformat(),
        "chain_close_lag_minutes": round(
            chain_close_lag_minutes,
            2
        ),
        "max_chain_close_lag_minutes":
            max_chain_close_lag_minutes,
        "max_contract_lag_minutes":
            max_lag_minutes,
        "counts": freshness_counts
    }

    return (
        quote_metadata,
        freshness_counts,
        chain_latest_timestamp,
        summary
    )


# ==========================================
# FETCH OPTION CHAIN
# ==========================================

def package_option_chain_result(
    contracts,
    freshness,
    include_freshness
):
    """
    Preserve the existing list return value
    unless the scanner requests diagnostics.
    """

    if include_freshness:
        return {
            "contracts": contracts,
            "freshness": freshness
        }

    return contracts


def unavailable_option_freshness(
    market_session_date,
    reason
):
    """
    Build a consistent diagnostic when option
    snapshots cannot be evaluated.
    """

    return {
        "status": "UNAVAILABLE",
        "reason": reason,
        "source": OPTION_DATA_SOURCE,
        "expected_session": str(
            market_session_date
        ),
        "market_session_close": None,
        "chain_latest_timestamp": None,
        "chain_close_lag_minutes": None,
        "max_chain_close_lag_minutes":
            MAX_OPTION_CHAIN_CLOSE_LAG_MINUTES,
        "max_contract_lag_minutes":
            MAX_OPTION_QUOTE_LAG_MINUTES,
        "counts": {
            "FRESH": 0,
            "MISSING": 0,
            "MALFORMED": 0,
            "FUTURE": 0,
            "SESSION_MISMATCH": 0,
            "STALE": 0
        },
        "liquidity": {
            "status": "UNAVAILABLE",
            "reason": reason,
            "minimum_open_interest": MIN_OPEN_INTEREST,
            "acceptable_open_interest_sessions": [],
            "open_interest_counts": {},
            "daily_volume_counts": {},
            "daily_volume_scoring_policy": "FRESH_ONLY",
            "score_normalizes_when_daily_volume_unavailable": True
        }
    }

def get_option_chain(
    ticker,
    stock_price,
    direction,
    market_session_date,
    include_freshness=False
):
    """
    Fetch option snapshots from Alpaca.

    BULLISH -> calls
    BEARISH -> puts

    By default, preserve the existing list
    return value. When include_freshness is
    True, return contracts plus chain-level
    freshness diagnostics for the scanner.
    """

    if direction == "BULLISH":
        contract_type = "call"

    elif direction == "BEARISH":
        contract_type = "put"

    else:
        freshness = unavailable_option_freshness(
            market_session_date,
            "UNSUPPORTED_DIRECTION"
        )

        return package_option_chain_result(
            [],
            freshness,
            include_freshness
        )


    today = datetime.now(
        MARKET_TIMEZONE
    ).date()

    market_session_close = (
        get_market_session_close(
            market_session_date
        )
    )

    min_expiration = (
        today
        + timedelta(days=MIN_DTE)
    )

    max_expiration = (
        today
        + timedelta(days=MAX_DTE)
    )


    # Search strikes within 25% of stock price

    min_strike = stock_price * 0.75

    max_strike = stock_price * 1.25


    url = (
        "https://data.alpaca.markets/"
        f"v1beta1/options/snapshots/{ticker}"
    )


    headers = {
        "APCA-API-KEY-ID":
            ALPACA_API_KEY,

        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }


    params = {
        "feed": "indicative",

        "type":
            contract_type,

        "expiration_date_gte":
            min_expiration.isoformat(),

        "expiration_date_lte":
            max_expiration.isoformat(),

        "strike_price_gte":
            round(min_strike, 2),

        "strike_price_lte":
            round(max_strike, 2),

        "limit": 1000
    }


    all_snapshots = {}
    seen_pages = set()

    page_token = None


    while True:

        if page_token:

            params[
                "page_token"
            ] = page_token


        response = alpaca_get(
            url,
            headers=headers,
            params=params,
            timeout=30
        )


        if response.status_code == 401:

            print(
                f"{ticker}: Alpaca API "
                f"credentials are invalid."
            )

            freshness = unavailable_option_freshness(
                market_session_date,
                "INVALID_CREDENTIALS"
            )

            return package_option_chain_result(
                [],
                freshness,
                include_freshness
            )


        if response.status_code == 403:

            print(
                f"{ticker}: Alpaca denied "
                f"option market-data access."
            )

            freshness = unavailable_option_freshness(
                market_session_date,
                "ACCESS_DENIED"
            )

            return package_option_chain_result(
                [],
                freshness,
                include_freshness
            )


        if response.status_code == 429:

            print(
                f"{ticker}: Alpaca rate limit hit."
            )

            freshness = unavailable_option_freshness(
                market_session_date,
                "RATE_LIMITED"
            )

            return package_option_chain_result(
                [],
                freshness,
                include_freshness
            )


        response.raise_for_status()


        data = response.json()


        snapshots = data.get("snapshots")
        if not isinstance(snapshots, dict) or (seen_pages and not snapshots):
            raise ValueError("Missing option snapshot page")


        all_snapshots.update(
            snapshots
        )


        page_token = next_page(data, seen_pages)


        if not page_token:
            break

    filter_result = (
        filter_option_contracts(
            all_snapshots,
            today,
            market_session_date,
            market_session_close=
                market_session_close,
            ticker=ticker,
            include_freshness=True
        )
    )

    filtered_options = filter_result[
        "contracts"
    ]

    freshness = filter_result[
        "freshness"
    ]

    # ==========================================
    # OPEN INTEREST
    # ==========================================

    open_interest_map = (
        get_open_interest_map(
            ticker=ticker,

            contract_type=
            contract_type,

            min_expiration=
            min_expiration,

            max_expiration=
            max_expiration,

            min_strike=
            min_strike,

            max_strike=
            max_strike
        )
    )

    known_oi_sessions = (
        get_recent_market_sessions(
            market_session_date,
            count=
                OPEN_INTEREST_DIAGNOSTIC_SESSION_COUNT
        )
    )

    acceptable_oi_sessions = known_oi_sessions[
        -OPEN_INTEREST_VALID_SESSION_COUNT:
    ]

    # ==========================================
    # DAILY VOLUME
    # ==========================================

    filtered_options = (
        add_liquidity_data(
            filtered_options,
            open_interest_map,
            market_session_date=
                market_session_date,
            acceptable_oi_sessions=
                acceptable_oi_sessions,
            known_market_sessions=
                known_oi_sessions
        )
    )

    filtered_options, liquidity = filter_options_by_liquidity(
        filtered_options,
        acceptable_oi_sessions=acceptable_oi_sessions
    )

    freshness["liquidity"] = liquidity

    oi_counts = liquidity["open_interest_counts"]
    volume_counts = liquidity["daily_volume_counts"]

    print(
        f"{ticker}: Option liquidity | "
        f"Fresh OI {oi_counts['FRESH']} | "
        f"Below minimum {oi_counts['BELOW_MINIMUM']} | "
        f"Stale {oi_counts['STALE']} | "
        f"Missing {oi_counts['MISSING']} | "
        f"Fresh daily volume {volume_counts['FRESH']} | "
        f"Volume unavailable {volume_counts['UNAVAILABLE']}"
    )

    oi_date_text = ", ".join(
        f"{value}: {count}"
        for value, count in sorted(
            liquidity.get(
                "open_interest_date_counts",
                {}
            ).items()
        )
    ) or "NONE"

    oi_age_text = ", ".join(
        f"{value} sessions: {count}"
        for value, count in sorted(
            liquidity.get(
                "open_interest_age_session_counts",
                {}
            ).items()
        )
    ) or "NONE"

    print(
        f"{ticker}: OI provenance | "
        f"Dates {oi_date_text} | "
        f"Ages {oi_age_text} | "
        "State "
        f"{liquidity.get('freshness_state', 'UNKNOWN')}"
    )

    return package_option_chain_result(
        filtered_options,
        freshness,
        include_freshness
    )


# ==========================================
# PARSE OPTION SYMBOL
# ==========================================

def parse_option_symbol(symbol):
    """
    Parse OCC-style option symbol.

    Example:

    MSFT260925C00500000
    """

    try:

        # Find where date begins
        index = 0

        while (
            index < len(symbol)
            and not symbol[index].isdigit()
        ):
            index += 1


        root = symbol[:index]

        date_string = symbol[
            index:index + 6
        ]

        option_type = symbol[
            index + 6
        ]

        strike_string = symbol[
            index + 7:
        ]


        expiration = datetime.strptime(
            date_string,
            "%y%m%d"
        ).date()


        strike = (
            int(strike_string)
            / 1000
        )


        return {
            "root": root,
            "expiration": expiration,
            "type": option_type,
            "strike": strike
        }


    except Exception:

        return None


def parse_option_data_session_date(value):
    """Parse a date or RFC-3339 timestamp into a US market date."""

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        return value
    elif not value:
        return None
    else:
        text = str(value).strip()

        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass

        try:
            parsed = datetime.fromisoformat(
                text.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    if parsed.tzinfo is None:
        return parsed.date()

    return parsed.astimezone(MARKET_TIMEZONE).date()


def get_recent_market_sessions(
    market_session_date,
    count=OPEN_INTEREST_VALID_SESSION_COUNT
):
    """Return the current and prior official Alpaca sessions."""

    session_date = normalize_market_session_date(
        market_session_date
    )
    cache_key = (session_date, count)

    if cache_key in _recent_market_sessions_cache:
        return _recent_market_sessions_cache[cache_key]

    if not ALPACA_API_KEY or not ALPACA_SECRET_KEY:
        raise RuntimeError("Alpaca API keys not found in .env")

    response = alpaca_get(
        f"{ALPACA_TRADING_URL}/v2/calendar",
        headers={
            "APCA-API-KEY-ID": ALPACA_API_KEY,
            "APCA-API-SECRET-KEY": ALPACA_SECRET_KEY
        },
        params={
            "start": (session_date - timedelta(days=max(14, count * 2))).isoformat(),
            "end": session_date.isoformat(),
            "date_type": "TRADING"
        },
        timeout=30
    )
    response.raise_for_status()

    calendar = response.json()
    if not isinstance(calendar, list):
        raise RuntimeError(
            "Alpaca market calendar returned an invalid response."
        )

    sessions = sorted({
        parsed
        for parsed in (
            normalize_market_session_date(item.get("date"))
            for item in calendar
            if isinstance(item, dict)
        )
        if parsed is not None and parsed <= session_date
    })

    if not sessions or sessions[-1] != session_date:
        raise RuntimeError(
            "Could not validate the option open-interest session."
        )

    result = tuple(sessions[-count:])
    _recent_market_sessions_cache[cache_key] = result
    return result


def evaluate_open_interest_freshness(
    open_interest,
    open_interest_date,
    market_session_date,
    acceptable_sessions=None,
    known_market_sessions=None
):
    """Validate OI provenance without treating missing OI as zero."""

    expected_session = normalize_market_session_date(
        market_session_date
    )

    if open_interest is None:
        return {
            "status": "MISSING",
            "reason": "OPEN_INTEREST_MISSING",
            "date": None,
            "age_calendar_days": None,
            "age_sessions": None
        }

    try:
        normalized_oi = int(float(open_interest))
    except (TypeError, ValueError):
        return {
            "status": "MALFORMED",
            "reason": "OPEN_INTEREST_MALFORMED",
            "date": None,
            "age_calendar_days": None,
            "age_sessions": None
        }

    if normalized_oi < 0:
        return {
            "status": "MALFORMED",
            "reason": "OPEN_INTEREST_NEGATIVE",
            "date": None,
            "age_calendar_days": None,
            "age_sessions": None
        }

    oi_session = parse_option_data_session_date(
        open_interest_date
    )

    if oi_session is None:
        return {
            "status": "MISSING",
            "reason": "OPEN_INTEREST_DATE_MISSING_OR_MALFORMED",
            "date": None,
            "age_calendar_days": None,
            "age_sessions": None
        }

    age_days = (expected_session - oi_session).days

    normalized_market_sessions = sorted({
        normalized
        for normalized in (
            normalize_market_session_date(value)
            for value in (known_market_sessions or ())
        )
        if normalized is not None
        and normalized <= expected_session
    })

    if oi_session > expected_session:
        age_sessions = None
    elif oi_session in normalized_market_sessions:
        age_sessions = sum(
            oi_session < session <= expected_session
            for session in normalized_market_sessions
        )
    elif normalized_market_sessions:
        age_sessions = (
            len(normalized_market_sessions)
            if oi_session < normalized_market_sessions[0]
            else None
        )
    else:
        age_sessions = None

    if oi_session > expected_session:
        status = "FUTURE"
        reason = "OPEN_INTEREST_DATE_FUTURE"
    else:
        accepted = {
            normalize_market_session_date(value)
            for value in (acceptable_sessions or ())
        }

        # Unit callers may omit a calendar. The bounded fallback covers
        # a normal weekend/holiday gap; production supplies official
        # current/prior sessions from Alpaca.
        is_fresh = (
            oi_session in accepted
            if accepted
            else 0 <= age_days <= 4
        )

        if is_fresh:
            status = "FRESH"
            reason = None
        else:
            status = "STALE"
            reason = "OPEN_INTEREST_DATE_STALE"

    return {
        "status": status,
        "reason": reason,
        "date": oi_session.isoformat(),
        "age_calendar_days": age_days,
        "age_sessions": age_sessions
    }


def evaluate_daily_option_volume_freshness(
    volume,
    volume_date,
    market_session_date
):
    """Only current-session daily option volume may enter scoring."""

    if volume is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "DAILY_OPTION_VOLUME_UNAVAILABLE",
            "date": None
        }

    try:
        normalized_volume = int(float(volume))
    except (TypeError, ValueError):
        return {
            "status": "MALFORMED",
            "reason": "DAILY_OPTION_VOLUME_MALFORMED",
            "date": None
        }

    if normalized_volume < 0:
        return {
            "status": "MALFORMED",
            "reason": "DAILY_OPTION_VOLUME_NEGATIVE",
            "date": None
        }

    volume_session = parse_option_data_session_date(volume_date)
    expected_session = normalize_market_session_date(
        market_session_date
    )

    if volume_session is None:
        status = "MALFORMED"
        reason = "DAILY_OPTION_VOLUME_DATE_MALFORMED"
    elif volume_session > expected_session:
        status = "FUTURE"
        reason = "DAILY_OPTION_VOLUME_DATE_FUTURE"
    elif volume_session < expected_session:
        status = "STALE"
        reason = "DAILY_OPTION_VOLUME_DATE_STALE"
    else:
        status = "FRESH"
        reason = None

    return {
        "status": status,
        "reason": reason,
        "date": (
            volume_session.isoformat()
            if volume_session is not None
            else None
        )
    }


# ==========================================
# FILTER CONTRACTS
# ==========================================

def filter_option_contracts(
    snapshots,
    today,
    market_session_date,
    ticker="OPTION CHAIN",
    now_utc=None,
    max_quote_lag_minutes=
    MAX_OPTION_QUOTE_LAG_MINUTES,
    market_session_close=None,
    max_chain_close_lag_minutes=
    MAX_OPTION_CHAIN_CLOSE_LAG_MINUTES,
    include_freshness=False
):

    filtered = []

    (
        freshness_by_symbol,
        freshness_counts,
        chain_latest_timestamp,
        freshness_summary
    ) = evaluate_option_quote_freshness(
        snapshots,
        market_session_date,
        market_session_close=
            market_session_close,
        now_utc=now_utc,
        max_lag_minutes=
            max_quote_lag_minutes,
        max_chain_close_lag_minutes=
            max_chain_close_lag_minutes
    )

    chain_latest_text = (
        chain_latest_timestamp.isoformat()
        if chain_latest_timestamp is not None
        else "N/A"
    )

    freshness_reason = (
        freshness_summary.get("reason")
        or "NONE"
    )

    print(
        f"{ticker}: Option quote freshness | "
        f"Fresh {freshness_counts['FRESH']} | "
        f"Missing {freshness_counts['MISSING']} | "
        f"Malformed "
        f"{freshness_counts['MALFORMED']} | "
        f"Future {freshness_counts['FUTURE']} | "
        f"Session mismatch "
        f"{freshness_counts['SESSION_MISMATCH']} | "
        f"Stale {freshness_counts['STALE']} | "
        f"Status {freshness_summary['status']} | "
        f"Reason {freshness_reason} | "
        f"Chain latest {chain_latest_text} | "
        f"Session close "
        f"{freshness_summary['market_session_close']} | "
        f"Close lag "
        f"{freshness_summary['chain_close_lag_minutes']}m"
    )

    if freshness_summary[
        "status"
    ] != "FRESH":
        return package_option_chain_result(
            [],
            freshness_summary,
            include_freshness
        )


    for symbol, snapshot in snapshots.items():

        freshness = freshness_by_symbol.get(
            symbol,
            {}
        )

        if freshness.get(
            "status"
        ) != "FRESH":
            continue

        parsed = parse_option_symbol(
            symbol
        )


        if parsed is None:
            continue


        expiration = parsed[
            "expiration"
        ]

        strike = parsed[
            "strike"
        ]


        dte = (
            expiration - today
        ).days


        greeks = snapshot.get(
            "greeks",
            {}
        ) or {}


        delta = greeks.get(
            "delta"
        )


        if delta is None:
            continue


        absolute_delta = abs(
            delta
        )


        quote = snapshot.get(
            "latestQuote",
            {}
        ) or {}


        bid = (
            quote.get("bp")
            or 0
        )

        ask = (
            quote.get("ap")
            or 0
        )


        if not all(type(p) in (float, int) and p > 0 and math.isfinite(p)
                   for p in (bid, ask)) or bid > ask:
            continue


        midpoint = (
            bid + ask
        ) / 2


        spread_percent = (
            (ask - bid)
            / midpoint
        ) * 100


        implied_volatility = (
            snapshot.get(
                "impliedVolatility"
            )
        )


        # ==================================
        # HARD FILTERS
        # ==================================

        if not (
            MIN_DTE
            <= dte
            <= MAX_DTE
        ):
            continue


        if not (
            MIN_DELTA
            <= absolute_delta
            <= MAX_DELTA
        ):
            continue


        if (
            spread_percent
            > MAX_SPREAD_PERCENT
        ):
            continue


        if implied_volatility is not None:

            iv_percent = (
                implied_volatility
                * 100
            )

        else:

            iv_percent = None


        filtered.append({
            "ticker":
                symbol,

            "expiration":
                expiration.isoformat(),

            "dte":
                dte,

            "strike":
                strike,

            "delta":
                round(delta, 3),

            "abs_delta":
                round(
                    absolute_delta,
                    3
                ),

            "iv_percent":
                round(
                    iv_percent,
                    2
                )
                if iv_percent is not None
                else None,

            "bid":
                round(bid, 2),

            "ask":
                round(ask, 2),

            "midpoint":
                round(
                    midpoint,
                    2
                ),

            "spread_percent":
                round(
                    spread_percent,
                    2
                ),

            "quote_timestamp":
                freshness[
                    "quote_timestamp"
                ],

            "quote_session_date":
                freshness[
                    "quote_session_date"
                ],

            "quote_lag_minutes":
                freshness[
                    "quote_lag_minutes"
                ],

            "quote_close_lag_minutes":
                freshness[
                    "quote_close_lag_minutes"
                ],

            "quote_freshness_status":
                freshness[
                    "status"
                ]
        })


    return package_option_chain_result(
        filtered,
        freshness_summary,
        include_freshness
    )

def get_open_interest_map(
    ticker,
    contract_type,
    min_expiration,
    max_expiration,
    min_strike,
    max_strike
):
    """
    Retrieve open interest for the option
    contracts in our search range.
    """

    url = (
        "https://paper-api.alpaca.markets/"
        "v2/options/contracts"
    )

    headers = {
        "APCA-API-KEY-ID":
            ALPACA_API_KEY,

        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }

    params = {
        "underlying_symbols":
            ticker,

        "type":
            contract_type,

        "expiration_date_gte":
            min_expiration.isoformat(),

        "expiration_date_lte":
            max_expiration.isoformat(),

        "strike_price_gte":
            round(min_strike, 2),

        "strike_price_lte":
            round(max_strike, 2),

        "limit":
            10000
    }

    open_interest_map = {}
    seen_pages = set()

    while True:

        response = alpaca_get(
            url,
            headers=headers,
            params=params,
            timeout=30
        )

        response.raise_for_status()

        data = response.json()

        contracts = data.get("option_contracts")
        if not isinstance(contracts, list) or (seen_pages and not contracts):
            raise ValueError("Missing option open-interest page")

        for contract in contracts:

            symbol = contract.get(
                "symbol"
            )

            open_interest = contract.get(
                "open_interest"
            )

            open_interest_date = (
                contract.get(
                    "open_interest_date"
                )
            )

            try:

                open_interest = int(
                    float(open_interest)
                )

            except (
                TypeError,
                ValueError
            ):

                open_interest = None

            if symbol:

                open_interest_map[
                    symbol
                ] = {
                    "open_interest":
                        open_interest,

                    "open_interest_date":
                        open_interest_date
                }

        page_token = next_page(data, seen_pages, "next_page_token" if "next_page_token" in data else "page_token")

        if not page_token:
            break

        params["page_token"] = (
            page_token
        )

    return open_interest_map

def get_daily_volume_map(option_symbols, market_session_date, *, now_utc=None):
    """Request only the scanner's completed session, including early closes."""
    if not option_symbols:
        return {}

    session = normalize_market_session_date(market_session_date)
    close = get_market_session_close(session).astimezone(timezone.utc)
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=ALPACA_HISTORY_DELAY_MINUTES)
    if cutoff < close:
        print("Daily option volume pending the Alpaca Basic history delay.")
        return {}

    midnight = datetime.combine(session, datetime.min.time(), tzinfo=MARKET_TIMEZONE)
    start = midnight.astimezone(timezone.utc)
    end = min(cutoff, (midnight + timedelta(days=1, seconds=-1)).astimezone(timezone.utc))
    headers = {
        "APCA-API-KEY-ID": ALPACA_API_KEY,
        "APCA-API-SECRET-KEY": ALPACA_SECRET_KEY,
    }
    volume_map = {}
    for index in range(0, len(option_symbols), 100):
        batch = option_symbols[index:index + 100]
        params = {
            "symbols": ",".join(batch),
            "timeframe": "1Day",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "limit": 10000,
            "sort": "asc",
        }
        seen_pages = set()
        batch_volumes = {}
        while True:
            try:
                response = alpaca_get(
                    "https://data.alpaca.markets/v1beta1/options/bars",
                    headers=headers, params=params.copy(), timeout=30
                )
                if response.status_code == 403:
                    if params["end"] != close.isoformat() and "page_token" not in params:
                        print("Option bars denied (403). Retrying at the official close.")
                        params["end"] = close.isoformat()
                        continue
                    print("Option bars denied (403). Daily volume unavailable for this batch.")
                    break
                response.raise_for_status()
                data = response.json()
                bars = data.get("bars") if isinstance(data, dict) else None
                if not isinstance(bars, dict) or (seen_pages and not bars):
                    raise ValueError("Missing option volume page")
                token = next_page(data, seen_pages)
            except (requests.RequestException, ValueError) as error:
                print(f"Daily option volume unavailable ({type(error).__name__}).")
                break

            for symbol in batch:
                rows = bars.get(symbol)
                if isinstance(rows, list) and rows and isinstance(rows[-1], dict):
                    batch_volumes[symbol] = {
                        "volume": rows[-1].get("v"),
                        "volume_date": rows[-1].get("t"),
                    }
            if not token:
                volume_map.update(batch_volumes)
                break
            params["page_token"] = token

    return volume_map

def add_liquidity_data(
    options,
    open_interest_map,
    market_session_date=None,
    acceptable_oi_sessions=None,
    known_market_sessions=None
):
    """
    Add daily volume and open interest
    to each filtered option contract.
    """

    symbols = [
        option["ticker"]
        for option in options
    ]

    volume_map = (
        get_daily_volume_map(
            symbols, market_session_date
        )
    )

    for option in options:

        symbol = option[
            "ticker"
        ]

        oi_data = (
            open_interest_map.get(
                symbol,
                {}
            )
        )

        volume_data = (
            volume_map.get(
                symbol,
                {}
            )
        )

        open_interest = oi_data.get(
            "open_interest"
        )

        oi_freshness = evaluate_open_interest_freshness(
            open_interest,
            oi_data.get("open_interest_date"),
            market_session_date,
            acceptable_sessions=acceptable_oi_sessions,
            known_market_sessions=known_market_sessions
        )

        option["open_interest"] = open_interest

        option[
            "open_interest_date"
        ] = oi_freshness["date"]

        option[
            "open_interest_freshness_status"
        ] = oi_freshness["status"]

        option[
            "open_interest_freshness_reason"
        ] = oi_freshness["reason"]

        option[
            "open_interest_age_calendar_days"
        ] = oi_freshness["age_calendar_days"]

        option[
            "open_interest_age_sessions"
        ] = oi_freshness["age_sessions"]

        volume = volume_data.get("volume")

        volume_freshness = (
            evaluate_daily_option_volume_freshness(
                volume,
                volume_data.get("volume_date"),
                market_session_date
            )
        )

        option["volume"] = (
            volume
            if volume_freshness["status"] == "FRESH"
            else None
        )

        option[
            "volume_date"
        ] = volume_freshness["date"]

        option[
            "daily_volume_freshness_status"
        ] = volume_freshness["status"]

        option[
            "daily_volume_freshness_reason"
        ] = volume_freshness["reason"]

    return options


def filter_options_by_liquidity(
    options,
    acceptable_oi_sessions=None,
    minimum_open_interest=MIN_OPEN_INTEREST
):
    """Fail closed on OI freshness and enforce the declared minimum."""

    oi_counts = {
        "FRESH": 0,
        "MISSING": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "STALE": 0,
        "BELOW_MINIMUM": 0
    }
    volume_counts = {
        "FRESH": 0,
        "UNAVAILABLE": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "STALE": 0
    }
    oi_date_counts = {}
    oi_age_session_counts = {}
    liquid_options = []

    for option in options:
        oi_status = option.get(
            "open_interest_freshness_status",
            "MISSING"
        )
        oi_counts.setdefault(oi_status, 0)
        oi_counts[oi_status] += 1

        oi_date = option.get(
            "open_interest_date"
        ) or "MISSING"

        oi_date_counts[oi_date] = (
            oi_date_counts.get(oi_date, 0) + 1
        )

        oi_age_sessions = option.get(
            "open_interest_age_sessions"
        )

        age_key = (
            str(oi_age_sessions)
            if oi_age_sessions is not None
            else "UNKNOWN"
        )

        oi_age_session_counts[age_key] = (
            oi_age_session_counts.get(age_key, 0) + 1
        )

        volume_status = option.get(
            "daily_volume_freshness_status",
            "UNAVAILABLE"
        )
        volume_counts.setdefault(volume_status, 0)
        volume_counts[volume_status] += 1

        if oi_status != "FRESH":
            continue

        try:
            open_interest = int(option.get("open_interest"))
        except (TypeError, ValueError):
            continue

        if open_interest < minimum_open_interest:
            oi_counts["BELOW_MINIMUM"] += 1
            continue

        liquid_options.append(option)

    oi_refresh_pending = (
        not liquid_options
        and oi_counts.get("FRESH", 0) == 0
        and oi_counts.get("STALE", 0) > 0
    )

    diagnostics = {
        "status": "FRESH" if liquid_options else "REJECTED",
        "reason": (
            None
            if liquid_options
            else (
                "OPEN_INTEREST_REFRESH_PENDING"
                if oi_refresh_pending
                else "NO_CONTRACTS_WITH_FRESH_MINIMUM_OPEN_INTEREST"
            )
        ),
        "freshness_state": (
            "OI_PROVIDER_UPDATE_PENDING"
            if oi_refresh_pending
            else "CURRENT"
        ),
        "minimum_open_interest": minimum_open_interest,
        "acceptable_open_interest_sessions": [
            value.isoformat()
            if hasattr(value, "isoformat")
            else str(value)
            for value in (acceptable_oi_sessions or [])
        ],
        "open_interest_counts": oi_counts,
        "open_interest_date_counts": oi_date_counts,
        "open_interest_age_session_counts": oi_age_session_counts,
        "daily_volume_counts": volume_counts,
        "daily_volume_scoring_policy": "FRESH_ONLY",
        "score_normalizes_when_daily_volume_unavailable": True
    }

    return liquid_options, diagnostics

# ==========================================
# CONTRACT SCORE
# ==========================================

def score_option_contract(
    option
):
    """
    Score option contract quality.

    If daily volume data is unavailable,
    score using delta, DTE, open interest,
    and spread, then normalize to 100.
    """

    score = 0
    max_possible_score = 0


    # ==================================
    # DELTA - MAX 25
    # ==================================

    delta = option[
        "abs_delta"
    ]

    delta_distance = abs(
        delta - 0.55
    )

    delta_score = max(
        0,
        25 - (
            delta_distance * 100
        )
    )

    score += delta_score
    max_possible_score += 25


    # ==================================
    # DTE - MAX 20
    # ==================================

    dte = option["dte"]

    if 30 <= dte <= 50:

        score += 20

    elif 25 <= dte <= 55:

        score += 15

    else:

        score += 10

    max_possible_score += 20


    # ==================================
    # OPEN INTEREST - MAX 20
    # ==================================

    open_interest = option.get(
        "open_interest",
        0
    )

    try:
        open_interest = int(open_interest)
    except (TypeError, ValueError):
        open_interest = 0

    if open_interest >= 5000:

        score += 20

    elif open_interest >= 2000:

        score += 17

    elif open_interest >= 1000:

        score += 14

    elif open_interest >= 500:

        score += 10

    elif open_interest >= 250:

        score += 6

    else:

        score += 2

    max_possible_score += 20


    # ==================================
    # DAILY VOLUME - MAX 20
    # ONLY IF AVAILABLE
    # ==================================

    volume = option.get("volume")
    volume_status = option.get(
        "daily_volume_freshness_status"
    )

    volume_used = (
        volume is not None
        and volume_status == "FRESH"
    )

    if volume_used:

        if volume >= 1000:

            score += 20

        elif volume >= 500:

            score += 17

        elif volume >= 200:

            score += 14

        elif volume >= 100:

            score += 10

        elif volume >= 50:

            score += 6

        elif volume >= 20:

            score += 3

        max_possible_score += 20


    # ==================================
    # BID / ASK SPREAD - MAX 15
    # ==================================

    spread = option[
        "spread_percent"
    ]

    if spread <= 3:

        score += 15

    elif spread <= 5:

        score += 12

    elif spread <= 8:

        score += 8

    elif spread <= 10:

        score += 5

    else:

        score += 2

    max_possible_score += 15


    # ==================================
    # NORMALIZE TO 100
    # ==================================

    if max_possible_score == 0:

        return 0


    normalized_score = (
        score
        / max_possible_score
    ) * 100

    option["score_components_used"] = [
        "DELTA",
        "DTE",
        "OPEN_INTEREST",
        *( ["DAILY_VOLUME"] if volume_used else [] ),
        "BID_ASK_SPREAD"
    ]
    option["option_score_max_raw_points"] = max_possible_score
    option["option_score_normalized"] = (
        max_possible_score < 100
    )
    option["daily_volume_used_in_score"] = volume_used


    return round(
        min(
            normalized_score,
            100
        ),
        1
    )


def rank_option_contracts(
    options
):

    for option in options:

        option["option_score"] = (
            score_option_contract(
                option
            )
        )


    options.sort(
        key=lambda x:
            x["option_score"],
        reverse=True
    )


    return options


# ==========================================
# TEST
# ==========================================

if __name__ == "__main__":

    print()
    print("=" * 70)
    print("MSFT ALPACA OPTION CHAIN TEST")
    print("=" * 70)


    options = get_option_chain(
        ticker="MSFT",
        stock_price=483.24,
        direction="BULLISH",
        market_session_date=
        datetime.now(
            MARKET_TIMEZONE
        ).date()
    )


    options = rank_option_contracts(
        options
    )


    print()
    print(
        f"Contracts passing filters: "
        f"{len(options)}"
    )


    print()
    print("TOP CONTRACTS")
    print("-" * 70)


    for option in options[:10]:

        print()

        print(
            option["ticker"]
        )

        print(
            f"Expiration: "
            f"{option['expiration']} "
            f"({option['dte']} DTE)"
        )

        print(
            f"Strike: "
            f"${option['strike']}"
        )

        print(
            f"Delta: "
            f"{option['delta']}"
        )

        print(
            f"IV: "
            f"{option['iv_percent']}%"
        )

        print(
            f"Bid / Ask: "
            f"${option['bid']} / "
            f"${option['ask']}"
        )

        print(
            f"Spread: "
            f"{option['spread_percent']}%"
        )

        print(
            f"Option Score: "
            f"{option['option_score']}/100"
        )

        print("-" * 70)
