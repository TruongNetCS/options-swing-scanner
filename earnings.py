import os
import csv
import io
import json
import requests
from scan_controls import record_request

from datetime import (
    date,
    datetime,
    timedelta,
    timezone
)
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

from options_chain import (
    get_market_session_close
)


load_dotenv()


ALPHA_VANTAGE_API_KEY = os.getenv(
    "ALPHA_VANTAGE_API_KEY"
)


# ==========================================
# CACHE SETTINGS
# ==========================================

CACHE_FILE = Path(__file__).with_name(
    "earnings_cache.json"
)

CACHE_SCHEMA_VERSION = 3
CACHE_SOURCE = "ALPHA_VANTAGE"
CACHE_HORIZON = "3month"
CACHE_MAX_AGE_HOURS = 24
CACHE_FUTURE_TOLERANCE_MINUTES = 5
POST_EARNINGS_COOLDOWN_DAYS = 2
EVENT_HISTORY_SCHEMA_VERSION = 1

MARKET_TIMEZONE = ZoneInfo(
    "America/New_York"
)

_calendar_cache = None
_calendar_metadata = None
_calendar_failure = None

_SESSION_CLOSE_UNSET = object()


class EarningsRequestError(RuntimeError):
    """Safe provider failure code for reports and cached failures."""


class EarningsCalendarUnavailable(
    RuntimeError
):
    """
    Carry a machine-readable calendar status
    without exposing stale data as current.
    """

    def __init__(
        self,
        message,
        data_status="CALENDAR_UNAVAILABLE",
        cache_rejection_reason=None,
        calendar_metadata=None
    ):
        super().__init__(
            message
        )

        self.data_status = data_status
        self.cache_rejection_reason = (
            cache_rejection_reason
        )

        self.calendar_metadata = dict(
            calendar_metadata
            or {}
        )


# ==========================================
# TIME / EVENT NORMALIZATION
# ==========================================

def normalize_now_utc(
    now_utc=None
):
    """
    Return a timezone-aware UTC timestamp.
    """

    if now_utc is None:
        return datetime.now(
            timezone.utc
        )

    if now_utc.tzinfo is None:
        raise ValueError(
            "now_utc must be timezone-aware"
        )

    return now_utc.astimezone(
        timezone.utc
    )


def parse_utc_timestamp(
    value
):
    """
    Parse a timezone-aware ISO timestamp.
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


def format_utc_timestamp(
    value
):
    """
    Format a UTC timestamp consistently for
    cache provenance and scan diagnostics.
    """

    if value is None:
        return None

    return value.astimezone(
        timezone.utc
    ).isoformat().replace(
        "+00:00",
        "Z"
    )


def resolve_market_session_close(
    now_utc,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Resolve the official close for the current
    New York market date. A missing calendar
    row identifies a non-trading weekday.
    """

    now_utc = normalize_now_utc(
        now_utc
    )

    market_date = (
        now_utc.astimezone(
            MARKET_TIMEZONE
        ).date()
    )

    if market_date.weekday() >= 5:
        return None

    if (
            market_session_close
            is _SESSION_CLOSE_UNSET
    ):
        market_session_close = (
            get_market_session_close(
                market_date,
                allow_missing=True
            )
        )

    if market_session_close is None:
        return None

    if isinstance(
        market_session_close,
        datetime
    ):
        parsed_close = market_session_close

        if parsed_close.tzinfo is None:
            raise ValueError(
                "market_session_close must be "
                "timezone-aware"
            )

        parsed_close = parsed_close.astimezone(
            timezone.utc
        )

    else:
        parsed_close = parse_utc_timestamp(
            market_session_close
        )

        if parsed_close is None:
            raise ValueError(
                "market_session_close must be a "
                "timezone-aware ISO timestamp"
            )

    close_market_date = (
        parsed_close.astimezone(
            MARKET_TIMEZONE
        ).date()
    )

    if close_market_date != market_date:
        raise ValueError(
            "Market-session close date mismatch | "
            f"Close {close_market_date} | "
            f"Expected {market_date}"
        )

    return parsed_close


def build_scan_context(
    now_utc,
    market_session_close
):
    """
    Build runtime-only calendar diagnostics
    for the scanner's fixed as-of timestamp.
    """

    now_utc = normalize_now_utc(
        now_utc
    )

    market_date = (
        now_utc.astimezone(
            MARKET_TIMEZONE
        ).date()
    )

    return {
        "scan_as_of_utc":
            format_utc_timestamp(
                now_utc
            ),
        "scan_market_date":
            market_date.isoformat(),
        "market_session_close_utc":
            format_utc_timestamp(
                market_session_close
            )
    }


def get_cache_window(
    now_utc,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Separate a weekday's pre-close and
    post-close cache windows so an intraday
    download cannot be reused after close.
    """

    now_utc = normalize_now_utc(
        now_utc
    )

    session_close = resolve_market_session_close(
        now_utc,
        market_session_close=
            market_session_close
    )

    if session_close is None:
        return "CALENDAR_DAY"

    if now_utc >= session_close:
        return "POST_CLOSE"

    return "PRE_CLOSE"


def normalize_events(
    events,
    as_of_date
):
    """
    Validate cached or downloaded events,
    drop past dates, and sort each ticker.
    """

    normalized = {}
    malformed_count = 0
    past_count = 0

    if not isinstance(events, dict):
        return (
            {},
            {
                "malformed_event_count": 1,
                "past_event_count": 0,
                "event_count": 0
            }
        )

    for ticker, ticker_events in events.items():

        normalized_ticker = str(
            ticker
        ).upper().strip()

        if (
                not normalized_ticker
                or not isinstance(
                    ticker_events,
                    list
                )
        ):
            malformed_count += 1
            continue

        for event in ticker_events:

            if not isinstance(event, dict):
                malformed_count += 1
                continue

            try:
                report_date = date.fromisoformat(
                    str(
                        event.get(
                            "earnings_date"
                        )
                    )
                )

            except (
                TypeError,
                ValueError
            ):
                malformed_count += 1
                continue

            if report_date < as_of_date:
                past_count += 1
                continue

            normalized_event = dict(
                event
            )

            normalized_event[
                "ticker"
            ] = normalized_ticker

            normalized_event[
                "earnings_date"
            ] = report_date.isoformat()

            normalized_event.pop(
                "days_until_earnings",
                None
            )

            normalized.setdefault(
                normalized_ticker,
                []
            ).append(
                normalized_event
            )

    for ticker_events in normalized.values():
        ticker_events.sort(
            key=lambda event:
                event[
                    "earnings_date"
                ]
        )

    event_count = sum(
        len(ticker_events)
        for ticker_events in normalized.values()
    )

    return (
        normalized,
        {
            "malformed_event_count":
                malformed_count,
            "past_event_count":
                past_count,
            "event_count":
                event_count
        }
    )


# ==========================================
# LOAD SAVED FRESHNESS CACHE
# ==========================================

def validate_cache_payload(
    cache,
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Return a validated calendar snapshot and
    a diagnostic rejection reason.
    """

    now_utc = normalize_now_utc(
        now_utc
    )

    if not isinstance(cache, dict):
        return None, "MALFORMED_CACHE"

    if (
            cache.get("schema_version")
            != CACHE_SCHEMA_VERSION
    ):
        return None, "SCHEMA_MISMATCH"

    if cache.get("source") != CACHE_SOURCE:
        return None, "SOURCE_MISMATCH"

    if cache.get("horizon") != CACHE_HORIZON:
        return None, "HORIZON_MISMATCH"

    fetched_at = parse_utc_timestamp(
        cache.get(
            "fetched_at_utc"
        )
    )

    if fetched_at is None:
        return None, "MALFORMED_FETCH_TIMESTAMP"

    future_limit = (
        now_utc
        + timedelta(
            minutes=
            CACHE_FUTURE_TOLERANCE_MINUTES
        )
    )

    if fetched_at > future_limit:
        return None, "FUTURE_FETCH_TIMESTAMP"

    age_minutes = (
        now_utc
        - fetched_at
    ).total_seconds() / 60

    if age_minutes > (
            CACHE_MAX_AGE_HOURS
            * 60
    ):
        return None, "STALE_CACHE"

    market_now = now_utc.astimezone(
        MARKET_TIMEZONE
    )

    market_date = market_now.date()

    fetched_market_date = (
        fetched_at.astimezone(
            MARKET_TIMEZONE
        ).date()
    )

    if (
            cache.get("market_date")
            != fetched_market_date.isoformat()
    ):
        return None, "CACHE_MARKET_DATE_MISMATCH"

    if fetched_market_date != market_date:
        return None, "STALE_MARKET_DATE"

    session_close = resolve_market_session_close(
        now_utc,
        market_session_close=
            market_session_close
    )

    cached_close_value = cache.get(
        "market_session_close_utc"
    )

    if session_close is None:

        if (
                "market_session_close_utc"
                not in cache
                or cached_close_value is not None
        ):
            return (
                None,
                "MARKET_SESSION_CLOSE_MISMATCH"
            )

    else:
        cached_close = parse_utc_timestamp(
            cached_close_value
        )

        if cached_close != session_close:
            return (
                None,
                "MARKET_SESSION_CLOSE_MISMATCH"
            )

    expected_window = get_cache_window(
        now_utc,
        market_session_close=session_close
    )

    if (
            cache.get("cache_window")
            != expected_window
    ):
        return None, "CACHE_WINDOW_MISMATCH"

    events, event_stats = normalize_events(
        cache.get(
            "events"
        ),
        market_date
    )

    if event_stats["event_count"] <= 0:
        return None, "EMPTY_CALENDAR"

    if (
            cache.get("event_count")
            != event_stats["event_count"]
    ):
        return None, "EVENT_COUNT_MISMATCH"

    metadata = {
        key: value
        for key, value in cache.items()
        if key != "events"
    }

    metadata.update(
        event_stats
    )

    metadata[
        "age_minutes"
    ] = round(
        max(
            age_minutes,
            0
        ),
        1
    )

    metadata[
        "status"
    ] = "FRESH_CACHE"

    metadata.update(
        build_scan_context(
            now_utc,
            session_close
        )
    )

    metadata[
        "cache_rejection_reason"
    ] = None

    return (
        {
            "events": events,
            "metadata": metadata
        },
        None
    )


def load_saved_cache(
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Load and validate the saved calendar.
    """

    if not CACHE_FILE.exists():
        return None, "CACHE_MISSING"

    try:
        with open(
            CACHE_FILE,
            "r",
            encoding="utf-8"
        ) as file:
            cache = json.load(
                file
            )

    except Exception as error:
        return (
            None,
            "CACHE_READ_FAILED: "
            f"{type(error).__name__}"
        )

    return validate_cache_payload(
        cache,
        now_utc=now_utc,
        market_session_close=
            market_session_close
    )


# ==========================================
# SAVE DAILY CACHE
# ==========================================

def save_cache(
    events,
    metadata
):
    """
    Save the calendar so repeated scanner
    runs do not consume more API requests.
    """

    cache = {
        key: value
        for key, value in metadata.items()
        if key not in {
            "age_minutes",
            "status",
            "scan_as_of_utc",
            "scan_market_date",
            "cache_rejection_reason"
        }
    }

    cache["events"] = events

    temporary_path = CACHE_FILE.with_suffix(
        ".tmp"
    )

    with open(
        temporary_path,
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            cache,
            file,
            indent=2
        )

    temporary_path.replace(
        CACHE_FILE
    )


def get_event_history_file():
    """Keep event continuity beside the active cache, including in tests."""

    return CACHE_FILE.with_name(
        "earnings_history.json"
    )


def load_event_history():
    """Load previously confirmed per-ticker dates without trusting them as live."""

    path = get_event_history_file()
    if not path.exists():
        return {
            "schema_version": EVENT_HISTORY_SCHEMA_VERSION,
            "tickers": {}
        }

    try:
        history = json.loads(
            path.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        history = {}

    if (
        not isinstance(history, dict)
        or history.get("schema_version")
        != EVENT_HISTORY_SCHEMA_VERSION
        or not isinstance(history.get("tickers"), dict)
    ):
        return {
            "schema_version": EVENT_HISTORY_SCHEMA_VERSION,
            "tickers": {}
        }

    return history


def save_event_history(history):
    """Atomically persist non-secret earnings-date continuity metadata."""

    path = get_event_history_file()
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps(
            history,
            indent=2,
            sort_keys=True
        ),
        encoding="utf-8"
    )
    temporary_path.replace(path)


def record_confirmed_event(ticker, event, now_utc):
    """Record a confirmed event and disclose provider date revisions."""

    history = load_event_history()
    tickers = history.setdefault("tickers", {})
    previous = tickers.get(ticker, {}) or {}
    previous_date = previous.get("earnings_date")
    current_date = event.get("earnings_date")
    prior_period = (previous.get("event") or {}).get("fiscal_date_ending")
    period = event.get("fiscal_date_ending")
    try:
        new_period = date.fromisoformat(str(prior_period)) != date.fromisoformat(str(period))
    except ValueError:
        new_period = False
    date_changed = bool(
        previous_date and previous_date != current_date and not new_period
    )

    record = {
        "earnings_date": current_date,
        "event": {
            key: value
            for key, value in event.items()
            if key != "days_until_earnings"
        },
        "source": CACHE_SOURCE,
        "confirmed_at_utc": (
            previous.get("confirmed_at_utc")
            if previous_date == current_date and not new_period
            else format_utc_timestamp(now_utc)
        ),
        "last_seen_at_utc": format_utc_timestamp(now_utc),
        "previous_earnings_date": (
            previous_date
            if date_changed
            else None if new_period else previous.get("previous_earnings_date")
        ),
        "date_changed": date_changed
    }

    tickers[ticker] = record

    try:
        save_event_history(history)
    except OSError:
        pass

    return {
        "prior_confirmed_earnings_date": previous_date,
        "new_fiscal_period": new_period,
        "earnings_date_changed": date_changed
    }


def get_recent_confirmed_event(ticker, market_date):
    """Return a just-completed confirmed event for the cooldown window."""

    record = (
        load_event_history().get("tickers", {}).get(ticker, {})
        or {}
    )
    event_date_value = record.get("earnings_date")

    try:
        event_date = date.fromisoformat(event_date_value)
    except (TypeError, ValueError):
        return None, record

    age_days = (market_date - event_date).days
    if not 0 <= age_days <= POST_EARNINGS_COOLDOWN_DAYS:
        return None, record

    event = dict(record.get("event", {}) or {})
    event["ticker"] = ticker
    event["earnings_date"] = event_date.isoformat()
    event.setdefault("event_timing", "UNKNOWN")
    event["days_until_earnings"] = -age_days
    event["event_context"] = "POST_EARNINGS_WINDOW"
    event["history_source"] = "LAST_CONFIRMED_EVENT"
    return event, record


# ==========================================
# FETCH FULL EARNINGS CALENDAR
# ==========================================

def fetch_earnings_calendar_snapshot(
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Download and validate the upcoming
    three-month earnings calendar.
    """

    now_utc = normalize_now_utc(
        now_utc
    )

    session_close = resolve_market_session_close(
        now_utc,
        market_session_close=
            market_session_close
    )

    if not ALPHA_VANTAGE_API_KEY:
        raise RuntimeError(
            "Alpha Vantage API key not found."
        )

    url = (
        "https://www.alphavantage.co/query"
    )

    params = {
        "function":
            "EARNINGS_CALENDAR",
        "horizon":
            CACHE_HORIZON,
        "apikey":
            ALPHA_VANTAGE_API_KEY
    }

    try:
        record_request("Earnings")
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
    except requests.RequestException as error:
        status = getattr(error.response, "status_code", None)
        code = f"EARNINGS_HTTP_{status}" if isinstance(status, int) else "EARNINGS_REQUEST_FAILED"
        raise EarningsRequestError(code) from None

    text = (
        response.text.strip()
        .lstrip("\ufeff")
    )

    if not text:
        raise RuntimeError(
            "Alpha Vantage returned "
            "an empty earnings response."
        )

    if text.startswith("{"):
        raise EarningsRequestError("EARNINGS_PROVIDER_ERROR")

    reader = csv.DictReader(
        io.StringIO(text)
    )

    required_columns = {
        "symbol",
        "reportDate"
    }

    fieldnames = set(
        reader.fieldnames
        or []
    )

    if not required_columns.issubset(
        fieldnames
    ):
        raise RuntimeError(
            "Alpha Vantage earnings calendar "
            "is missing required columns."
        )

    market_now = now_utc.astimezone(
        MARKET_TIMEZONE
    )

    today = market_now.date()

    events = {}
    total_row_count = 0
    malformed_row_count = 0
    past_row_count = 0

    for row in reader:

        total_row_count += 1

        ticker = (
            row.get("symbol")
            or ""
        ).upper().strip()

        report_date_string = row.get(
            "reportDate"
        )

        if (
                not ticker
                or not report_date_string
        ):
            malformed_row_count += 1
            continue

        try:
            report_date = date.fromisoformat(
                report_date_string
            )

        except ValueError:
            malformed_row_count += 1
            continue

        if report_date < today:
            past_row_count += 1
            continue

        event = {
            "ticker":
                ticker,
            "earnings_date":
                report_date.isoformat(),
            "event_timing":
                "UNKNOWN",
            "fiscal_date_ending":
                row.get(
                    "fiscalDateEnding"
                ),
            "eps_estimate":
                row.get(
                    "estimate"
                ),
            "currency":
                row.get(
                    "currency"
                )
        }

        events.setdefault(
            ticker,
            []
        ).append(
            event
        )

    events, event_stats = normalize_events(
        events,
        today
    )

    malformed_row_count += event_stats[
        "malformed_event_count"
    ]

    past_row_count += event_stats[
        "past_event_count"
    ]

    event_count = event_stats[
        "event_count"
    ]

    if event_count <= 0:
        raise RuntimeError(
            "Alpha Vantage returned no valid "
            "future earnings events."
        )

    metadata = {
        "schema_version":
            CACHE_SCHEMA_VERSION,
        "source":
            CACHE_SOURCE,
        "horizon":
            CACHE_HORIZON,
        "fetched_at_utc":
            now_utc.isoformat().replace(
                "+00:00",
                "Z"
            ),
        "market_date":
            today.isoformat(),
        "cache_window":
            get_cache_window(
                now_utc,
                market_session_close=
                    session_close
            ),
        "event_count":
            event_count,
        "total_row_count":
            total_row_count,
        "malformed_row_count":
            malformed_row_count,
        "past_row_count":
            past_row_count,
        "age_minutes":
            0.0,
        "status":
            "LIVE"
    }

    metadata.update(
        build_scan_context(
            now_utc,
            session_close
        )
    )

    metadata[
        "cache_rejection_reason"
    ] = None

    try:
        save_cache(
            events,
            metadata
        )

    except Exception as error:
        print(
            "Earnings DATA WARNING - "
            "Could not save calendar cache - "
            f"{type(error).__name__}"
        )

    return {
        "events": events,
        "metadata": metadata
    }


def fetch_earnings_calendar(
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Backward-compatible event-only wrapper.
    """

    snapshot = fetch_earnings_calendar_snapshot(
        now_utc=now_utc,
        market_session_close=
            market_session_close
    )

    return snapshot[
        "events"
    ]


# ==========================================
# GET CALENDAR
# ==========================================

def get_calendar_snapshot(
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Get a freshness-validated calendar and
    its provenance metadata.
    """

    global _calendar_cache
    global _calendar_metadata
    global _calendar_failure

    now_utc = normalize_now_utc(
        now_utc
    )

    market_now = now_utc.astimezone(
        MARKET_TIMEZONE
    )

    current_market_date = (
        market_now.date().isoformat()
    )

    if (
            _calendar_failure is not None
            and _calendar_failure.get(
                "market_date"
            ) == current_market_date
            and _calendar_failure.get(
                "cache_rejection_reason"
            ) == "MARKET_SESSION_CLOSE_UNAVAILABLE"
            and market_session_close
            is _SESSION_CLOSE_UNSET
    ):
        failure_metadata = dict(
            _calendar_failure.get(
                "calendar_metadata",
                {}
            )
        )

        failure_metadata.update(
            build_scan_context(
                now_utc,
                None
            )
        )

        raise EarningsCalendarUnavailable(
            _calendar_failure[
                "message"
            ],
            data_status=
                _calendar_failure[
                    "data_status"
                ],
            cache_rejection_reason=
                _calendar_failure.get(
                    "cache_rejection_reason"
                ),
            calendar_metadata=
                failure_metadata
        )

    try:
        session_close = resolve_market_session_close(
            now_utc,
            market_session_close=
                market_session_close
        )

    except Exception as error:
        rejection_reason = (
            "MARKET_SESSION_CLOSE_UNAVAILABLE"
        )

        failure_metadata = build_scan_context(
            now_utc,
            None
        )

        failure_metadata.update(
            {
                "status": "UNAVAILABLE",
                "source": CACHE_SOURCE,
                "horizon": CACHE_HORIZON,
                "cache_window": "UNKNOWN",
                "cache_rejection_reason":
                    rejection_reason,
                "refresh_reason":
                    rejection_reason
            }
        )

        calendar_error = EarningsCalendarUnavailable(
            "MARKET_SESSION_CLOSE_UNAVAILABLE",
            data_status="CALENDAR_UNAVAILABLE",
            cache_rejection_reason=
                rejection_reason,
            calendar_metadata=
                failure_metadata
        )

        _calendar_failure = {
            "market_date": current_market_date,
            "cache_window": None,
            "message": str(
                calendar_error
            ),
            "data_status":
                calendar_error.data_status,
            "cache_rejection_reason":
                rejection_reason,
            "calendar_metadata":
                failure_metadata
        }

        raise calendar_error from error

    current_cache_window = get_cache_window(
        now_utc,
        market_session_close=session_close
    )

    if _calendar_failure is not None:

        if (
                _calendar_failure.get(
                    "market_date"
                )
                == current_market_date
                and _calendar_failure.get(
                    "cache_window"
                )
                == current_cache_window
        ):
            failure_metadata = dict(
                _calendar_failure.get(
                    "calendar_metadata",
                    {}
                )
            )

            failure_metadata.update(
                build_scan_context(
                    now_utc,
                    session_close
                )
            )

            raise EarningsCalendarUnavailable(
                _calendar_failure[
                    "message"
                ],
                data_status=
                    _calendar_failure[
                        "data_status"
                    ],
                cache_rejection_reason=
                    _calendar_failure.get(
                        "cache_rejection_reason"
                    ),
                calendar_metadata=
                    failure_metadata
            )

        _calendar_failure = None

    if (
            _calendar_cache is not None
            and _calendar_metadata is not None
    ):

        memory_payload = {
            key: value
            for key, value
            in _calendar_metadata.items()
            if key not in {
                "age_minutes",
                "status",
                "scan_as_of_utc",
                "scan_market_date",
                "cache_rejection_reason"
            }
        }

        memory_payload[
            "events"
        ] = _calendar_cache

        memory_snapshot, _ = (
            validate_cache_payload(
                memory_payload,
                now_utc=now_utc,
                market_session_close=
                    session_close
            )
        )

        if memory_snapshot is not None:

            memory_snapshot[
                "metadata"
            ]["status"] = (
                _calendar_metadata.get(
                    "status",
                    "MEMORY_CACHE"
                )
            )

            _calendar_cache = (
                memory_snapshot[
                    "events"
                ]
            )

            _calendar_metadata = (
                memory_snapshot[
                    "metadata"
                ]
            )

            return memory_snapshot

        _calendar_cache = None
        _calendar_metadata = None

    saved_snapshot, rejection_reason = (
        load_saved_cache(
            now_utc=now_utc,
            market_session_close=
                session_close
        )
    )

    if saved_snapshot is not None:

        metadata = saved_snapshot[
            "metadata"
        ]

        print(
            "Using fresh earnings calendar "
            "cache | Fetched "
            f"{metadata['fetched_at_utc']} | "
            f"Age {metadata['age_minutes']}m | "
            f"Events {metadata['event_count']}"
        )

        _calendar_cache = saved_snapshot[
            "events"
        ]

        _calendar_metadata = metadata
        _calendar_failure = None

        return saved_snapshot

    if rejection_reason != "CACHE_MISSING":
        print(
            "Earnings cache rejected - "
            f"{rejection_reason}"
        )

    print(
        "Downloading fresh earnings calendar..."
    )

    try:
        snapshot = fetch_earnings_calendar_snapshot(
            now_utc=now_utc,
            market_session_close=
                session_close
        )

    except Exception as error:

        stale_reasons = {
            "STALE_CACHE",
            "STALE_MARKET_DATE",
            "CACHE_WINDOW_MISMATCH",
            "MARKET_SESSION_CLOSE_MISMATCH"
        }

        if rejection_reason in stale_reasons:
            data_status = "STALE_CALENDAR"

        else:
            data_status = "CALENDAR_UNAVAILABLE"

        failure_metadata = build_scan_context(
            now_utc,
            session_close
        )

        failure_metadata.update(
            {
                "status": (
                    "STALE"
                    if data_status
                    == "STALE_CALENDAR"
                    else "UNAVAILABLE"
                ),
                "source": CACHE_SOURCE,
                "horizon": CACHE_HORIZON,
                "cache_window":
                    current_cache_window,
                "cache_rejection_reason":
                    rejection_reason,
                "refresh_reason":
                    rejection_reason
            }
        )

        calendar_error = EarningsCalendarUnavailable(
            str(error) if isinstance(error, EarningsRequestError) else "EARNINGS_REFRESH_FAILED",
            data_status=data_status,
            cache_rejection_reason=
                rejection_reason,
            calendar_metadata=
                failure_metadata
        )

        _calendar_failure = {
            "market_date":
                current_market_date,
            "cache_window":
                current_cache_window,
            "message":
                str(
                    calendar_error
                ),
            "data_status":
                calendar_error.data_status,
            "cache_rejection_reason":
                calendar_error.cache_rejection_reason,
            "calendar_metadata":
                failure_metadata
        }

        raise calendar_error from error

    snapshot[
        "metadata"
    ]["refresh_reason"] = rejection_reason

    _calendar_cache = snapshot[
        "events"
    ]

    _calendar_metadata = snapshot[
        "metadata"
    ]

    _calendar_failure = None

    return snapshot


def get_calendar(
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Backward-compatible event-only accessor.
    """

    snapshot = get_calendar_snapshot(
        now_utc=now_utc,
        market_session_close=
            market_session_close
    )

    return snapshot[
        "events"
    ]


def get_earnings_calendar_metadata(
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Return validated calendar provenance.
    """

    snapshot = get_calendar_snapshot(
        now_utc=now_utc,
        market_session_close=
            market_session_close
    )

    return dict(
        snapshot[
            "metadata"
        ]
    )


# ==========================================
# GET ONE STOCK'S NEXT EARNINGS
# ==========================================

def get_earnings_lookup(
    ticker,
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Return one ticker's event together with
    calendar freshness and coverage status.
    """

    now_utc = normalize_now_utc(
        now_utc
    )

    try:
        snapshot = get_calendar_snapshot(
            now_utc=now_utc,
            market_session_close=
                market_session_close
        )

    except EarningsCalendarUnavailable as error:
        metadata = {
            "status": (
                "STALE"
                if error.data_status
                == "STALE_CALENDAR"
                else "UNAVAILABLE"
            ),
            "source": CACHE_SOURCE,
            "horizon": CACHE_HORIZON,
            "cache_rejection_reason":
                error.cache_rejection_reason
        }

        metadata.update(
            error.calendar_metadata
        )

        return {
            "event": None,
            "earnings_data_status":
                error.data_status,
            "calendar_metadata": metadata,
            "error": str(error)
        }

    except Exception:
        scan_context = build_scan_context(
            now_utc,
            None
        )

        return {
            "event": None,
            "earnings_data_status":
                "CALENDAR_UNAVAILABLE",
            "calendar_metadata": {
                "status": "UNAVAILABLE",
                "source": CACHE_SOURCE,
                "horizon": CACHE_HORIZON,
                **scan_context
            },
            "error": "EARNINGS_LOOKUP_FAILED"
        }

    ticker = ticker.upper()

    events = snapshot[
        "events"
    ].get(
        ticker,
        []
    )

    metadata = dict(
        snapshot[
            "metadata"
        ]
    )

    market_date = (
        now_utc.astimezone(
            MARKET_TIMEZONE
        ).date()
    )

    if not events:
        recent_event, history_record = (
            get_recent_confirmed_event(
                ticker,
                market_date
            )
        )

        metadata[
            "prior_confirmed_earnings_date"
        ] = history_record.get("earnings_date")
        metadata[
            "previous_earnings_date"
        ] = history_record.get(
            "previous_earnings_date"
        )
        metadata[
            "earnings_date_changed"
        ] = history_record.get("date_changed", False)

        if recent_event is not None:
            metadata[
                "event_continuity_status"
            ] = "RECENT_EVENT_RETAINED"
            return {
                "event": recent_event,
                "earnings_data_status":
                    "RECENT_EVENT_CONFIRMED",
                "calendar_metadata": metadata,
                "error": None
            }

        metadata[
            "event_continuity_status"
        ] = (
            "FUTURE_DATE_MISSING_FROM_LIVE_CALENDAR"
            if history_record.get("earnings_date")
            and history_record.get("earnings_date")
            > market_date.isoformat()
            else "NO_RECENT_CONFIRMED_EVENT"
        )
        return {
            "event": None,
            "earnings_data_status":
                "DATE_UNCONFIRMED",
            "calendar_metadata": metadata,
            "error": None
        }

    event = dict(
        events[0]
    )
    event.setdefault("event_timing", "UNKNOWN")

    report_date = date.fromisoformat(
        event[
            "earnings_date"
        ]
    )

    event[
        "days_until_earnings"
    ] = (
        report_date
        - market_date
    ).days

    continuity = record_confirmed_event(
        ticker,
        event,
        now_utc
    )
    metadata.update(continuity)
    metadata["event_continuity_status"] = (
        "DATE_CHANGED"
        if continuity["earnings_date_changed"]
        else "NEW_FISCAL_PERIOD" if continuity["new_fiscal_period"]
        else "CONFIRMED"
    )

    return {
        "event": event,
        "earnings_data_status":
            "CONFIRMED",
        "calendar_metadata": metadata,
        "error": None
    }


def get_next_earnings(
    ticker,
    now_utc=None,
    market_session_close=
        _SESSION_CLOSE_UNSET
):
    """
    Backward-compatible event-only lookup.
    """

    lookup = get_earnings_lookup(
        ticker,
        now_utc=now_utc,
        market_session_close=
            market_session_close
    )

    if (
            lookup[
                "earnings_data_status"
            ]
            in {
                "CALENDAR_UNAVAILABLE",
                "STALE_CALENDAR"
            }
    ):
        raise RuntimeError(
            lookup.get(
                "error"
            )
            or "Earnings calendar unavailable."
        )

    return lookup[
        "event"
    ]


# ==========================================
# EARNINGS RISK
# ==========================================

def classify_earnings_risk(
    earnings
):

    if earnings is None:

        return {
            "earnings_risk":
                "UNKNOWN",

            "earnings_penalty":
                0
        }


    if earnings.get("event_context") == "POST_EARNINGS_WINDOW":
        return {
            "earnings_risk": "POST_EVENT",
            "earnings_penalty": 20
        }

    days = earnings[
        "days_until_earnings"
    ]


    if days <= 3:

        risk = "EXTREME"
        penalty = 20

    elif days <= 7:

        risk = "HIGH"
        penalty = 15

    elif days <= 14:

        risk = "MODERATE"
        penalty = 8

    elif days <= 30:

        risk = "LOW"
        penalty = 3

    else:

        risk = "CLEAR"
        penalty = 0


    return {
        "earnings_risk":
            risk,

        "earnings_penalty":
            penalty
    }


# ==========================================
# TEST
# ==========================================

if __name__ == "__main__":

    ticker = "CRM"


    print()
    print("=" * 60)
    print("EARNINGS TEST")
    print("=" * 60)


    try:

        lookup = get_earnings_lookup(
            ticker
        )

        earnings = lookup[
            "event"
        ]


        if earnings is None:

            print(
                f"{ticker}: "
                "Earnings date unconfirmed | "
                "Data status: "
                f"{lookup['earnings_data_status']}"
            )


        else:

            risk = classify_earnings_risk(
                earnings
            )


            print(
                f"Ticker: "
                f"{ticker}"
            )

            print(
                f"Earnings Date: "
                f"{earnings['earnings_date']}"
            )

            print(
                f"Days Until Earnings: "
                f"{earnings['days_until_earnings']}"
            )

            print(
                f"EPS Estimate: "
                f"{earnings['eps_estimate']}"
            )

            print(
                f"Earnings Risk: "
                f"{risk['earnings_risk']}"
            )

            print(
                f"Score Penalty: "
                f"-{risk['earnings_penalty']}"
            )


    except Exception as e:

        print(
            f"Earnings lookup failed: "
            f"{type(e).__name__}"
        )
