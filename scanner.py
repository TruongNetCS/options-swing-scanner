from earnings import (
    get_next_earnings,
    classify_earnings_risk
)

from options_chain import (
    get_option_chain,
    rank_option_contracts
)

from claude_ranker import (
    analyze_candidate,
    calculate_final_score
)

from claude_volume import (
    analyze_volume_structure
)

from volume_profile import (
    analyze_volume_profiles,
    compare_reference_levels,
    get_nearest_volume_zones
)

import sys
from pathlib import Path

from datetime import (
    datetime,
    timedelta,
    timezone
)

import numpy as np

# ==========================================
# SAVE TERMINAL OUTPUT TO A FILE
# ==========================================

class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, data):
        for stream in self.streams:
            stream.write(data)
            stream.flush()

    def flush(self):
        for stream in self.streams:
            stream.flush()


# Create scan_output.txt in the same folder as scanner.py
output_file_path = Path(__file__).with_name("scan_output.txt")

output_file = open(
    output_file_path,
    "w",
    encoding="utf-8"
)

# Save original terminal output
original_stdout = sys.stdout
original_stderr = sys.stderr

# Show output in PyCharm AND save it to the file
sys.stdout = Tee(
    original_stdout,
    output_file
)

sys.stderr = Tee(
    original_stderr,
    output_file
)

import textwrap

import time

from config import (
    TICKERS,
    MIN_CATALYST_SCORE_THRESHOLD,
    NEWS_LOOKBACK_DAYS,
    NEWS_ARTICLE_LIMIT
)

from catalysts import get_recent_news

from market_data import get_daily_bars

from technicals import (
    add_indicators,
    analyze_setup,
    calculate_setup_score,
    classify_price_structure,
    calculate_relative_strength,
    calculate_trade_levels
)

# ==========================================
# OUTPUT FORMATTING
# ==========================================

OUTPUT_WIDTH = 88


def print_wrapped(label, text, width=OUTPUT_WIDTH):
    """
    Print long text without exceeding the
    desired terminal width.
    """

    if text is None:
        text = ""

    text = str(text)

    prefix = f"{label}: "

    print(
        textwrap.fill(
            text,
            width=width,
            initial_indent=prefix,
            subsequent_indent=" " * len(prefix)
        )
    )

# ==========================================
# CLEAN TRADE REPORT
# ==========================================

def write_report_wrapped(
    file,
    label,
    text,
    width=100
):
    """
    Write wrapped text to the clean trade
    report without printing to the terminal.
    """

    if text is None:
        text = ""

    text = str(text)

    prefix = f"{label}: "

    file.write(
        textwrap.fill(
            text,
            width=width,
            initial_indent=prefix,
            subsequent_indent=" " * len(prefix)
        )
    )

    file.write("\n")


def format_report_value(
    value,
    decimals=2
):
    """
    Safely format numeric report values.
    """

    if value is None:
        return "N/A"

    try:
        return f"{float(value):.{decimals}f}"

    except (
        TypeError,
        ValueError
    ):
        return str(value)


def write_trade_report(
    final_candidates
):
    """
    Create a clean human-readable report
    containing only useful trade data and
    analysis.

    Diagnostic/API output is intentionally
    excluded.
    """

    report_path = Path(
        __file__
    ).with_name(
        "trade_report.txt"
    )


    with open(
        report_path,
        "w",
        encoding="utf-8"
    ) as report:

        report.write(
            "=" * 88
            + "\n"
        )

        report.write(
            "OPTIONS SWING TRADE REPORT\n"
        )

        report.write(
            "=" * 88
            + "\n"
        )

        report.write(
            f"Generated: "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        )

        report.write(
            f"Qualified Trades: "
            f"{len(final_candidates)}\n"
        )

        report.write(
            "=" * 88
            + "\n\n"
        )


        for number, stock in enumerate(
            final_candidates,
            start=1
        ):

            catalyst = stock.get(
                "catalyst_analysis",
                {}
            )

            volume = stock.get(
                "volume_analysis",
                {}
            ) or {}

            comparisons = stock.get(
                "volume_level_comparisons",
                {}
            ) or {}

            options = stock.get(
                "option_candidates",
                []
            )


            # ==================================
            # HEADER
            # ==================================

            report.write(
                f"#{number} "
                f"{stock.get('ticker', 'UNKNOWN')}\n"
            )

            report.write(
                "-" * 88
                + "\n"
            )

            report.write(
                f"Direction: "
                f"{stock.get('trend', 'N/A')}\n"
            )

            report.write(
                f"Structure: "
                f"{stock.get('structure', 'N/A')}\n"
            )

            report.write(
                f"Classification: "
                f"{stock.get('setup_type', 'N/A')}\n"
            )

            report.write(
                f"Trade Grade: "
                f"{stock.get('trade_grade', 'N/A')}\n"
            )

            report.write("\n")


            # ==================================
            # SCORES
            # ==================================

            report.write(
                "SCORES\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            report.write(
                f"Technical Score: "
                f"{stock.get('score', 'N/A')}/100\n"
            )

            report.write(
                f"Catalyst Score: "
                f"{catalyst.get('catalyst_score', 'N/A')}/100\n"
            )

            report.write(
                f"Catalyst Direction: "
                f"{catalyst.get('catalyst_direction', 'N/A')}\n"
            )

            report.write(
                f"Catalyst Strength: "
                f"{catalyst.get('catalyst_strength', 'N/A')}\n"
            )

            report.write(
                f"Catalyst Adjustment: "
                f"{stock.get('score_adjustment', 0):+d}\n"
            )

            report.write(
                f"Stock Setup Score: "
                f"{stock.get('final_score', 'N/A')}/100\n"
            )

            report.write(
                f"Volume Profile: "
                f"{volume.get('volume_bias', 'N/A')} | "
                f"{volume.get('volume_score', 'N/A')}/100 | "
                f"Confidence "
                f"{volume.get('confidence', 'N/A')}\n"
            )

            report.write(
                f"Volume Adjustment: "
                f"{stock.get('volume_adjustment', 0):+d}\n"
            )

            report.write(
                f"Trade Quality Score: "
                f"{stock.get('trade_quality', 'N/A')}/100\n"
            )

            report.write("\n")


            # ==================================
            # TRADE PLAN
            # ==================================

            report.write(
                "TRADE PLAN\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            report.write(
                f"Current Price: "
                f"${format_report_value(stock.get('price'))}\n"
            )

            report.write(
                f"Entry Trigger: "
                f"${format_report_value(stock.get('entry'))}\n"
            )

            report.write(
                f"Entry Status: "
                f"{stock.get('entry_status', 'N/A')}\n"
            )

            report.write(
                f"Distance to Trigger: "
                f"{format_report_value(stock.get('entry_distance_pct'))}%\n"
            )

            report.write(
                f"Invalidation / Stop: "
                f"${format_report_value(stock.get('stop'))}\n"
            )

            report.write(
                f"Target 1: "
                f"${format_report_value(stock.get('target_1'))}\n"
            )

            report.write(
                f"Target 2: "
                f"${format_report_value(stock.get('target_2'))}\n"
            )

            report.write(
                f"Risk Per Share: "
                f"${format_report_value(stock.get('risk_per_share'))}\n"
            )

            report.write(
                f"Underlying Risk: "
                f"{format_report_value(stock.get('risk_pct'))}%\n"
            )

            report.write(
                f"Risk Quality: "
                f"{stock.get('risk_score', 'N/A')}/100\n"
            )

            report.write("\n")


            # ==================================
            # TECHNICAL CONTEXT
            # ==================================

            report.write(
                "TECHNICAL CONTEXT\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            report.write(
                f"RSI: "
                f"{format_report_value(stock.get('rsi'))}\n"
            )

            report.write(
                f"ATR: "
                f"{format_report_value(stock.get('atr_pct'))}%\n"
            )

            report.write(
                f"RS5D: "
                f"{format_report_value(stock.get('relative_strength_5d'))}%\n"
            )

            report.write(
                f"RS20D: "
                f"{format_report_value(stock.get('relative_strength_20d'))}%\n"
            )

            report.write(
                f"EMA20: "
                f"${format_report_value(stock.get('ema20'))}\n"
            )

            report.write(
                f"EMA50: "
                f"${format_report_value(stock.get('ema50'))}\n"
            )

            report.write("\n")


            # ==================================
            # EARNINGS
            # ==================================

            report.write(
                "EVENT / EARNINGS RISK\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            report.write(
                f"Event Status: "
                f"{stock.get('event_status', 'N/A')}\n"
            )


            earnings_date = stock.get(
                "earnings_date"
            )


            if earnings_date is None:

                report.write(
                    "Earnings Date: "
                    "No scheduled date found\n"
                )

            else:

                report.write(
                    f"Earnings Date: "
                    f"{earnings_date}\n"
                )

                report.write(
                    f"Days Until Earnings: "
                    f"{stock.get('days_until_earnings', 'N/A')}\n"
                )


            report.write(
                f"Earnings Risk: "
                f"{stock.get('earnings_risk', 'N/A')}\n"
            )

            report.write(
                f"Earnings Penalty: "
                f"-{stock.get('earnings_penalty', 0)}\n"
            )

            report.write("\n")


            # ==================================
            # OPTION CONTRACTS
            # ==================================

            report.write(
                "TOP OPTION CONTRACTS\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )


            if not options:

                report.write(
                    "No option contracts passed filters.\n"
                )


            else:

                for option_number, option in enumerate(
                    options[:2],
                    start=1
                ):

                    report.write(
                        f"#{option_number} "
                        f"{option.get('ticker', 'N/A')}\n"
                    )

                    report.write(
                        f"   DTE: "
                        f"{option.get('dte', 'N/A')} | "
                        f"Strike: "
                        f"${format_report_value(option.get('strike'))} | "
                        f"Delta: "
                        f"{option.get('delta', 'N/A')}\n"
                    )

                    report.write(
                        f"   IV: "
                        f"{format_report_value(option.get('iv_percent'))}% | "
                        f"RV: "
                        f"{format_report_value(option.get('rv_reference'))}% | "
                        f"IV/RV: "
                        f"{option.get('iv_rv_ratio', 'N/A')}x | "
                        f"{option.get('iv_assessment', 'N/A')}\n"
                    )


                    open_interest = option.get(
                        "open_interest"
                    )


                    if open_interest is None:

                        oi_text = "N/A"

                    else:

                        oi_text = (
                            f"{open_interest:,}"
                        )


                    report.write(
                        f"   OI: "
                        f"{oi_text} | "
                        f"Spread: "
                        f"{format_report_value(option.get('spread_percent'))}% | "
                        f"Bid/Ask: "
                        f"${format_report_value(option.get('bid'))}/"
                        f"${format_report_value(option.get('ask'))}\n"
                    )

                    report.write(
                        f"   Option Score: "
                        f"{option.get('option_score', 'N/A')}/100 | "
                        f"Earnings: "
                        f"{option.get('earnings_status', 'N/A')}\n"
                    )

                    report.write("\n")


            # ==================================
            # DETERMINISTIC VOLUME LEVELS
            # ==================================

            report.write(
                "VOLUME LEVEL RELATIONSHIPS\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )


            for level_name in [
                "ENTRY",
                "STOP",
                "TARGET_1",
                "TARGET_2"
            ]:

                comparison = comparisons.get(
                    level_name
                )


                if not comparison:

                    report.write(
                        f"{level_name}: N/A\n"
                    )

                    continue


                edge_distance = comparison.get(
                    "edge_distance_pct"
                )


                if edge_distance is not None:

                    report.write(
                        f"{level_name}: "
                        f"${format_report_value(comparison.get('price'))} | "
                        f"{comparison.get('location', 'N/A')} | "
                        f"{edge_distance}% | "
                        f"{comparison.get('proximity', 'N/A')}\n"
                    )


                else:

                    report.write(
                        f"{level_name}: "
                        f"${format_report_value(comparison.get('price'))} | "
                        f"{comparison.get('location', 'N/A')} | "
                        f"Boundary "
                        f"${format_report_value(comparison.get('profile_boundary'))} | "
                        f"{comparison.get('boundary_distance_pct', 'N/A')}%\n"
                    )


            report.write("\n")


            # ==================================
            # CATALYST ANALYSIS
            # ==================================

            report.write(
                "CATALYST ANALYSIS\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            write_report_wrapped(
                report,
                "Summary",
                catalyst.get(
                    "summary",
                    "N/A"
                )
            )

            write_report_wrapped(
                report,
                "Main Catalyst",
                catalyst.get(
                    "main_catalyst",
                    "N/A"
                )
            )

            write_report_wrapped(
                report,
                "Main Risk",
                catalyst.get(
                    "main_risk",
                    "N/A"
                )
            )

            report.write("\n")


            # ==================================
            # VOLUME ANALYSIS
            # ==================================

            report.write(
                "VOLUME PROFILE ANALYSIS\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )


            if not volume:

                report.write(
                    "No Claude volume analysis available.\n"
                )


            else:

                write_report_wrapped(
                    report,
                    "Summary",
                    volume.get(
                        "summary",
                        "N/A"
                    )
                )

                write_report_wrapped(
                    report,
                    "Entry",
                    volume.get(
                        "entry_assessment",
                        "N/A"
                    )
                )

                write_report_wrapped(
                    report,
                    "Stop",
                    volume.get(
                        "stop_assessment",
                        "N/A"
                    )
                )

                write_report_wrapped(
                    report,
                    "Targets",
                    volume.get(
                        "target_assessment",
                        "N/A"
                    )
                )

                write_report_wrapped(
                    report,
                    "Expected Price Path",
                    volume.get(
                        "price_path",
                        "N/A"
                    )
                )

                write_report_wrapped(
                    report,
                    "Main Volume Risk",
                    volume.get(
                        "main_volume_risk",
                        "N/A"
                    )
                )


            report.write("\n")

            report.write(
                "=" * 88
                + "\n\n"
            )

# ==========================================
# MARKET SESSION DATA INTEGRITY
# ==========================================

def get_latest_market_session(df):
    """
    Return the date of the most recent market
    session contained in a market-data DataFrame.
    """

    if df is None or df.empty:
        return None

    if "timestamp" in df.columns:
        latest_value = df[
            "timestamp"
        ].iloc[-1]

    else:
        latest_value = df.index[-1]

    if hasattr(
        latest_value,
        "date"
    ):
        return latest_value.date()

    try:
        return datetime.fromisoformat(
            str(latest_value)
        ).date()

    except (
        TypeError,
        ValueError
    ):
        return None

# ==========================================
# NEWS TIMESTAMP DATA INTEGRITY
# ==========================================

def validate_news_timestamps(
    ticker,
    news_items,
    lookback_days
):
    """
    Remove news articles with missing,
    malformed, future, or stale timestamps.
    """

    valid_articles = []

    now_utc = datetime.now(
        timezone.utc
    )

    oldest_allowed = (
        now_utc
        - timedelta(
            days=lookback_days
        )
    )


    for article in news_items:

        published_value = article.get(
            "published_utc"
        )


        if not published_value:

            print(
                f"{ticker}: DATA WARNING - "
                f"News article missing "
                f"published timestamp."
            )

            continue


        try:

            published_time = (
                datetime.fromisoformat(
                    str(
                        published_value
                    ).replace(
                        "Z",
                        "+00:00"
                    )
                )
            )


            if (
                published_time.tzinfo
                is None
            ):

                published_time = (
                    published_time.replace(
                        tzinfo=timezone.utc
                    )
                )


            published_time = (
                published_time.astimezone(
                    timezone.utc
                )
            )


        except (
            TypeError,
            ValueError
        ):

            print(
                f"{ticker}: DATA WARNING - "
                f"Invalid news timestamp | "
                f"{published_value}"
            )

            continue


        # ======================================
        # FUTURE ARTICLE
        # ======================================

        if published_time > (
            now_utc
            + timedelta(
                minutes=5
            )
        ):

            print(
                f"{ticker}: DATA WARNING - "
                f"Future-dated news article | "
                f"{published_time.isoformat()}"
            )

            continue


        # ======================================
        # OUTSIDE CONFIGURED LOOKBACK
        # ======================================

        if published_time < oldest_allowed:

            print(
                f"{ticker}: DATA WARNING - "
                f"Stale news article | "
                f"{published_time.isoformat()}"
            )

            continue


        valid_articles.append(
            article
        )


    return valid_articles

def calculate_realized_volatility(df):
    """
    Calculate annualized realized volatility
    from historical daily closing prices.
    """

    close = (
        df["close"]
        .astype(float)
    )

    log_returns = (
        np.log(
            close
            / close.shift(1)
        )
        .dropna()
    )


    rv20 = None
    rv60 = None


    if len(log_returns) >= 20:

        rv20 = (
            log_returns
            .tail(20)
            .std(ddof=1)
            * np.sqrt(252)
            * 100
        )

        rv20 = round(
            rv20,
            2
        )


    if len(log_returns) >= 60:

        rv60 = (
            log_returns
            .tail(60)
            .std(ddof=1)
            * np.sqrt(252)
            * 100
        )

        rv60 = round(
            rv60,
            2
        )


    return {
        "rv20": rv20,
        "rv60": rv60
    }

def analyze_option_iv(
    option,
    stock
):
    """
    Compare option implied volatility
    against recent realized volatility.
    """

    iv = option.get(
        "iv_percent"
    )

    rv20 = stock.get(
        "rv20"
    )

    rv60 = stock.get(
        "rv60"
    )


    if iv is None:

        return {
            "rv_reference": None,
            "iv_rv_ratio": None,
            "iv_premium_pct": None,
            "iv_assessment": "UNKNOWN"
        }


    # ==========================================
    # BUILD REALIZED VOLATILITY REFERENCE
    # ==========================================

    if (
        rv20 is not None
        and rv60 is not None
    ):

        # Weight recent movement more heavily.
        rv_reference = (
            (rv20 * 0.70)
            + (rv60 * 0.30)
        )

    elif rv20 is not None:

        rv_reference = rv20

    elif rv60 is not None:

        rv_reference = rv60

    else:

        return {
            "rv_reference": None,
            "iv_rv_ratio": None,
            "iv_premium_pct": None,
            "iv_assessment": "UNKNOWN"
        }


    if rv_reference <= 0:

        return {
            "rv_reference": None,
            "iv_rv_ratio": None,
            "iv_premium_pct": None,
            "iv_assessment": "UNKNOWN"
        }


    # ==========================================
    # IV / RV RATIO
    # ==========================================

    ratio = (
        iv
        / rv_reference
    )


    premium_pct = (
        (ratio - 1)
        * 100
    )


    # ==========================================
    # CLASSIFICATION
    # ==========================================

    if ratio <= 0.90:

        assessment = (
            "LOW VS RV"
        )

    elif ratio <= 1.10:

        assessment = (
            "NEAR RV"
        )

    elif ratio <= 1.30:

        assessment = (
            "ELEVATED"
        )

    else:

        assessment = (
            "HIGH"
        )


    return {
        "rv_reference":
            round(
                rv_reference,
                2
            ),

        "iv_rv_ratio":
            round(
                ratio,
                2
            ),

        "iv_premium_pct":
            round(
                premium_pct,
                1
            ),

        "iv_assessment":
            assessment
    }

def calculate_volume_adjustment(stock):
    """
    Apply a small bounded adjustment based on
    Claude's higher-timeframe volume analysis.

    Volume is intentionally limited to +/- 5
    points so it cannot overpower the primary
    technical, option, and earnings analysis.
    """

    volume_analysis = stock.get(
        "volume_analysis"
    )


    if not volume_analysis:

        return 0


    volume_bias = volume_analysis.get(
        "volume_bias",
        "NEUTRAL"
    )


    adjustments = {

        "STRONGLY SUPPORTIVE": 5,

        "SUPPORTIVE": 3,

        "NEUTRAL": 0,

        "CONFLICTING": -3,

        "STRONGLY CONFLICTING": -5
    }


    return adjustments.get(
        volume_bias,
        0
    )

def calculate_trade_quality(stock):
    """
    Combine:

    60% stock/setup score
    25% option contract quality
    15% underlying risk quality

    Returns a final trade-quality score.
    """

    stock_score = stock.get(
        "final_score",
        0
    )

    option_candidates = stock.get(
        "option_candidates",
        []
    )

    # ==========================================
    # OPTION QUALITY
    # ==========================================

    if option_candidates:

        option_score = (
            option_candidates[0]
            .get(
                "option_score",
                0
            )
        )

    else:

        option_score = 0


    # ==========================================
    # UNDERLYING RISK QUALITY
    # ==========================================

    risk_pct = stock.get(
        "risk_pct"
    )


    if risk_pct is None:

        risk_score = 0

    elif risk_pct <= 4:

        risk_score = 100

    elif risk_pct <= 5:

        risk_score = 90

    elif risk_pct <= 6:

        risk_score = 80

    elif risk_pct <= 7:

        risk_score = 70

    elif risk_pct <= 8:

        risk_score = 60

    elif risk_pct <= 10:

        risk_score = 50

    else:

        risk_score = 35


    # ==========================================
    # COMBINE SCORES
    # ==========================================

    earnings_penalty = stock.get(
        "earnings_penalty",
        0
    )

    trade_quality = (
            (stock_score * 0.60)
            + (option_score * 0.25)
            + (risk_score * 0.15)
            - earnings_penalty
    )

    # ==========================================
    # VOLUME PROFILE ADJUSTMENT
    # ==========================================

    volume_adjustment = (
        calculate_volume_adjustment(
            stock
        )
    )

    trade_quality += (
        volume_adjustment
    )

    stock[
        "volume_adjustment"
    ] = volume_adjustment

    trade_quality = round(
        max(
            0,
            min(
                trade_quality,
                100
            )
        ),
        1
    )

    earnings_risk = stock.get(
        "earnings_risk",
        "UNKNOWN"
    )

    if earnings_risk == "EXTREME":

        event_status = (
            "AVOID - EARNINGS IMMINENT"
        )

    elif earnings_risk == "HIGH":

        event_status = (
            "HIGH EARNINGS RISK"
        )

    elif earnings_risk == "MODERATE":

        event_status = (
            "EARNINGS CAUTION"
        )

    elif earnings_risk == "LOW":

        event_status = (
            "EARNINGS ON HORIZON"
        )


    elif earnings_risk == "CLEAR":

        event_status = (

            "CLEAR"

        )


    elif earnings_risk == "NOT SCHEDULED":

        event_status = (

            "NO SCHEDULED EARNINGS FOUND"

        )


    else:

        event_status = (

            "EARNINGS UNKNOWN"

        )
    # ==========================================
    # QUALITY GRADE
    # ==========================================

    if trade_quality >= 90:

        grade = "A+"

    elif trade_quality >= 85:

        grade = "A"

    elif trade_quality >= 80:

        grade = "B"

    elif trade_quality >= 75:

        grade = "C"

    else:

        grade = "D"


    return {
        "trade_quality":
            trade_quality,

        "risk_score":
            risk_score,

        "option_score":
            option_score,

        "trade_grade":
            grade,

        "event_status":
            event_status
    }

def calculate_entry_status(stock):
    """
    Determine how far the stock is from
    its entry trigger.
    """

    price = stock.get(
        "price"
    )

    entry = stock.get(
        "entry"
    )

    trend = stock.get(
        "trend"
    )


    if (
        price is None
        or entry is None
    ):

        return {
            "entry_distance_pct": None,
            "entry_status": "UNKNOWN"
        }


    # ==========================================
    # BULLISH
    # ==========================================

    if trend == "BULLISH":

        distance_pct = (
            (entry - price)
            / price
        ) * 100

        if price >= entry:

            status = "TRIGGERED"

        elif distance_pct <= 1:

            status = "VERY CLOSE"

        elif distance_pct <= 2:

            status = "NEAR TRIGGER"

        elif distance_pct <= 4:

            status = "WATCH"

        else:

            status = "WAITING"


    # ==========================================
    # BEARISH
    # ==========================================

    elif trend == "BEARISH":

        distance_pct = (
            (price - entry)
            / price
        ) * 100

        if price <= entry:

            status = "TRIGGERED"

        elif distance_pct <= 1:

            status = "VERY CLOSE"

        elif distance_pct <= 2:

            status = "NEAR TRIGGER"

        elif distance_pct <= 4:

            status = "WATCH"

        else:

            status = "WAITING"


    else:

        return {
            "entry_distance_pct": None,
            "entry_status": "UNKNOWN"
        }


    return {
        "entry_distance_pct":
            round(
                max(distance_pct, 0),
                2
            ),

        "entry_status":
            status
    }

def annotate_option_earnings_status(
    stock
):
    """
    Mark whether each option contract
    expires before or after earnings.
    """

    options = stock.get(
        "option_candidates",
        []
    )

    earnings_date_string = (
        stock.get(
            "earnings_date"
        )
    )


    # ==========================================
    # NO EARNINGS IN OUR WINDOW
    # ==========================================

    if not earnings_date_string:

        for option in options:

            option[
                "crosses_earnings"
            ] = False

            option[
                "earnings_status"
            ] = (
                "NO SCHEDULED EARNINGS FOUND"
            )

            option[
                "days_after_earnings"
            ] = None

        return options


    # ==========================================
    # CONVERT EARNINGS DATE
    # ==========================================

    earnings_date = (
        datetime.strptime(
            earnings_date_string,
            "%Y-%m-%d"
        ).date()
    )


    for option in options:

        expiration_string = (
            option.get(
                "expiration"
            )
        )


        if not expiration_string:

            option[
                "crosses_earnings"
            ] = None

            option[
                "earnings_status"
            ] = "UNKNOWN"

            continue


        expiration_date = (
            datetime.strptime(
                expiration_string,
                "%Y-%m-%d"
            ).date()
        )


        # ======================================
        # CONTRACT EXPIRES AFTER EARNINGS
        # ======================================

        if expiration_date >= earnings_date:

            days_after = (
                expiration_date
                - earnings_date
            ).days

            option[
                "crosses_earnings"
            ] = True

            option[
                "days_after_earnings"
            ] = days_after

            option[
                "earnings_status"
            ] = "CROSSES EARNINGS"


        # ======================================
        # CONTRACT EXPIRES BEFORE EARNINGS
        # ======================================

        else:

            days_before = (
                earnings_date
                - expiration_date
            ).days

            option[
                "crosses_earnings"
            ] = False

            option[
                "days_after_earnings"
            ] = None

            option[
                "earnings_status"
            ] = (
                f"EXPIRES "
                f"{days_before} DAYS "
                f"BEFORE EARNINGS"
            )


    return options

bullish_stocks = []
bearish_stocks = []
neutral_stocks = []

print("Loading SPY benchmark data...")

spy_df = get_daily_bars("SPY")

if spy_df is None:
    print("ERROR: Could not load SPY data.")
    raise SystemExit

spy_df = add_indicators(spy_df)

spy_session_date = (
    get_latest_market_session(
        spy_df
    )
)

if spy_session_date is None:

    print(
        "ERROR: Could not determine "
        "SPY market session date."
    )

    raise SystemExit


print(
    f"SPY reference session: "
    f"{spy_session_date}"
)

print("SPY benchmark loaded.")
print()


print()
print("=" * 60)
print("OPTIONS SWING SCANNER")
print("=" * 60)
print()

print(f"Scanning {len(TICKERS)} stocks...")
print()


for ticker in TICKERS:

    try:
        print(f"Scanning {ticker}...")

        # Get historical market data
        df = get_daily_bars(ticker)

        if df is None:
            print(
                f"{ticker}: "
                f"No market data returned"
            )

            print()
            continue

        # ==========================================
        # DAILY SESSION INTEGRITY CHECK
        # ==========================================

        stock_session_date = (
            get_latest_market_session(
                df
            )
        )

        if stock_session_date is None:
            print(
                f"{ticker}: DATA WARNING - "
                f"Could not determine latest "
                f"market session."
            )

            print(
                f"{ticker}: REJECTED - "
                f"Market data integrity failure."
            )

            print()
            continue

        if (
                stock_session_date
                != spy_session_date
        ):
            print(
                f"{ticker}: DATA WARNING - "
                f"Session mismatch | "
                f"Stock {stock_session_date} | "
                f"SPY {spy_session_date}"
            )

            print(
                f"{ticker}: REJECTED - "
                f"Stale or mismatched daily data."
            )

            print()
            continue

        setup_market_session = (
            stock_session_date
        )

        # Add technical indicators
        df = add_indicators(df)

        if df is None:
            print(f"{ticker}: Indicator calculation failed")
            print()
            continue

        # Analyze setup
        setup = analyze_setup(df)

        realized_volatility = (
            calculate_realized_volatility(
                df
            )
        )

        setup["rv20"] = (
            realized_volatility["rv20"]
        )

        setup["rv60"] = (
            realized_volatility["rv60"]
        )

        structure = classify_price_structure(
            df,
            setup
        )

        setup["structure"] = structure["structure"]

        relative_strength = calculate_relative_strength(
            df,
            spy_df
        )

        # Add relative strength to set up BEFORE scoring
        setup["relative_strength_5d"] = (
            relative_strength["relative_strength_5d"]
        )

        setup["relative_strength_20d"] = (
            relative_strength["relative_strength_20d"]
        )

        setup["stock_return_5d"] = (
            relative_strength["stock_return_5d"]
        )

        setup["stock_return_20d"] = (
            relative_strength["stock_return_20d"]
        )

        setup["spy_return_5d"] = (
            relative_strength["spy_return_5d"]
        )

        setup["spy_return_20d"] = (
            relative_strength["spy_return_20d"]
        )

        # NOW calculate the score
        ranking = calculate_setup_score(setup)

        setup["score"] = ranking["score"]
        setup["grade"] = ranking["grade"]
        setup["reasons"] = ranking["reasons"]

        setup["structure"] = structure["structure"]

        setup["prior_high20"] = (
            structure["prior_high20"]
        )

        setup["prior_low20"] = (
            structure["prior_low20"]
        )

        setup["distance_to_resistance"] = (
            structure["distance_to_resistance"]
        )

        setup["distance_to_support"] = (
            structure["distance_to_support"]
        )

        setup["ema20_slope"] = (
            structure["ema20_slope"]
        )

        setup["ema50_slope"] = (
            structure["ema50_slope"]
        )

        # ==========================================
        # CALCULATE TRADE LEVELS
        # ==========================================

        trade_levels = calculate_trade_levels(
            df,
            setup
        )

        if trade_levels is not None:

            setup["entry"] = (
                trade_levels["entry"]
            )

            setup["stop"] = (
                trade_levels["stop"]
            )

            setup["target_1"] = (
                trade_levels["target_1"]
            )

            setup["target_2"] = (
                trade_levels["target_2"]
            )

            setup["risk_per_share"] = (
                trade_levels["risk_per_share"]
            )

            setup["risk_pct"] = (
                trade_levels["risk_pct"]
            )

        else:

            setup["entry"] = None
            setup["stop"] = None
            setup["target_1"] = None
            setup["target_2"] = None
            setup["risk_per_share"] = None
            setup["risk_pct"] = None

        setup["relative_strength_5d"] = (
            relative_strength["relative_strength_5d"]
        )

        setup["relative_strength_20d"] = (
            relative_strength["relative_strength_20d"]
        )

        setup["stock_return_5d"] = (
            relative_strength["stock_return_5d"]
        )

        setup["stock_return_20d"] = (
            relative_strength["stock_return_20d"]
        )

        setup["spy_return_5d"] = (
            relative_strength["spy_return_5d"]
        )

        setup["spy_return_20d"] = (
            relative_strength["spy_return_20d"]
        )

        trend = setup["trend"]

        print(
            f"{ticker}: "
            f"{setup['structure']} | "
            f"Score {setup['score']}/100 | "
            f"Grade {setup['grade']} | "
            f"${setup['price']} | "
            f"RSI {setup['rsi']} | "
            f"ATR {setup['atr_pct']}% | "
            f"RS5D {setup['relative_strength_5d']:+.2f}% | "
            f"RS20D {setup['relative_strength_20d']:+.2f}%"
        )

        # Store result
        result = {
            "ticker": ticker,
            "market_session_date":
                stock_session_date,
            **setup
        }

        if trend == "BULLISH":
            bullish_stocks.append(result)

        elif trend == "BEARISH":
            bearish_stocks.append(result)

        else:
            neutral_stocks.append(result)

        print()

    except Exception as e:

        print(
            f"{ticker}: ERROR - {e}"
        )

        print()

# ==========================================
# BUILD LIST OF TECHNICAL CANDIDATES
# ==========================================

technical_candidates = (
    bullish_stocks
    + bearish_stocks
)

technical_candidates.sort(
    key=lambda x: x["score"],
    reverse=True
)

catalyst_candidates = [
    stock
    for stock in technical_candidates
    if stock["score"]
    >= MIN_CATALYST_SCORE_THRESHOLD
]

print()
print("=" * 60)
print("CATALYST CANDIDATES")
print("=" * 60)

for stock in catalyst_candidates:

    print(
        f"{stock['ticker']} | "
        f"{stock['structure']} | "
        f"Technical Score: "
        f"{stock['score']}/100"
    )

print()
print("=" * 60)
print("FETCHING CATALYST DATA")
print("=" * 60)


for stock in catalyst_candidates:

    ticker = stock["ticker"]

    print()
    print(
        f"Fetching recent news for "
        f"{ticker}..."
    )

    news = get_recent_news(
        ticker,
        days_back=NEWS_LOOKBACK_DAYS,
        limit=NEWS_ARTICLE_LIMIT
    )

    news = validate_news_timestamps(
        ticker,
        news,
        NEWS_LOOKBACK_DAYS
    )

    # Save only timestamp-validated news
    stock["news"] = news
    print(
        f"{ticker}: "
        f"{len(news)} articles found"
    )

    # Print headlines so we can verify the data
    for article in news:

        print(
            f"   [{article['relevance_type']}] "
            f"[{article['relevance_score']}] "
            f"{article['title']}"
        )

        if article["description"]:
            print(
                f"       {article['description'][:180]}..."
            )

    # Respect API rate limits
    time.sleep(13)

# ==========================================
# CLAUDE CATALYST ANALYSIS
# ==========================================

print()
print("=" * 60)
print("CLAUDE CATALYST ANALYSIS")
print("=" * 60)


final_candidates = []


for stock in catalyst_candidates:

    ticker = stock["ticker"]

    print()
    print(
        f"Analyzing {ticker} with Claude..."
    )

    try:

        catalyst_analysis = analyze_candidate(
            stock
        )

        stock["catalyst_analysis"] = (
            catalyst_analysis
        )

        final_result = calculate_final_score(
            stock,
            catalyst_analysis
        )

        stock["final_score"] = (
            final_result["final_score"]
        )

        stock["score_adjustment"] = (
            final_result["adjustment"]
        )

        stock["setup_type"] = (
            final_result["setup_type"]
        )

        print(
            f"{ticker}: "
            f"Technical {stock['score']}/100 | "
            f"Catalyst "
            f"{catalyst_analysis['catalyst_score']}/100 | "
            f"Adjustment "
            f"{final_result['adjustment']:+d} | "
            f"Final "
            f"{final_result['final_score']}/100"
        )

        print(
            f"Direction: "
            f"{catalyst_analysis['catalyst_direction']}"
        )

        print(
            f"Catalyst Strength: "
            f"{catalyst_analysis['catalyst_strength']}"
        )

        print(
            f"Setup Type: "
            f"{final_result['setup_type']}"
        )

        final_candidates.append(
            stock
        )

        print_wrapped(
            "Summary",
            catalyst_analysis["summary"]
        )

        print_wrapped(
            "Main Catalyst",
            catalyst_analysis["main_catalyst"]
        )

        print_wrapped(
            "Main Risk",
            catalyst_analysis["main_risk"]
        )

        usage = catalyst_analysis.get(
            "token_usage",
            {}
        )

        print(
            f"Claude Tokens: "
            f"Input "
            f"{usage.get('total_input_tokens', 0):,} | "
            f"Output "
            f"{usage.get('output_tokens', 0):,} | "
            f"Total "
            f"{usage.get('total_tokens', 0):,}"
        )

        cache_created = usage.get(
            "cache_creation_tokens",
            0
        )

        cache_read = usage.get(
            "cache_read_tokens",
            0
        )

        if (
                cache_created > 0
                or cache_read > 0
        ):
            print(
                f"Prompt Cache: "
                f"Created "
                f"{cache_created:,} | "
                f"Read "
                f"{cache_read:,}"
            )

        thinking_tokens = usage.get(
            "thinking_tokens",
            0
        )

        if thinking_tokens > 0:
            print(
                f"Claude Thinking Tokens: "
                f"{thinking_tokens:,}"
            )

    except Exception as e:

        print(
            f"{ticker}: "
            f"Claude analysis failed - {e}"
        )

# ==========================================
# SORT FINAL CANDIDATES
# ==========================================

final_candidates.sort(
    key=lambda x: x["final_score"],
    reverse=True
)

# ==========================================
# OPTION CONTRACT ANALYSIS
# ==========================================

print()
print("=" * 70)
print("OPTION CONTRACT ANALYSIS")
print("=" * 70)


for stock in final_candidates:

    ticker = stock["ticker"]

    print()
    print(
        f"Fetching option contracts for "
        f"{ticker}..."
    )


    try:

        options = get_option_chain(
            ticker=ticker,
            stock_price=stock["price"],
            direction=stock["trend"]
        )


        options = rank_option_contracts(
            options
        )


        # Store only the best 5 contracts
        stock["option_candidates"] = (
            options[:5]
        )


        print(
            f"{ticker}: "
            f"{len(options)} contracts "
            f"passed filters"
        )


        if options:

            best = options[0]

            print(
                f"Best contract: "
                f"{best['ticker']}"
            )

            print(
                f"Option Score: "
                f"{best['option_score']}/100"
            )

    except Exception as e:

        print(
            f"{ticker}: "
            f"Option analysis failed - {e}"
        )

        stock[
            "option_candidates"
        ] = []

# ==========================================
# EARNINGS RISK ANALYSIS
# ==========================================

print()
print("=" * 70)
print("EARNINGS RISK ANALYSIS")
print("=" * 70)


for stock in final_candidates:

    ticker = stock["ticker"]

    print()
    print(
        f"Checking earnings for "
        f"{ticker}..."
    )

    try:

        earnings = get_next_earnings(
            ticker
        )

        earnings_risk = (
            classify_earnings_risk(
                earnings
            )
        )


        stock["earnings"] = earnings

        stock["earnings_risk"] = (
            earnings_risk[
                "earnings_risk"
            ]
        )

        stock["earnings_penalty"] = (
            earnings_risk[
                "earnings_penalty"
            ]
        )


        if earnings is not None:

            stock["earnings_date"] = (
                earnings[
                    "earnings_date"
                ]
            )

            stock[
                "days_until_earnings"
            ] = earnings[
                "days_until_earnings"
            ]


            print(
                f"{ticker}: "
                f"Earnings "
                f"{stock['earnings_date']} | "
                f"{stock['days_until_earnings']} days | "
                f"Risk: "
                f"{stock['earnings_risk']} | "
                f"Penalty: "
                f"-{stock['earnings_penalty']}"
            )


        else:

            stock["earnings_date"] = None

            stock[
                "days_until_earnings"
            ] = None

            print(
                f"{ticker}: "
                f"No upcoming earnings found."
            )


    except Exception as e:

        print(
            f"{ticker}: "
            f"Earnings lookup failed - {e}"
        )

        stock["earnings"] = None
        stock["earnings_date"] = None
        stock["days_until_earnings"] = None
        stock["earnings_risk"] = "UNKNOWN"
        stock["earnings_penalty"] = 0

# ==========================================
# OPTION / EARNINGS RELATIONSHIP
# ==========================================

for stock in final_candidates:

    stock["option_candidates"] = (
        annotate_option_earnings_status(
            stock
        )
    )

# ==========================================
# OPTION IV ANALYSIS
# ==========================================

for stock in final_candidates:

    for option in stock.get(
        "option_candidates",
        []
    ):

        iv_analysis = (
            analyze_option_iv(
                option,
                stock
            )
        )

        option.update(
            iv_analysis
        )

# ==========================================
# HIGHER-TIMEFRAME VOLUME ANALYSIS
# ==========================================

print()
print("=" * 70)
print("HIGHER-TIMEFRAME VOLUME ANALYSIS")
print("=" * 70)


for stock in final_candidates:

    ticker = stock["ticker"]


    print()

    print(
        f"Analyzing volume structure for "
        f"{ticker}..."
    )


    try:

        volume_result = (
            analyze_volume_profiles(
                ticker
            )
        )


        if volume_result is None:

            stock[
                "volume_profile"
            ] = None

            stock[
                "volume_level_comparisons"
            ] = {}

            stock[
                "nearest_volume_zones"
            ] = {}

            print(
                f"{ticker}: "
                f"No volume profile returned."
            )

            continue

        # ======================================
        # VOLUME SESSION INTEGRITY CHECK
        # ======================================

        volume_session_value = (
            volume_result.get(
                "latest_session_date"
            )
        )

        try:

            volume_session_date = (
                datetime.fromisoformat(
                    str(
                        volume_session_value
                    )
                ).date()
            )

        except (
                TypeError,
                ValueError
        ):

            volume_session_date = None

        market_session_date = stock.get(
            "market_session_date"
        )

        if volume_session_date is None:
            print(
                f"{ticker}: DATA WARNING - "
                f"Could not determine latest "
                f"volume session."
            )

            stock[
                "volume_profile"
            ] = None

            stock[
                "volume_level_comparisons"
            ] = {}

            stock[
                "nearest_volume_zones"
            ] = {}

            continue

        if (
                volume_session_date
                != market_session_date
        ):
            print(
                f"{ticker}: DATA WARNING - "
                f"Volume session mismatch | "
                f"Volume {volume_session_date} | "
                f"Daily {market_session_date}"
            )

            stock[
                "volume_profile"
            ] = None

            stock[
                "volume_level_comparisons"
            ] = {}

            stock[
                "nearest_volume_zones"
            ] = {}

            continue

        # ======================================
        # DAILY / TRADE REFERENCE LEVELS
        # ======================================

        reference_levels = {

            "ENTRY":
                stock.get(
                    "entry"
                ),

            "STOP":
                stock.get(
                    "stop"
                ),

            "TARGET_1":
                stock.get(
                    "target_1"
                ),

            "TARGET_2":
                stock.get(
                    "target_2"
                ),

            "EMA20":
                stock.get(
                    "ema20"
                ),

            "EMA50":
                stock.get(
                    "ema50"
                ),

            "PRIOR_HIGH20":
                stock.get(
                    "prior_high20"
                ),

            "PRIOR_LOW20":
                stock.get(
                    "prior_low20"
                )
        }


        comparisons = (
            compare_reference_levels(
                volume_result,
                reference_levels
            )
        )


        nearest_zones = (
            get_nearest_volume_zones(
                volume_result
            )
        )


        stock[
            "volume_profile"
        ] = volume_result


        stock[
            "volume_level_comparisons"
        ] = comparisons


        stock[
            "nearest_volume_zones"
        ] = nearest_zones

        print(
            f"{ticker}: Latest volume session "
            f"{volume_result.get('latest_session_date')}"
        )

        print(
            f"{ticker}: "
            f"{len(volume_result['confluence_clusters'])}"
            f"volume clusters found"
        )


        for comparison_name in [
            "ENTRY",
            "STOP",
            "TARGET_1",
            "TARGET_2"
        ]:

            comparison = (
                comparisons.get(
                    comparison_name
                )
            )


            if comparison is None:

                continue

            if (
                    comparison[
                        "edge_distance_pct"
                    ]
                    is not None
            ):

                print(
                    f"   "
                    f"{comparison_name}: "
                    f"${comparison['price']} | "
                    f"{comparison['location']} | "
                    f"{comparison['edge_distance_pct']}% | "
                    f"{comparison['proximity']}"
                )


            else:

                print(
                    f"   "
                    f"{comparison_name}: "
                    f"${comparison['price']} | "
                    f"{comparison['location']} | "
                    f"Boundary "
                    f"${comparison['profile_boundary']} | "
                    f"{comparison['boundary_distance_pct']}%"
                )


    except Exception as e:

        print(
            f"{ticker}: "
            f"Volume analysis failed - "
            f"{e}"
        )


        stock[
            "volume_profile"
        ] = None

        stock[
            "volume_level_comparisons"
        ] = {}

        stock[
            "nearest_volume_zones"
        ] = {}

# ==========================================
# CLAUDE VOLUME PROFILE ANALYSIS
# ==========================================

print()
print("=" * 70)
print("CLAUDE VOLUME PROFILE ANALYSIS")
print("=" * 70)


for stock in final_candidates:

    ticker = stock[
        "ticker"
    ]


    volume_profile = stock.get(
        "volume_profile"
    )


    if not volume_profile:

        stock[
            "volume_analysis"
        ] = None

        print()
        print(
            f"{ticker}: "
            f"No volume profile available."
        )

        continue


    print()
    print(
        f"Analyzing {ticker} "
        f"volume structure with Claude..."
    )


    try:

        volume_analysis = (
            analyze_volume_structure(
                stock
            )
        )


        stock[
            "volume_analysis"
        ] = volume_analysis


        print(
            f"{ticker}: "
            f"{volume_analysis['volume_bias']} | "
            f"Score "
            f"{volume_analysis['volume_score']}/100 | "
            f"Confidence "
            f"{volume_analysis['confidence']}"
        )


        print_wrapped(
            "Volume Summary",
            volume_analysis[
                "summary"
            ]
        )


        print_wrapped(
            "Entry",
            volume_analysis[
                "entry_assessment"
            ]
        )


        print_wrapped(
            "Volume Risk",
            volume_analysis[
                "main_volume_risk"
            ]
        )

        usage = volume_analysis.get(
            "token_usage",
            {}
        )

        print(
            f"Claude Tokens: "
            f"Input "
            f"{usage.get('total_input_tokens', 0):,} | "
            f"Output "
            f"{usage.get('output_tokens', 0):,} | "
            f"Total "
            f"{usage.get('total_tokens', 0):,}"
        )


    except Exception as e:

        stock[
            "volume_analysis"
        ] = None


        print(
            f"{ticker}: "
            f"Claude volume analysis failed - "
            f"{e}"
        )

# ==========================================
# CLAUDE TOKEN USAGE SUMMARY
# ==========================================

catalyst_input = 0
catalyst_output = 0
catalyst_thinking = 0

volume_input = 0
volume_output = 0
volume_thinking = 0


for stock in final_candidates:

    # ======================================
    # CATALYST USAGE
    # ======================================

    catalyst_analysis = stock.get(
        "catalyst_analysis"
    )


    if catalyst_analysis:

        usage = catalyst_analysis.get(
            "token_usage",
            {}
        )


        catalyst_input += usage.get(
            "total_input_tokens",
            0
        )


        catalyst_output += usage.get(
            "output_tokens",
            0
        )


        catalyst_thinking += usage.get(
            "thinking_tokens",
            0
        )


    # ======================================
    # VOLUME USAGE
    # ======================================

    volume_analysis = stock.get(
        "volume_analysis"
    )


    if volume_analysis:

        usage = volume_analysis.get(
            "token_usage",
            {}
        )


        volume_input += usage.get(
            "total_input_tokens",
            0
        )


        volume_output += usage.get(
            "output_tokens",
            0
        )


        volume_thinking += usage.get(
            "thinking_tokens",
            0
        )


# ==========================================
# GRAND TOTALS
# ==========================================

total_input = (
    catalyst_input
    + volume_input
)


total_output = (
    catalyst_output
    + volume_output
)


total_thinking = (
    catalyst_thinking
    + volume_thinking
)


total_tokens = (
    total_input
    + total_output
)

# ==========================================
# FINAL TRADE QUALITY SCORE
# ==========================================

scored_candidates = []


for stock in final_candidates:

    quality = calculate_trade_quality(
        stock
    )

    stock["trade_quality"] = (
        quality["trade_quality"]
    )

    stock["risk_score"] = (
        quality["risk_score"]
    )

    stock["best_option_score"] = (
        quality["option_score"]
    )

    stock["trade_grade"] = (
        quality["trade_grade"]
    )

    stock["event_status"] = (
        quality["event_status"]
    )


    # ======================================
    # ENTRY STATUS
    # ======================================

    entry_info = calculate_entry_status(
        stock
    )

    stock["entry_distance_pct"] = (
        entry_info["entry_distance_pct"]
    )

    stock["entry_status"] = (
        entry_info["entry_status"]
    )


    scored_candidates.append(
        stock
    )


# ==========================================
# REMOVE DUPLICATE TICKERS
# ==========================================

unique_candidates = {}

for stock in scored_candidates:

    unique_candidates[
        stock["ticker"]
    ] = stock


final_candidates = list(
    unique_candidates.values()
)


# ==========================================
# SORT BY TRADE QUALITY
# ==========================================

final_candidates.sort(
    key=lambda x: x["trade_quality"],
    reverse=True
)


print()
print(
    "Final ranked tickers:",
    [
        stock["ticker"]
        for stock in final_candidates
    ]
)


# ==========================================
# FINAL OPTIONS SWING TRADE RANKING
# ==========================================

print()
print("=" * 70)
print("FINAL OPTIONS SWING TRADE RANKING")
print("=" * 70)


for number, stock in enumerate(
    final_candidates,
    start=1
):

    catalyst = stock[
        "catalyst_analysis"
    ]


    print()
    print(
        f"#{number} {stock['ticker']}"
    )

    print(
        f"Direction: "
        f"{stock['trend']}"
    )

    print(
        f"Structure: "
        f"{stock['structure']}"
    )

    print(
        f"Technical Score: "
        f"{stock['score']}/100"
    )

    print(
        f"Catalyst Score: "
        f"{catalyst['catalyst_score']}/100"
    )

    print(
        f"Catalyst Direction: "
        f"{catalyst['catalyst_direction']}"
    )

    print(
        f"Score Adjustment: "
        f"{stock['score_adjustment']:+d}"
    )

    print(
        f"Stock Setup Score: "
        f"{stock['final_score']}/100"
    )

    print(
        f"Trade Quality Score: "
        f"{stock['trade_quality']}/100"
    )

    volume_analysis = (
            stock.get(
                "volume_analysis"
            )
            or {}
    )

    print(
        f"Volume Profile: "
        f"{volume_analysis.get('volume_bias', 'N/A')} | "
        f"Score "
        f"{volume_analysis.get('volume_score', 'N/A')}/100 | "
        f"Adjustment "
        f"{stock.get('volume_adjustment', 0):+d}"
    )

    print(
        f"Trade Grade: "
        f"{stock['trade_grade']}"
    )

    print(
        f"Classification: "
        f"{stock['setup_type']}"
    )

    print(
        f"Price: "
        f"${stock['price']}"
    )

    print(
        f"Entry Trigger: "
        f"${stock['entry']}"
    )

    print(
        f"Event Status: "
        f"{stock['event_status']}"
    )

    if stock["earnings_date"] is not None:

        print(
            f"Earnings Date: "
            f"{stock['earnings_date']}"
        )

        print(
            f"Days Until Earnings: "
            f"{stock['days_until_earnings']}"
        )

        print(
            f"Earnings Risk: "
            f"{stock['earnings_risk']}"
        )

        print(
            f"Earnings Penalty: "
            f"-{stock['earnings_penalty']}"
        )


    elif (
            stock["earnings_risk"]
            == "NOT SCHEDULED"
    ):

        print(
            "Earnings Date: "
            "No scheduled date found"
        )

        print(
            "Earnings Risk: "
            "NOT SCHEDULED"
        )


    elif (
            stock["earnings_risk"]
            == "CLEAR"
    ):

        print(
            "Earnings Date: "
            "None in risk window"
        )

        print(
            "Earnings Risk: CLEAR"
        )


    else:

        print(
            "Earnings Date: UNKNOWN"
        )

        print(
            "Earnings Risk: UNKNOWN"
        )

    print(
        f"Entry Status: "
        f"{stock['entry_status']}"
    )

    print(
        f"Distance to Trigger: "
        f"{stock['entry_distance_pct']}%"
    )

    print(
        f"Invalidation / Stop: "
        f"${stock['stop']}"
    )

    print(
        f"Target 1: "
        f"${stock['target_1']}"
    )

    print(
        f"Target 2: "
        f"${stock['target_2']}"
    )

    print(
        f"Risk Per Share: "
        f"${stock['risk_per_share']}"
    )

    print(
        f"Underlying Risk: "
        f"{stock['risk_pct']}%"
    )

    print(
        f"Risk Quality: "
        f"{stock['risk_score']}/100"
    )

    print(
        f"Best Option Quality: "
        f"{stock['best_option_score']}/100"
    )


    # ======================================
    # TOP OPTION CONTRACTS
    # ======================================

    print()
    print("Top Option Contracts:")
    print("-" * 50)


    option_candidates = stock.get(
        "option_candidates",
        []
    )


    if not option_candidates:

        print(
            "No option contracts passed "
            "the filters."
        )


    else:

        for option_number, option in enumerate(
            option_candidates[:2],
            start=1
        ):

            print()

            print(
                f"#{option_number} "
                f"{option['ticker']} | "
                f"{option['dte']} DTE | "
                f"${option['strike']:.2f} | "
                f"Delta {option['delta']}"
            )

            if (
                    option.get(
                        "iv_rv_ratio"
                    )
                    is not None
            ):

                print(
                    f"   IV {option['iv_percent']}% | "
                    f"RV {option['rv_reference']}% | "
                    f"IV/RV "
                    f"{option['iv_rv_ratio']}x | "
                    f"{option['iv_assessment']}"
                )

            else:

                print(
                    f"   IV "
                    f"{option['iv_percent']}% | "
                    f"RV unavailable"
                )

            print(
                f"   OI "
                f"{option['open_interest']:,} | "
                f"Spread "
                f"{option['spread_percent']}% | "
                f"Bid/Ask "
                f"${option['bid']:.2f}/"
                f"${option['ask']:.2f} | "
                f"Score "
                f"{option['option_score']}"
            )

            print(
                f"   Earnings: "
                f"{option['earnings_status']}"
            )


    print(
        f"RSI: {stock['rsi']}"
    )

    print(
        f"ATR: {stock['atr_pct']}%"
    )

    print(
        f"RS5D: "
        f"{stock['relative_strength_5d']:+.2f}%"
    )

    print(
        f"RS20D: "
        f"{stock['relative_strength_20d']:+.2f}%"
    )

    print_wrapped(
        "Thesis",
        catalyst["summary"]
    )

    print_wrapped(
        "Main Risk",
        catalyst["main_risk"]
    )

    print("-" * 70)

# -----------------------------------------
# RESULTS
# -----------------------------------------

print()
print("=" * 60)
print("SCAN RESULTS")
print("=" * 60)


print()

bullish_stocks.sort(
    key=lambda x: x["score"],
    reverse=True
)

bearish_stocks.sort(
    key=lambda x: x["score"],
    reverse=True
)

print("BULLISH CANDIDATES")
print("-" * 60)

if bullish_stocks:

    for stock in bullish_stocks:
        print(
            f"{stock['ticker']:6} | "
            f"{stock['structure']:22} | "
            f"Score: {stock['score']:3}/100 | "
            f"Grade: {stock['grade']} | "
            f"${stock['price']:8.2f} | "
            f"RSI: {stock['rsi']:5.1f}"
        )

else:

    print("None")


print()
print("BEARISH CANDIDATES")
print("-" * 60)

if bearish_stocks:

    for stock in bearish_stocks:
        print(
            f"{stock['ticker']:6} | "
            f"{stock['structure']:22} | "
            f"Score: {stock['score']:3}/100 | "
            f"Grade: {stock['grade']} | "
            f"${stock['price']:8.2f} | "
            f"RSI: {stock['rsi']:5.1f}"
        )

else:

    print("None")


print()
print("NEUTRAL / REJECTED")
print("-" * 60)

for stock in neutral_stocks:

    print(
        f"{stock['ticker']:6} "
        f"Price: ${stock['price']:8.2f}"
    )


print()
print("=" * 60)

print(
    f"Bullish: {len(bullish_stocks)} | "
    f"Bearish: {len(bearish_stocks)} | "
    f"Neutral: {len(neutral_stocks)}"
)

print("=" * 60)

# ==========================================
# WRITE CLEAN TRADE REPORT
# ==========================================

write_trade_report(
    final_candidates
)

# ==========================================
# FINAL CLAUDE TOKEN USAGE
# ==========================================

print()
print("=" * 70)
print("CLAUDE API TOKEN USAGE")
print("=" * 70)

print(
    f"Catalyst Analysis | "
    f"Input {catalyst_input:,} | "
    f"Output {catalyst_output:,} | "
    f"Total "
    f"{catalyst_input + catalyst_output:,}"
)

print(
    f"Volume Analysis   | "
    f"Input {volume_input:,} | "
    f"Output {volume_output:,} | "
    f"Total "
    f"{volume_input + volume_output:,}"
)

print("-" * 70)

print(
    f"FULL SCAN         | "
    f"Input {total_input:,} | "
    f"Output {total_output:,} | "
    f"Total {total_tokens:,}"
)


if total_thinking > 0:

    print(
        f"Thinking Tokens   | "
        f"{total_thinking:,} "
        f"(already included in output)"
    )