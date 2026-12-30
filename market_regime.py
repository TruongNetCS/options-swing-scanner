import math

from datetime import date, datetime

import pandas as pd


MARKET_REGIME_RULESET_VERSION = 1

REGIME_BENCHMARK_WEIGHTS = {
    "SPY": 2,
    "QQQ": 1,
    "IWM": 1
}

REGIME_ALIGNMENT_LOOKBACK_SESSIONS = 60
REGIME_VOLATILITY_LOOKBACK_SESSIONS = 60
REGIME_SLOPE_DEADBAND_PCT = 0.05
MARKET_REGIME_MAX_ADJUSTMENT = 3

REQUIRED_REGIME_COLUMNS = {
    "date",
    "close",
    "ema20",
    "ema50",
    "ema20_slope_pct",
    "ema50_slope_pct"
}


def _normalize_session(value):
    if value is None or value is pd.NaT:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        timestamp = pd.Timestamp(value)
        return None if pd.isna(timestamp) else timestamp.date()
    except (TypeError, ValueError):
        return None


def build_unavailable_market_regime(
    reason,
    expected_session=None,
    details=None
):
    """Return a stable fail-closed market-regime result."""

    expected = _normalize_session(
        expected_session
    )

    return {
        "ruleset_version":
            MARKET_REGIME_RULESET_VERSION,
        "status": "UNAVAILABLE",
        "reason": reason,
        "source": "ALPACA_SIP_DAILY",
        "as_of_session": (
            expected.isoformat()
            if expected is not None
            else None
        ),
        "regime": "UNKNOWN",
        "confidence": "NONE",
        "regime_score": 0,
        "benchmarks": {},
        "volatility": {
            "context": "UNKNOWN",
            "atr_pct": None,
            "atr_percentile": None,
            "lookback_sessions": 0
        },
        "details": dict(details or {})
    }


def _prepare_benchmark_frame(
    symbol,
    frame,
    expected_session=None
):
    if frame is None or not isinstance(
        frame,
        pd.DataFrame
    ) or frame.empty:
        raise ValueError(
            f"{symbol}:REGIME_BENCHMARK_MISSING"
        )

    if not frame.columns.is_unique:
        raise ValueError(f"{symbol}:REGIME_COLUMNS_INVALID")

    missing_columns = (
        REQUIRED_REGIME_COLUMNS
        - set(frame.columns)
    )

    if symbol == "SPY" and "atr14" not in frame.columns:
        missing_columns.add("atr14")

    if missing_columns:
        raise ValueError(
            f"{symbol}:REGIME_COLUMNS_MISSING:"
            + ",".join(sorted(missing_columns))
        )

    prepared = frame.copy()
    prepared["_regime_session"] = (
        pd.to_datetime(
            prepared["date"],
            errors="coerce"
        ).dt.date
    )
    prepared = prepared.dropna(
        subset=["_regime_session"]
    )
    prepared = prepared.drop_duplicates(
        subset=["_regime_session"],
        keep="last"
    ).sort_values("_regime_session")

    expected = _normalize_session(
        expected_session
    )

    if expected is not None:
        prepared = prepared[
            prepared["_regime_session"]
            <= expected
        ]

    if prepared.empty:
        raise ValueError(
            f"{symbol}:REGIME_HISTORY_UNAVAILABLE"
        )

    return prepared.reset_index(drop=True)


def _finite_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(
            "REGIME_VALUE_INVALID"
        )

    if not math.isfinite(number):
        raise ValueError(
            "REGIME_VALUE_INVALID"
        )

    return number


def _classify_benchmark(symbol, frame):
    latest = frame.iloc[-1]
    close = _finite_float(latest["close"])
    ema20 = _finite_float(latest["ema20"])
    ema50 = _finite_float(latest["ema50"])
    ema20_slope = _finite_float(
        latest["ema20_slope_pct"]
    )
    ema50_slope = _finite_float(
        latest["ema50_slope_pct"]
    )

    bullish = (
        close > ema20 > ema50
        and ema20_slope
        > REGIME_SLOPE_DEADBAND_PCT
        and ema50_slope
        > REGIME_SLOPE_DEADBAND_PCT
    )
    bearish = (
        close < ema20 < ema50
        and ema20_slope
        < -REGIME_SLOPE_DEADBAND_PCT
        and ema50_slope
        < -REGIME_SLOPE_DEADBAND_PCT
    )

    if bullish:
        vote = "BULLISH"
        vote_value = 1
    elif bearish:
        vote = "BEARISH"
        vote_value = -1
    else:
        vote = "NEUTRAL"
        vote_value = 0

    return {
        "symbol": symbol,
        "session": latest[
            "_regime_session"
        ].isoformat(),
        "vote": vote,
        "vote_value": vote_value,
        "weight": REGIME_BENCHMARK_WEIGHTS[
            symbol
        ],
        "close": round(close, 4),
        "ema20": round(ema20, 4),
        "ema50": round(ema50, 4),
        "ema20_slope_pct": round(
            ema20_slope,
            4
        ),
        "ema50_slope_pct": round(
            ema50_slope,
            4
        )
    }


def _classify_spy_volatility(spy_frame):
    close = pd.to_numeric(
        spy_frame["close"],
        errors="coerce"
    )
    atr = pd.to_numeric(
        spy_frame["atr14"],
        errors="coerce"
    )
    atr_pct = (
        atr
        / close.replace(0, pd.NA)
        * 100.0
    ).replace(
        [float("inf"), float("-inf")],
        pd.NA
    )

    current = _finite_float(
        atr_pct.iloc[-1]
    )
    prior = atr_pct.iloc[:-1].dropna().tail(
        REGIME_VOLATILITY_LOOKBACK_SESSIONS
    )

    if len(prior) < (
        REGIME_VOLATILITY_LOOKBACK_SESSIONS
    ):
        raise ValueError(
            "SPY:REGIME_VOLATILITY_HISTORY_INSUFFICIENT"
        )

    percentile = (
        sum(
            float(value) <= current
            for value in prior
        )
        / len(prior)
        * 100.0
    )

    if percentile <= 25:
        context = "LOW"
    elif percentile <= 75:
        context = "NORMAL"
    elif percentile <= 90:
        context = "ELEVATED"
    else:
        context = "EXTREME"

    return {
        "context": context,
        "atr_pct": round(current, 4),
        "atr_percentile": round(
            percentile,
            1
        ),
        "lookback_sessions": len(prior)
    }


def _regime_confidence(
    regime,
    regime_score,
    volatility_context
):
    if regime == "NEUTRAL":
        return "LOW"

    confidence = (
        "HIGH"
        if abs(regime_score) == 4
        else "MEDIUM"
    )

    if volatility_context == "ELEVATED":
        return {
            "HIGH": "MEDIUM",
            "MEDIUM": "LOW"
        }[confidence]

    if volatility_context == "EXTREME":
        return "LOW"

    return confidence


def build_market_regime(
    benchmark_frames,
    expected_session=None
):
    """
    Classify the point-in-time market regime from SPY, QQQ and IWM.

    All calculations use data no later than expected_session. Any missing,
    malformed or misaligned benchmark disables the scoring adjustment.
    """

    if not isinstance(benchmark_frames, dict):
        return build_unavailable_market_regime(
            "REGIME_BENCHMARK_MISSING",
            expected_session=expected_session
        )

    missing = [
        symbol
        for symbol in REGIME_BENCHMARK_WEIGHTS
        if benchmark_frames.get(symbol) is None
    ]

    if missing:
        return build_unavailable_market_regime(
            "REGIME_BENCHMARK_MISSING",
            expected_session=expected_session,
            details={"missing_benchmarks": missing}
        )

    if expected_session is None:
        try:
            spy_frame = _prepare_benchmark_frame("SPY", benchmark_frames["SPY"])
        except (TypeError, ValueError, AttributeError) as error:
            detail = str(error) if isinstance(error, ValueError) else "REGIME_VALUE_INVALID"
            reason = detail.split(":", 1)[-1].split(":", 1)[0]
            return build_unavailable_market_regime(
                reason, details={"validation_error": detail}
            )

        expected_session = spy_frame.iloc[-1]["_regime_session"]

    expected = _normalize_session(
        expected_session
    )

    if expected is None:
        return build_unavailable_market_regime(
            "REGIME_SESSION_INVALID"
        )

    try:
        prepared = {
            symbol: _prepare_benchmark_frame(
                symbol,
                benchmark_frames[symbol],
                expected_session=expected
            )
            for symbol in REGIME_BENCHMARK_WEIGHTS
        }
    except (TypeError, ValueError, AttributeError) as error:
        detail = str(error) if isinstance(error, ValueError) else "REGIME_VALUE_INVALID"
        reason = (
            detail.split(":", 1)[1]
            if ":" in detail
            else detail
        ).split(":", 1)[0]
        return build_unavailable_market_regime(
            reason,
            expected_session=expected,
            details={"validation_error": detail}
        )

    sessions = {
        symbol: frame.iloc[-1][
            "_regime_session"
        ]
        for symbol, frame in prepared.items()
    }

    if any(
        session != expected
        for session in sessions.values()
    ):
        return build_unavailable_market_regime(
            "REGIME_SESSION_MISMATCH",
            expected_session=expected,
            details={
                "benchmark_sessions": {
                    symbol: session.isoformat()
                    for symbol, session
                    in sessions.items()
                }
            }
        )

    reference_sessions = list(
        prepared["SPY"][
            "_regime_session"
        ].tail(
            REGIME_ALIGNMENT_LOOKBACK_SESSIONS
        )
    )

    if len(reference_sessions) < (
        REGIME_ALIGNMENT_LOOKBACK_SESSIONS
    ):
        return build_unavailable_market_regime(
            "REGIME_HISTORY_INSUFFICIENT",
            expected_session=expected
        )

    for symbol in ("QQQ", "IWM"):
        comparison_sessions = list(
            prepared[symbol][
                "_regime_session"
            ].tail(
                REGIME_ALIGNMENT_LOOKBACK_SESSIONS
            )
        )

        if comparison_sessions != reference_sessions:
            return build_unavailable_market_regime(
                "REGIME_SESSION_ALIGNMENT_FAILED",
                expected_session=expected,
                details={
                    "misaligned_benchmark": symbol
                }
            )

    try:
        benchmarks = {
            symbol: _classify_benchmark(
                symbol,
                frame
            )
            for symbol, frame in prepared.items()
        }
        volatility = _classify_spy_volatility(
            prepared["SPY"]
        )
    except ValueError as error:
        detail = str(error)
        reason = (
            detail.split(":", 1)[1]
            if ":" in detail
            else detail
        )
        return build_unavailable_market_regime(
            reason,
            expected_session=expected,
            details={"validation_error": detail}
        )

    regime_score = sum(
        benchmark["vote_value"]
        * benchmark["weight"]
        for benchmark in benchmarks.values()
    )

    if regime_score >= 3:
        regime = "BULLISH"
    elif regime_score <= -3:
        regime = "BEARISH"
    else:
        regime = "NEUTRAL"

    confidence = _regime_confidence(
        regime,
        regime_score,
        volatility["context"]
    )

    return {
        "ruleset_version":
            MARKET_REGIME_RULESET_VERSION,
        "status": "AVAILABLE",
        "reason": None,
        "source": "ALPACA_SIP_DAILY",
        "as_of_session": expected.isoformat(),
        "regime": regime,
        "confidence": confidence,
        "regime_score": regime_score,
        "benchmarks": benchmarks,
        "volatility": volatility,
        "details": {
            "alignment_lookback_sessions":
                REGIME_ALIGNMENT_LOOKBACK_SESSIONS,
            "slope_deadband_pct":
                REGIME_SLOPE_DEADBAND_PCT,
            "maximum_adjustment":
                MARKET_REGIME_MAX_ADJUSTMENT
        }
    }


def calculate_market_regime_adjustment(
    trade_direction,
    market_regime
):
    """Return a symmetric, deterministic adjustment capped at +/-3."""

    if (
        not isinstance(market_regime, dict)
        or market_regime.get("status")
        != "AVAILABLE"
    ):
        return 0

    regime = str(
        market_regime.get("regime", "")
    ).upper()
    direction = str(
        trade_direction or ""
    ).upper()

    if (
        regime not in {"BULLISH", "BEARISH"}
        or direction not in {"BULLISH", "BEARISH"}
    ):
        return 0

    magnitude = {
        "HIGH": 3,
        "MEDIUM": 2,
        "LOW": 1
    }.get(
        str(
            market_regime.get(
                "confidence",
                ""
            )
        ).upper(),
        0
    )
    magnitude = min(
        magnitude,
        MARKET_REGIME_MAX_ADJUSTMENT
    )

    if direction == regime:
        return magnitude

    return -magnitude
