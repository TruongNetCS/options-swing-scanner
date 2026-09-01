import os
import requests

from datetime import (
    datetime,
    timedelta,
    timezone
)

from dotenv import load_dotenv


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


# ==========================================
# FETCH OPTION CHAIN
# ==========================================

def get_option_chain(
    ticker,
    stock_price,
    direction
):
    """
    Fetch option snapshots from Alpaca.

    BULLISH -> calls
    BEARISH -> puts
    """

    if direction == "BULLISH":
        contract_type = "call"

    elif direction == "BEARISH":
        contract_type = "put"

    else:
        return []


    today = datetime.now().date()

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

    page_token = None


    while True:

        if page_token:

            params[
                "page_token"
            ] = page_token


        response = requests.get(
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

            return []


        if response.status_code == 403:

            print(
                f"{ticker}: Alpaca denied "
                f"option market-data access."
            )

            return []


        if response.status_code == 429:

            print(
                f"{ticker}: Alpaca rate limit hit."
            )

            return []


        response.raise_for_status()


        data = response.json()


        snapshots = data.get(
            "snapshots",
            {}
        )


        all_snapshots.update(
            snapshots
        )


        page_token = data.get(
            "next_page_token"
        )


        if not page_token:
            break

    filtered_options = (
        filter_option_contracts(
            all_snapshots,
            today
        )
    )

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

    # ==========================================
    # DAILY VOLUME
    # ==========================================

    filtered_options = (
        add_liquidity_data(
            filtered_options,
            open_interest_map
        )
    )

    return filtered_options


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


# ==========================================
# FILTER CONTRACTS
# ==========================================

def filter_option_contracts(
    snapshots,
    today
):

    filtered = []


    for symbol, snapshot in snapshots.items():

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


        if bid <= 0 or ask <= 0:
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
                )
        })


    return filtered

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

    while True:

        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=30
        )

        response.raise_for_status()

        data = response.json()

        contracts = data.get(
            "option_contracts",
            []
        )

        for contract in contracts:

            symbol = contract.get(
                "symbol"
            )

            open_interest = (
                contract.get(
                    "open_interest"
                )
                or 0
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

                open_interest = 0

            if symbol:

                open_interest_map[
                    symbol
                ] = {
                    "open_interest":
                        open_interest,

                    "open_interest_date":
                        open_interest_date
                }

        page_token = data.get(
            "page_token"
        )

        if not page_token:
            break

        params["page_token"] = (
            page_token
        )

    return open_interest_map

def get_daily_volume_map(
    option_symbols
):
    """
    Retrieve the most recent daily option
    volume for each contract.

    Alpaca allows up to 100 option symbols
    per historical bars request.
    """

    if not option_symbols:
        return {}

    url = (
        "https://data.alpaca.markets/"
        "v1beta1/options/bars"
    )

    headers = {
        "APCA-API-KEY-ID":
            ALPACA_API_KEY,

        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }

    now = datetime.now(
        timezone.utc
    )

    start = (
        now
        - timedelta(days=7)
    )

    volume_map = {}

    # Process max 100 symbols at a time
    for index in range(
        0,
        len(option_symbols),
        100
    ):

        batch = option_symbols[
            index:index + 100
        ]

        params = {
            "symbols":
                ",".join(batch),

            "timeframe":
                "1Day",

            "start":
                start.isoformat(),

            "end":
                now.isoformat(),

            "limit":
                10000,

            "sort":
                "asc"
        }

        while True:

            response = requests.get(
                url,
                headers=headers,
                params=params,
                timeout=30
            )

            # ==========================================
            # HISTORICAL VOLUME NOT AVAILABLE
            # ==========================================

            if response.status_code == 403:
                print(
                    "Daily option volume is unavailable "
                    "on the current Alpaca data access."
                )

                print(
                    "Continuing with open interest, "
                    "delta, DTE, and spread."
                )

                return {}

            response.raise_for_status()

            data = response.json()

            bars_data = data.get(
                "bars",
                {}
            )

            # Expected multi-symbol format:
            #
            # {
            #   "MSFT...": [bar, bar],
            #   "MSFT...": [bar, bar]
            # }

            if isinstance(
                bars_data,
                dict
            ):

                for (
                    symbol,
                    bars
                ) in bars_data.items():

                    if not bars:
                        continue

                    latest_bar = bars[-1]

                    volume_map[
                        symbol
                    ] = {
                        "volume":
                            latest_bar.get(
                                "v",
                                0
                            ),

                        "volume_date":
                            latest_bar.get(
                                "t"
                            )
                    }

            page_token = data.get(
                "next_page_token"
            )

            if not page_token:
                break

            params["page_token"] = (
                page_token
            )

    return volume_map

def add_liquidity_data(
    options,
    open_interest_map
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
            symbols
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

        option[
            "open_interest"
        ] = oi_data.get(
            "open_interest",
            0
        )

        option[
            "open_interest_date"
        ] = oi_data.get(
            "open_interest_date"
        )

        option[
            "volume"
        ] = volume_data.get(
            "volume"
        )

        option[
            "volume_date"
        ] = volume_data.get(
            "volume_date"
        )

    return options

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

    volume = option.get(
        "volume"
    )

    if volume is not None:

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
        direction="BULLISH"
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