import pandas as pd


def calculate_rsi(close, period=14):
    """
    Calculate Relative Strength Index (RSI).
    """

    delta = close.diff()

    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.rolling(window=period).mean()
    avg_loss = loss.rolling(window=period).mean()

    rs = avg_gain / avg_loss

    rsi = 100 - (100 / (1 + rs))

    return rsi


def calculate_atr(df, period=14):
    """
    Calculate Average True Range (ATR).
    """

    previous_close = df["close"].shift(1)

    high_low = df["high"] - df["low"]

    high_previous_close = abs(
        df["high"] - previous_close
    )

    low_previous_close = abs(
        df["low"] - previous_close
    )

    true_range = pd.concat(
        [
            high_low,
            high_previous_close,
            low_previous_close
        ],
        axis=1
    ).max(axis=1)

    atr = true_range.rolling(
        window=period
    ).mean()

    return atr


def add_indicators(df):
    """
    Add technical indicators to stock dataframe.
    """

    df = df.copy()

    # 20-day exponential moving average
    df["ema20"] = (
        df["close"]
        .ewm(span=20, adjust=False)
        .mean()
    )

    # 50-day exponential moving average
    df["ema50"] = (
        df["close"]
        .ewm(span=50, adjust=False)
        .mean()
    )

    # RSI
    df["rsi14"] = calculate_rsi(
        df["close"]
    )

    # ATR
    df["atr14"] = calculate_atr(df)

    # Average volume over 20 trading days
    df["avg_volume20"] = (
        df["volume"]
        .rolling(window=20)
        .mean()
    )

    # Relative volume
    df["relative_volume"] = (
        df["volume"] /
        df["avg_volume20"]
    )

    # Highest high during last 20 days
    df["high20"] = (
        df["high"]
        .rolling(window=20)
        .max()
    )

    # Lowest low during last 20 days
    df["low20"] = (
        df["low"]
        .rolling(window=20)
        .min()
    )

    # Previous 20-day resistance level
    # shift(1) prevents today's candle from being included
    df["prior_high20"] = (
        df["high"]
        .shift(1)
        .rolling(window=20)
        .max()
    )

    # Previous 20-day support level
    df["prior_low20"] = (
        df["low"]
        .shift(1)
        .rolling(window=20)
        .min()
    )

    # 5-day slope of the 20 EMA
    df["ema20_slope_pct"] = (
                                    (
                                            df["ema20"] /
                                            df["ema20"].shift(5)
                                    ) - 1
                            ) * 100

    # 5-day slope of the 50 EMA
    df["ema50_slope_pct"] = (
                                    (
                                            df["ema50"] /
                                            df["ema50"].shift(5)
                                    ) - 1
                            ) * 100

    return df

def analyze_setup(df):
    """
    Analyze the latest candle and classify
    the stock as bullish, bearish, or neutral.
    """

    latest = df.iloc[-1]

    price = latest["close"]
    ema20 = latest["ema20"]
    ema50 = latest["ema50"]
    rsi = latest["rsi14"]
    atr = latest["atr14"]
    relative_volume = latest["relative_volume"]
    high20 = latest["high20"]
    low20 = latest["low20"]

    # ATR as percentage of stock price
    atr_pct = (atr / price) * 100

    # Distance from 20 EMA
    distance_from_ema20 = (
        (price - ema20) / ema20
    ) * 100

    # Distance from 20-day high
    distance_from_high20 = (
        (high20 - price) / price
    ) * 100

    # Distance from 20-day low
    distance_from_low20 = (
        (price - low20) / price
    ) * 100

    # Basic bullish trend
    bullish = (
        price > ema20
        and ema20 > ema50
        and rsi >= 45
    )

    # Basic bearish trend
    bearish = (
        price < ema20
        and ema20 < ema50
        and rsi <= 55
    )

    if bullish:
        trend = "BULLISH"

    elif bearish:
        trend = "BEARISH"

    else:
        trend = "NEUTRAL"

    return {
        "price": round(price, 2),
        "ema20": round(ema20, 2),
        "ema50": round(ema50, 2),
        "rsi": round(rsi, 2),
        "atr": round(atr, 2),
        "atr_pct": round(atr_pct, 2),
        "relative_volume": round(relative_volume, 2),
        "high20": round(high20, 2),
        "low20": round(low20, 2),
        "distance_from_ema20": round(
            distance_from_ema20, 2
        ),
        "distance_from_high20": round(
            distance_from_high20, 2
        ),
        "distance_from_low20": round(
            distance_from_low20, 2
        ),
        "trend": trend
    }

def calculate_setup_score(setup):
    """
    Score a bullish or bearish swing setup.
    Final score is capped at 100.
    """

    score = 0
    reasons = []

    # ---------------------------------
    # GET DATA FROM SETUP
    # ---------------------------------

    trend = setup["trend"]
    rsi = setup["rsi"]
    atr_pct = setup["atr_pct"]
    relative_volume = setup["relative_volume"]
    structure = setup.get(
        "structure",
        "NO SETUP"
    )

    distance_ema20 = abs(
        setup["distance_from_ema20"]
    )

    # Relative strength values
    # If they do not exist yet, default to 0
    relative_strength_5d = setup.get(
        "relative_strength_5d",
        0
    )

    relative_strength_20d = setup.get(
        "relative_strength_20d",
        0
    )

    # =================================
    # 1. TREND STRUCTURE
    # MAX: 30 POINTS
    # =================================

    if trend == "BULLISH":

        score += 30

        reasons.append(
            "Bullish EMA structure +30"
        )

    elif trend == "BEARISH":

        score += 30

        reasons.append(
            "Bearish EMA structure +30"
        )

    else:

        reasons.append(
            "Neutral trend +0"
        )

        return {
            "score": 0,
            "grade": "REJECT",
            "reasons": reasons,
            "raw_score_before_structure": 0,
            "score_before_final_bounds": 0,
            "pre_structure_cap_applied": False,
            "final_cap_applied": False,
            "score_cap_applied": False
        }

    # =================================
    # 2. RSI / MOMENTUM
    # MAX: 15 POINTS
    # =================================

    if trend == "BULLISH":

        if 50 <= rsi <= 65:

            score += 15

            reasons.append(
                "Strong bullish RSI +15"
            )

        elif (
            45 <= rsi < 50
            or 65 < rsi <= 70
        ):

            score += 10

            reasons.append(
                "Acceptable bullish RSI +10"
            )

        elif (
            40 <= rsi < 45
            or 70 < rsi <= 75
        ):

            score += 5

            reasons.append(
                "Weak or extended RSI +5"
            )

    elif trend == "BEARISH":

        if 35 <= rsi <= 50:

            score += 15

            reasons.append(
                "Strong bearish RSI +15"
            )

        elif (
            30 <= rsi < 35
            or 50 < rsi <= 55
        ):

            score += 10

            reasons.append(
                "Acceptable bearish RSI +10"
            )

        elif (
            25 <= rsi < 30
            or 55 < rsi <= 60
        ):

            score += 5

            reasons.append(
                "Weak or extended RSI +5"
            )

    # =================================
    # 3. ATR / VOLATILITY
    # MAX: 15 POINTS
    # =================================

    if 2 <= atr_pct <= 5:

        score += 15

        reasons.append(
            "Ideal swing volatility +15"
        )

    elif (
        1.5 <= atr_pct < 2
        or 5 < atr_pct <= 7
    ):

        score += 10

        reasons.append(
            "Good volatility +10"
        )

    elif (
        1 <= atr_pct < 1.5
        or 7 < atr_pct <= 10
    ):

        score += 5

        reasons.append(
            "Marginal volatility +5"
        )

    else:

        reasons.append(
            "Poor or extreme volatility +0"
        )

    # =================================
    # 4. RELATIVE VOLUME
    # MAX: 10 POINTS
    # =================================

    if relative_volume >= 1.5:

        score += 10

        reasons.append(
            "Strong relative volume +10"
        )

    elif relative_volume >= 1.2:

        score += 8

        reasons.append(
            "Good relative volume +8"
        )

    elif relative_volume >= 1.0:

        score += 5

        reasons.append(
            "Normal relative volume +5"
        )

    elif relative_volume >= 0.8:

        score += 2

        reasons.append(
            "Low relative volume +2"
        )

    else:

        reasons.append(
            "Very low relative volume +0"
        )

    # =================================
    # 5. DISTANCE FROM EMA20
    # MAX: 20 POINTS
    # =================================

    if distance_ema20 <= 3:

        score += 20

        reasons.append(
            "Excellent EMA20 location +20"
        )

    elif distance_ema20 <= 6:

        score += 12

        reasons.append(
            "Good EMA20 location +12"
        )

    elif distance_ema20 <= 10:

        score += 5

        reasons.append(
            "Extended from EMA20 +5"
        )

    else:

        reasons.append(
            "Very extended from EMA20 +0"
        )

    # =================================
    # 6. LOCATION VS 20-DAY LEVEL
    # MAX: 10 POINTS
    # =================================

    if trend == "BULLISH":

        distance_level = setup[
            "distance_from_high20"
        ]

        if distance_level <= 3:

            score += 10

            reasons.append(
                "Near 20-day breakout +10"
            )

        elif distance_level <= 6:

            score += 7

            reasons.append(
                "Approaching resistance +7"
            )

        elif distance_level <= 10:

            score += 3

            reasons.append(
                "Moderately below resistance +3"
            )

    elif trend == "BEARISH":

        distance_level = setup[
            "distance_from_low20"
        ]

        if distance_level <= 3:

            score += 10

            reasons.append(
                "Near 20-day breakdown +10"
            )

        elif distance_level <= 6:

            score += 7

            reasons.append(
                "Approaching support +7"
            )

        elif distance_level <= 10:

            score += 3

            reasons.append(
                "Moderately above support +3"
            )

    # =================================
    # 7. RELATIVE STRENGTH VS SPY
    # BONUS: UP TO 10 POINTS
    # =================================

    if trend == "BULLISH":

        if (
            relative_strength_5d >= 3
            and relative_strength_20d >= 5
        ):

            score += 10

            reasons.append(
                "Strong relative strength vs SPY +10"
            )

        elif (
            relative_strength_5d > 0
            and relative_strength_20d > 0
        ):

            score += 5

            reasons.append(
                "Positive relative strength vs SPY +5"
            )

    elif trend == "BEARISH":

        if (
            relative_strength_5d <= -3
            and relative_strength_20d <= -5
        ):

            score += 10

            reasons.append(
                "Strong relative weakness vs SPY +10"
            )

        elif (
            relative_strength_5d < 0
            and relative_strength_20d < 0
        ):

            score += 5

            reasons.append(
                "Relative weakness vs SPY +5"
            )

    # =================================
    # CAP SCORE AT 100
    # =================================

    raw_score_before_structure = score
    pre_structure_cap_applied = not (
        0 <= raw_score_before_structure <= 100
    )
    score = max(0, min(score, 100))
    # =================================
    # 8. PRICE STRUCTURE ADJUSTMENT
    # =================================

    if structure in [
        "BULLISH OVEREXTENDED",
        "BEARISH OVEREXTENDED"
    ]:

        score -= 20

        reasons.append(
            "Overextended price structure -20"
        )


    elif structure in [
        "BREAKOUT - LOW VOLUME",
        "BREAKDOWN - LOW VOLUME"
    ]:

        score -= 10

        reasons.append(
            "Breakout/breakdown lacks volume -10"
        )


    elif structure in [
        "BULLISH PULLBACK",
        "BEARISH PULLBACK"
    ]:

        score += 5

        reasons.append(
            "Quality pullback structure +5"
        )


    elif structure in [
        "BULLISH BREAKOUT",
        "BEARISH BREAKDOWN"
    ]:

        score += 5

        reasons.append(
            "Confirmed momentum structure +5"
        )


    elif structure in [
        "BREAKOUT CANDIDATE",
        "BREAKDOWN CANDIDATE"
    ]:

        score += 3

        reasons.append(
            "Near trigger level +3"
        )

    # ==========================================
    # FINAL SCORE BOUNDS
    # ==========================================

    score_before_final_bounds = score
    final_cap_applied = not (
        0 <= score_before_final_bounds <= 100
    )

    score = max(
        0,
        min(
            100,
            score
        )
    )

    # =================================
    # GRADE
    # =================================

    if score >= 85:

        grade = "A"

    elif score >= 75:

        grade = "B"

    elif score >= 65:

        grade = "C"

    else:

        grade = "D"

    # =================================
    # RETURN RESULT
    # =================================

    return {
        "score": score,
        "grade": grade,
        "reasons": reasons,
        "raw_score_before_structure":
            raw_score_before_structure,
        "score_before_final_bounds":
            score_before_final_bounds,
        "pre_structure_cap_applied":
            pre_structure_cap_applied,
        "final_cap_applied":
            final_cap_applied,
        "score_cap_applied": (
            pre_structure_cap_applied
            or final_cap_applied
        )
    }

    return df

def classify_price_structure(df, setup):
    """
    Classify the current stock into a swing-trading structure.
    """

    latest = df.iloc[-1]

    price = latest["close"]
    ema20 = latest["ema20"]
    ema50 = latest["ema50"]

    prior_high20 = latest["prior_high20"]
    prior_low20 = latest["prior_low20"]

    ema20_slope = latest["ema20_slope_pct"]
    ema50_slope = latest["ema50_slope_pct"]

    relative_volume = setup["relative_volume"]
    rsi = setup["rsi"]
    trend = setup["trend"]

    distance_ema20 = setup["distance_from_ema20"]

    # Distance below resistance
    distance_to_resistance = (
        (prior_high20 - price) /
        price
    ) * 100

    # Distance above support
    distance_to_support = (
        (price - prior_low20) /
        price
    ) * 100

    structure = "NO SETUP"

    # =================================
    # BULLISH STRUCTURES
    # =================================

    if trend == "BULLISH":

        # -----------------------------
        # OVEREXTENDED
        # -----------------------------

        if (
            distance_ema20 > 8
            or rsi > 72
        ):
            structure = "BULLISH OVEREXTENDED"

        # -----------------------------
        # CONFIRMED BREAKOUT
        # -----------------------------

        elif (
            price > prior_high20
            and relative_volume >= 1.2
        ):
            structure = "BULLISH BREAKOUT"

        # -----------------------------
        # BREAKOUT WITH WEAK VOLUME
        # -----------------------------

        elif (
            price > prior_high20
            and relative_volume < 1.2
        ):
            structure = "BREAKOUT - LOW VOLUME"

        # -----------------------------
        # NEAR RESISTANCE
        # -----------------------------

        elif (
            0 <= distance_to_resistance <= 2
            and ema20_slope > 0
        ):
            structure = "BREAKOUT CANDIDATE"

        # -----------------------------
        # 20 EMA PULLBACK
        # -----------------------------

        elif (
            abs(distance_ema20) <= 3
            and 45 <= rsi <= 65
            and ema20_slope > 0
        ):
            structure = "BULLISH PULLBACK"

        else:
            structure = "BULLISH CONTINUATION"

    # =================================
    # BEARISH STRUCTURES
    # =================================

    elif trend == "BEARISH":

        # -----------------------------
        # OVEREXTENDED
        # -----------------------------

        if (
            distance_ema20 < -8
            or rsi < 28
        ):
            structure = "BEARISH OVEREXTENDED"

        # -----------------------------
        # CONFIRMED BREAKDOWN
        # -----------------------------

        elif (
            price < prior_low20
            and relative_volume >= 1.2
        ):
            structure = "BEARISH BREAKDOWN"

        # -----------------------------
        # BREAKDOWN WITH WEAK VOLUME
        # -----------------------------

        elif (
            price < prior_low20
            and relative_volume < 1.2
        ):
            structure = "BREAKDOWN - LOW VOLUME"

        # -----------------------------
        # NEAR SUPPORT
        # -----------------------------

        elif (
            0 <= distance_to_support <= 2
            and ema20_slope < 0
        ):
            structure = "BREAKDOWN CANDIDATE"

        # -----------------------------
        # EMA PULLBACK
        # -----------------------------

        elif (
            abs(distance_ema20) <= 3
            and 35 <= rsi <= 55
            and ema20_slope < 0
        ):
            structure = "BEARISH PULLBACK"

        else:
            structure = "BEARISH CONTINUATION"

    return {
        "structure": structure,

        "prior_high20": round(
            prior_high20,
            2
        ),

        "prior_low20": round(
            prior_low20,
            2
        ),

        "distance_to_resistance": round(
            distance_to_resistance,
            2
        ),

        "distance_to_support": round(
            distance_to_support,
            2
        ),

        "ema20_slope": round(
            ema20_slope,
            2
        ),

        "ema50_slope": round(
            ema50_slope,
            2
        )
    }

def calculate_relative_strength(stock_df, spy_df):
    """
    Compare the stock's performance against SPY
    over 5 trading days and 20 trading days.
    """

    stock_prices = stock_df[["date", "close"]].copy()
    spy_prices = spy_df[["date", "close"]].copy()

    stock_prices["session"] = pd.to_datetime(
        stock_prices["date"],
        errors="coerce"
    ).dt.date
    spy_prices["session"] = pd.to_datetime(
        spy_prices["date"],
        errors="coerce"
    ).dt.date

    stock_prices = (
        stock_prices
        .dropna(subset=["session", "close"])
        .drop_duplicates(subset=["session"], keep="last")
    )
    spy_prices = (
        spy_prices
        .dropna(subset=["session", "close"])
        .drop_duplicates(subset=["session"], keep="last")
    )

    aligned = (
        stock_prices[["session", "close"]]
        .merge(
            spy_prices[["session", "close"]],
            on="session",
            how="inner",
            suffixes=("_stock", "_spy")
        )
        .sort_values("session")
        .reset_index(drop=True)
    )

    # Make sure the two return windows use the exact same sessions.
    if len(aligned) < 21:
        return {
            "stock_return_5d": 0,
            "spy_return_5d": 0,
            "relative_strength_5d": 0,
            "stock_return_20d": 0,
            "spy_return_20d": 0,
            "relative_strength_20d": 0,
            "alignment_status": "INSUFFICIENT",
            "aligned_session_count": len(aligned),
            "first_aligned_session": None,
            "last_aligned_session": None
        }

    # Latest prices
    stock_current = aligned["close_stock"].iloc[-1]
    spy_current = aligned["close_spy"].iloc[-1]

    # Prices 5 trading days ago
    stock_5d_ago = aligned["close_stock"].iloc[-6]
    spy_5d_ago = aligned["close_spy"].iloc[-6]

    # Prices 20 trading days ago
    stock_20d_ago = aligned["close_stock"].iloc[-21]
    spy_20d_ago = aligned["close_spy"].iloc[-21]

    # -----------------------------
    # 5-DAY RETURNS
    # -----------------------------

    stock_return_5d = (
        (stock_current / stock_5d_ago) - 1
    ) * 100

    spy_return_5d = (
        (spy_current / spy_5d_ago) - 1
    ) * 100

    relative_strength_5d = (
        stock_return_5d - spy_return_5d
    )

    # -----------------------------
    # 20-DAY RETURNS
    # -----------------------------

    stock_return_20d = (
        (stock_current / stock_20d_ago) - 1
    ) * 100

    spy_return_20d = (
        (spy_current / spy_20d_ago) - 1
    ) * 100

    relative_strength_20d = (
        stock_return_20d - spy_return_20d
    )

    return {
        "stock_return_5d": round(stock_return_5d, 2),
        "spy_return_5d": round(spy_return_5d, 2),
        "relative_strength_5d": round(
            relative_strength_5d,
            2
        ),

        "stock_return_20d": round(
            stock_return_20d,
            2
        ),

        "spy_return_20d": round(
            spy_return_20d,
            2
        ),

        "relative_strength_20d": round(
            relative_strength_20d,
            2
        ),

        "alignment_status": "ALIGNED",
        "aligned_session_count": len(aligned),
        "first_aligned_session": (
            aligned["session"].iloc[-21].isoformat()
        ),
        "last_aligned_session": (
            aligned["session"].iloc[-1].isoformat()
        )
    }

def calculate_trade_levels(df, setup):
    """
    Create mechanical entry, invalidation, and target levels
    for a swing trade.

    Targets are based on risk multiples:
    Target 1 = 1.5R
    Target 2 = 2.5R
    """

    latest = df.iloc[-1]

    price = latest["close"]
    high = latest["high"]
    low = latest["low"]

    ema20 = latest["ema20"]
    atr = latest["atr14"]

    prior_high20 = latest["prior_high20"]
    prior_low20 = latest["prior_low20"]

    trend = setup["trend"]
    structure = setup["structure"]

    # Recent 5-day swing levels
    recent_low5 = (
        df["low"]
        .tail(5)
        .min()
    )

    recent_high5 = (
        df["high"]
        .tail(5)
        .max()
    )

    entry = None
    stop = None
    target_1 = None
    target_2 = None
    risk_per_share = None


    # ==========================================
    # BULLISH TRADE
    # ==========================================

    if trend == "BULLISH":

        # ------------------------------
        # ENTRY
        # ------------------------------

        if structure == "BREAKOUT CANDIDATE":

            entry = (
                prior_high20
                + (atr * 0.05)
            )

        elif structure == "BULLISH BREAKOUT":

            entry = (
                high
                + (atr * 0.05)
            )

        else:

            # Pullback / continuation
            # Enter above today's high
            entry = (
                high
                + (atr * 0.05)
            )


        # ------------------------------
        # INVALIDATION / STOP
        # ------------------------------

        stop = (
            min(
                recent_low5,
                ema20
            )
            - (atr * 0.25)
        )


        risk_per_share = (
            entry - stop
        )


        if risk_per_share > 0:

            target_1 = (
                entry
                + (risk_per_share * 1.5)
            )

            target_2 = (
                entry
                + (risk_per_share * 2.5)
            )


    # ==========================================
    # BEARISH TRADE
    # ==========================================

    elif trend == "BEARISH":

        # ------------------------------
        # ENTRY
        # ------------------------------

        if structure == "BREAKDOWN CANDIDATE":

            entry = (
                prior_low20
                - (atr * 0.05)
            )

        elif structure == "BEARISH BREAKDOWN":

            entry = (
                low
                - (atr * 0.05)
            )

        else:

            # Bearish continuation / pullback
            # Enter below today's low
            entry = (
                low
                - (atr * 0.05)
            )


        # ------------------------------
        # INVALIDATION / STOP
        # ------------------------------

        stop = (
            max(
                recent_high5,
                ema20
            )
            + (atr * 0.25)
        )


        risk_per_share = (
            stop - entry
        )


        if risk_per_share > 0:

            target_1 = (
                entry
                - (risk_per_share * 1.5)
            )

            target_2 = (
                entry
                - (risk_per_share * 2.5)
            )


    # ==========================================
    # RETURN LEVELS
    # ==========================================

    if entry is None or risk_per_share is None:

        return None


    risk_pct = (
        risk_per_share / entry
    ) * 100


    return {
        "entry": round(entry, 2),

        "stop": round(stop, 2),

        "target_1": round(
            target_1,
            2
        ),

        "target_2": round(
            target_2,
            2
        ),

        "risk_per_share": round(
            risk_per_share,
            2
        ),

        "risk_pct": round(
            risk_pct,
            2
        ),

        "reward_risk_1": 1.5,

        "reward_risk_2": 2.5
    }
