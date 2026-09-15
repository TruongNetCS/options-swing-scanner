import os
import json
import hashlib
import anthropic

from pathlib import Path

from claude_usage import (
    extract_token_usage
)

from dotenv import load_dotenv


load_dotenv()

ANTHROPIC_API_KEY = os.getenv(
    "ANTHROPIC_API_KEY"
)

client = anthropic.Anthropic(
    api_key=ANTHROPIC_API_KEY
)

# ==========================================
# CATALYST ANALYSIS CACHE
# ==========================================

CATALYST_CACHE_FILE = (
    Path(__file__).with_name(
        "catalyst_cache.json"
    )
)


CATALYST_CACHE_VERSION = (
    "2026-08-28-v3"
)


# ==========================================
# LOAD CATALYST CACHE
# ==========================================

def load_catalyst_cache():
    """
    Load previously saved Claude catalyst
    analyses from disk.

    If the cache does not exist or is
    corrupted, safely return an empty cache.
    """

    if not CATALYST_CACHE_FILE.exists():

        return {}


    try:

        with CATALYST_CACHE_FILE.open(
            "r",
            encoding="utf-8"
        ) as file:

            cache = json.load(
                file
            )


        if not isinstance(
            cache,
            dict
        ):

            return {}


        return cache


    except (
        OSError,
        json.JSONDecodeError
    ):

        return {}


# ==========================================
# SAVE CATALYST CACHE
# ==========================================

def save_catalyst_cache(
    cache
):
    """
    Safely save catalyst cache to disk.
    """

    temporary_file = (
        CATALYST_CACHE_FILE.with_suffix(
            ".tmp"
        )
    )


    try:
        with temporary_file.open(
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                cache,
                file,
                indent=2,
                ensure_ascii=False
            )


        temporary_file.replace(
            CATALYST_CACHE_FILE
        )

        return True

    except OSError:
        try:
            temporary_file.unlink(
                missing_ok=True
            )
        except OSError:
            pass

        return False


# ==========================================
# BUILD CATALYST CACHE KEY
# ==========================================

def build_catalyst_cache_key(
    input_data
):
    """
    Create a deterministic fingerprint for
    the exact catalyst-analysis input.
    """

    fingerprint_data = {
        "cache_version":
            CATALYST_CACHE_VERSION,

        "model":
            "claude-sonnet-5",

        "input_data":
            input_data
    }


    canonical_data = json.dumps(
        fingerprint_data,
        sort_keys=True,
        separators=(
            ",",
            ":"
        ),
        ensure_ascii=False,
        default=str
    )


    return hashlib.sha256(
        canonical_data.encode(
            "utf-8"
        )
    ).hexdigest()

# ==========================================
# CLAUDE CATALYST RESPONSE VALIDATION
# ==========================================

def validate_catalyst_result(
    result,
    expected_ticker
):
    """
    Validate Claude's parsed catalyst result.

    Returns:
        (True, None)
        or
        (False, reason)
    """

    if not isinstance(
        result,
        dict
    ):

        return (
            False,
            "response is not a JSON object"
        )


    # ==========================================
    # TICKER
    # ==========================================

    returned_ticker = str(
        result.get(
            "ticker",
            ""
        )
    ).strip().upper()


    if (
        returned_ticker
        != expected_ticker.upper()
    ):

        return (
            False,
            (
                "ticker mismatch: "
                f"expected {expected_ticker}, "
                f"received {returned_ticker}"
            )
        )

    # ==========================================
    # REQUIRED TEXT FIELDS
    # ==========================================

    text_fields = {
        "summary": 40,
        "main_catalyst": 10,
        "main_risk": 10
    }


    invalid_exact_values = {
        "",
        ",",
        ".",
        "-",
        "--",
        "none",
        "n/a",
        "na",
        "null",
        "placeholder",
        "tbd",
        "unknown"
    }


    for (
        field_name,
        minimum_length
    ) in text_fields.items():

        value = result.get(
            field_name
        )


        if not isinstance(
            value,
            str
        ):

            return (
                False,
                (
                    f"{field_name} "
                    "is not a string"
                )
            )


        cleaned_value = (
            value.strip()
        )


        normalized_value = (
            cleaned_value
            .lower()
            .strip(
                " \t\r\n.,;:!?-_"
            )
        )


        if (
            normalized_value
            in invalid_exact_values
        ):

            return (
                False,
                (
                    f"{field_name} "
                    "contains placeholder "
                    "or empty text"
                )
            )


        if (
            len(
                cleaned_value
            )
            < minimum_length
        ):

            return (
                False,
                (
                    f"{field_name} "
                    "is suspiciously short"
                )
            )


    enum_fields = {
        "catalyst_direction": {
            "BULLISH", "BEARISH", "NEUTRAL", "MIXED"
        },
        "catalyst_strength": {
            "STRONG", "MODERATE", "WEAK", "NONE"
        },
        "primary_catalyst_materiality": {
            "HIGH", "MEDIUM", "LOW", "NONE"
        },
        "primary_catalyst_directness": {
            "DIRECT", "INDIRECT", "NONE"
        },
        "contradictory_catalyst_materiality": {
            "HIGH", "MEDIUM", "LOW", "NONE"
        }
    }

    for field_name, allowed_values in enum_fields.items():
        if result.get(field_name) not in allowed_values:
            return False, f"{field_name} has an invalid value"

    if not isinstance(
        result.get("supports_technical_setup"),
        bool
    ):
        return False, "supports_technical_setup is not boolean"

    try:
        catalyst_count = int(
            result.get("independent_material_catalyst_count")
        )
    except (TypeError, ValueError):
        return False, "independent catalyst count is invalid"

    if not 0 <= catalyst_count <= 3:
        return False, "independent catalyst count is outside 0-3"

    if "catalyst_score" in result:
        expected_strength = calculate_stable_catalyst_strength(
            result["primary_catalyst_materiality"],
            result["primary_catalyst_directness"],
            catalyst_count
        )
        expected_score = calculate_stable_catalyst_score(
            expected_strength
        )

        if result.get("catalyst_strength") != expected_strength:
            return False, "cached catalyst strength is inconsistent"

        if result.get("catalyst_score") != expected_score:
            return False, "cached catalyst score is inconsistent"

    return (
        True,
        None
    )


def build_unavailable_catalyst_result(ticker, reason):
    """Fail-safe neutral result when Claude analysis is unavailable."""

    return {
        "ticker": ticker,
        "catalyst_direction": "NEUTRAL",
        "catalyst_strength": "NONE",
        "raw_catalyst_strength": "NONE",
        "primary_catalyst_materiality": "NONE",
        "primary_catalyst_directness": "NONE",
        "independent_material_catalyst_count": 0,
        "contradictory_catalyst_materiality": "NONE",
        "supports_technical_setup": False,
        "catalyst_score": 10,
        "summary": (
            "Catalyst interpretation was unavailable; the candidate "
            "remains technical-only and requires a fresh review."
        ),
        "main_catalyst": "No validated catalyst interpretation is available.",
        "main_risk": (
            "Catalyst context is incomplete because the analysis failed."
        ),
        "analysis_status": "UNAVAILABLE",
        "failure_reason": reason,
        "token_usage": {
            "input_tokens": 0,
            "cache_creation_tokens": 0,
            "cache_read_tokens": 0,
            "total_input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "total_tokens": 0
        },
        "claude_attempts": 0,
        "cache_hit": False
    }

# ==========================================
# COMBINE CLAUDE TOKEN USAGE
# ==========================================

def combine_token_usage(
    first_usage,
    second_usage
):
    """
    Combine token usage from two Claude
    attempts.

    Thinking tokens are already contained
    inside output_tokens, so total_tokens
    should simply be summed from each
    attempt rather than recalculated with
    thinking tokens added again.
    """

    keys = [
        "input_tokens",
        "cache_creation_tokens",
        "cache_read_tokens",
        "total_input_tokens",
        "output_tokens",
        "thinking_tokens",
        "total_tokens"
    ]


    combined = {}


    for key in keys:

        combined[key] = (
            (
                first_usage.get(
                    key,
                    0
                )
                or 0
            )
            +
            (
                second_usage.get(
                    key,
                    0
                )
                or 0
            )
        )


    return combined

# ==========================================
# DETERMINISTIC CATALYST SCORE
# ==========================================

def calculate_stable_catalyst_score(
    catalyst_strength
):
    """
    Convert Claude's categorical catalyst
    strength into a deterministic 0-100 score.

    Claude determines semantic strength.
    Python determines the numeric score.
    """

    strength_scores = {
        "STRONG": 85,
        "MODERATE": 65,
        "WEAK": 40,
        "NONE": 10
    }


    normalized_strength = str(
        catalyst_strength
    ).strip().upper()


    return strength_scores.get(
        normalized_strength,
        10
    )

# ==========================================
# DETERMINISTIC CATALYST STRENGTH
# ==========================================

def calculate_stable_catalyst_strength(
    primary_materiality,
    primary_directness,
    independent_material_count
):
    """
    Convert Claude's smaller evidence
    classifications into a deterministic
    catalyst strength.

    Claude classifies evidence.
    Python determines STRONG / MODERATE /
    WEAK / NONE.
    """

    materiality = str(
        primary_materiality
    ).strip().upper()


    directness = str(
        primary_directness
    ).strip().upper()


    try:

        catalyst_count = int(
            independent_material_count
        )

    except (
        TypeError,
        ValueError
    ):

        catalyst_count = 0


    catalyst_count = max(
        0,
        min(
            catalyst_count,
            3
        )
    )


    # ======================================
    # NO MEANINGFUL CATALYST
    # ======================================

    if (
        materiality == "NONE"
        and directness == "NONE"
    ):

        return "NONE"


    # ======================================
    # STRONG
    # ======================================

    # One highly material DIRECT catalyst
    # is enough to qualify as STRONG.

    if (
        materiality == "HIGH"
        and directness == "DIRECT"
    ):

        return "STRONG"

    # ======================================
    # MODERATE
    # ======================================

    # One meaningful DIRECT catalyst.

    if (
        materiality == "MEDIUM"
        and directness == "DIRECT"
    ):

        return "MODERATE"


    # A highly material INDIRECT catalyst
    # matters, but we conservatively prevent
    # indirect news from reaching STRONG.

    if (
        materiality == "HIGH"
        and directness == "INDIRECT"
    ):

        return "MODERATE"


    # ======================================
    # WEAK
    # ======================================

    # Low-materiality direct news or
    # medium/low indirect news provides
    # context but is not a major catalyst.

    if materiality in {
        "LOW",
        "MEDIUM"
    }:

        return "WEAK"


    if directness == "INDIRECT":

        return "WEAK"


    # Conservative fallback.

    return "NONE"

def analyze_candidate(
    stock,
    retry_attempt=0
):

    """
    Send one technically qualified stock plus its
    news/catalyst data to Claude for final analysis.
    """

    ticker = stock["ticker"]

    news_items = []

    for article in stock.get("news", []):

        news_items.append({
            "title": article.get(
                "title",
                ""
            ),

            "description": article.get(
                "description",
                ""
            )[:1000],

            "published_utc": article.get(
                "published_utc",
                ""
            ),

            "publisher": article.get(
                "publisher",
                ""
            ),

            "relevance_type": article.get(
                "relevance_type",
                ""
            )
        })

    input_data = {
        "ticker": ticker,

        "technical": {
            "direction": stock["trend"],
            "structure": stock["structure"],
            "technical_score": stock["score"],
            "price": stock["price"],
            "rsi": stock["rsi"],
            "atr_pct": stock["atr_pct"],

            "relative_volume":
                stock["relative_volume"],

            "relative_strength_5d":
                stock["relative_strength_5d"],

            "relative_strength_20d":
                stock["relative_strength_20d"],

            "distance_from_ema20":
                stock["distance_from_ema20"],

            "distance_to_resistance":
                stock["distance_to_resistance"],

            "distance_to_support":
                stock["distance_to_support"],

            "ema20_slope":
                stock["ema20_slope"],

            "ema50_slope":
                stock["ema50_slope"]
        },

        "news": news_items
    }

    # ==========================================
    # CATALYST CACHE LOOKUP
    # ==========================================

    cache_key = build_catalyst_cache_key(
        input_data
    )


    if retry_attempt == 0:

        catalyst_cache = load_catalyst_cache()

        cached_result = catalyst_cache.get(
            cache_key
        )


        if isinstance(
            cached_result,
            dict
        ):

            cache_is_valid, _ = (
                validate_catalyst_result(
                    cached_result,
                    ticker
                )
            )

            if not cache_is_valid:
                cached_result = None


        if isinstance(
            cached_result,
            dict
        ):

            cached_result = dict(
                cached_result
            )


            cached_result[
                "token_usage"
            ] = {
                "input_tokens": 0,
                "cache_creation_tokens": 0,
                "cache_read_tokens": 0,
                "total_input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "total_tokens": 0
            }


            cached_result[
                "claude_attempts"
            ] = 0


            cached_result[
                "cache_hit"
            ] = True


            print(
                f"{ticker}: Using cached "
                f"Claude catalyst analysis."
            )


            print(
                f"{ticker}: Evidence | "
                f"Materiality "
                f"{cached_result['primary_catalyst_materiality']} | "
                f"Directness "
                f"{cached_result['primary_catalyst_directness']} | "
                f"Independent "
                f"{cached_result['independent_material_catalyst_count']} | "
                f"Contradictory "
                f"{cached_result['contradictory_catalyst_materiality']} | "
                f"Raw Strength "
                f"{cached_result['raw_catalyst_strength']} | "
                f"Stable Strength "
                f"{cached_result['catalyst_strength']}"
            )


            return cached_result

    prompt = f"""
You are evaluating a potential OPTIONS SWING TRADE.

You must ONLY use the market data and news supplied below.

Do not invent:
- prices
- earnings dates
- catalysts
- analyst ratings
- support/resistance
- financial data
- company events

The technical scanner has already qualified this stock.

Your job is to determine whether the available catalyst/news
SUPPORTS, CONFLICTS WITH, or is NEUTRAL toward the technical setup.

Important:

DIRECT news means the article is primarily about the company.

INDIRECT news means the company is only mentioned as part of
another company's story, an industry trend, customer relationship,
supplier relationship, or sector development.

Indirect news should usually receive less weight than direct
company-specific news.

Evaluate:

1. Catalyst relevance
2. Catalyst strength
3. Catalyst freshness
4. Whether the news agrees with the technical direction
5. Whether there are contradictory catalysts
6. Whether the technical setup is strong enough without a catalyst

CATALYST STRENGTH
=================

Return one diagnostic catalyst_strength value:

STRONG
MODERATE
WEAK
NONE

Base this label only on the supplied news.

Do not let the technical setup change catalyst strength.

The production catalyst strength will be determined
separately in Python from the evidence classifications
below.

EVIDENCE CLASSIFICATION
=======================

Also classify the underlying catalyst evidence.

primary_catalyst_materiality:

HIGH =
A fresh catalyst that could materially change
investor expectations or independently move
the stock.

Examples:
- major earnings surprise
- major guidance change
- major contract
- major regulatory decision
- major product/platform development
- other highly material company event

MEDIUM =
Meaningful company-specific news, but less
decisive or less likely to independently cause
a major move.

Examples:
- analyst upgrade/downgrade
- meaningful product news
- meaningful investment plans
- important but not transformative company news

LOW =
Minor, thematic, opinion-based, stale, or
limited-impact news.

NONE =
No meaningful catalyst exists.


primary_catalyst_directness:

DIRECT =
The primary catalyst is specifically about
this company's own event or development.

INDIRECT =
The primary catalyst comes mainly from:
- another company
- sector trends
- customers
- suppliers
- peer comparisons
- investor commentary

NONE =
No meaningful primary catalyst exists.


independent_material_catalyst_count:

Count distinct underlying material catalyst
EVENTS.

Do NOT count articles.

If five articles all discuss the same earnings
report, that counts as ONE catalyst.

Use:
0 = no meaningful material catalysts
1 = one independent material catalyst
2 = two independent material catalysts
3 = three or more independent material catalysts

Never return more than 3.


contradictory_catalyst_materiality:

Rate the strongest meaningful catalyst that
points AGAINST the dominant catalyst direction.

HIGH =
Strong contradictory catalyst capable of
materially changing expectations.

MEDIUM =
Meaningful contradictory catalyst.

LOW =
Minor or weak contradictory evidence.

NONE =
No meaningful contradictory catalyst.


IMPORTANT:

These four evidence fields must be judged
from the NEWS ONLY.

Do not let:
- technical direction
- technical score
- RSI
- EMA structure
- support/resistance
- whether the news agrees with the trade

change these four evidence classifications.


Stock data:

{json.dumps(input_data, indent=2)}
"""

    # ==========================================
    # RETRY REPAIR INSTRUCTION
    # ==========================================

    if retry_attempt > 0:
        prompt += """

    This is a retry because the previous structured
    response failed deterministic validation.

    Make sure:
    - summary contains a meaningful explanation
    - main_catalyst contains meaningful catalyst text
    - main_risk contains meaningful risk text

    Do not use placeholders, empty punctuation,
    "TBD", "N/A", or dummy text.
    """

    response = client.messages.create(
        model="claude-sonnet-5",
        max_tokens=2000,

        # ==========================================
        # DISABLE ADAPTIVE THINKING
        # ==========================================

        thinking={
            "type": "disabled"
        },

        messages=[
            {
                "role": "user",
                "content": prompt
            }
        ],

        output_config={
            "format": {
                "type": "json_schema",

                "schema": {
                    "type": "object",

                    "properties": {
                        "ticker": {
                            "type": "string"
                        },

                        "catalyst_direction": {
                            "type": "string",
                            "enum": [
                                "BULLISH",
                                "BEARISH",
                                "NEUTRAL",
                                "MIXED"
                            ]
                        },

                                                "catalyst_strength": {
                            "type": "string",
                            "enum": [
                                "STRONG",
                                "MODERATE",
                                "WEAK",
                                "NONE"
                            ]
                        },

                        # ======================================
                        # CATALYST EVIDENCE
                        # ======================================

                        "primary_catalyst_materiality": {
                            "type": "string",
                            "enum": [
                                "HIGH",
                                "MEDIUM",
                                "LOW",
                                "NONE"
                            ]
                        },

                        "primary_catalyst_directness": {
                            "type": "string",
                            "enum": [
                                "DIRECT",
                                "INDIRECT",
                                "NONE"
                            ]
                        },

                        "independent_material_catalyst_count": {
                            "type": "integer"
                        },

                        "contradictory_catalyst_materiality": {
                            "type": "string",
                            "enum": [
                                "HIGH",
                                "MEDIUM",
                                "LOW",
                                "NONE"
                            ]
                        },

                        "supports_technical_setup": {
                            "type": "boolean"
                        },

                        "summary": {
                            "type": "string"
                        },

                        "main_catalyst": {
                            "type": "string"
                        },

                        "main_risk": {
                            "type": "string"
                        }
                    },

                    "required": [
                        "ticker",
                        "catalyst_direction",
                        "catalyst_strength",
                        "primary_catalyst_materiality",
                        "primary_catalyst_directness",
                        "independent_material_catalyst_count",
                        "contradictory_catalyst_materiality",
                        "supports_technical_setup",
                        "summary",
                        "main_catalyst",
                        "main_risk"
                    ],

                    "additionalProperties": False
                }
            }
        }
    )

    # ==========================================
    # TOKEN USAGE
    # ==========================================

    token_usage = extract_token_usage(
        response
    )

    # ==========================================
    # CHECK WHETHER CLAUDE HIT OUTPUT LIMIT
    # ==========================================

    if response.stop_reason == "max_tokens":
        raise RuntimeError(
            f"{ticker}: Claude response was truncated "
            f"because max_tokens was reached."
        )

    # ==========================================
    # COLLECT CLAUDE TEXT RESPONSE
    # ==========================================

    response_text = "".join(
        block.text
        for block in response.content
        if block.type == "text"
    )

    # ==========================================
    # CONVERT JSON RESPONSE
    # ==========================================

    try:

        result = json.loads(
            response_text
        )

        # ==========================================
        # VALIDATE CLAUDE RESULT
        # ==========================================

        is_valid, validation_error = (
            validate_catalyst_result(
                result,
                ticker
            )
        )

        if not is_valid:

            print()
            print("=" * 60)

            print(
                f"INVALID CLAUDE RESPONSE "
                f"FOR {ticker}"
            )

            print("=" * 60)

            print(
                f"Reason: "
                f"{validation_error}"
            )

            print()

            print(
                response_text
            )

            print("=" * 60)

            # ==================================
            # RETRY EXACTLY ONCE
            # ==================================

            if retry_attempt == 0:
                print(
                    f"{ticker}: Retrying Claude "
                    f"catalyst analysis once..."
                )

                retry_result = (
                    analyze_candidate(
                        stock,
                        retry_attempt=1
                    )
                )

                retry_usage = (
                    retry_result.get(
                        "token_usage",
                        {}
                    )
                )

                retry_result[
                    "token_usage"
                ] = combine_token_usage(
                    token_usage,
                    retry_usage
                )

                retry_result[
                    "claude_attempts"
                ] = 2

                return retry_result

            # ==================================
            # SECOND ATTEMPT ALSO FAILED
            # ==================================

            raise RuntimeError(
                f"{ticker}: Claude catalyst "
                f"response failed validation "
                f"after retry: "
                f"{validation_error}"
            )

        # ==========================================
        # STABILIZE CATALYST STRENGTH
        # ==========================================

        result[
            "raw_catalyst_strength"
        ] = result[
            "catalyst_strength"
        ]

        result[
            "catalyst_strength"
        ] = (
            calculate_stable_catalyst_strength(
                result[
                    "primary_catalyst_materiality"
                ],
                result[
                    "primary_catalyst_directness"
                ],
                result[
                    "independent_material_catalyst_count"
                ]
            )
        )

        # ==========================================
        # CALCULATE CATALYST SCORE
        # ==========================================

        result[
            "catalyst_score"
        ] = (
            calculate_stable_catalyst_score(
                result[
                    "catalyst_strength"
                ]
            )
        )

        result[
            "token_usage"
        ] = token_usage

        result[
            "claude_attempts"
        ] = (
                retry_attempt
                + 1
        )

        # ==========================================
        # SAVE SUCCESSFUL RESULT TO CACHE
        # ==========================================

        result[
            "cache_hit"
        ] = False


        cache_result = dict(
            result
        )


        cache_result.pop(
            "token_usage",
            None
        )


        cache_result.pop(
            "claude_attempts",
            None
        )


        cache_result.pop(
            "cache_hit",
            None
        )


        catalyst_cache = load_catalyst_cache()


        catalyst_cache[
            cache_key
        ] = cache_result


        save_catalyst_cache(
            catalyst_cache
        )

        # ==========================================
        # CATALYST EVIDENCE DEBUG
        # ==========================================

        print(
            f"{ticker}: Evidence | "
            f"Materiality "
            f"{result['primary_catalyst_materiality']} | "
            f"Directness "
            f"{result['primary_catalyst_directness']} | "
            f"Independent "
            f"{result['independent_material_catalyst_count']} | "
            f"Contradictory "
            f"{result['contradictory_catalyst_materiality']} | "
            f"Raw Strength "
            f"{result['raw_catalyst_strength']} | "
            f"Stable Strength "
            f"{result['catalyst_strength']}"
        )

        return result

    except json.JSONDecodeError as e:

        print()
        print("=" * 60)
        print(
            f"RAW CLAUDE RESPONSE FOR {ticker}"
        )
        print("=" * 60)

        print(response_text)

        print("=" * 60)

        raise RuntimeError(
            f"{ticker}: Claude returned invalid JSON: {e}"
        )

def calculate_final_score(stock, catalyst):
    """
    Combine technical setup quality with Claude's catalyst analysis.

    Technical score is the base.
    Catalysts can boost or penalize the setup.
    """

    technical_score = stock["score"]

    catalyst_score = catalyst["catalyst_score"]

    catalyst_direction = catalyst[
        "catalyst_direction"
    ]

    catalyst_strength = catalyst[
        "catalyst_strength"
    ]

    supports_setup = catalyst[
        "supports_technical_setup"
    ]

    trend = stock["trend"]

    final_score = technical_score
    adjustment = 0

    # ==========================================
    # DETERMINE WHETHER CATALYST ALIGNS
    # ==========================================

    aligned = (
        trend == "BULLISH"
        and catalyst_direction == "BULLISH"
    ) or (
        trend == "BEARISH"
        and catalyst_direction == "BEARISH"
    )

    opposite = (
        trend == "BULLISH"
        and catalyst_direction == "BEARISH"
    ) or (
        trend == "BEARISH"
        and catalyst_direction == "BULLISH"
    )

    # ==========================================
    # ALIGNED CATALYST
    # ==========================================

    if (
            aligned
            and supports_setup
            and catalyst_strength
            in {
        "MODERATE",
        "STRONG"
    }
    ):

        # Only meaningful catalysts can
        # positively adjust the technical setup.
        #
        # WEAK and NONE catalysts receive
        # zero positive bonus.

        adjustment = round(
            catalyst_score * 0.15
        )

        final_score += adjustment

        setup_type = (
            "CATALYST-BACKED"
        )
    # ==========================================
    # CONTRADICTORY CATALYST
    # ==========================================

    elif (

            opposite

            and catalyst_strength

            in {

                "MODERATE",

                "STRONG"

            }

    ):

        # Strong contradictory news matters more
        # Maximum penalty = 20 points
        adjustment = -round(
            catalyst_score * 0.20
        )

        final_score += adjustment

        setup_type = "CATALYST CONFLICT"

    # ==========================================
    # MIXED CATALYST
    # ==========================================

    elif (

            catalyst_direction == "MIXED"

            and catalyst_strength

            in {

                "MODERATE",

                "STRONG"

            }

    ):

        if supports_setup:

            setup_type = "MIXED / SUPPORTIVE"

        else:

            adjustment = -5
            final_score += adjustment

            setup_type = "MIXED / CAUTION"

    # ==========================================
    # NEUTRAL / WEAK NEWS
    # ==========================================

    else:

        setup_type = "TECHNICAL-ONLY"

    raw_final_score = final_score

    # Keep score between 0 and 100
    final_score = max(
        0,
        min(final_score, 100)
    )

    return {
        "final_score": final_score,
        "raw_final_score": raw_final_score,
        "score_cap_applied": (
            raw_final_score != final_score
        ),
        "adjustment": adjustment,
        "setup_type": setup_type
    }

if __name__ == "__main__":

    test_stock = {
        "ticker": "MSFT",
        "trend": "BULLISH",
        "structure": "BULLISH PULLBACK",
        "score": 83,
        "price": 483.24,
        "rsi": 46.98,
        "atr_pct": 2.18,
        "relative_volume": 1.0,
        "relative_strength_5d": -1.09,
        "relative_strength_20d": 22.98,
        "distance_from_ema20": 1.5,
        "distance_to_resistance": 4.0,
        "distance_to_support": 10.0,
        "ema20_slope": 1.2,
        "ema50_slope": 2.0,

        "news": [
            {
                "title":
                    "2 Energy Stocks Riding the Data Center Power Crunch",

                "description":
                    "Constellation Energy signed a 20-year power deal with Microsoft.",

                "published_utc":
                    "2026-08-23T18:35:00Z",

                "publisher":
                    "The Motley Fool",

                "relevance_type":
                    "INDIRECT"
            }
        ]
    }

    try:

        result = analyze_candidate(
            test_stock
        )

        print()
        print(
            json.dumps(
                result,
                indent=2
            )
        )

    except anthropic.BadRequestError as e:

        print()
        print("=" * 60)
        print("ANTHROPIC BAD REQUEST")
        print("=" * 60)

        print("Status code:")
        print(e.status_code)

        print()
        print("Full error body:")
        print(
            json.dumps(
                e.body,
                indent=2
            )
        )
