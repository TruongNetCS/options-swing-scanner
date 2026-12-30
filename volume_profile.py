import os
import random
import time
import requests
from scan_controls import record_request, next_page
import numpy as np
import pandas as pd

from datetime import (
    datetime,
    timedelta,
    timezone
)

from pathlib import Path

from dotenv import load_dotenv
from config import ALPACA_HISTORY_DELAY_MINUTES
from options_chain import get_market_session_close

load_dotenv()

ALPACA_API_KEY = os.getenv(
    "ALPACA_API_KEY"
)


ALPACA_SECRET_KEY = os.getenv(
    "ALPACA_SECRET_KEY"
)



# ==========================================
# SETTINGS
# ==========================================

# ==========================================
# INTRADAY DATA CACHE
# ==========================================

INTRADAY_CACHE_DIR = (
    Path(__file__).with_name(
        "intraday_cache"
    )
)


INTRADAY_CACHE_MAX_AGE_HOURS = 12

INTRADAY_CHECKPOINT_MAX_AGE_HOURS = 48

INTRADAY_REFRESH_OVERLAP_HOURS = 24

INTRADAY_MAX_REQUEST_ATTEMPTS = 6

INTRADAY_RETRY_MAX_SECONDS = 60

INTRADAY_PAGE_DELAY_SECONDS = 0.15


INTRADAY_CACHE_VERSION = "v2"

_intraday_http_session = None

PROFILE_LOOKBACK_CALENDAR_DAYS = 220

TARGET_VALIDATION_LOOKBACK_CALENDAR_DAYS = 800

TARGET_VALIDATION_MAX_SESSIONS = 504

TARGET_VALIDATION_PROFILE_PERIODS = [
    252,
    504
]

PROFILE_PERIODS = [
    20,
    60,
    120
]

PROFILE_BINS = 80

TARGET_VALIDATION_MAX_BINS = 320

TARGET_VALIDATION_COVERAGE_TOLERANCE_DAYS = 7

VALUE_AREA_PERCENT = 0.70

# ==========================================
# KEY LEVEL CLUSTER SETTINGS
# ==========================================

CONFLUENCE_TOLERANCE_PCT = 0.0075

MAX_CONFLUENCE_CLUSTERS = 8


LEVEL_WEIGHTS = {
    "POC": 3.0,
    "HVN": 2.5,
    "VAH": 2.0,
    "VAL": 2.0,
    "LVN": 1.5
}

# ==========================================
# GET 30-MINUTE DATA
# ==========================================

def get_intraday_cache_path(
    ticker
):
    """
    Return the local cache file used for
    this ticker's Alpaca SIP 30-minute bars.
    """

    filename = (
        f"{ticker.upper()}"
        f"_alpaca_sip_30min_"
        f"{INTRADAY_CACHE_VERSION}.pkl"
    )


    return (
        INTRADAY_CACHE_DIR
        / filename
    )


def load_intraday_cache(
    ticker,
    allow_expired=False
):
    """
    Load recently downloaded intraday bars.

    Returns None when:
    - no cache exists
    - cache is too old and allow_expired is False
    - cache cannot be read
    - cached dataframe is empty
    """

    cache_path = (
        get_intraday_cache_path(
            ticker
        )
    )


    if not cache_path.exists():

        return None


    # ==========================================
    # CACHE AGE
    # ==========================================

    age_seconds = (
        time.time()
        - cache_path.stat().st_mtime
    )


    max_age_seconds = (
        INTRADAY_CACHE_MAX_AGE_HOURS
        * 60
        * 60
    )


    cache_expired = (
        age_seconds > max_age_seconds
    )


    if (
        cache_expired
        and not allow_expired
    ):

        print(
            f"{ticker}: Intraday cache "
            f"expired"
        )

        return None


    # ==========================================
    # READ CACHE
    # ==========================================

    try:

        df = pd.read_pickle(
            cache_path
        )


    except Exception as error:

        print(
            f"{ticker}: Could not read "
            f"intraday cache - {error}"
        )

        return None


    if (
        df is None
        or df.empty
    ):

        return None


    if "datetime" not in df.columns:
        print(
            f"{ticker}: Intraday cache "
            "missing datetime coverage"
        )

        return None


    cached_copy = df.copy()

    cached_copy.attrs[
        "intraday_cache_expired"
    ] = cache_expired


    if cache_expired:
        print(
            f"{ticker}: Intraday cache expired; "
            "using it only as a refresh base"
        )

    else:
        print(
            f"{ticker}: Using cached Alpaca "
            f"intraday bars "
            f"({len(df)} bars)"
        )


    return (
        cached_copy
    )


def save_intraday_cache(
    ticker,
    df,
    requested_start_utc=None
):
    """
    Save standardized Alpaca intraday bars
    for reuse during later scanner runs.
    """

    if (
        df is None
        or df.empty
    ):

        return


    INTRADAY_CACHE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


    cache_path = (
        get_intraday_cache_path(
            ticker
        )
    )


    try:

        cached_copy = df.copy()

        cache_datetimes = pd.to_datetime(
            cached_copy["datetime"],
            utc=True,
            errors="coerce"
        ).dropna()

        cached_copy.attrs[
            "cache_version"
        ] = INTRADAY_CACHE_VERSION

        cached_copy.attrs[
            "coverage_start_utc"
        ] = (
            cache_datetimes.min().isoformat()
            if not cache_datetimes.empty
            else None
        )

        cached_copy.attrs[
            "coverage_end_utc"
        ] = (
            cache_datetimes.max().isoformat()
            if not cache_datetimes.empty
            else None
        )

        if requested_start_utc is None:
            requested_start_utc = (
                cached_copy.attrs.get(
                    "requested_start_utc"
                )
            )

        cached_copy.attrs[
            "requested_start_utc"
        ] = (
            pd.Timestamp(
                requested_start_utc
            ).isoformat()
            if requested_start_utc is not None
            else None
        )

        temporary_path = cache_path.with_suffix(
            f"{cache_path.suffix}.tmp"
        )

        cached_copy.to_pickle(
            temporary_path
        )

        temporary_path.replace(
            cache_path
        )


        print(
            f"{ticker}: Saved intraday "
            f"bars to cache"
        )


    except Exception as error:

        # Cache failure should never stop
        # the actual scanner.

        print(
            f"{ticker}: Could not save "
            f"intraday cache - {error}"
        )


def get_intraday_checkpoint_path(ticker):
    """Return the private partial-download checkpoint path."""

    cache_path = get_intraday_cache_path(ticker)

    return cache_path.with_suffix(
        f"{cache_path.suffix}.checkpoint"
    )


def load_intraday_checkpoint(ticker):
    """Load a recent, structurally valid pagination checkpoint."""

    checkpoint_path = get_intraday_checkpoint_path(
        ticker
    )

    if not checkpoint_path.exists():
        return None

    age_seconds = (
        time.time()
        - checkpoint_path.stat().st_mtime
    )

    if age_seconds > (
        INTRADAY_CHECKPOINT_MAX_AGE_HOURS
        * 60
        * 60
    ):
        try:
            checkpoint_path.unlink()
        except OSError:
            pass

        return None

    try:
        checkpoint = pd.read_pickle(
            checkpoint_path
        )
    except Exception as error:
        print(
            f"{ticker}: Could not read intraday "
            f"checkpoint - {error}"
        )
        return None

    required_keys = {
        "ticker",
        "request_start_utc",
        "request_end_utc",
        "next_page_token",
        "page_number",
        "results"
    }

    if (
        not isinstance(checkpoint, dict)
        or not required_keys.issubset(
            checkpoint
        )
        or checkpoint.get("ticker")
        != ticker.upper()
        or not isinstance(
            checkpoint.get("results"),
            list
        )
        or not checkpoint.get(
            "next_page_token"
        )
    ):
        return None

    return checkpoint


def save_intraday_checkpoint(
    ticker,
    start_time,
    end_time,
    next_page_token,
    page_number,
    results
):
    """Atomically persist completed pages without promoting them."""

    if not next_page_token:
        return

    INTRADAY_CACHE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    checkpoint_path = get_intraday_checkpoint_path(
        ticker
    )
    temporary_path = checkpoint_path.with_suffix(
        f"{checkpoint_path.suffix}.tmp"
    )

    checkpoint = {
        "ticker": ticker.upper(),
        "request_start_utc":
            pd.Timestamp(start_time).isoformat(),
        "request_end_utc":
            pd.Timestamp(end_time).isoformat(),
        "next_page_token": next_page_token,
        "page_number": page_number,
        "results": list(results)
    }

    try:
        pd.to_pickle(
            checkpoint,
            temporary_path
        )
        temporary_path.replace(
            checkpoint_path
        )
    except Exception as error:
        print(
            f"{ticker}: Could not save intraday "
            f"checkpoint - {error}"
        )


def clear_intraday_checkpoint(ticker):
    """Remove a completed or incompatible partial checkpoint."""

    checkpoint_path = get_intraday_checkpoint_path(
        ticker
    )

    try:
        checkpoint_path.unlink(
            missing_ok=True
        )
    except OSError as error:
        print(
            f"{ticker}: Could not clear intraday "
            f"checkpoint - {error}"
        )


def get_intraday_http_session():
    """Reuse connections across Alpaca pagination requests."""

    global _intraday_http_session

    if _intraday_http_session is None:
        _intraday_http_session = requests.Session()

    return _intraday_http_session


def get_intraday_retry_delay(
    attempt,
    response=None
):
    """Return a bounded retry delay, honoring numeric Retry-After."""

    if response is not None:
        retry_after = response.headers.get(
            "Retry-After"
        )

        if retry_after is not None:
            try:
                return min(
                    max(
                        float(retry_after),
                        0.0
                    ),
                    INTRADAY_RETRY_MAX_SECONDS
                )
            except (TypeError, ValueError):
                pass

    backoff = min(
        2 ** attempt,
        INTRADAY_RETRY_MAX_SECONDS
    )

    return min(
        backoff + random.uniform(0.0, 0.5),
        INTRADAY_RETRY_MAX_SECONDS
    )


def download_intraday_window(
    ticker,
    start_time,
    end_time,
    session=None
):
    """Download one complete Alpaca window with resumable pages."""

    if session is None:
        session = get_intraday_http_session()

    url = (
        "https://data.alpaca.markets"
        f"/v2/stocks/{ticker}/bars"
    )

    headers = {
        "APCA-API-KEY-ID": ALPACA_API_KEY,
        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }

    params = {
        "timeframe": "30Min",
        "start": start_time.isoformat(),
        "end": end_time.isoformat(),
        "adjustment": "split",
        "feed": "sip",
        "sort": "asc",
        "limit": 10000
    }

    checkpoint = load_intraday_checkpoint(
        ticker
    )
    expected_start = pd.Timestamp(
        start_time
    ).isoformat()
    expected_end = pd.Timestamp(
        end_time
    ).isoformat()

    if checkpoint is not None and (
        checkpoint["request_start_utc"]
        == expected_start
        and checkpoint["request_end_utc"]
        == expected_end
    ):
        all_results = list(
            checkpoint["results"]
        )
        page_token = checkpoint[
            "next_page_token"
        ]
        page_number = (
            int(checkpoint["page_number"])
            + 1
        )
        print(
            f"{ticker}: Resuming Alpaca intraday "
            f"download at page {page_number}"
        )
    else:
        if checkpoint is not None:
            clear_intraday_checkpoint(
                ticker
            )

        all_results = []
        page_token = None
        page_number = 1

    seen_pages = {page_token} if page_token else set()
    while True:
        print(
            f"{ticker}: Downloading Alpaca "
            f"intraday page {page_number}..."
        )

        request_params = params.copy()

        if page_token:
            request_params["page_token"] = (
                page_token
            )

        response = None

        for attempt in range(
            INTRADAY_MAX_REQUEST_ATTEMPTS
        ):
            try:
                record_request("Alpaca")
                response = session.get(
                    url,
                    headers=headers,
                    params=request_params,
                    timeout=30
                )
            except requests.exceptions.RequestException as error:
                if attempt >= (
                    INTRADAY_MAX_REQUEST_ATTEMPTS
                    - 1
                ):
                    raise

                wait_seconds = (
                    get_intraday_retry_delay(
                        attempt
                    )
                )
                print(
                    f"{ticker}: Alpaca connection "
                    f"issue on page {page_number}, "
                    f"attempt {attempt + 1}: {error}"
                )
                print(
                    f"{ticker}: Retrying in "
                    f"{wait_seconds:.1f}s..."
                )
                time.sleep(wait_seconds)
                continue

            retryable_status = (
                response.status_code == 429
                or response.status_code >= 500
            )

            if (
                retryable_status
                and attempt < (
                    INTRADAY_MAX_REQUEST_ATTEMPTS
                    - 1
                )
            ):
                wait_seconds = (
                    get_intraday_retry_delay(
                        attempt,
                        response=response
                    )
                )
                print(
                    f"{ticker}: Alpaca temporary "
                    f"API issue "
                    f"({response.status_code}) on "
                    f"page {page_number}. Retrying "
                    f"in {wait_seconds:.1f}s..."
                )
                time.sleep(wait_seconds)
                continue

            response.raise_for_status()
            break

        if response is None:
            raise RuntimeError(
                "No response from Alpaca."
            )

        data = response.json()
        results = data.get("bars")
        if not isinstance(results, list) or (page_token and not results):
            raise ValueError("Missing intraday page")

        print(
            f"{ticker}: Page {page_number}: "
            f"{len(results)} 30-minute bars "
            "returned"
        )

        all_results.extend(results)
        page_token = next_page(data, seen_pages)

        if not page_token:
            clear_intraday_checkpoint(
                ticker
            )
            break

        save_intraday_checkpoint(
            ticker,
            start_time,
            end_time,
            page_token,
            page_number,
            all_results
        )
        time.sleep(
            INTRADAY_PAGE_DELAY_SECONDS
        )
        page_number += 1

    return all_results

def get_intraday_bars(
    ticker,
    calendar_days=PROFILE_LOOKBACK_CALENDAR_DAYS,
    *, expected_close=None
):
    """
    Fetch 30-minute historical stock bars from Alpaca SIP.

    Expired caches may seed an incremental refresh, but are never
    returned as current unless the refresh request completes.
    """

    delayed_end = (
        datetime.now(timezone.utc)
        - timedelta(minutes=ALPACA_HISTORY_DELAY_MINUTES)
    )
    end_time = delayed_end.replace(
        minute=(delayed_end.minute // 30) * 30,
        second=0,
        microsecond=0
    )
    requested_start_time = (
        end_time
        - timedelta(days=calendar_days)
    )
    download_start = requested_start_time
    download_end = end_time

    cached_df = load_intraday_cache(
        ticker,
        allow_expired=True
    )
    cached_df_for_merge = None
    cache_covers_start = False
    cache_expired = False
    requested_start_for_save = (
        requested_start_time
    )

    if cached_df is not None:
        cache_datetimes = pd.to_datetime(
            cached_df["datetime"],
            utc=True,
            errors="coerce"
        ).dropna()

        if not cache_datetimes.empty:
            cached_df_for_merge = cached_df
            cache_expired = bool(
                cached_df.attrs.get(
                    "intraday_cache_expired",
                    False
                )
            )

            requested_cache_start = pd.to_datetime(
                cached_df.attrs.get(
                    "requested_start_utc"
                ),
                utc=True,
                errors="coerce"
            )

            if not pd.isna(
                requested_cache_start
            ):
                requested_start_for_save = min(
                    requested_start_time,
                    requested_cache_start.to_pydatetime()
                )
            actual_cache_start = (
                cache_datetimes.min()
            )
            cache_coverage_start = (
                requested_cache_start
                if not pd.isna(
                    requested_cache_start
                )
                else actual_cache_start
            )
            coverage_tolerance = timedelta(
                days=(
                    TARGET_VALIDATION_COVERAGE_TOLERANCE_DAYS
                )
            )
            cache_covers_start = (
                cache_coverage_start
                <= (
                    requested_start_time
                    + coverage_tolerance
                )
            )

            if expected_close is not None:
                regular = filter_regular_session(cached_df)
                regular = regular.loc[regular["datetime"] < expected_close]
                if not latest_session_complete(regular, expected_close.date(), expected_close):
                    cache_expired = True

            if (
                cache_covers_start
                and not cache_expired
            ):
                return cached_df

            if (
                cache_covers_start
                and cache_expired
            ):
                download_start = max(
                    requested_start_time,
                    cache_datetimes.max().to_pydatetime()
                    - timedelta(
                        hours=(
                            INTRADAY_REFRESH_OVERLAP_HOURS
                        )
                    )
                )
                if expected_close is not None:
                    # A later partial session in the cache must not hide gaps in the expected one.
                    download_start = min(download_start, expected_close - timedelta(hours=8))
                print(
                    f"{ticker}: Refreshing only the "
                    "missing recent intraday tail"
                )

            elif not cache_expired:
                download_end = min(
                    end_time,
                    actual_cache_start.to_pydatetime()
                    - timedelta(microseconds=1)
                )
                print(
                    f"{ticker}: Intraday cache does "
                    "not cover requested "
                    f"{calendar_days}-day history; "
                    "downloading older bars"
                )

                if (
                    requested_start_time
                    >= download_end
                ):
                    return cached_df

            else:
                print(
                    f"{ticker}: Expired cache also "
                    "lacks requested historical "
                    "coverage; refreshing the full "
                    "requested window"
                )

    if (
        not ALPACA_API_KEY
        or not ALPACA_SECRET_KEY
    ):
        raise RuntimeError(
            "Alpaca API credentials "
            "not found in .env"
        )

    all_results = download_intraday_window(
        ticker,
        download_start,
        download_end,
        get_intraday_http_session()
    )

    if not all_results:
        if cached_df_for_merge is not None:
            if not (
                cache_expired
                and cache_covers_start
            ):
                save_intraday_cache(
                    ticker,
                    cached_df_for_merge,
                    requested_start_utc=(
                        requested_start_for_save
                    )
                )
            return cached_df_for_merge

        return None

    print(
        f"{ticker}: Total 30-minute bars: "
        f"{len(all_results)}"
    )

    df = pd.DataFrame(all_results)
    df = df.rename(
        columns={
            "o": "open",
            "h": "high",
            "l": "low",
            "c": "close",
            "v": "volume",
            "vw": "vwap",
            "t": "timestamp"
        }
    )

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
                f"Missing Alpaca column: "
                f"{column}"
            )

    df = df.drop_duplicates(
        subset=["timestamp"]
    )
    df["datetime"] = (
        pd.to_datetime(
            df["timestamp"],
            utc=True
        )
        .dt.tz_convert(
            "America/New_York"
        )
    )

    if cached_df_for_merge is not None:
        df = pd.concat(
            [cached_df_for_merge, df],
            ignore_index=True,
            sort=False
        )
        df = df.drop_duplicates(
            subset=["timestamp"],
            keep="last"
        )

    df = (
        df.sort_values("datetime")
        .reset_index(drop=True)
    )

    save_intraday_cache(
        ticker,
        df,
        requested_start_utc=(
            requested_start_for_save
        )
    )

    return df

# ==========================================
# REGULAR MARKET HOURS
# ==========================================

def filter_regular_session(df):
    """
    Keep only bars starting during
    regular market hours:

    9:30 AM - 4:00 PM Eastern.
    """

    if df is None or df.empty:

        return None


    df = df.copy()


    df["hour"] = (
        df["datetime"].dt.hour
    )

    df["minute"] = (
        df["datetime"].dt.minute
    )


    minute_of_day = (
        df["hour"] * 60
        + df["minute"]
    )


    market_open = (
        9 * 60
        + 30
    )

    market_close = (
        16 * 60
    )


    mask = (
        (minute_of_day >= market_open)
        & (minute_of_day < market_close)
    )


    df = df.loc[
        mask
    ].copy()


    df["session_date"] = (
        df["datetime"].dt.date
    )


    return df.reset_index(
        drop=True
    )


# ==========================================
# CREATE HOURLY RTH BARS
# ==========================================

def build_hourly_bars(df):
    """
    Combine 30-minute regular-session bars
    into hourly bars aligned from 9:30 AM.

    Example:

    9:30 + 10:00 -> first hourly bar
    10:30 + 11:00 -> second hourly bar
    ...
    15:30 -> final partial-session bar
    """

    if df is None or df.empty:

        return None


    df = df.copy()


    minute_of_day = (
        df["datetime"].dt.hour * 60
        + df["datetime"].dt.minute
    )


    market_open_minutes = (
        9 * 60
        + 30
    )


    minutes_from_open = (
        minute_of_day
        - market_open_minutes
    )


    df["hour_slot"] = (
        minutes_from_open
        // 60
    )


    grouped = (
        df.groupby(
            [
                "session_date",
                "hour_slot"
            ],
            sort=True
        )
    )


    hourly = grouped.agg(
        datetime=(
            "datetime",
            "first"
        ),

        open=(
            "open",
            "first"
        ),

        high=(
            "high",
            "max"
        ),

        low=(
            "low",
            "min"
        ),

        close=(
            "close",
            "last"
        ),

        volume=(
            "volume",
            "sum"
        )
    ).reset_index()


    hourly = hourly.sort_values(
        "datetime"
    ).reset_index(
        drop=True
    )


    return hourly


# ==========================================
# LAST N TRADING SESSIONS
# ==========================================

def get_last_sessions(
    df,
    session_count
):
    """
    Select the most recent N unique
    trading sessions.
    """

    if df is None or df.empty:

        return None


    session_dates = (
        pd.Series(
            df["session_date"]
            .unique()
        )
        .sort_values()
        .tolist()
    )


    selected_dates = (
        session_dates[
            -session_count:
        ]
    )


    result = df[
        df["session_date"]
        .isin(
            selected_dates
        )
    ].copy()


    return result.reset_index(
        drop=True
    )


# ==========================================
# VALUE AREA
# ==========================================

def calculate_value_area(
    profile,
    target_percent=VALUE_AREA_PERCENT
):
    """
    Starting at the Point of Control,
    expand outward until the selected
    bins contain approximately 70% of
    total profile volume.
    """

    volumes = (
        profile["volume"]
        .to_numpy()
    )


    total_volume = (
        volumes.sum()
    )


    if total_volume <= 0:

        return None, None


    poc_index = int(
        np.argmax(
            volumes
        )
    )


    selected = {
        poc_index
    }


    accumulated_volume = (
        volumes[poc_index]
    )


    target_volume = (
        total_volume
        * target_percent
    )


    left = (
        poc_index - 1
    )

    right = (
        poc_index + 1
    )


    while (
        accumulated_volume
        < target_volume
    ):

        left_volume = (
            volumes[left]
            if left >= 0
            else -1
        )

        right_volume = (
            volumes[right]
            if right < len(volumes)
            else -1
        )


        if (
            left_volume < 0
            and right_volume < 0
        ):

            break


        if right_volume > left_volume:

            selected.add(
                right
            )

            accumulated_volume += (
                right_volume
            )

            right += 1


        else:

            selected.add(
                left
            )

            accumulated_volume += (
                left_volume
            )

            left -= 1


    lowest_index = min(
        selected
    )

    highest_index = max(
        selected
    )


    val = profile.iloc[
        lowest_index
    ]["price_low"]


    vah = profile.iloc[
        highest_index
    ]["price_high"]


    return (
        round(
            float(val),
            2
        ),
        round(
            float(vah),
            2
        )
    )


# ==========================================
# NODE DETECTION
# ==========================================

def select_separated_nodes(
    candidates,
    max_nodes=3,
    minimum_bin_distance=3
):
    """
    Prevent several adjacent bins from
    being reported as separate key nodes.
    """

    selected = []


    for candidate in candidates:

        index = candidate["index"]


        too_close = any(

            abs(
                index
                - existing["index"]
            )
            < minimum_bin_distance

            for existing in selected
        )


        if too_close:

            continue


        selected.append(
            candidate
        )


        if len(selected) >= max_nodes:

            break


    return selected


def identify_volume_nodes(
    profile,
    current_price
):
    """
    Identify major high-volume and
    low-volume nodes.

    HVNs:
    major local peaks in volume.

    LVNs:
    major local valleys in volume.
    """

    volumes = (
        profile["volume"]
        .to_numpy(
            dtype=float
        )
    )


    if len(volumes) < 5:

        return [], []


    # Mild smoothing to reduce
    # one-bin noise.

    kernel = np.array(
        [
            0.25,
            0.50,
            0.25
        ]
    )


    smooth = np.convolve(
        volumes,
        kernel,
        mode="same"
    )


    positive = smooth[
        smooth > 0
    ]


    if len(positive) == 0:

        return [], []


    high_threshold = (
        np.percentile(
            positive,
            75
        )
    )


    low_threshold = (
        np.percentile(
            positive,
            35
        )
    )


    hvn_candidates = []

    lvn_candidates = []


    for index in range(
        1,
        len(smooth) - 1
    ):

        current = smooth[
            index
        ]


        previous = smooth[
            index - 1
        ]

        following = smooth[
            index + 1
        ]


        price = float(
            profile.iloc[
                index
            ]["price"]
        )


        # ======================================
        # HIGH VOLUME NODE
        # ======================================

        if (
            current >= previous
            and current > following
            and current >= high_threshold
        ):

            hvn_candidates.append(
                {
                    "index": index,
                    "price": price,
                    "volume": current
                }
            )


        # ======================================
        # LOW VOLUME NODE
        # ======================================

        if (
            current <= previous
            and current < following
            and current <= low_threshold
            and current > 0
        ):

            lvn_candidates.append(
                {
                    "index": index,
                    "price": price,
                    "volume": current,
                    "distance":
                        abs(
                            price
                            - current_price
                        )
                }
            )


    # Strongest HVNs first

    hvn_candidates.sort(
        key=lambda x:
            x["volume"],
        reverse=True
    )


    # Most relevant LVNs =
    # closest valleys to current price

    lvn_candidates.sort(
        key=lambda x:
            x["distance"]
    )


    hvns = select_separated_nodes(
        hvn_candidates,
        max_nodes=3
    )


    lvns = select_separated_nodes(
        lvn_candidates,
        max_nodes=3
    )


    hvn_prices = [
        round(
            node["price"],
            2
        )
        for node in hvns
    ]


    lvn_prices = [
        round(
            node["price"],
            2
        )
        for node in lvns
    ]


    return (
        hvn_prices,
        lvn_prices
    )


# ==========================================
# BUILD VOLUME PROFILE
# ==========================================

def build_volume_profile(
    df,
    session_count,
    bin_count=PROFILE_BINS
):
    """
    Build an approximate volume-by-price
    profile from hourly bars.

    Each hourly candle's total volume is
    distributed evenly across bins with positive price overlap.
    Flat bars use the bin containing the price, with the profile
    maximum included in the final bin.
    """

    selected = get_last_sessions(
        df,
        session_count
    )


    if (
        selected is None
        or selected.empty
    ):

        return None


    profile_low = float(
        selected["low"].min()
    )


    profile_high = float(
        selected["high"].max()
    )


    if profile_high <= profile_low:

        return None


    edges = np.linspace(
        profile_low,
        profile_high,
        bin_count + 1
    )


    bin_volumes = np.zeros(
        bin_count,
        dtype=float
    )


    # ==========================================
    # DISTRIBUTE EACH BAR'S VOLUME
    # ==========================================

    for _, bar in selected.iterrows():

        bar_low = float(
            bar["low"]
        )

        bar_high = float(
            bar["high"]
        )

        bar_volume = float(
            bar["volume"]
        )


        if bar_volume <= 0:

            continue


        start_index = (
            np.searchsorted(
                edges,
                bar_low,
                side="right"
            )
            - 1
        )


        start_index = max(
            0,
            min(
                start_index,
                bin_count - 1
            )
        )


        # The upper insertion point is exclusive. An exact high on an
        # edge contributes nothing to the bin starting at that edge.
        if bar_high == bar_low:
            bin_volumes[start_index] += bar_volume
            continue

        stop = min(np.searchsorted(edges, bar_high, side="left"), bin_count)
        if stop > start_index:
            bin_volumes[start_index:stop] += bar_volume / (stop - start_index)


    price_low = edges[:-1]

    price_high = edges[1:]

    price_center = (
        price_low
        + price_high
    ) / 2


    profile = pd.DataFrame(
        {
            "price_low":
                price_low,

            "price_high":
                price_high,

            "price":
                price_center,

            "volume":
                bin_volumes
        }
    )


    # ==========================================
    # POINT OF CONTROL
    # ==========================================

    poc_index = int(
        profile["volume"]
        .idxmax()
    )


    poc = float(
        profile.loc[
            poc_index,
            "price"
        ]
    )


    # ==========================================
    # VALUE AREA
    # ==========================================

    val, vah = (
        calculate_value_area(
            profile
        )
    )


    current_price = float(
        selected.iloc[-1][
            "close"
        ]
    )


    # ==========================================
    # VOLUME NODES
    # ==========================================

    hvns, lvns = (
        identify_volume_nodes(
            profile,
            current_price
        )
    )


    return {
        "sessions":
            len(
                selected[
                    "session_date"
                ].unique()
            ),

        "bars":
            len(selected),

        "current_price":
            round(
                current_price,
                2
            ),

        "profile_low":
            round(
                profile_low,
                2
            ),

        "profile_high":
            round(
                profile_high,
                2
            ),

        "poc":
            round(
                poc,
                2
            ),

        "vah":
            vah,

        "val":
            val,

        "hvn":
            hvns,

        "lvn":
            lvns,

        "profile":
            profile
    }

def collect_volume_levels(
    profiles
):
    """
    Convert all 20D / 60D / 120D
    volume-profile levels into one
    standardized list.

    Avoid double-counting an HVN when
    it is essentially the same level
    as the POC.
    """

    levels = []


    for timeframe, profile in (
        profiles.items()
    ):

        if profile is None:

            continue


        profile_range = (
            profile["profile_high"]
            - profile["profile_low"]
        )


        bin_width = (
            profile_range
            / profile.get(
                "bin_count",
                PROFILE_BINS
            )
        )


        # ======================================
        # CORE PROFILE LEVELS
        # ======================================

        core_levels = [
            (
                "POC",
                profile["poc"]
            ),
            (
                "VAH",
                profile["vah"]
            ),
            (
                "VAL",
                profile["val"]
            )
        ]


        for level_type, price in (
            core_levels
        ):

            if price is None:

                continue


            levels.append(
                {
                    "timeframe":
                        timeframe.upper(),

                    "type":
                        level_type,

                    "price":
                        float(price),

                    "weight":
                        LEVEL_WEIGHTS[
                            level_type
                        ]
                }
            )


        # ======================================
        # HIGH VOLUME NODES
        # ======================================

        for price in profile["hvn"]:

            # POC is inherently a major
            # high-volume area.
            #
            # Avoid counting an HVN as a
            # separate signal when it is
            # effectively the same bin.

            if (
                abs(
                    price
                    - profile["poc"]
                )
                <= bin_width * 0.75
            ):

                continue


            levels.append(
                {
                    "timeframe":
                        timeframe.upper(),

                    "type":
                        "HVN",

                    "price":
                        float(price),

                    "weight":
                        LEVEL_WEIGHTS[
                            "HVN"
                        ]
                }
            )


        # ======================================
        # LOW VOLUME NODES
        # ======================================

        for price in profile["lvn"]:

            levels.append(
                {
                    "timeframe":
                        timeframe.upper(),

                    "type":
                        "LVN",

                    "price":
                        float(price),

                    "weight":
                        LEVEL_WEIGHTS[
                            "LVN"
                        ]
                }
            )


    return levels

def cluster_volume_levels(
    levels,
    current_price,
    tolerance_pct=CONFLUENCE_TOLERANCE_PCT,
    max_clusters=MAX_CONFLUENCE_CLUSTERS,
    include_single_timeframe=False
):
    """
    Group nearby volume-profile levels
    into key price zones.
    """

    if not levels:
        return []


    tolerance_dollars = (
        current_price
        * tolerance_pct
    )


    sorted_levels = sorted(
        levels,
        key=lambda x:
            x["price"]
    )


    raw_clusters = []


    # ==========================================
    # BUILD CLUSTERS
    # ==========================================

    for level in sorted_levels:

        added = False


        for cluster in raw_clusters:

            total_weight = sum(
                item["weight"]
                for item in cluster
            )


            weighted_center = (
                sum(
                    item["price"]
                    * item["weight"]
                    for item in cluster
                )
                / total_weight
            )


            if (
                abs(
                    level["price"]
                    - weighted_center
                )
                <= tolerance_dollars
            ):

                cluster.append(
                    level
                )

                added = True

                break


        if not added:

            raw_clusters.append(
                [
                    level
                ]
            )


    results = []


    # ==========================================
    # ANALYZE CLUSTERS
    # ==========================================

    for cluster in raw_clusters:

        cluster_timeframes = set(
            item["timeframe"]
            for item in cluster
        )


        # True confluence must come from
        # at least two different timeframes.

        if (
                len(cluster_timeframes) < 2
                and not include_single_timeframe
        ):

            continue


        total_weight = sum(
            item["weight"]
            for item in cluster
        )


        center = (
            sum(
                item["price"]
                * item["weight"]
                for item in cluster
            )
            / total_weight
        )


        price_low = min(
            item["price"]
            for item in cluster
        )


        price_high = max(
            item["price"]
            for item in cluster
        )


        timeframes = sorted(
            set(
                item["timeframe"]
                for item in cluster
            )
        )


        level_types = sorted(
            set(
                item["type"]
                for item in cluster
            )
        )


        timeframe_count = len(
            timeframes
        )


        source_count = len(
            cluster
        )


        # ==========================================
        # STRENGTH
        # ==========================================

        strength_score = (
            total_weight
            + (
                max(
                    timeframe_count - 1,
                    0
                )
                * 1.5
            )
        )


        if (
            timeframe_count >= 3
            or strength_score >= 8
        ):

            strength = "STRONG"


        elif (
            timeframe_count >= 2
            or strength_score >= 5
        ):

            strength = "MODERATE"


        else:

            strength = "WEAK"


        # ==========================================
        # LOCATION VS CURRENT PRICE
        # ==========================================

        if (
            price_low
            <= current_price
            <= price_high
        ):

            relation = "AT PRICE"


        elif center > current_price:

            relation = "ABOVE"


        else:

            relation = "BELOW"


        distance_pct = (
            (
                center
                - current_price
            )
            / current_price
        ) * 100


        sources = [
            {
                "timeframe":
                    item["timeframe"],

                "type":
                    item["type"],

                "price":
                    round(
                        item["price"],
                        2
                    )
            }

            for item in cluster
        ]


        results.append(
            {
                "center":
                    round(
                        center,
                        2
                    ),

                "low":
                    round(
                        price_low,
                        2
                    ),

                "high":
                    round(
                        price_high,
                        2
                    ),

                "relation":
                    relation,

                "distance_pct":
                    round(
                        distance_pct,
                        2
                    ),

                "strength":
                    strength,

                "strength_score":
                    round(
                        strength_score,
                        1
                    ),

                "source_count":
                    source_count,

                "timeframe_count":
                    timeframe_count,

                "timeframes":
                    timeframes,

                "level_types":
                    level_types,

                "sources":
                    sources
            }
        )


    # ==========================================
    # MOST RELEVANT FIRST
    # ==========================================

    results.sort(
        key=lambda x: (
            abs(
                x["distance_pct"]
            ),
            -x["strength_score"]
        )
    )


    if max_clusters is None:
        return results

    return results[
        :max_clusters
    ]


# ==========================================
# REFERENCE LEVEL COMPARISON
# ==========================================

def compare_reference_levels(
    volume_result,
    reference_levels
):
    """
    Compare daily chart / trade levels
    against multi-timeframe volume zones.

    Also identify reference prices that
    lie outside the full analyzed
    volume-profile range.
    """

    clusters = volume_result.get(
        "confluence_clusters",
        []
    )


    profiles = volume_result.get(
        "profiles",
        {}
    )


    comparisons = {}


    # ==========================================
    # FIND FULL ANALYZED PRICE RANGE
    # ==========================================

    valid_profiles = [
        profile
        for profile in profiles.values()
        if profile is not None
    ]


    if valid_profiles:

        overall_profile_low = min(
            profile["profile_low"]
            for profile in valid_profiles
        )

        overall_profile_high = max(
            profile["profile_high"]
            for profile in valid_profiles
        )

    else:

        overall_profile_low = None
        overall_profile_high = None


    # ==========================================
    # ANALYZE EACH REFERENCE LEVEL
    # ==========================================

    for name, price in (
        reference_levels.items()
    ):

        if price is None:

            continue


        price = float(
            price
        )


        # ======================================
        # ABOVE ALL ANALYZED HISTORY
        # ======================================

        if (
            overall_profile_high is not None
            and price > overall_profile_high
        ):

            distance_pct = (
                (
                    price
                    - overall_profile_high
                )
                / price
            ) * 100


            comparisons[
                name
            ] = {

                "price":
                    round(
                        price,
                        2
                    ),

                "location":
                    "ABOVE PROFILE RANGE",

                "proximity":
                    "OUTSIDE RANGE",

                "profile_boundary":
                    round(
                        overall_profile_high,
                        2
                    ),

                "boundary_distance_pct":
                    round(
                        distance_pct,
                        2
                    ),

                "nearest_zone_low":
                    None,

                "nearest_zone_high":
                    None,

                "nearest_zone_center":
                    None,

                "zone_strength":
                    None,

                "zone_timeframes":
                    [],

                "zone_level_types":
                    [],

                "edge_distance_pct":
                    None,

                "center_distance_pct":
                    None
            }


            continue


        # ======================================
        # BELOW ALL ANALYZED HISTORY
        # ======================================

        if (
            overall_profile_low is not None
            and price < overall_profile_low
        ):

            distance_pct = (
                (
                    overall_profile_low
                    - price
                )
                / price
            ) * 100


            comparisons[
                name
            ] = {

                "price":
                    round(
                        price,
                        2
                    ),

                "location":
                    "BELOW PROFILE RANGE",

                "proximity":
                    "OUTSIDE RANGE",

                "profile_boundary":
                    round(
                        overall_profile_low,
                        2
                    ),

                "boundary_distance_pct":
                    round(
                        distance_pct,
                        2
                    ),

                "nearest_zone_low":
                    None,

                "nearest_zone_high":
                    None,

                "nearest_zone_center":
                    None,

                "zone_strength":
                    None,

                "zone_timeframes":
                    [],

                "zone_level_types":
                    [],

                "edge_distance_pct":
                    None,

                "center_distance_pct":
                    None
            }


            continue


        # ======================================
        # INSIDE PROFILE RANGE BUT
        # NO CONFLUENCE CLUSTERS
        # ======================================

        if not clusters:

            comparisons[
                name
            ] = {

                "price":
                    round(
                        price,
                        2
                    ),

                "location":
                    "INSIDE PROFILE RANGE",

                "proximity":
                    "NO CLUSTER",

                "profile_boundary":
                    None,

                "boundary_distance_pct":
                    None,

                "nearest_zone_low":
                    None,

                "nearest_zone_high":
                    None,

                "nearest_zone_center":
                    None,

                "zone_strength":
                    None,

                "zone_timeframes":
                    [],

                "zone_level_types":
                    [],

                "edge_distance_pct":
                    None,

                "center_distance_pct":
                    None
            }


            continue


        # ======================================
        # FIND NEAREST CONFLUENCE ZONE
        # ======================================

        nearest = min(
            clusters,
            key=lambda cluster:
                abs(
                    cluster["center"]
                    - price
                )
        )


        # ======================================
        # LEVEL INSIDE ZONE
        # ======================================

        if (
            nearest["low"]
            <= price
            <= nearest["high"]
        ):

            location = (
                "INSIDE ZONE"
            )

            edge_distance_pct = 0.0


        # ======================================
        # ZONE ABOVE LEVEL
        # ======================================

        elif nearest["low"] > price:

            location = (
                "ZONE ABOVE"
            )

            edge_distance_pct = (
                (
                    nearest["low"]
                    - price
                )
                / price
            ) * 100


        # ======================================
        # ZONE BELOW LEVEL
        # ======================================

        else:

            location = (
                "ZONE BELOW"
            )

            edge_distance_pct = (
                (
                    price
                    - nearest["high"]
                )
                / price
            ) * 100


        center_distance_pct = (
            (
                nearest["center"]
                - price
            )
            / price
        ) * 100


        if edge_distance_pct <= 0.50:

            proximity = (
                "VERY CLOSE"
            )


        elif edge_distance_pct <= 1.50:

            proximity = (
                "NEAR"
            )


        elif edge_distance_pct <= 3.00:

            proximity = (
                "MODERATE"
            )


        else:

            proximity = (
                "DISTANT"
            )


        comparisons[
            name
        ] = {

            "price":
                round(
                    price,
                    2
                ),

            "location":
                location,

            "proximity":
                proximity,

            "profile_boundary":
                None,

            "boundary_distance_pct":
                None,

            "nearest_zone_low":
                nearest["low"],

            "nearest_zone_high":
                nearest["high"],

            "nearest_zone_center":
                nearest["center"],

            "zone_strength":
                nearest["strength"],

            "zone_timeframes":
                nearest["timeframes"],

            "zone_level_types":
                nearest.get(
                    "level_types",
                    []
                ),

            "edge_distance_pct":
                round(
                    edge_distance_pct,
                    2
                ),

            "center_distance_pct":
                round(
                    center_distance_pct,
                    2
                )
        }


    return comparisons


def calculate_adaptive_profile_bins(
    hourly,
    session_count,
    reference_bin_width
):
    """
    Preserve approximately the 120-session
    profile's dollar resolution when a deeper
    validation profile spans a wider range.
    """

    selected = get_last_sessions(
        hourly,
        session_count
    )

    if selected is None or selected.empty:
        return PROFILE_BINS

    try:
        reference_bin_width = float(
            reference_bin_width
        )

    except (
        TypeError,
        ValueError
    ):
        reference_bin_width = 0

    if reference_bin_width <= 0:
        return PROFILE_BINS

    price_range = (
        float(selected["high"].max())
        - float(selected["low"].min())
    )

    desired_bins = int(
        np.ceil(
            price_range
            / reference_bin_width
        )
    )

    return max(
        PROFILE_BINS,
        min(
            desired_bins,
            TARGET_VALIDATION_MAX_BINS
        )
    )


def build_target_validation_context_from_hourly(
    hourly,
    base_volume_result,
    max_sessions=
        TARGET_VALIDATION_MAX_SESSIONS
):
    """
    Build validation-only 252-session and deeper
    profiles without changing the base profiles
    used for entry selection or scoring.
    """

    if hourly is None or hourly.empty:
        return {
            "status": "INSUFFICIENT",
            "reason": "NO_EXTENDED_HOURLY_BARS",
            "profiles": {},
            "validation_clusters": []
        }

    session_dates = sorted(
        set(
            hourly["session_date"]
        )
    )

    sessions_available = len(
        session_dates
    )

    sessions_used = min(
        sessions_available,
        max_sessions
    )

    base_profiles = base_volume_result.get(
        "profiles",
        {}
    ) or {}

    base_120 = (
        base_profiles.get("120d")
        or base_profiles.get("120D")
        or {}
    )

    try:
        reference_bin_width = (
            (
                float(base_120["profile_high"])
                - float(base_120["profile_low"])
            )
            / PROFILE_BINS
        )

    except (
        KeyError,
        TypeError,
        ValueError,
        ZeroDivisionError
    ):
        reference_bin_width = None

    requested_periods = [
        period
        for period
        in TARGET_VALIDATION_PROFILE_PERIODS
        if (
            period <= sessions_used
            and period > max(PROFILE_PERIODS)
        )
    ]

    if (
            sessions_used > max(PROFILE_PERIODS)
            and sessions_used
            not in requested_periods
    ):
        requested_periods.append(
            sessions_used
        )

    requested_periods = sorted(
        set(requested_periods)
    )

    extended_profiles = {}

    for period in requested_periods:
        bin_count = (
            calculate_adaptive_profile_bins(
                hourly,
                period,
                reference_bin_width
            )
        )

        profile = build_volume_profile(
            hourly,
            session_count=period,
            bin_count=bin_count
        )

        if profile is None:
            continue

        profile[
            "validation_only"
        ] = True

        profile[
            "bin_count"
        ] = bin_count

        extended_profiles[
            f"{period}d"
        ] = profile

    if not extended_profiles:
        return {
            "status": "INSUFFICIENT",
            "reason":
                "NO_SESSIONS_BEYOND_BASE_PROFILE",
            "sessions_requested": max_sessions,
            "sessions_available": sessions_available,
            "sessions_used": sessions_used,
            "earliest_session": (
                str(session_dates[0])
                if session_dates
                else None
            ),
            "latest_session": (
                str(session_dates[-1])
                if session_dates
                else None
            ),
            "profiles": {},
            "validation_clusters": []
        }

    validation_profiles = dict(
        base_profiles
    )

    validation_profiles.update(
        extended_profiles
    )

    validation_levels = collect_volume_levels(
        validation_profiles
    )

    current_price = float(
        hourly.iloc[-1]["close"]
    )

    validation_clusters = cluster_volume_levels(
        validation_levels,
        current_price,
        max_clusters=None,
        include_single_timeframe=True
    )

    valid_profiles = [
        profile
        for profile
        in validation_profiles.values()
        if (
            profile
            and profile.get("profile_low")
            is not None
            and profile.get("profile_high")
            is not None
        )
    ]

    profile_low = (
        min(
            float(profile["profile_low"])
            for profile in valid_profiles
        )
        if valid_profiles
        else None
    )

    profile_high = (
        max(
            float(profile["profile_high"])
            for profile in valid_profiles
        )
        if valid_profiles
        else None
    )

    return {
        "status": "AVAILABLE",
        "reason": None,
        "sessions_requested": max_sessions,
        "sessions_available": sessions_available,
        "sessions_used": sessions_used,
        "earliest_session": str(
            session_dates[-sessions_used]
        ),
        "latest_session": str(
            session_dates[-1]
        ),
        "profile_low": profile_low,
        "profile_high": profile_high,
        "profiles": extended_profiles,
        "validation_clusters":
            validation_clusters
    }


def build_target_validation_context(
    ticker,
    base_volume_result,
    calendar_days=
        TARGET_VALIDATION_LOOKBACK_CALENDAR_DAYS,
    max_sessions=
        TARGET_VALIDATION_MAX_SESSIONS
):
    """
    Load bounded deeper intraday history and build
    a validation-only context for uncovered target
    paths.
    """

    raw = get_intraday_bars(
        ticker,
        calendar_days=calendar_days
    )

    if raw is None:
        return {
            "status": "INSUFFICIENT",
            "reason": "NO_EXTENDED_INTRADAY_BARS",
            "calendar_days_requested":
                calendar_days,
            "profiles": {},
            "validation_clusters": []
        }

    regular = filter_regular_session(
        raw
    )

    if regular is None or regular.empty:
        return {
            "status": "INSUFFICIENT",
            "reason": "NO_EXTENDED_REGULAR_SESSION_BARS",
            "calendar_days_requested":
                calendar_days,
            "profiles": {},
            "validation_clusters": []
        }

    if base_volume_result.get("session_close_utc"):
        regular = regular.loc[regular["datetime"] < pd.Timestamp(base_volume_result["session_close_utc"])]
    hourly = build_hourly_bars(regular)

    latest_session = str(
        regular["session_date"].max()
    )

    expected_session = str(
        base_volume_result.get(
            "latest_session_date"
        )
    )

    if latest_session != expected_session:
        return {
            "status": "REJECTED",
            "reason": "EXTENDED_SESSION_MISMATCH",
            "expected_session": expected_session,
            "actual_session": latest_session,
            "calendar_days_requested":
                calendar_days,
            "profiles": {},
            "validation_clusters": []
        }

    result = (
        build_target_validation_context_from_hourly(
            hourly,
            base_volume_result,
            max_sessions=max_sessions
        )
    )

    result[
        "calendar_days_requested"
    ] = calendar_days

    return result

# ==========================================
# MULTI-TIMEFRAME PROFILE
# ==========================================

def latest_session_complete(regular, session_date, close):
    if close is None or datetime.now(timezone.utc) < close + timedelta(minutes=ALPACA_HISTORY_DELAY_MINUTES):
        return False
    local_close = pd.Timestamp(close).tz_convert("America/New_York")
    expected = pd.date_range(local_close.replace(hour=9, minute=30), local_close,
                             freq="30min", inclusive="left")
    bars = regular.loc[regular["session_date"] == session_date]
    numeric = bars[["open", "high", "low", "close", "volume"]].apply(pd.to_numeric, errors="coerce")
    return (len(expected) > 0 and bars["datetime"].tolist() == expected.tolist()
            and bool(np.isfinite(numeric.to_numpy(dtype=float)).all())
            and bool((numeric > 0).all().all())
            and bool((numeric["high"] >= numeric[["open", "low", "close"]].max(axis=1)).all())
            and bool((numeric["low"] <= numeric[["open", "close"]].min(axis=1)).all()))


def analyze_volume_profiles(
    ticker, *, expected_session=None
):
    """
    Fetch data once and calculate
    20D, 60D and 120D profiles.
    """

    expected_close = None
    if expected_session is not None:
        expected_close = get_market_session_close(expected_session)
        if expected_close is None:
            return None
    raw = get_intraday_bars(ticker, expected_close=expected_close)


    if raw is None:

        return None


    regular = (
        filter_regular_session(
            raw
        )
    )


    if regular is None or regular.empty:
        return None
    if expected_close is not None:
        regular = regular.loc[regular["datetime"] < expected_close]
        if regular.empty:
            return None
    session = regular["session_date"].max()
    if expected_close is not None and session != expected_close.date():
        return {"ticker": ticker, "latest_session_date": str(session), "session_complete": False}
    close = expected_close or get_market_session_close(session)
    if close is None:
        return None
    regular = regular.loc[regular["datetime"] < close]
    if not latest_session_complete(regular, session, close):
        return {"ticker": ticker, "latest_session_date": str(session), "session_complete": False}

    hourly = build_hourly_bars(regular)
    latest_session_date = (
        regular[
            "session_date"
        ].max()
    )

    if hourly is None:

        return None


    profiles = {}


    for period in PROFILE_PERIODS:

        profile = (
            build_volume_profile(
                hourly,
                session_count=period
            )
        )


        profiles[
            f"{period}d"
        ] = profile

    current_price = float(
        hourly.iloc[-1][
            "close"
        ]
    )

    # ==========================================
    # COLLECT ALL PROFILE LEVELS
    # ==========================================

    volume_levels = (
        collect_volume_levels(
            profiles
        )
    )

    # ==========================================
    # FIND MULTI-TIMEFRAME CONFLUENCE
    # ==========================================

    confluence_clusters = (
        cluster_volume_levels(
            volume_levels,
            current_price
        )
    )

    return {
        "ticker":
            ticker,

        "session_complete": True,
        "session_close_utc": close.isoformat(),
        "latest_session_date":
            str(
                latest_session_date
            ),

        "current_price":
            round(
                current_price,
                2
            ),

        "hourly_bars":
            len(hourly),

        "profiles":
            profiles,

        "volume_levels":
            volume_levels,

        "confluence_clusters":
            confluence_clusters
    }


# ==========================================
# STANDALONE TEST
# ==========================================

if __name__ == "__main__":

    ticker = "PLTR"


    print()
    print("=" * 60)
    print("VOLUME PROFILE TEST")
    print("=" * 60)

    print(
        f"Ticker: {ticker}"
    )


    try:

        result = (
            analyze_volume_profiles(
                ticker
            )
        )


        if not result or not result.get("session_complete"):

            print(
                "No complete volume-profile "
                "data returned."
            )

            raise SystemExit


        print(
            f"Hourly RTH Bars: "
            f"{result['hourly_bars']}"
        )


        for name, profile in (
            result["profiles"].items()
        ):

            print()
            print(
                "-" * 60
            )

            print(
                f"{name.upper()} PROFILE"
            )

            print(
                "-" * 60
            )


            if profile is None:

                print(
                    "Insufficient data."
                )

                continue


            print(
                f"Sessions: "
                f"{profile['sessions']}"
            )

            print(
                f"Range: "
                f"${profile['profile_low']} "
                f"- "
                f"${profile['profile_high']}"
            )

            print(
                f"Current Price: "
                f"${profile['current_price']}"
            )

            print(
                f"POC: "
                f"${profile['poc']}"
            )

            print(
                f"VAH: "
                f"${profile['vah']}"
            )

            print(
                f"VAL: "
                f"${profile['val']}"
            )

            print(
                f"HVNs: "
                f"{profile['hvn']}"
            )

            print(
                f"LVNs: "
                f"{profile['lvn']}"
            )

        print()
        print("=" * 60)
        print("KEY VOLUME LEVEL CLUSTERS")
        print("=" * 60)


        clusters = result[
            "confluence_clusters"
        ]


        if not clusters:

            print(
                "No major confluence "
                "clusters found."
            )


        else:

            for number, cluster in (
                enumerate(
                    clusters,
                    start=1
                )
            ):

                print()

                print(
                    f"#{number} "
                    f"${cluster['low']} "
                    f"- "
                    f"${cluster['high']}"
                )

                print(
                    f"Center: "
                    f"${cluster['center']} | "
                    f"{cluster['relation']} | "
                    f"{cluster['distance_pct']:+.2f}%"
                )

                print(
                    f"Strength: "
                    f"{cluster['strength']} | "
                    f"Timeframes: "
                    f"{cluster['timeframe_count']} | "
                    f"Sources: "
                    f"{cluster['source_count']}"
                )


                source_text = ", ".join(

                    f"{source['timeframe']} "
                    f"{source['type']} "
                    f"${source['price']}"

                    for source in (
                        cluster["sources"]
                    )
                )


                print(
                    f"Levels: "
                    f"{source_text}"
                )


    except Exception as e:

        print(
            f"Volume profile failed: "
            f"{e}"
        )
