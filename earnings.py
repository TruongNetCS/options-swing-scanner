import os
import csv
import io
import json
import requests

from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv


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

_calendar_cache = None


# ==========================================
# LOAD SAVED DAILY CACHE
# ==========================================

def load_saved_cache():
    """
    Load today's earnings calendar from disk
    if we already downloaded it.
    """

    if not CACHE_FILE.exists():
        return None


    try:

        with open(
            CACHE_FILE,
            "r",
            encoding="utf-8"
        ) as file:

            cache = json.load(
                file
            )


        today_string = (
            datetime.now()
            .date()
            .isoformat()
        )


        if (
            cache.get("cache_date")
            == today_string
        ):

            return cache.get(
                "events",
                {}
            )


    except Exception:

        return None


    return None


# ==========================================
# SAVE DAILY CACHE
# ==========================================

def save_cache(events):
    """
    Save the calendar so repeated scanner
    runs do not consume more API requests.
    """

    cache = {
        "cache_date":
            datetime.now()
            .date()
            .isoformat(),

        "events":
            events
    }


    with open(
        CACHE_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            cache,
            file,
            indent=2
        )


# ==========================================
# FETCH FULL EARNINGS CALENDAR
# ==========================================

def fetch_earnings_calendar():
    """
    Download the entire upcoming 3-month
    earnings calendar using ONE API request.
    """

    url = (
        "https://www.alphavantage.co/query"
    )


    params = {
        "function":
            "EARNINGS_CALENDAR",

        "horizon":
            "3month",

        "apikey":
            ALPHA_VANTAGE_API_KEY
    }


    response = requests.get(
        url,
        params=params,
        timeout=30
    )


    response.raise_for_status()


    text = response.text.strip()


    if not text:

        raise RuntimeError(
            "Alpha Vantage returned "
            "an empty earnings response."
        )


    # ======================================
    # DETECT API ERROR / LIMIT MESSAGE
    # ======================================

    if text.startswith("{"):

        try:

            data = response.json()

        except Exception:

            data = {}


        message = (
            data.get("Information")
            or data.get("Note")
            or data.get("Error Message")
            or text
        )


        raise RuntimeError(
            f"Alpha Vantage API response: "
            f"{message}"
        )


    # ======================================
    # VERIFY THIS IS ACTUALLY CSV DATA
    # ======================================

    first_line = (
        text.splitlines()[0]
        .lower()
    )


    if (
        "symbol" not in first_line
        or "reportdate" not in first_line
    ):

        raise RuntimeError(
            "Alpha Vantage did not return "
            "a valid earnings calendar."
        )


    reader = csv.DictReader(
        io.StringIO(text)
    )


    today = datetime.now().date()

    events = {}


    for row in reader:

        ticker = (
            row.get("symbol")
            or ""
        ).upper()


        report_date_string = row.get(
            "reportDate"
        )


        if (
            not ticker
            or not report_date_string
        ):

            continue


        try:

            report_date = (
                datetime.strptime(
                    report_date_string,
                    "%Y-%m-%d"
                ).date()
            )

        except ValueError:

            continue


        # Ignore past earnings
        if report_date < today:
            continue


        days_until = (
            report_date - today
        ).days


        event = {
            "ticker":
                ticker,

            "earnings_date":
                report_date_string,

            "days_until_earnings":
                days_until,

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


        if ticker not in events:

            events[ticker] = []


        events[ticker].append(
            event
        )


    # Sort each ticker so nearest earnings
    # always comes first.

    for ticker in events:

        events[ticker].sort(
            key=lambda x:
                x[
                    "days_until_earnings"
                ]
        )


    save_cache(
        events
    )


    return events


# ==========================================
# GET CALENDAR
# ==========================================

def get_calendar():
    """
    Get calendar from memory, disk cache,
    or Alpha Vantage in that order.
    """

    global _calendar_cache


    # Already loaded this program run
    if _calendar_cache is not None:

        return _calendar_cache


    # Already downloaded earlier today
    saved = load_saved_cache()


    if saved is not None:

        print(
            "Using cached earnings calendar."
        )

        _calendar_cache = saved

        return _calendar_cache


    # Need fresh calendar
    print(
        "Downloading earnings calendar..."
    )


    _calendar_cache = (
        fetch_earnings_calendar()
    )


    return _calendar_cache


# ==========================================
# GET ONE STOCK'S NEXT EARNINGS
# ==========================================

def get_next_earnings(ticker):
    """
    Return the next earnings event for
    one ticker.
    """

    calendar = get_calendar()


    ticker = ticker.upper()


    events = calendar.get(
        ticker,
        []
    )


    if not events:

        return None


    return events[0]


# ==========================================
# EARNINGS RISK
# ==========================================

def classify_earnings_risk(
    earnings
):

    if earnings is None:

        return {
            "earnings_risk":
                "NOT SCHEDULED",

            "earnings_penalty":
                0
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

        earnings = get_next_earnings(
            ticker
        )


        if earnings is None:

            print(
                f"{ticker}: "
                f"No upcoming earnings found."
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
            f"{e}"
        )