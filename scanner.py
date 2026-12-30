from scan_controls import scan_controls, ClaudeLimitReached
from claude_checks import (
    catalyst_skip_reason, parse_publication_time, profile_problem, volume_skip_reason
)
from earnings import (
    get_earnings_lookup,
    classify_earnings_risk
)

from options_chain import (
    get_option_chain,
    rank_option_contracts
)

from claude_ranker import (
    analyze_candidate,
    calculate_final_score,
    build_unavailable_catalyst_result
)

from claude_volume import (
    analyze_volume_structure, calculate_volume_metrics
)

from volume_profile import (
    analyze_volume_profiles,
    build_target_validation_context,
    compare_reference_levels
)

from integrity import (
    build_candidate_integrity,
    build_scan_integrity_summary
)

from volume_targets import (
    build_entry_plan,
    build_unavailable_target_validation,
    plan_target_profile_extension,
    validate_target_paths
)

from pathlib import Path

from datetime import (
    datetime,
    timedelta,
    timezone
)

import numpy as np


from scan_logging import capture_scan_output
from trade_report import write_trade_report
from diagnostic_report import (
    format_report_value,
    format_score_diagnostics,
    format_history_warning,
    describe_market_regime_alignment,
    write_diagnostic_report
)

import textwrap

import time

from config import (
    TICKERS,
    MIN_TECHNICAL_SCORE_FOR_CATALYST,
    NEWS_LOOKBACK_DAYS,
    NEWS_ARTICLE_LIMIT
)

from catalysts import get_recent_news

from market_data import (
    expected_completed_session,
    get_daily_batch,
    validate_daily_session_alignment
)

from market_regime import (
    build_market_regime,
    calculate_market_regime_adjustment
)

from reporting import (
    build_candidate_actionability,
    build_entry_lifecycle,
    build_candidate_summary_lines,
    get_candidate_bucket,
    get_summary_rank_score
)

from historical_replay import (
    reconcile_saved_signals,
    save_validation_signals
)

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
    lookback_days,
    now_utc=None,
    include_diagnostics=False
):
    """
    Remove news articles with missing,
    malformed, future, or stale timestamps.
    """

    valid_articles = []
    accepted_times = []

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

    counts = {
        "RETRIEVED": len(news_items),
        "ACCEPTED": 0,
        "MISSING": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "STALE": 0
    }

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

            counts["MISSING"] += 1

            print(
                f"{ticker}: DATA WARNING - "
                f"News article missing "
                f"published timestamp."
            )

            continue


        try:

            published_time = parse_publication_time(published_value)
        except (ValueError, OverflowError):
            counts["MALFORMED"] += 1

            print(
                f"{ticker}: DATA WARNING - "
                f"Invalid news timestamp | "
                f"{published_value}"
            )

            continue


        # ======================================
        # FUTURE ARTICLE
        # ======================================

        if published_time > now_utc:
            counts["FUTURE"] += 1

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

            counts["STALE"] += 1

            print(
                f"{ticker}: DATA WARNING - "
                f"Stale news article | "
                f"{published_time.isoformat()}"
            )

            continue


        valid_articles.append(
            article
        )

        accepted_times.append(
            published_time
        )

        counts["ACCEPTED"] += 1

    if not include_diagnostics:
        return valid_articles

    if valid_articles:
        status = "FRESH"
        reason = None

    else:
        status = "NO_VALID_ARTICLES"
        reason = "NO_VALID_NEWS_ARTICLES"

    if accepted_times:
        oldest_accepted = min(
            accepted_times
        ).isoformat().replace(
            "+00:00",
            "Z"
        )

        newest_accepted = max(
            accepted_times
        ).isoformat().replace(
            "+00:00",
            "Z"
        )

    else:
        oldest_accepted = None
        newest_accepted = None

    return {
        "articles": valid_articles,
        "integrity": {
            "status": status,
            "reason": reason,
            "source": "MASSIVE",
            "as_of_utc": (
                now_utc.isoformat().replace(
                    "+00:00",
                    "Z"
                )
            ),
            "lookback_days": lookback_days,
            "oldest_accepted_utc":
                oldest_accepted,
            "newest_accepted_utc":
                newest_accepted,
            "counts": counts
        }
    }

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
    the deterministic higher-timeframe volume bias.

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

    def event_status_for(earnings_risk):
        return {
            "EXTREME": "AVOID - EARNINGS IMMINENT",
            "POST_EVENT": "AVOID - POST-EARNINGS COOLDOWN",
            "HIGH": "HIGH EARNINGS RISK",
            "MODERATE": "EARNINGS CAUTION",
            "LOW": "EARNINGS ON HORIZON",
            "CLEAR": "CLEAR",
            "NOT SCHEDULED": "NO SCHEDULED EARNINGS FOUND"
        }.get(earnings_risk, "EARNINGS UNKNOWN")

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

        option_score = None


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

    earnings_risk = stock.get(
        "earnings_risk",
        "UNKNOWN"
    )

    event_status = event_status_for(
        earnings_risk
    )

    if option_score is None:
        stock["volume_adjustment"] = 0
        stock["market_regime_adjustment"] = 0
        return {
            "trade_quality": None,
            "raw_trade_quality": None,
            "pre_regime_trade_quality": None,
            "score_cap_applied": False,
            "score_components": {
                "stock_setup_weighted":
                    round(stock_score * 0.60, 2),
                "option_quality_weighted": None,
                "risk_quality_weighted":
                    round(risk_score * 0.15, 2),
                "earnings_penalty": earnings_penalty,
                "volume_adjustment": None,
                "market_regime_adjustment": None
            },
            "risk_score": risk_score,
            "option_score": None,
            "trade_grade": "N/A",
            "event_status": event_status
        }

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

    pre_regime_trade_quality = (
        trade_quality
    )

    # ==========================================
    # MARKET REGIME ADJUSTMENT
    # ==========================================

    market_regime_adjustment = (
        calculate_market_regime_adjustment(
            stock.get("trend"),
            stock.get("market_regime")
        )
    )

    trade_quality += (
        market_regime_adjustment
    )

    stock[
        "market_regime_adjustment"
    ] = market_regime_adjustment

    raw_trade_quality = trade_quality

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

        "raw_trade_quality":
            round(raw_trade_quality, 2),

        "pre_regime_trade_quality":
            round(
                pre_regime_trade_quality,
                2
            ),

        "score_cap_applied": (
            raw_trade_quality < 0
            or raw_trade_quality > 100
        ),

        "score_components": {
            "stock_setup_weighted":
                round(stock_score * 0.60, 2),
            "option_quality_weighted":
                round(option_score * 0.25, 2),
            "risk_quality_weighted":
                round(risk_score * 0.15, 2),
            "earnings_penalty":
                earnings_penalty,
            "volume_adjustment":
                volume_adjustment,
            "market_regime_adjustment":
                market_regime_adjustment
        },

        "risk_score":
            risk_score,

        "option_score":
            option_score,

        "trade_grade":
            grade,

        "event_status":
            event_status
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

    if stock.get("earnings_risk") == "POST_EVENT":
        for option in options:
            option["crosses_earnings"] = False
            option["earnings_status"] = (
                "POST-EARNINGS COOLDOWN"
            )
            option["days_after_earnings"] = None

        return options


    # ==========================================
    # NO EARNINGS IN OUR WINDOW
    # ==========================================

    if not earnings_date_string:

        earnings_data_status = stock.get(
            "earnings_data_status",
            "UNKNOWN"
        )

        if (
                earnings_data_status
                == "DATE_UNCONFIRMED"
        ):
            option_earnings_status = (
                "EARNINGS DATE UNCONFIRMED"
            )

        elif (
                earnings_data_status
                == "CALENDAR_UNAVAILABLE"
        ):
            option_earnings_status = (
                "EARNINGS CALENDAR UNAVAILABLE"
            )

        elif (
                earnings_data_status
                == "STALE_CALENDAR"
        ):
            option_earnings_status = (
                "EARNINGS CALENDAR STALE"
            )

        else:
            option_earnings_status = (
                "EARNINGS STATUS UNKNOWN"
            )

        for option in options:

            option[
                "crosses_earnings"
            ] = None

            option[
                "earnings_status"
            ] = option_earnings_status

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

def analyze_after_option_check(stock):
    """Keep diagnostic candidates, without buying analysis for an unusable chain."""
    reason = catalyst_skip_reason(stock)
    if not reason and not stock.get("option_candidates"):
        reason = "NO_VIABLE_OPTION"
    if reason:
        return build_unavailable_catalyst_result(stock["ticker"], reason)
    print(f"{stock['ticker']}: Analyzing catalyst with Claude...")
    return analyze_candidate(stock)


def run_scan():
    """Run the analysis pipeline only when explicitly invoked."""
    with scan_controls() as stats:
        return _run_scan(stats)


def _run_scan(stats):
    scan_as_of_utc = datetime.now(timezone.utc)

    bullish_stocks = []
    bearish_stocks = []
    neutral_stocks = []
    daily_integrity_records = {}
    daily_bars_by_ticker = {}

    print("Loading SPY benchmark data...")

    try:
        expected = expected_completed_session(scan_as_of_utc)
        frames = get_daily_batch(["SPY", "QQQ", "IWM", *TICKERS], expected, scan_as_of_utc, stats=stats)
    except Exception as error:
        raise SystemExit(f"Daily calendar or batch verification failed ({type(error).__name__})") from None
    spy_df = frames.get("SPY")

    if spy_df is None:
        raise SystemExit("Daily scan stopped: incomplete SPY history. Previous reports are unchanged.")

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


    if spy_session_date != expected:
        raise SystemExit(f"SPY session mismatch: expected {expected}, received {spy_session_date}")

    print(
        f"SPY reference session: "
        f"{spy_session_date}"
    )

    print("SPY benchmark loaded.")
    print()


    # ==========================================
    # MARKET REGIME
    # ==========================================

    print(
        "Loading market regime confirmation "
        "data..."
    )

    market_regime_frames = {
        "SPY": spy_df
    }
    market_regime_load_errors = {}

    for benchmark_symbol in ("QQQ", "IWM"):

        try:
            benchmark_df = frames.get(benchmark_symbol)

            if benchmark_df is None:
                market_regime_load_errors[
                    benchmark_symbol
                ] = "DAILY_DATA_UNAVAILABLE"
                continue

            benchmark_alignment = (
                validate_daily_session_alignment(
                    benchmark_df,
                    spy_df
                )
            )

            if (
                benchmark_alignment.get("status")
                != "ALIGNED"
            ):
                market_regime_load_errors[
                    benchmark_symbol
                ] = (
                    benchmark_alignment.get("reason")
                    or "DAILY_SESSION_ALIGNMENT_FAILED"
                )
                continue

            market_regime_frames[
                benchmark_symbol
            ] = add_indicators(
                benchmark_df
            )

        except Exception as regime_error:
            market_regime_load_errors[
                benchmark_symbol
            ] = (
                "DAILY_PIPELINE_ERROR:"
                f"{type(regime_error).__name__}"
            )

    market_regime = build_market_regime(
        market_regime_frames,
        expected_session=spy_session_date
    )

    if market_regime_load_errors:
        market_regime.setdefault(
            "details",
            {}
        )["benchmark_load_errors"] = (
            market_regime_load_errors
        )

    market_regime_votes = ", ".join(
        f"{symbol}={details.get('vote', 'N/A')}"
        for symbol, details in (
            market_regime.get(
                "benchmarks",
                {}
            ).items()
        )
    )
    market_regime_volatility = (
        market_regime.get(
            "volatility",
            {}
        )
    )

    print(
        "Market Regime: "
        f"{market_regime.get('status', 'UNAVAILABLE')} | "
        f"{market_regime.get('regime', 'UNKNOWN')} | "
        "Confidence "
        f"{market_regime.get('confidence', 'NONE')} | "
        "Session "
        f"{market_regime.get('as_of_session') or 'N/A'}"
    )
    print(
        "Benchmark Votes: "
        f"{market_regime_votes or 'UNAVAILABLE'}"
    )
    print(
        "SPY Volatility: "
        f"{market_regime_volatility.get('context', 'UNKNOWN')} | "
        "ATR "
        f"{format_report_value(market_regime_volatility.get('atr_pct'))}% | "
        "Percentile "
        f"{format_report_value(market_regime_volatility.get('atr_percentile'), decimals=1)}"
    )

    if market_regime.get("reason"):
        print(
            "Market Regime Reason: "
            f"{market_regime.get('reason')}"
        )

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
            df = frames.get(ticker)

            if df is None:
                daily_integrity_records[
                    ticker
                ] = {
                    "ticker": ticker,
                    "status": "UNAVAILABLE",
                    "reason": "DAILY_DATA_UNAVAILABLE",
                    "source": "ALPACA",
                    "expected_session":
                        spy_session_date,
                    "actual_session": None
                }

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
                daily_integrity_records[
                    ticker
                ] = {
                    "ticker": ticker,
                    "status": "INVALID",
                    "reason":
                        "DAILY_SESSION_UNDETERMINED",
                    "source": "ALPACA",
                    "expected_session":
                        spy_session_date,
                    "actual_session": None
                }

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

            session_alignment = (
                validate_daily_session_alignment(
                    df,
                    spy_df
                )
            )

            daily_integrity_records[ticker] = {
                "ticker": ticker,
                "source": "ALPACA",
                **session_alignment
            }

            if session_alignment["status"] != "ALIGNED":

                print(
                    f"{ticker}: DATA WARNING - "
                    f"{session_alignment['reason']} | "
                    "Aligned "
                    f"{session_alignment['aligned_session_count']}/"
                    f"{session_alignment['expected_session_count']} | "
                    "Missing "
                    f"{', '.join(session_alignment['missing_sessions']) or 'NONE'} | "
                    "Unexpected "
                    f"{', '.join(session_alignment['unexpected_sessions']) or 'NONE'}"
                )

                print(
                    f"{ticker}: REJECTED - "
                    f"Stale or mismatched daily data."
                )

                print()
                continue

            # Add technical indicators
            df = add_indicators(df)

            if df is None:
                daily_integrity_records[ticker].update(status="ERROR", reason="INDICATOR_ERROR")
                print(f"{ticker}: Indicator calculation failed")
                print()
                continue

            daily_bars_by_ticker[ticker] = df[
                ["date", "open", "high", "low", "close"]
            ].copy()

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

            setup["relative_strength_alignment"] = {
                "status": relative_strength.get(
                    "alignment_status"
                ),
                "aligned_session_count":
                    relative_strength.get(
                        "aligned_session_count"
                    ),
                "first_aligned_session":
                    relative_strength.get(
                        "first_aligned_session"
                    ),
                "last_aligned_session":
                    relative_strength.get(
                        "last_aligned_session"
                    )
            }

            # NOW calculate the score
            ranking = calculate_setup_score(setup)

            setup["score"] = ranking["score"]
            setup["grade"] = ranking["grade"]
            setup["reasons"] = ranking["reasons"]
            setup["technical_score_diagnostics"] = {
                "raw_score_before_structure":
                    ranking.get(
                        "raw_score_before_structure"
                    ),
                "score_before_final_bounds":
                    ranking.get(
                        "score_before_final_bounds"
                    ),
                "score_cap_applied":
                    ranking.get(
                        "score_cap_applied",
                        False
                    )
            }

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

            # The volume stage builds the active plan from these daily references.
            trade_levels = calculate_trade_levels(df, setup) or {}
            setup["technical_entry"] = trade_levels.get("entry")
            setup["technical_stop"] = trade_levels.get("stop")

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
                "market_regime":
                    market_regime,
                "daily_integrity":
                    dict(
                        daily_integrity_records[
                            ticker
                        ]
                    ),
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

            if ticker in daily_integrity_records:
                daily_integrity_records[ticker].update(status="ERROR", reason="DAILY_PIPELINE_ERROR")
            else:
                daily_integrity_records[
                    ticker
                ] = {
                    "ticker": ticker,
                    "status": "ERROR",
                    "reason":
                        "DAILY_PIPELINE_ERROR",
                    "source": "ALPACA",
                    "expected_session":
                        spy_session_date,
                    "actual_session": None
                }

            print(
                f"{ticker}: ERROR - {e}"
            )

            print()

    # ==========================================
    # BUILD LIST OF TECHNICAL CANDIDATES
    # ==========================================

    plan_reconciliation = reconcile_saved_signals(
        daily_bars_by_ticker,
        current_session=spy_session_date,
        session_dates=spy_df["date"].tolist() if "date" in spy_df else None
    )

    print()
    print("=" * 60)
    print("PRIOR ENTRY PLAN LIFECYCLE")
    print("=" * 60)

    plan_updates = plan_reconciliation.get("updates", [])
    history_warning = format_history_warning(plan_reconciliation)
    if history_warning:
        print(history_warning)

    for warning in plan_reconciliation.get("warnings", []):
        print(f"Validation history warning | {warning}")

    if plan_updates:
        for update in plan_updates:
            print(
                f"{update['ticker']} | "
                f"Plan {update['plan_id']} | "
                f"Generated {update['generated_session']} | "
                f"Status {update['status']} | "
                f"Entry {update.get('entry_date') or 'NOT_REACHED'} | "
                f"Event {update.get('event_date') or 'NONE'}"
            )
    elif not history_warning:
        print("No prior plan status changes.")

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
        >= MIN_TECHNICAL_SCORE_FOR_CATALYST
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

    # ==========================================
    # OPTION CONTRACT ANALYSIS
    # ==========================================

    print()
    print("=" * 70)
    print("OPTION CONTRACT ANALYSIS")
    print("=" * 70)


    for stock in catalyst_candidates:

        ticker = stock["ticker"]

        print()
        print(
            f"Fetching option contracts for "
            f"{ticker}..."
        )


        try:

            option_chain_result = get_option_chain(
                ticker=ticker,
                stock_price=stock["price"],
                direction=stock["trend"],
                market_session_date=
                stock["market_session_date"],
                include_freshness=True
            )

            options = option_chain_result[
                "contracts"
            ]

            stock["option_freshness"] = option_chain_result["freshness"]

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
                f"Option analysis failed - {type(e).__name__}"
            )

            stock[
                "option_candidates"
            ] = []

            stock["option_freshness"] = {
                "status": "UNAVAILABLE",
                "reason": "OPTION_ANALYSIS_FAILED",
                "source": "ALPACA_INDICATIVE",
                "expected_session": str(
                    stock.get(
                        "market_session_date"
                    )
                ),
                "market_session_close": None,
                "chain_latest_timestamp": None,
                "chain_close_lag_minutes": None,
                "counts": {},
                "liquidity": {
                    "status": "UNAVAILABLE",
                    "reason": "OPTION_ANALYSIS_FAILED",
                    "minimum_open_interest": None,
                    "acceptable_open_interest_sessions": [],
                    "open_interest_counts": {},
                    "daily_volume_counts": {},
                    "daily_volume_scoring_policy": "FRESH_ONLY",
                    "score_normalizes_when_daily_volume_unavailable": True
                }
            }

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

        news_request_failed = False

        try:
            rejected = {}
            news = get_recent_news(
                ticker,
                days_back=NEWS_LOOKBACK_DAYS,
                limit=NEWS_ARTICLE_LIMIT, now_utc=scan_as_of_utc, rejected=rejected
            )

            news_validation = validate_news_timestamps(
                ticker,
                news,
                NEWS_LOOKBACK_DAYS,
                now_utc=scan_as_of_utc,
                include_diagnostics=True
            )

            counts = news_validation["integrity"]["counts"]
            for reason, count in rejected.items():
                counts[reason] += count
                counts["RETRIEVED"] += count

        except Exception as news_error:
            news_request_failed = True
            news_validation = {
                "articles": [],
                "integrity": {
                    "status": "UNAVAILABLE",
                    "reason": "NEWS_API_FAILED",
                    "source": "MASSIVE",
                    "as_of_utc": scan_as_of_utc.isoformat().replace(
                        "+00:00",
                        "Z"
                    ),
                    "lookback_days": NEWS_LOOKBACK_DAYS,
                    "oldest_accepted_utc": None,
                    "newest_accepted_utc": None,
                    "error_type": type(news_error).__name__,
                    "counts": {
                        "RETRIEVED": 0,
                        "ACCEPTED": 0,
                        "MISSING": 0,
                        "MALFORMED": 0,
                        "FUTURE": 0,
                        "STALE": 0
                    }
                }
            }

            print(
                f"{ticker}: News retrieval failed; "
                "continuing with quarantined empty news | "
                f"{type(news_error).__name__}"
            )

        news = news_validation[
            "articles"
        ]

        stock[
            "news_integrity"
        ] = news_validation[
            "integrity"
        ]

        news_counts = stock[
            "news_integrity"
        ]["counts"]

        print(
            f"{ticker}: News integrity | "
            f"Accepted {news_counts['ACCEPTED']} | "
            f"Missing {news_counts['MISSING']} | "
            f"Malformed {news_counts['MALFORMED']} | "
            f"Future {news_counts['FUTURE']} | "
            f"Stale {news_counts['STALE']}"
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
        if not news_request_failed:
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
        try:
            catalyst_analysis = analyze_after_option_check(stock)
            if catalyst_analysis.get("analysis_status") == "UNAVAILABLE":
                reason = catalyst_analysis.get("failure_reason") or "UNAVAILABLE"
                stats.skipped[f"catalyst/{reason}"] += 1
                print(f"{ticker}: Skipping Claude catalyst analysis | {reason}")
            stock["catalyst_analysis"] = catalyst_analysis

            final_result = calculate_final_score(
                stock,
                catalyst_analysis
            )

            stock["final_score"] = (
                final_result["final_score"]
            )

            stock["final_score_diagnostics"] = {
                "raw_final_score": final_result.get(
                    "raw_final_score"
                ),
                "score_cap_applied": final_result.get(
                    "score_cap_applied",
                    False
                )
            }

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
            stats.skipped["catalyst/error"] += 1
            print(
                f"{ticker}: "
                f"Claude analysis failed - {type(e).__name__}"
            )

            catalyst_analysis = (
                build_unavailable_catalyst_result(
                    ticker,
                    type(e).__name__
                )
            )

            stock["catalyst_analysis"] = catalyst_analysis

            final_result = calculate_final_score(
                stock,
                catalyst_analysis
            )

            stock["final_score"] = final_result["final_score"]
            stock["score_adjustment"] = final_result["adjustment"]
            stock["setup_type"] = "TECHNICAL-ONLY / CATALYST UNAVAILABLE"
            stock["final_score_diagnostics"] = {
                "raw_final_score": final_result.get(
                    "raw_final_score"
                ),
                "score_cap_applied": final_result.get(
                    "score_cap_applied",
                    False
                )
            }

            final_candidates.append(stock)

    # ==========================================
    # SORT FINAL CANDIDATES
    # ==========================================

    final_candidates.sort(
        key=lambda x: x["final_score"],
        reverse=True
    )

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

            earnings_lookup = get_earnings_lookup(
                ticker,
                now_utc=scan_as_of_utc
            )

            earnings = earnings_lookup[
                "event"
            ]

            earnings_data_status = (
                earnings_lookup[
                    "earnings_data_status"
                ]
            )

            calendar_metadata = (
                earnings_lookup.get(
                    "calendar_metadata",
                    {}
                )
            )

            earnings_risk = (
                classify_earnings_risk(
                    earnings
                )
            )


            stock["earnings"] = earnings
            stock["earnings_event_timing"] = (
                earnings.get("event_timing", "UNKNOWN")
                if earnings is not None
                else None
            )

            stock[
                "earnings_data_status"
            ] = earnings_data_status

            stock[
                "earnings_calendar_status"
            ] = calendar_metadata.get(
                "status",
                "UNAVAILABLE"
            )

            stock[
                "earnings_calendar_fetched_at"
            ] = calendar_metadata.get(
                "fetched_at_utc"
            )

            stock[
                "earnings_calendar_age_minutes"
            ] = calendar_metadata.get(
                "age_minutes"
            )

            stock[
                "earnings_source"
            ] = calendar_metadata.get(
                "source"
            )

            stock[
                "earnings_scan_as_of_utc"
            ] = calendar_metadata.get(
                "scan_as_of_utc"
            )

            stock[
                "earnings_market_date"
            ] = calendar_metadata.get(
                "scan_market_date"
            )

            stock[
                "earnings_cache_window"
            ] = calendar_metadata.get(
                "cache_window"
            )

            stock[
                "earnings_market_session_close"
            ] = calendar_metadata.get(
                "market_session_close_utc"
            )

            stock[
                "earnings_cache_rejection_reason"
            ] = calendar_metadata.get(
                "cache_rejection_reason"
            )

            stock[
                "earnings_calendar_refresh_reason"
            ] = calendar_metadata.get(
                "refresh_reason"
            )

            stock[
                "earnings_prior_confirmed_date"
            ] = calendar_metadata.get(
                "prior_confirmed_earnings_date"
            )

            stock[
                "earnings_previous_date"
            ] = calendar_metadata.get(
                "previous_earnings_date"
            )

            stock[
                "earnings_date_changed"
            ] = calendar_metadata.get(
                "earnings_date_changed",
                False
            )

            stock[
                "earnings_event_continuity_status"
            ] = calendar_metadata.get(
                "event_continuity_status"
            )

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


                earnings_day_text = (
                    f"{abs(stock['days_until_earnings'])} days since"
                    if stock["earnings_risk"] == "POST_EVENT"
                    else f"{stock['days_until_earnings']} days"
                )

                print(
                    f"{ticker}: "
                    f"Earnings "
                    f"{stock['earnings_date']} | "
                    f"{earnings_day_text} | "
                    f"Risk: "
                    f"{stock['earnings_risk']} | "
                    f"Penalty: "
                    f"-{stock['earnings_penalty']} | "
                    f"Calendar: "
                    f"{stock['earnings_calendar_status']}"
                )


            else:

                stock["earnings_date"] = None

                stock[
                    "days_until_earnings"
                ] = None

                if (
                        earnings_data_status
                        == "DATE_UNCONFIRMED"
                ):
                    print(
                        f"{ticker}: Earnings date "
                        "unconfirmed in fresh "
                        f"{calendar_metadata.get('horizon', 'calendar')} "
                        "calendar | Calendar: "
                        f"{stock['earnings_calendar_status']}"
                    )

                elif (
                        earnings_data_status
                        == "STALE_CALENDAR"
                ):
                    print(
                        f"{ticker}: Earnings calendar "
                        "stale; date unavailable | "
                        f"{earnings_lookup.get('error')}"
                    )

                else:
                    print(
                        f"{ticker}: Earnings calendar "
                        "unavailable | "
                        f"{earnings_lookup.get('error')}"
                    )


        except Exception as e:

            print(
                f"{ticker}: "
                f"Earnings lookup failed - {type(e).__name__}"
            )

            stock["earnings"] = None
            stock["earnings_event_timing"] = None
            stock["earnings_date"] = None
            stock["days_until_earnings"] = None
            stock["earnings_risk"] = "UNKNOWN"
            stock["earnings_penalty"] = 0
            stock[
                "earnings_data_status"
            ] = "CALENDAR_UNAVAILABLE"
            stock[
                "earnings_calendar_status"
            ] = "UNAVAILABLE"
            stock[
                "earnings_calendar_fetched_at"
            ] = None
            stock[
                "earnings_calendar_age_minutes"
            ] = None
            stock[
                "earnings_source"
            ] = None
            stock[
                "earnings_scan_as_of_utc"
            ] = scan_as_of_utc.isoformat().replace(
                "+00:00",
                "Z"
            )
            stock[
                "earnings_market_date"
            ] = None
            stock[
                "earnings_cache_window"
            ] = None
            stock[
                "earnings_market_session_close"
            ] = None
            stock[
                "earnings_cache_rejection_reason"
            ] = "EARNINGS_LOOKUP_FAILED"
            stock[
                "earnings_calendar_refresh_reason"
            ] = None
            stock["earnings_prior_confirmed_date"] = None
            stock["earnings_previous_date"] = None
            stock["earnings_date_changed"] = False
            stock["earnings_event_continuity_status"] = (
                "UNAVAILABLE"
            )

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

        market_session_date = stock.get(
            "market_session_date"
        )

        stock["volume_integrity"] = {
            "status": "UNAVAILABLE",
            "reason": "VOLUME_PROFILE_UNAVAILABLE",
            "source": "ALPACA_SIP_30_MINUTE",
            "expected_session":
                market_session_date,
            "actual_session": None
        }

        print()

        print(
            f"Analyzing volume structure for "
            f"{ticker}..."
        )


        try:

            volume_result = (
                analyze_volume_profiles(
                    ticker, expected_session=market_session_date
                )
            )


            if volume_result is None:

                stock["volume_integrity"] = {
                    "status": "UNAVAILABLE",
                    "reason":
                        "NO_VOLUME_PROFILE_RETURNED",
                    "source":
                        "ALPACA_SIP_30_MINUTE",
                    "expected_session":
                        market_session_date,
                    "actual_session": None
                }

                stock[
                    "volume_profile"
                ] = None

                stock[
                    "volume_level_comparisons"
                ] = {}

                stock.update(
                    build_entry_plan(
                        stock,
                        None,
                        missing_volume_reason=
                            "NO_VOLUME_PROFILE_RETURNED"
                    )
                )

                stock["volume_target_validation"] = (
                    build_unavailable_target_validation(
                        "NO_VOLUME_PROFILE_RETURNED"
                    )
                )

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

            if volume_session_date is None:
                stock["volume_integrity"] = {
                    "status": "REJECTED",
                    "reason":
                        "VOLUME_SESSION_UNDETERMINED",
                    "source":
                        "ALPACA_SIP_30_MINUTE",
                    "expected_session":
                        market_session_date,
                    "actual_session": None
                }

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

                stock.update(
                    build_entry_plan(
                        stock,
                        None,
                        missing_volume_reason=
                            "VOLUME_SESSION_UNDETERMINED"
                    )
                )

                stock["volume_target_validation"] = (
                    build_unavailable_target_validation(
                        "VOLUME_SESSION_UNDETERMINED"
                    )
                )

                continue

            if (
                    volume_session_date
                    != market_session_date
            ):
                stock["volume_integrity"] = {
                    "status": "REJECTED",
                    "reason":
                        "VOLUME_SESSION_MISMATCH",
                    "source":
                        "ALPACA_SIP_30_MINUTE",
                    "expected_session":
                        market_session_date,
                    "actual_session":
                        volume_session_date
                }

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

                stock.update(
                    build_entry_plan(
                        stock,
                        None,
                        missing_volume_reason=
                            "VOLUME_SESSION_MISMATCH"
                    )
                )

                stock["volume_target_validation"] = (
                    build_unavailable_target_validation(
                        "VOLUME_SESSION_MISMATCH"
                    )
                )

                continue

            problem = profile_problem(volume_result, market_session_date)
            if problem:
                stock["volume_integrity"].update(
                    status="REJECTED", reason=problem, actual_session=volume_session_date
                )
                stock["volume_profile"] = None
                stock.update(build_entry_plan(stock, None, missing_volume_reason=problem))
                stock["volume_target_validation"] = build_unavailable_target_validation(problem)
                print(f"{ticker}: Volume rejected | {problem}")
                continue

            stock["volume_integrity"] = {
                "status": "FRESH",
                "reason": None,
                "source": "ALPACA_SIP_30_MINUTE",
                "expected_session":
                    market_session_date,
                "actual_session":
                    volume_session_date
            }

            # ======================================
            # DAILY / TRADE REFERENCE LEVELS
            # ======================================

            entry_plan = build_entry_plan(
                stock,
                volume_result
            )

            stock.update(
                entry_plan
            )

            extension_request = (
                plan_target_profile_extension(
                    stock,
                    volume_result
                )
            )

            validation_context = {
                "status": "NOT_REQUESTED",
                "reason": extension_request[
                    "reason"
                ],
                "profiles": {},
                "validation_clusters": []
            }

            if extension_request["required"]:
                print(
                    f"{ticker}: Target path exceeds "
                    "base profile; loading bounded "
                    "extended history"
                )

                try:
                    validation_context = (
                        build_target_validation_context(
                            ticker,
                            volume_result
                        )
                    )

                except Exception as extension_error:
                    validation_context = {
                        "status": "FAILED",
                        "reason":
                            "EXTENDED_HISTORY_FETCH_FAILED",
                        "error_type":
                            type(extension_error).__name__,
                        "profiles": {},
                        "validation_clusters": []
                    }

                    print(
                        f"{ticker}: Extended target "
                        "history unavailable - "
                        f"{extension_error}"
                    )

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

            stock["volume_profile"] = volume_result
            stock["volume_level_comparisons"] = comparisons

            stock["volume_target_validation"] = (
                validate_target_paths(
                    stock,
                    volume_result,
                    comparisons,
                    validation_context=
                        validation_context
                )
            )

            print(
                f"{ticker}: Latest volume session "
                f"{volume_result.get('latest_session_date')}"
            )

            print(
                f"{ticker}: "
                f"{len(volume_result['confluence_clusters'])}"
                f" volume clusters found"
            )

            if stock.get("entry_range_low") is not None:
                print(
                    f"{ticker}: Entry range "
                    f"${stock['entry_range_low']:.2f}-"
                    f"${stock['entry_range_high']:.2f} | "
                    f"{stock.get('entry_method')}"
                )

            else:
                print(
                    f"{ticker}: No validated entry range | "
                    f"{stock.get('entry_range_status')}"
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

            target_validation = stock.get(
                "volume_target_validation",
                {}
            )

            print(
                "   Target Validation: "
                f"{target_validation.get('overall_status', 'INVALID')} | "
                "Coverage "
                f"{target_validation.get('coverage_status', 'INVALID')} | "
                "Barriers "
                f"{target_validation.get('barrier_status', 'UNASSESSED')} | "
                f"{target_validation.get('mode', 'REPORT_ONLY')}"
            )

            print(
                "   Extended History: "
                f"{target_validation.get('extension_fetch_status', target_validation.get('extension_status', 'NOT_REQUESTED'))} | "
                "Sessions Used "
                f"{target_validation.get('extension_sessions_used') or 'N/A'} | "
                "Coverage Gain "
                f"{', '.join(target_validation.get('extension_coverage_gain_targets', [])) or 'NONE'} | "
                "Range "
                f"${format_report_value(target_validation.get('profile_low'))}-"
                f"${format_report_value(target_validation.get('profile_high'))}"
            )

            for target_name in (
                "TARGET_1",
                "TARGET_2"
            ):
                target_result = (
                    target_validation.get(
                        "targets",
                        {}
                    ).get(
                        target_name,
                        {}
                    )
                )

                if not target_result:
                    continue

                print(
                    f"      {target_name}: "
                    f"{target_result.get('status')} | "
                    "Coverage "
                    f"{target_result.get('coverage_status')} | "
                    "Barrier "
                    f"{target_result.get('barrier_status')} | "
                    "Coverage Base/Final "
                    f"{target_result.get('base_coverage_pct')}%/"
                    f"{target_result.get('coverage_pct')}% | "
                    "Source "
                    f"{target_result.get('coverage_source')} | "
                    "Extension "
                    f"{target_result.get('extension_status')} | "
                    "Barriers "
                    f"{target_result.get('barrier_count')}"
                )

                for barrier_number, barrier in enumerate(
                    target_result.get("barriers", []),
                    start=1
                ):
                    print(
                        f"         Barrier {barrier_number}: "
                        f"${format_report_value(barrier.get('low'))}-"
                        f"${format_report_value(barrier.get('high'))} | "
                        f"{barrier.get('strength', 'N/A')} | "
                        f"Source {barrier.get('profile_source', 'N/A')} | "
                        f"TF {', '.join(barrier.get('timeframes', [])) or 'N/A'} | "
                        f"Types {', '.join(barrier.get('level_types', [])) or 'N/A'}"
                    )


        except Exception as e:

            stock["volume_integrity"] = {
                "status": "UNAVAILABLE",
                "reason":
                    "VOLUME_ANALYSIS_FAILED",
                "source": "ALPACA_SIP_30_MINUTE",
                "expected_session":
                    market_session_date,
                "actual_session": None,
                "error_type":
                    type(e).__name__
            }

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

            stock.update(
                build_entry_plan(
                    stock,
                    None,
                    missing_volume_reason=
                        "VOLUME_ANALYSIS_FAILED"
                )
            )

            stock["volume_target_validation"] = (
                build_unavailable_target_validation(
                    "VOLUME_ANALYSIS_FAILED"
                )
            )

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

        claude_volume_skip_reason = volume_skip_reason(stock)
        if claude_volume_skip_reason:
            stats.skipped[f"volume/{claude_volume_skip_reason}"] += 1
            stock["volume_analysis"] = None
            stock["volume_analysis_skip_reason"] = (
                claude_volume_skip_reason
            )
            print()
            print(
                f"{ticker}: Skipping Claude volume analysis | "
                f"{claude_volume_skip_reason}"
            )
            continue


        try:
            # Diagnostic only on interpretation failure. Existing scoring uses volume_analysis.
            stock["volume_metrics"] = calculate_volume_metrics(stock)
            print(f"Analyzing {ticker} volume structure with Claude...")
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


        except ClaudeLimitReached as limit:
            stock["volume_analysis"] = None
            stock["volume_analysis_skip_reason"] = str(limit)
            stats.skipped[f"volume/{limit}"] += 1
            print(f"{ticker}: Skipping Claude volume analysis | {limit}")
        except Exception as e:

            stock[
                "volume_analysis"
            ] = None


            stats.skipped["volume/error"] += 1
            stock["volume_analysis_skip_reason"] = "VOLUME_INTERPRETATION_UNAVAILABLE"
            if stock.get("volume_metrics"):
                print(f"{ticker}: Python volume score {stock['volume_metrics']['volume_score']} (diagnostic only)")
            print(
                f"{ticker}: "
                f"Claude volume analysis failed - {type(e).__name__}"
            )

    # Include API responses rejected during validation and repair attempts.
    catalyst_input = stats.tokens["catalyst", "total_input_tokens"]
    catalyst_output = stats.tokens["catalyst", "output_tokens"]
    catalyst_thinking = stats.tokens["catalyst", "thinking_tokens"]
    volume_input = stats.tokens["volume", "total_input_tokens"]
    volume_output = stats.tokens["volume", "output_tokens"]
    volume_thinking = stats.tokens["volume", "thinking_tokens"]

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

        stock["score_diagnostics"] = {
            "technical_cap_applied": (
                stock.get(
                    "technical_score_diagnostics",
                    {}
                ).get("score_cap_applied", False)
            ),
            "final_cap_applied": (
                stock.get(
                    "final_score_diagnostics",
                    {}
                ).get("score_cap_applied", False)
            ),
            "trade_quality_cap_applied": quality.get(
                "score_cap_applied",
                False
            ),
            "technical_raw_before_structure": (
                stock.get("technical_score_diagnostics", {})
                .get("raw_score_before_structure")
            ),
            "technical_before_final_bounds": (
                stock.get("technical_score_diagnostics", {})
                .get("score_before_final_bounds")
            ),
            "catalyst_adjusted_raw": (
                stock.get("final_score_diagnostics", {})
                .get("raw_final_score")
            ),
            "trade_quality_before_regime": quality.get(
                "pre_regime_trade_quality"
            ),
            "trade_quality_raw": quality.get(
                "raw_trade_quality"
            )
        }

        stock["catalyst_score"] = (
            (stock.get("catalyst_analysis") or {})
            .get("catalyst_score")
        )


        # ======================================
        # ENTRY STATUS
        # ======================================

        stock["entry_plan_generated_session"] = (
            stock.get("market_session_date")
        )

        entry_lifecycle = build_entry_lifecycle(
            stock,
            current_session=stock.get(
                "market_session_date"
            ),
            generated_session=stock.get(
                "entry_plan_generated_session"
            ),
            session_dates=spy_df["date"].tolist()
        )

        stock["entry_lifecycle"] = entry_lifecycle

        stock["entry_distance_pct"] = (
            entry_lifecycle["entry_distance_pct"]
        )

        stock["entry_status"] = (
            entry_lifecycle["entry_status"]
        )

        stock["data_integrity"] = (
            build_candidate_integrity(
                stock
            )
        )

        stock["prior_plan_lifecycle"] = (
            plan_reconciliation.get(
                "latest_by_ticker",
                {}
            ).get(stock.get("ticker"))
            or {}
        )

        stock["actionability"] = (
            build_candidate_actionability(
                stock
            )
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
        key=lambda x: (
            x.get("trade_quality") is not None,
            get_summary_rank_score(x)
        ),
        reverse=True
    )

    for stock in final_candidates:
        stock["candidate_bucket"] = get_candidate_bucket(stock)

    final_option_candidates = [
        stock
        for stock in final_candidates
        if stock["candidate_bucket"] == "FINAL_OPTIONS"
    ]

    deferred_candidates = [
        stock
        for stock in final_candidates
        if stock["candidate_bucket"] != "FINAL_OPTIONS"
    ]


    stats.stages["daily"] = sum(r.get("status") != "ALIGNED" for r in daily_integrity_records.values())
    stats.stages["technical"] = len(TICKERS) - stats.stages["daily"] - len(catalyst_candidates)
    for stock in deferred_candidates:
        reason = (stock.get("actionability") or {}).get("reason") or "unclassified"
        stats.stages["options" if not stock.get("option_candidates") else reason] += 1

    scan_integrity_summary = (
        build_scan_integrity_summary(
            final_candidates,
            list(
                daily_integrity_records.values()
            ),
            scan_as_of_utc
        )
    )


    print()
    print("=" * 70)
    print("OVERALL DATA INTEGRITY")
    print("=" * 70)

    integrity_candidate_counts = (
        scan_integrity_summary[
            "candidate_counts"
        ]
    )

    integrity_daily_counts = (
        scan_integrity_summary[
            "daily_counts"
        ]
    )

    print(
        "Status: "
        f"{scan_integrity_summary['status']} | "
        "Ruleset: "
        f"v{scan_integrity_summary['ruleset_version']}"
    )

    print(
        "Scan As Of: "
        f"{scan_integrity_summary['scan_as_of_utc']}"
    )

    print(
        "Stale Data Used In Scoring: "
        f"{'YES' if scan_integrity_summary['stale_data_used'] else 'NO'}"
    )

    print(
        "Evaluated Setups: "
        f"PASS {integrity_candidate_counts['PASS']} | "
        "DEGRADED "
        f"{integrity_candidate_counts['DEGRADED']} | "
        f"FAIL {integrity_candidate_counts['FAIL']}"
    )

    print(
        "Daily Coverage: "
        f"Aligned {integrity_daily_counts['ALIGNED']}/"
        f"{integrity_daily_counts['TOTAL']} | "
        f"Rejected {integrity_daily_counts['REJECTED']} | "
        "Unavailable "
        f"{integrity_daily_counts['UNAVAILABLE']} | "
        f"Errors {integrity_daily_counts['ERROR']}"
    )

    integrity_news_counts = (
        scan_integrity_summary[
            "news_counts"
        ]
    )

    print(
        "News Articles: "
        f"Retrieved {integrity_news_counts['RETRIEVED']} | "
        f"Accepted {integrity_news_counts['ACCEPTED']} | "
        f"Missing {integrity_news_counts['MISSING']} | "
        f"Malformed {integrity_news_counts['MALFORMED']} | "
        f"Future {integrity_news_counts['FUTURE']} | "
        f"Stale {integrity_news_counts['STALE']}"
    )

    integrity_quote_counts = (
        scan_integrity_summary[
            "option_quote_counts"
        ]
    )

    print(
        "Option Quotes: "
        f"Fresh {integrity_quote_counts['FRESH']} | "
        f"Stale {integrity_quote_counts['STALE']} | "
        f"Missing {integrity_quote_counts['MISSING']} | "
        f"Malformed {integrity_quote_counts['MALFORMED']} | "
        f"Future {integrity_quote_counts['FUTURE']} | "
        "Session Mismatch "
        f"{integrity_quote_counts['SESSION_MISMATCH']}"
    )

    integrity_oi_counts = scan_integrity_summary.get(
        "open_interest_counts",
        {}
    )

    print(
        "Open Interest: "
        f"Fresh {integrity_oi_counts.get('FRESH', 0)} | "
        f"Stale {integrity_oi_counts.get('STALE', 0)} | "
        f"Missing {integrity_oi_counts.get('MISSING', 0)} | "
        f"Malformed {integrity_oi_counts.get('MALFORMED', 0)} | "
        f"Future {integrity_oi_counts.get('FUTURE', 0)} | "
        "Below Minimum "
        f"{integrity_oi_counts.get('BELOW_MINIMUM', 0)}"
    )

    integrity_oi_dates = scan_integrity_summary.get(
        "open_interest_date_counts",
        {}
    )
    integrity_oi_ages = scan_integrity_summary.get(
        "open_interest_age_session_counts",
        {}
    )

    print(
        "Open Interest Dates: "
        + (
            ", ".join(
                f"{value}={count}"
                for value, count in sorted(integrity_oi_dates.items())
            )
            or "NONE"
        )
    )

    print(
        "Open Interest Age (Sessions): "
        + (
            ", ".join(
                f"{value}={count}"
                for value, count in sorted(integrity_oi_ages.items())
            )
            or "NONE"
        )
    )

    integrity_option_volume_counts = scan_integrity_summary.get(
        "daily_option_volume_counts",
        {}
    )

    print(
        "Daily Option Volume: "
        f"Fresh {integrity_option_volume_counts.get('FRESH', 0)} | "
        "Unavailable "
        f"{integrity_option_volume_counts.get('UNAVAILABLE', 0)} | "
        f"Stale {integrity_option_volume_counts.get('STALE', 0)} | "
        f"Malformed {integrity_option_volume_counts.get('MALFORMED', 0)} | "
        f"Future {integrity_option_volume_counts.get('FUTURE', 0)}"
    )

    integrity_earnings_counts = (
        scan_integrity_summary[
            "earnings_counts"
        ]
    )

    print(
        "Earnings Coverage: "
        f"Confirmed {integrity_earnings_counts['CONFIRMED']} | "
        "Recent Event "
        f"{integrity_earnings_counts.get('RECENT_EVENT_CONFIRMED', 0)} | "
        "Unconfirmed "
        f"{integrity_earnings_counts['DATE_UNCONFIRMED']} | "
        "Stale Calendar "
        f"{integrity_earnings_counts['STALE_CALENDAR']} | "
        "Unavailable "
        f"{integrity_earnings_counts['CALENDAR_UNAVAILABLE']} | "
        f"Other {integrity_earnings_counts['OTHER']}"
    )

    for component_name, counts in (
        scan_integrity_summary[
            "component_counts"
        ].items()
    ):
        print(
            f"{component_name.title()}: "
            f"PASS {counts['PASS']} | "
            f"DEGRADED {counts['DEGRADED']} | "
            f"FAIL {counts['FAIL']}"
        )

    integrity_reasons = (
        scan_integrity_summary.get(
            "reason_codes",
            []
        )
    )

    print(
        "Reasons: "
        + (
            ", ".join(
                integrity_reasons
            )
            if integrity_reasons
            else "NONE"
        )
    )


    print()
    print(
        "Final option tickers:",
        [
            stock["ticker"]
            for stock in final_option_candidates
        ]
    )

    print(
        "Deferred / excluded setups:",
        [
            stock["ticker"]
            for stock in deferred_candidates
        ]
    )


    # ==========================================
    # FINAL OPTIONS SWING TRADE RANKING
    # ==========================================

    print()
    print("=" * 70)
    print("EVALUATED OPTIONS SETUP DETAILS")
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
            "Candidate Bucket: "
            f"{stock.get('candidate_bucket', 'UNCLASSIFIED')}"
        )

        candidate_integrity = stock.get(
            "data_integrity",
            {}
        ) or {}

        candidate_reasons = (
            candidate_integrity.get(
                "reason_codes",
                []
            )
        )

        print(
            "Data Integrity: "
            f"{candidate_integrity.get('status', 'UNKNOWN')} | "
            "Stale Data Used "
            f"{'YES' if candidate_integrity.get('stale_data_used') else 'NO'} | "
            "Reasons "
            + (
                ", ".join(
                    candidate_reasons
                )
                if candidate_reasons
                else "NONE"
            )
        )

        component_status_text = " | ".join(
            f"{name.title()} "
            f"{component.get('status', 'UNKNOWN')}"
            for name, component in (
                candidate_integrity.get(
                    "components",
                    {}
                ).items()
            )
        )

        print(
            "Integrity Components: "
            f"{component_status_text or 'N/A'}"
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
            "Catalyst Analysis Status: "
            f"{catalyst.get('analysis_status', 'AVAILABLE')} | "
            "Cache Hit "
            f"{'YES' if catalyst.get('cache_hit') else 'NO'}"
        )

        if catalyst.get("failure_reason"):
            print(f"Catalyst unavailable | {catalyst['failure_reason']}")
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
            f"{format_report_value(stock.get('trade_quality'), decimals=1)}/100"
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
            f"{stock.get('volume_adjustment', 0):+d} | "
            "Claude Cache Hit "
            f"{'YES' if volume_analysis.get('cache_hit') else 'NO'}"
        )

        if stock.get("volume_analysis_skip_reason"):
            print(
                "Claude Volume Status: SKIPPED | "
                f"{stock.get('volume_analysis_skip_reason')}"
            )

        candidate_regime = (
            stock.get("market_regime")
            or {}
        )

        print(
            "Market Regime: "
            f"{candidate_regime.get('regime', 'UNKNOWN')} | "
            "Confidence "
            f"{candidate_regime.get('confidence', 'NONE')} | "
            "Alignment "
            f"{describe_market_regime_alignment(stock.get('trend'), candidate_regime)} | "
            "Adjustment "
            f"{stock.get('market_regime_adjustment', 0):+d}"
        )

        print(
            f"Trade Grade: "
            f"{stock['trade_grade']}"
        )

        actionability = stock.get("actionability", {}) or {}

        print(
            "Actionability: "
            f"{actionability.get('status', 'UNKNOWN')} | "
            f"{actionability.get('reason', 'UNAVAILABLE')} | "
            f"{actionability.get('next_step', 'Run a fresh scan.')}"
        )

        for diagnostic_line in format_score_diagnostics(stock):
            print(diagnostic_line)

        print(
            f"Classification: "
            f"{stock['setup_type']}"
        )

        print(
            f"Price: "
            f"${stock['price']}"
        )

        print(
            f"Entry Method: "
            f"{stock.get('entry_method', 'N/A')}"
        )

        if stock.get("entry_breakout_level") is not None:
            print(
                "Breakout / Breakdown Level: "
                f"${format_report_value(stock.get('entry_breakout_level'))}"
            )

        print(
            "Entry Range: "
            f"${format_report_value(stock.get('entry_range_low'))} - "
            f"${format_report_value(stock.get('entry_range_high'))}"
        )

        print(
            "Entry Reference (Risk): "
            f"${format_report_value(stock.get('entry_reference'))}"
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

            earnings_day_label = (
                "Days Since Earnings"
                if stock.get("earnings_risk") == "POST_EVENT"
                else "Days Until Earnings"
            )
            earnings_day_value = stock["days_until_earnings"]
            if stock.get("earnings_risk") == "POST_EVENT":
                earnings_day_value = abs(earnings_day_value or 0)

            print(
                f"{earnings_day_label}: "
                f"{earnings_day_value}"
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
            "Earnings Data: "
            f"{stock.get('earnings_data_status', 'UNKNOWN')} | "
            "Calendar: "
            f"{stock.get('earnings_calendar_status', 'UNKNOWN')}"
        )

        calendar_fetched_at = (
            stock.get(
                "earnings_calendar_fetched_at"
            )
            or "N/A"
        )

        calendar_age = stock.get(
            "earnings_calendar_age_minutes"
        )

        calendar_age_text = (
            calendar_age
            if calendar_age is not None
            else "N/A"
        )

        earnings_source = (
            stock.get(
                "earnings_source"
            )
            or "N/A"
        )

        print(
            "Calendar Fetched: "
            f"{calendar_fetched_at} | "
            "Age: "
            f"{calendar_age_text}m | "
            "Source: "
            f"{earnings_source}"
        )

        print(
            "Calendar Context: "
            "As Of "
            f"{stock.get('earnings_scan_as_of_utc') or 'N/A'} | "
            "Market Date "
            f"{stock.get('earnings_market_date') or 'N/A'} | "
            "Window "
            f"{stock.get('earnings_cache_window') or 'N/A'} | "
            "Session Close "
            f"{stock.get('earnings_market_session_close') or 'N/A'} | "
            "Rejection "
            f"{stock.get('earnings_cache_rejection_reason') or 'NONE'} | "
            "Refresh "
            f"{stock.get('earnings_calendar_refresh_reason') or 'NONE'}"
        )

        print(
            "Calendar Continuity: "
            f"{stock.get('earnings_event_continuity_status') or 'UNKNOWN'} | "
            "Timing "
            f"{stock.get('earnings_event_timing') or 'UNKNOWN'} | "
            "Prior Confirmed "
            f"{stock.get('earnings_prior_confirmed_date') or 'NONE'} | "
            "Previous Date "
            f"{stock.get('earnings_previous_date') or 'NONE'} | "
            "Date Changed "
            f"{'YES' if stock.get('earnings_date_changed') else 'NO'}"
        )

        print(
            f"Entry Status: "
            f"{stock['entry_status']}"
        )

        entry_lifecycle = stock.get("entry_lifecycle", {}) or {}

        print(
            "Entry Plan Lifecycle: "
            f"{entry_lifecycle.get('status', 'UNKNOWN')} | "
            "Generated "
            f"{entry_lifecycle.get('generated_session', 'N/A')} | "
            f"Age {entry_lifecycle.get('age_sessions', 'N/A')} sessions | "
            "Fresh Recheck Required YES"
        )

        prior_lifecycle = stock.get("prior_plan_lifecycle", {}) or {}
        if prior_lifecycle:
            print(
                "Prior Plan Lifecycle: "
                f"{prior_lifecycle.get('status', 'UNKNOWN')} | "
                "Generated "
                f"{prior_lifecycle.get('generated_session', 'N/A')} | "
                "Entry "
                f"{prior_lifecycle.get('entry_date') or 'NOT_REACHED'} | "
                "Plan "
                f"{prior_lifecycle.get('plan_id', 'N/A')}"
            )

        print(
            f"Distance to Range: "
            f"{format_report_value(stock.get('entry_distance_pct'))}%"
        )

        print(
            f"Invalidation / Stop: "
            f"${format_report_value(stock.get('stop'))}"
        )

        print(
            f"Target 1: "
            f"${format_report_value(stock.get('target_1'))}"
        )

        print(
            f"Target 2: "
            f"${format_report_value(stock.get('target_2'))}"
        )

        target_validation = stock.get(
            "volume_target_validation",
            {}
        ) or {}

        print(
            "Volume Target Validation: "
            f"{target_validation.get('overall_status', 'INVALID')} | "
            "Coverage "
            f"{target_validation.get('coverage_status', 'INVALID')} | "
            "Barriers "
            f"{target_validation.get('barrier_status', 'UNASSESSED')} | "
            f"{target_validation.get('mode', 'REPORT_ONLY')}"
        )

        print(
            "Target History: "
            f"{target_validation.get('extension_fetch_status', target_validation.get('extension_status', 'NOT_REQUESTED'))} | "
            "Sessions Used "
            f"{target_validation.get('extension_sessions_used') or 'N/A'} | "
            "Coverage Gain "
            f"{', '.join(target_validation.get('extension_coverage_gain_targets', [])) or 'NONE'} | "
            "Range "
            f"${format_report_value(target_validation.get('profile_low'))}-"
            f"${format_report_value(target_validation.get('profile_high'))}"
        )

        for target_name in (
            "TARGET_1",
            "TARGET_2"
        ):
            target_result = (
                target_validation.get(
                    "targets",
                    {}
                ).get(
                    target_name
                )
            )

            if not target_result:
                continue

            print(
                f"   {target_name}: "
                f"{target_result.get('status', 'INVALID')} | "
                "Coverage "
                f"{target_result.get('coverage_status', 'INVALID')} | "
                "Barrier "
                f"{target_result.get('barrier_status', 'UNASSESSED')} | "
                "Coverage Base/Final "
                f"{target_result.get('base_coverage_pct', 0)}%/"
                f"{target_result.get('coverage_pct', 0)}% | "
                "Source "
                f"{target_result.get('coverage_source', 'NONE')} | "
                "Extension "
                f"{target_result.get('extension_status', 'NOT_REQUIRED')} | "
                "Barriers "
                f"{target_result.get('barrier_count', 0)}"
            )

            for barrier_number, barrier in enumerate(
                target_result.get("barriers", []),
                start=1
            ):
                print(
                    f"      Barrier {barrier_number}: "
                    f"${format_report_value(barrier.get('low'))}-"
                    f"${format_report_value(barrier.get('high'))} | "
                    f"{barrier.get('strength', 'N/A')} | "
                    f"Source {barrier.get('profile_source', 'N/A')} | "
                    f"TF {', '.join(barrier.get('timeframes', [])) or 'N/A'} | "
                    f"Types {', '.join(barrier.get('level_types', [])) or 'N/A'}"
                )

        print(
            f"Risk Per Share: "
            f"${format_report_value(stock.get('risk_per_share'))}"
        )

        print(
            f"Underlying Risk: "
            f"{format_report_value(stock.get('risk_pct'))}%"
        )

        print(
            f"Risk Quality: "
            f"{stock['risk_score']}/100"
        )

        print(
            f"Best Option Quality: "
            f"{format_report_value(stock.get('best_option_score'), decimals=1)}/100"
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

        option_freshness = stock.get(
            "option_freshness",
            {}
        ) or {}

        print(
            "Option Data: "
            f"{option_freshness.get('status', 'UNKNOWN')} | "
            "Source "
            f"{option_freshness.get('source', 'N/A')} | "
            "Reason "
            f"{option_freshness.get('reason') or 'NONE'}"
        )

        print(
            "Quote Session: "
            f"{option_freshness.get('expected_session', 'N/A')} | "
            "Chain Latest "
            f"{option_freshness.get('chain_latest_timestamp', 'N/A')} | "
            "Close Lag "
            f"{option_freshness.get('chain_close_lag_minutes', 'N/A')}m"
        )

        option_liquidity = option_freshness.get(
            "liquidity",
            {}
        ) or {}

        print(
            "Liquidity Integrity: "
            f"{option_liquidity.get('status', 'UNKNOWN')} | "
            "Minimum OI "
            f"{option_liquidity.get('minimum_open_interest', 'N/A')} | "
            "Daily Volume Policy "
            f"{option_liquidity.get('daily_volume_scoring_policy', 'FRESH_ONLY')} | "
            "Normalize If Unavailable "
            f"{'YES' if option_liquidity.get('score_normalizes_when_daily_volume_unavailable') else 'NO'}"
        )

        option_oi_dates = option_liquidity.get(
            "open_interest_date_counts",
            {}
        ) or {}
        option_oi_ages = option_liquidity.get(
            "open_interest_age_session_counts",
            {}
        ) or {}

        print(
            "OI Provenance: Dates "
            + (
                ", ".join(
                    f"{value}={count}"
                    for value, count in sorted(option_oi_dates.items())
                )
                or "NONE"
            )
            + " | Ages "
            + (
                ", ".join(
                    f"{value} sessions={count}"
                    for value, count in sorted(option_oi_ages.items())
                )
                or "NONE"
            )
            + " | State "
            + str(option_liquidity.get("freshness_state", "UNKNOWN"))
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
                    "OI Date/Freshness "
                    f"{option.get('open_interest_date', 'N/A')}/"
                    f"{option.get('open_interest_freshness_status', 'N/A')} | "
                    f"Spread "
                    f"{option['spread_percent']}% | "
                    f"Bid/Ask "
                    f"${option['bid']:.2f}/"
                    f"${option['ask']:.2f} | "
                    f"Score "
                    f"{option['option_score']}"
                )

                print(
                    "   Score Basis "
                    f"{'+'.join(option.get('score_components_used', [])) or 'N/A'} | "
                    "Normalized "
                    f"{'YES' if option.get('option_score_normalized') else 'NO'} | "
                    "Daily Volume "
                    f"{option.get('daily_volume_freshness_status', 'N/A')} | "
                    "Used "
                    f"{'YES' if option.get('daily_volume_used_in_score') else 'NO'}"
                )

                print(
                    f"   Earnings: "
                    f"{option['earnings_status']}"
                )

                print(
                    "   Indicative Quote: "
                    f"{option.get('quote_timestamp', 'N/A')} | "
                    "Freshness "
                    f"{option.get('quote_freshness_status', 'N/A')} | "
                    "Close Lag "
                    f"{option.get('quote_close_lag_minutes', 'N/A')}m | "
                    "Chain Lag "
                    f"{option.get('quote_lag_minutes', 'N/A')}m"
                )


        daily_integrity = stock.get("daily_integrity", {}) or {}
        rs_alignment = stock.get("relative_strength_alignment", {}) or {}

        print(
            "Daily Session Alignment: "
            f"{daily_integrity.get('status', 'UNKNOWN')} | "
            f"{daily_integrity.get('aligned_session_count', 0)}/"
            f"{daily_integrity.get('expected_session_count', 0)} | "
            "RS Sessions "
            f"{rs_alignment.get('aligned_session_count', 0)}"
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
    # CONCISE CANDIDATE SUMMARY
    # -----------------------------------------

    print()
    print("=" * 88)
    for summary_line in build_candidate_summary_lines(final_candidates):
        print(summary_line)

    evaluated_tickers = {stock["ticker"] for stock in final_candidates}
    technical_only = [
        stock["ticker"]
        for stock in bullish_stocks + bearish_stocks
        if stock["ticker"] not in evaluated_tickers
    ]
    print("Not fully evaluated: " + (", ".join(technical_only) or "None"))
    print("Neutral / rejected: " + (", ".join(stock["ticker"] for stock in neutral_stocks) or "None"))
    print("=" * 88)

    # ==========================================
    # WRITE CLEAN TRADE REPORT
    # ==========================================

    for label, writer in (("Trade", write_trade_report), ("Diagnostic", write_diagnostic_report)):
        try:
            writer(
                final_candidates,
                integrity_summary=scan_integrity_summary,
                lifecycle_updates=plan_updates,
                lifecycle_result=plan_reconciliation,
                market_regime_result=market_regime,
            )
        except (OSError, UnicodeError) as report_error:
            print(f"{label} report writing failed | {type(report_error).__name__}")

    validation_save = save_validation_signals(
        final_candidates,
        scan_as_of_utc=scan_as_of_utc
    )

    print(
        "Validation Signals: "
        f"{validation_save['status']} | "
        f"Saved {validation_save['saved_count']} | "
        f"Total {validation_save['total_count'] if validation_save['total_count'] is not None else 'UNKNOWN'}"
    )
    if validation_save.get("reason"):
        print(f"Validation History Warning: {validation_save['reason']}")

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


def main():
    with capture_scan_output(Path(__file__).with_name("scan_output.txt")):
        return run_scan()


if __name__ == "__main__":
    main()
