import os
import time
import requests
import numpy as np
import pandas as pd

from datetime import (
    datetime,
    timedelta,
    timezone
)

from pathlib import Path

from dotenv import load_dotenv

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


INTRADAY_CACHE_VERSION = "v1"

PROFILE_LOOKBACK_CALENDAR_DAYS = 220

PROFILE_PERIODS = [
    20,
    60,
    120
]

PROFILE_BINS = 80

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
    ticker
):
    """
    Load recently downloaded intraday bars.

    Returns None when:
    - no cache exists
    - cache is too old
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


    if age_seconds > max_age_seconds:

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


    print(
        f"{ticker}: Using cached Alpaca "
        f"intraday bars "
        f"({len(df)} bars)"
    )


    return (
        df.copy()
    )


def save_intraday_cache(
    ticker,
    df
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

        df.to_pickle(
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

def get_intraday_bars(
    ticker,
    calendar_days=PROFILE_LOOKBACK_CALENDAR_DAYS
):
    """
    Fetch 30-minute historical stock bars
    from Alpaca SIP.

    Data is later filtered to regular market
    hours by filter_regular_session().
    """

    # ==========================================
    # USE RECENT LOCAL CACHE WHEN AVAILABLE
    # ==========================================

    cached_df = (
        load_intraday_cache(
            ticker
        )
    )

    if cached_df is not None:
        return cached_df

    if (
        not ALPACA_API_KEY
        or not ALPACA_SECRET_KEY
    ):

        raise RuntimeError(
            "Alpaca API credentials "
            "not found in .env"
        )


    # ==========================================
    # DATE RANGE
    # ==========================================

    # Keep a small historical-data delay so we
    # do not request the newest SIP data before
    # it is available on the account.
    #
    # Scanner is intended to run after market
    # close.

    end_time = (
        datetime.now(
            timezone.utc
        )
        - timedelta(
            minutes=20
        )
    )


    start_time = (
        end_time
        - timedelta(
            days=calendar_days
        )
    )


    # ==========================================
    # ALPACA HISTORICAL STOCK BARS
    # ==========================================

    url = (
        "https://data.alpaca.markets"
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
            "30Min",

        "start":
            start_time.isoformat(),

        "end":
            end_time.isoformat(),

        "adjustment":
            "split",

        "feed":
            "sip",

        "sort":
            "asc",

        "limit":
            10000
    }


    # ==========================================
    # DOWNLOAD ALL PAGES
    # ==========================================

    all_results = []

    page_token = None

    page_number = 1


    while True:

        print(
            f"Downloading Alpaca intraday "
            f"page {page_number}..."
        )


        request_params = (
            params.copy()
        )


        if page_token:

            request_params[
                "page_token"
            ] = page_token


        # ======================================
        # REQUEST WITH SHORT RETRIES
        # ======================================

        max_retries = 4

        response = None


        for attempt in range(
            max_retries
        ):

            try:

                response = requests.get(
                    url,
                    headers=headers,
                    params=request_params,
                    timeout=30
                )


                # Retry temporary API/server
                # conditions.

                if (
                    response.status_code
                    == 429

                    or

                    response.status_code
                    >= 500
                ):

                    if attempt < (
                        max_retries - 1
                    ):

                        wait_seconds = (
                            2 ** attempt
                        )


                        print(
                            f"Alpaca temporary "
                            f"API issue "
                            f"({response.status_code}). "
                            f"Retrying in "
                            f"{wait_seconds}s..."
                        )


                        time.sleep(
                            wait_seconds
                        )

                        continue


                response.raise_for_status()

                break


            except (
                requests.exceptions.RequestException
            ) as error:

                if attempt >= (
                    max_retries - 1
                ):

                    raise


                wait_seconds = (
                    2 ** attempt
                )


                print(
                    f"Alpaca connection issue: "
                    f"{error}"
                )


                print(
                    f"Retrying in "
                    f"{wait_seconds}s..."
                )


                time.sleep(
                    wait_seconds
                )


        if response is None:

            raise RuntimeError(
                "No response from Alpaca."
            )


        # ======================================
        # PARSE PAGE
        # ======================================

        data = response.json()


        results = data.get(
            "bars",
            []
        )


        print(
            f"Page {page_number}: "
            f"{len(results)} "
            f"30-minute bars returned"
        )


        all_results.extend(
            results
        )


        # ======================================
        # NEXT PAGE
        # ======================================

        page_token = data.get(
            "next_page_token"
        )


        if not page_token:

            break


        page_number += 1


    # ==========================================
    # VALIDATE DATA
    # ==========================================

    if not all_results:

        return None


    print(
        f"Total 30-minute bars: "
        f"{len(all_results)}"
    )


    df = pd.DataFrame(
        all_results
    )


    # ==========================================
    # STANDARDIZE COLUMN NAMES
    # ==========================================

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


    # ==========================================
    # REMOVE POSSIBLE PAGE DUPLICATES
    # ==========================================

    df = (
        df.drop_duplicates(
            subset=[
                "timestamp"
            ]
        )
    )


    # ==========================================
    # UTC -> NEW YORK TIME
    # ==========================================

    # Alpaca timestamps are RFC-3339 strings,
    # not Massive millisecond timestamps.
    #
    # Therefore DO NOT use unit="ms" here.

    df["datetime"] = (
        pd.to_datetime(
            df["timestamp"],
            utc=True
        )
        .dt.tz_convert(
            "America/New_York"
        )
    )

    df = (
        df.sort_values(
            "datetime"
        )
        .reset_index(
            drop=True
        )
    )

    # ==========================================
    # CACHE SUCCESSFUL DOWNLOAD
    # ==========================================

    save_intraday_cache(
        ticker,
        df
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
    distributed evenly across the price
    bins touched by that candle.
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


        end_index = (
            np.searchsorted(
                edges,
                bar_high,
                side="left"
            )
        )


        start_index = max(
            0,
            min(
                start_index,
                bin_count - 1
            )
        )


        end_index = max(
            0,
            min(
                end_index,
                bin_count - 1
            )
        )


        covered_bins = list(
            range(
                start_index,
                end_index + 1
            )
        )


        if not covered_bins:

            continue


        volume_per_bin = (
            bar_volume
            / len(
                covered_bins
            )
        )


        for index in covered_bins:

            bin_volumes[
                index
            ] += volume_per_bin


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
            / PROFILE_BINS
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
    tolerance_pct=CONFLUENCE_TOLERANCE_PCT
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

        if len(cluster_timeframes) < 2:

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


    return results[
        :MAX_CONFLUENCE_CLUSTERS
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


# ==========================================
# NEAREST VOLUME ZONES
# ==========================================

def get_nearest_volume_zones(
    volume_result
):
    """
    Find the nearest major volume zone
    above and below current price.
    """

    current_price = (
        volume_result.get(
            "current_price"
        )
    )


    clusters = (
        volume_result.get(
            "confluence_clusters",
            []
        )
    )


    if (
        current_price is None
        or not clusters
    ):

        return {
            "at_price": None,
            "nearest_above": None,
            "nearest_below": None
        }


    at_price = None

    above = []

    below = []


    for cluster in clusters:

        if (
            cluster["low"]
            <= current_price
            <= cluster["high"]
        ):

            at_price = cluster


        elif (
            cluster["low"]
            > current_price
        ):

            above.append(
                cluster
            )


        elif (
            cluster["high"]
            < current_price
        ):

            below.append(
                cluster
            )


    nearest_above = None

    nearest_below = None


    if above:

        nearest_above = min(
            above,
            key=lambda x:
                x["low"]
                - current_price
        )


    if below:

        nearest_below = min(
            below,
            key=lambda x:
                current_price
                - x["high"]
        )


    return {
        "at_price":
            at_price,

        "nearest_above":
            nearest_above,

        "nearest_below":
            nearest_below
    }

# ==========================================
# MULTI-TIMEFRAME PROFILE
# ==========================================

def analyze_volume_profiles(
    ticker
):
    """
    Fetch data once and calculate
    20D, 60D and 120D profiles.
    """

    raw = get_intraday_bars(
        ticker
    )


    if raw is None:

        return None


    regular = (
        filter_regular_session(
            raw
        )
    )


    hourly = build_hourly_bars(
        regular
    )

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


        if result is None:

            print(
                "No volume-profile "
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