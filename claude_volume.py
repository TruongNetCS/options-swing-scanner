import os
import json
import hashlib

from pathlib import Path

from scan_controls import record_usage, reserve_claude_call, ClaudeLimitReached
from claude_usage import (
    extract_token_usage
)

from claude_checks import volume_skip_reason
from volume_targets import calculate_entry_range_status
from anthropic import Anthropic
from dotenv import load_dotenv


load_dotenv()


ANTHROPIC_API_KEY = os.getenv(
    "ANTHROPIC_API_KEY"
)


client = Anthropic(
    api_key=ANTHROPIC_API_KEY
)


VOLUME_CACHE_FILE = Path(__file__).with_name(
    "volume_analysis_cache.json"
)
VOLUME_CACHE_VERSION = "2026-12-29-v2"
VOLUME_MODEL = "claude-sonnet-5"


def _zero_token_usage():
    return {
        "input_tokens": 0,
        "cache_creation_tokens": 0,
        "cache_read_tokens": 0,
        "total_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "total_tokens": 0
    }


def load_volume_cache():
    if not VOLUME_CACHE_FILE.exists():
        return {}

    try:
        with VOLUME_CACHE_FILE.open("r", encoding="utf-8") as file:
            cache = json.load(file)
        return cache if isinstance(cache, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_volume_cache(cache):
    """Best-effort atomic cache write; analysis survives cache failures."""

    temporary_file = VOLUME_CACHE_FILE.with_suffix(".tmp")

    try:
        with temporary_file.open("w", encoding="utf-8") as file:
            json.dump(cache, file, indent=2, ensure_ascii=False)
        temporary_file.replace(VOLUME_CACHE_FILE)
        return True
    except OSError:
        try:
            temporary_file.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def build_volume_cache_key(payload):
    fingerprint = {
        "cache_version": VOLUME_CACHE_VERSION,
        "model": VOLUME_MODEL,
        "payload": payload
    }
    canonical = json.dumps(
        fingerprint,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# Only Python describes live price and trigger facts. Claude selects the
# most relevant interpretation and risk from a bounded vocabulary.
VOLUME_INTERPRETATIONS = {
    "ACCEPTANCE": "Concentrated volume can encourage consolidation around a zone.",
    "TRANSITION": "Thin volume can allow faster movement between acceptance zones.",
    "CONFLUENCE": "Levels shared across timeframes may attract repeated tests.",
    "MIXED": "The profile offers limited directional confirmation."
}
VOLUME_RISKS = {
    "REJECTION": "Rejection at an acceptance zone could interrupt the move.",
    "BREAK_THROUGH": "A break through the reference zone could weaken the setup.",
    "STOP_PROXIMITY": "Rotation near the stop could trigger an early exit.",
    "COVERAGE": "Limited historical coverage leaves part of the target path uncertain.",
    "UNCERTAIN": "The available levels provide limited evidence about the main risk."
}

VOLUME_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string"},
        "confidence": {"type": "string", "enum": ["HIGH", "MODERATE", "LOW"]},
        "interpretation": {"type": "string", "enum": list(VOLUME_INTERPRETATIONS)},
        "risk": {"type": "string", "enum": list(VOLUME_RISKS)}
    },
    "required": ["ticker", "confidence", "interpretation", "risk"],
    "additionalProperties": False
}


def validate_volume_result(result, expected_ticker):
    if not isinstance(result, dict):
        return False, "response is not a JSON object"
    if result.get("ticker") != expected_ticker:
        return False, "ticker mismatch"
    if set(result) != set(VOLUME_ANALYSIS_SCHEMA["required"]):
        return False, "invalid volume fields"
    for key, field in VOLUME_ANALYSIS_SCHEMA["properties"].items():
        if "enum" in field and result[key] not in field["enum"]:
            return False, f"invalid {key}"
    return True, None


def calculate_volume_metrics(stock):
    entry = calculate_entry_structure(stock)
    stop = calculate_stop_structure(stock)
    target = calculate_target_structure(stock)
    return {
        "entry_structure": entry, "stop_structure": stop, "target_structure": target,
        **calculate_volume_score(entry, stop, target)
    }


def _finalize_volume_result(result, stock, metrics, token_usage, cache_hit):
    entry = calculate_entry_range_status(stock)
    risk = result["risk"]
    if (risk == "COVERAGE" and
            (stock.get("volume_target_validation") or {}).get("coverage_status") == "FULLY_COVERED"):
        risk = "UNCERTAIN"
    return {
        **result, **metrics,
        "summary": VOLUME_INTERPRETATIONS[result["interpretation"]],
        "entry_assessment": (
            f"{entry['entry_status']} | Close ${stock['price']:.2f} | "
            f"Range ${stock['entry_range_low']:.2f} to ${stock['entry_range_high']:.2f} | "
            f"Distance {entry['entry_distance_pct']:.2f}%"
        ),
        "main_volume_risk": VOLUME_RISKS[risk],
        "token_usage": token_usage, "cache_hit": cache_hit
    }


# ==========================================
# CONDENSE PROFILE DATA
# ==========================================

def build_volume_payload(
    stock
):
    """
    Build a decision-relevant Claude payload.

    Python retains the complete volume profile.

    Claude receives only:
    - profile boundaries / major value levels
    - trade-level relationships
    - volume zones relevant to entry, stop,
      or the target path
    """

    volume_result = stock.get(
        "volume_profile"
    )


    if not volume_result:

        return None


    # ==========================================
    # COMPACT PROFILE SUMMARY
    # ==========================================

    profiles = {}


    for timeframe, profile in (
        volume_result.get(
            "profiles",
            {}
        ).items()
    ):

        if not profile:

            continue


        compact_profile = {

            "low":
                profile.get(
                    "profile_low"
                ),

            "high":
                profile.get(
                    "profile_high"
                ),

            "poc":
                profile.get(
                    "poc"
                ),

            "vah":
                profile.get(
                    "vah"
                ),

            "val":
                profile.get(
                    "val"
                )
        }


        profiles[
            timeframe
        ] = {

            key: value

            for key, value
            in compact_profile.items()

            if value is not None
        }


    # ==========================================
    # RAW PYTHON VOLUME STRUCTURE
    # ==========================================

    raw_clusters = (
        volume_result.get(
            "confluence_clusters",
            []
        )
    )


    comparisons = stock.get(
        "volume_level_comparisons",
        {}
    )


    allowed_references = (
        "ENTRY",
        "STOP",
        "TARGET_1",
        "TARGET_2"
    )


    position_map = {

        "ZONE BELOW":
            "REFERENCE ABOVE ZONE",

        "ZONE ABOVE":
            "REFERENCE BELOW ZONE",

        "INSIDE ZONE":
            "REFERENCE INSIDE ZONE",

        "ABOVE PROFILE RANGE":
            "REFERENCE ABOVE PROFILE RANGE",

        "BELOW PROFILE RANGE":
            "REFERENCE BELOW PROFILE RANGE"
    }


    # ==========================================
    # MATCH COMPARISON TO CLUSTER TYPES
    # ==========================================

    def get_zone_level_types(
        comparison
    ):

        zone_center = comparison.get(
            "nearest_zone_center"
        )


        if zone_center is None:

            return []


        for cluster in raw_clusters:

            cluster_center = (
                cluster.get(
                    "center"
                )
            )


            if cluster_center is None:

                continue


            if abs(
                float(
                    cluster_center
                )
                - float(
                    zone_center
                )
            ) <= 0.02:

                return cluster.get(
                    "level_types",
                    []
                )


        return []


    # ==========================================
    # COMPACT TRADE-LEVEL RELATIONSHIPS
    # ==========================================

    claude_comparisons = {}

    reference_centers = {}


    for reference_name in (
        allowed_references
    ):

        comparison = comparisons.get(
            reference_name
        )


        if not comparison:

            continue


        location = comparison.get(
            "location"
        )


        reference_position = (
            position_map.get(
                location,
                location
            )
        )


        # ======================================
        # OUTSIDE PROFILE RANGE
        # ======================================

        if location in {
            "ABOVE PROFILE RANGE",
            "BELOW PROFILE RANGE"
        }:

            compact_comparison = {

                "price":
                    comparison.get(
                        "price"
                    ),

                "profile_boundary":
                    comparison.get(
                        "profile_boundary"
                    ),

                "boundary_distance_pct":
                    comparison.get(
                        "boundary_distance_pct"
                    ),

                "reference_position":
                    reference_position
            }


        # ======================================
        # NORMAL VOLUME ZONE
        # ======================================

        else:

            zone_center = (
                comparison.get(
                    "nearest_zone_center"
                )
            )


            if zone_center is not None:

                reference_centers[
                    reference_name
                ] = float(
                    zone_center
                )


            compact_comparison = {

                "price":
                    comparison.get(
                        "price"
                    ),

                "zone_low":
                    comparison.get(
                        "nearest_zone_low"
                    ),

                "zone_high":
                    comparison.get(
                        "nearest_zone_high"
                    ),

                "zone_strength":
                    comparison.get(
                        "zone_strength"
                    ),

                "zone_timeframes":
                    comparison.get(
                        "zone_timeframes",
                        []
                    ),

                "zone_level_types":
                    get_zone_level_types(
                        comparison
                    ),

                "proximity":
                    comparison.get(
                        "proximity"
                    ),

                "edge_distance_pct":
                    comparison.get(
                        "edge_distance_pct"
                    ),

                "reference_position":
                    reference_position
            }


        compact_comparison = {

            key: value

            for key, value
            in compact_comparison.items()

            if (
                value is not None
                and value != []
            )
        }


        claude_comparisons[
            reference_name
        ] = compact_comparison


    # ==========================================
    # DETERMINE TARGET PATH
    # ==========================================

    direction = stock.get(
        "trend"
    )


    entry = stock.get(
        "entry"
    )


    targets = []


    for target_name in (
        "target_1",
        "target_2"
    ):

        target_value = stock.get(
            target_name
        )


        if target_value is not None:

            targets.append(
                float(
                    target_value
                )
            )


    furthest_target = None


    if (
        entry is not None
        and targets
    ):

        entry = float(
            entry
        )


        if direction == "BULLISH":

            furthest_target = max(
                targets
            )

        elif direction == "BEARISH":

            furthest_target = min(
                targets
            )


    # ==========================================
    # IDENTIFY ENTRY'S OWN ZONE
    # ==========================================

    entry_comparison = comparisons.get(
        "ENTRY",
        {}
    )


    entry_zone_low = (
        entry_comparison.get(
            "nearest_zone_low"
        )
    )


    entry_zone_high = (
        entry_comparison.get(
            "nearest_zone_high"
        )
    )


    # ==========================================
    # ONLY SEND RELEVANT VOLUME ZONES
    # ==========================================

    relevant_clusters = []


    for cluster in raw_clusters:

        cluster_low = cluster.get(
            "low"
        )

        cluster_high = cluster.get(
            "high"
        )

        cluster_center = cluster.get(
            "center"
        )


        if (
            cluster_low is None
            or cluster_high is None
            or cluster_center is None
        ):

            continue


        cluster_low = float(
            cluster_low
        )

        cluster_high = float(
            cluster_high
        )

        cluster_center = float(
            cluster_center
        )


        roles = []


        # ======================================
        # NEAREST TO TRADE REFERENCE
        # ======================================

        for (
            reference_name,
            reference_center
        ) in reference_centers.items():

            if abs(
                cluster_center
                - reference_center
            ) <= 0.02:

                roles.append(
                    f"{reference_name}_NEAREST"
                )


        # ======================================
        # TARGET-PATH STRUCTURE
        # ======================================

        in_target_path = False


        if (
            entry is not None
            and furthest_target is not None
        ):

            if direction == "BULLISH":

                in_target_path = (
                    cluster_center > entry
                    and
                    cluster_low
                    <= furthest_target
                )


            elif direction == "BEARISH":

                in_target_path = (
                    cluster_center < entry
                    and
                    cluster_high
                    >= furthest_target
                )


        # ======================================
        # DO NOT DOUBLE-COUNT ENTRY ZONE
        # ======================================

        same_as_entry_zone = False


        if (
            entry_zone_low is not None
            and entry_zone_high is not None
        ):

            same_as_entry_zone = (
                abs(
                    cluster_low
                    - float(
                        entry_zone_low
                    )
                ) <= 0.02

                and

                abs(
                    cluster_high
                    - float(
                        entry_zone_high
                    )
                ) <= 0.02
            )


        if (
            in_target_path
            and not same_as_entry_zone
        ):

            roles.append(
                "TARGET_PATH"
            )


        # If the cluster has no direct relevance
        # to the trade, Claude does not need it.

        if not roles:

            continue


        relevant_clusters.append(
            {
                "low":
                    cluster_low,

                "high":
                    cluster_high,

                "strength":
                    cluster.get(
                        "strength"
                    ),

                "timeframes":
                    cluster.get(
                        "timeframes",
                        []
                    ),

                "level_types":
                    cluster.get(
                        "level_types",
                        []
                    ),

                "roles":
                    sorted(
                        set(
                            roles
                        )
                    )
            }
        )


    # ==========================================
    # FINAL CLAUDE PAYLOAD
    # ==========================================

    target_validation = stock.get(
        "volume_target_validation",
        {}
    ) or {}

    compact_target_results = {}

    for target_name, target_result in (
        target_validation.get(
            "targets",
            {}
        ).items()
    ):
        nearest_barrier = target_result.get(
            "nearest_barrier"
        )

        compact_target_results[target_name] = {
            "status": target_result.get(
                "status"
            ),
            "coverage_status": target_result.get(
                "coverage_status"
            ),
            "barrier_status": target_result.get(
                "barrier_status"
            ),
            "reason": target_result.get(
                "reason"
            ),
            "base_coverage_pct":
                target_result.get(
                    "base_coverage_pct"
                ),
            "coverage_pct": target_result.get(
                "coverage_pct"
            ),
            "coverage_source":
                target_result.get(
                    "coverage_source"
                ),
            "extension_status": target_result.get(
                "extension_status"
            ),
            "profile_boundary":
                target_result.get(
                    "profile_boundary"
                ),
            "barrier_count": target_result.get(
                "barrier_count"
            ),
            "nearest_barrier": nearest_barrier,
            "barriers": target_result.get(
                "barriers",
                []
            )
        }

    compact_target_validation = {
        "mode": target_validation.get(
            "mode"
        ),
        "overall_status": target_validation.get(
            "overall_status"
        ),
        "coverage_status": target_validation.get(
            "coverage_status"
        ),
        "barrier_status": target_validation.get(
            "barrier_status"
        ),
        "extension_status": target_validation.get(
            "extension_status"
        ),
        "extension_fetch_status": target_validation.get(
            "extension_fetch_status"
        ),
        "extension_coverage_gain_targets":
            target_validation.get(
                "extension_coverage_gain_targets",
                []
            ),
        "extension_sessions_used":
            target_validation.get(
                "extension_sessions_used"
            ),
        "base_profile_low": target_validation.get(
            "base_profile_low"
        ),
        "base_profile_high": target_validation.get(
            "base_profile_high"
        ),
        "profile_low": target_validation.get(
            "profile_low"
        ),
        "profile_high": target_validation.get(
            "profile_high"
        ),
        "targets": compact_target_results
    }

    payload = {

        "ticker":
            stock.get(
                "ticker"
            ),

        "setup": {

            "direction":
                direction,

            "structure":
                stock.get(
                    "structure"
                ),

            "price":
                stock.get(
                    "price"
                ),

            "entry":
                stock.get(
                    "entry"
                ),

            "entry_method":
                stock.get(
                    "entry_method"
                ),

            "entry_range_status":
                stock.get(
                    "entry_range_status"
                ),

            "entry_range_low":
                stock.get(
                    "entry_range_low"
                ),

            "entry_range_high":
                stock.get(
                    "entry_range_high"
                ),

            "entry_breakout_level":
                stock.get(
                    "entry_breakout_level"
                ),

            "stop":
                stock.get(
                    "stop"
                ),

            "target_1":
                stock.get(
                    "target_1"
                ),

            "target_2":
                stock.get(
                    "target_2"
                )
        },

        "profile_summary":
            profiles,

        "relevant_volume_zones":
            relevant_clusters,

        "reference_level_relationships":
            claude_comparisons,

        "target_validation":
            compact_target_validation
    }


    return payload

def calculate_entry_structure(
    stock
):
    """
    Deterministically classify entry placement
    relative to the nearest meaningful
    multi-timeframe acceptance zone.

    Python controls entry geometry and scoring.
    Claude does not classify the entry.
    """

    selected_entry_zone = stock.get(
        "entry_volume_zone"
    ) or {}

    if (
            stock.get("entry_range_status")
            == "VALIDATED"
            and selected_entry_zone.get("strength")
            == "STRONG"
    ):
        selected_timeframes = set(
            selected_entry_zone.get(
                "timeframes",
                []
            )
        )

        if len(selected_timeframes) >= 3:
            return "STRONGLY FAVORABLE"

        return "MILDLY FAVORABLE"

    comparisons = stock.get(
        "volume_level_comparisons",
        {}
    )


    entry_comparison = comparisons.get(
        "ENTRY"
    )


    if not entry_comparison:

        return "NEUTRAL"


    location = entry_comparison.get(
        "location"
    )


    direction = stock.get(
        "trend"
    )

    # ==========================================
    # REQUIRE REAL ACCEPTANCE STRUCTURE
    # ==========================================

    acceptance_types = {
        "POC",
        "HVN",
        "VAH",
        "VAL"
    }

    level_types = set(
        entry_comparison.get(
            "zone_level_types",
            []
        )
    )

    # LVN-only structure does not justify
    # a directional entry classification.

    if not (
            level_types
            & acceptance_types
    ):
        return "NEUTRAL"

    strength = entry_comparison.get(
        "zone_strength"
    )

    timeframes = set(
        entry_comparison.get(
            "zone_timeframes",
            []
        )
    )


    proximity = entry_comparison.get(
        "proximity"
    )


    # Reserve STRONGLY classifications for
    # immediate, strong, three-timeframe
    # confluence.

    strong_context = (
        strength == "STRONG"
        and len(timeframes) >= 3
        and proximity == "VERY CLOSE"
    )


    # ==========================================
    # INSIDE ACCEPTED VALUE
    # ==========================================

    if location == "INSIDE ZONE":

        if strong_context:

            return (
                "STRONGLY UNFAVORABLE"
            )

        return (
            "MILDLY UNFAVORABLE"
        )


    # ==========================================
    # BULLISH ENTRY
    # ==========================================

    if direction == "BULLISH":

        # ZONE BELOW means the entry itself
        # is ABOVE the zone.
        #
        # Acceptance structure is behind/below
        # the bullish entry.

        if location == "ZONE BELOW":

            if strong_context:

                return (
                    "STRONGLY FAVORABLE"
                )

            return (
                "MILDLY FAVORABLE"
            )


        # ZONE ABOVE means the entry remains
        # BELOW overhead acceptance.

        if location == "ZONE ABOVE":

            if strong_context:

                return (
                    "STRONGLY UNFAVORABLE"
                )

            return (
                "MILDLY UNFAVORABLE"
            )


    # ==========================================
    # BEARISH ENTRY
    # ==========================================

    if direction == "BEARISH":

        # ZONE ABOVE means the bearish entry
        # itself is BELOW the zone.
        #
        # Acceptance structure is behind/above
        # the bearish entry.

        if location == "ZONE ABOVE":

            if strong_context:

                return (
                    "STRONGLY FAVORABLE"
                )

            return (
                "MILDLY FAVORABLE"
            )


        # ZONE BELOW means the bearish entry
        # remains ABOVE acceptance that could
        # interfere with downside continuation.

        if location == "ZONE BELOW":

            if strong_context:

                return (
                    "STRONGLY UNFAVORABLE"
                )

            return (
                "MILDLY UNFAVORABLE"
            )


    # Entry outside the analyzed profile or
    # otherwise unsupported by mapped structure
    # is uncertainty, not directional evidence.

    return "NEUTRAL"

def calculate_stop_structure(
    stock
):
    """
    Deterministically classify stop placement
    using the nearest multi-timeframe volume
    confluence zone.

    Python controls geometry and scoring.
    Claude does not classify the stop.
    """

    comparisons = stock.get(
        "volume_level_comparisons",
        {}
    )


    stop_comparison = comparisons.get(
        "STOP"
    )


    if not stop_comparison:

        return "NEUTRAL"


    location = stop_comparison.get(
        "location"
    )

    direction = stock.get(
        "trend"
    )

    # ==========================================
    # REQUIRE REAL ACCEPTANCE STRUCTURE
    # ==========================================

    # An LVN by itself is a low-acceptance
    # transition area and should not qualify
    # as protective stop structure.

    acceptance_types = {
        "POC",
        "HVN",
        "VAH",
        "VAL"
    }

    level_types = set(
        stop_comparison.get(
            "zone_level_types",
            []
        )
    )

    has_acceptance_structure = bool(
        level_types
        & acceptance_types
    )

    if not has_acceptance_structure:
        return "NEUTRAL"


    # ==========================================
    # STOP INSIDE ACCEPTED VALUE
    # ==========================================

    if location == "INSIDE ZONE":

        return "AWKWARD"


    # ==========================================
    # BULLISH STOP
    # ==========================================

    if direction == "BULLISH":

        # ZONE ABOVE means:
        #
        # stop is BELOW the zone.
        #
        # That is the desired protective
        # configuration for a bullish trade.

        if location == "ZONE ABOVE":

            return "WELL POSITIONED"


        # ZONE BELOW means the stop itself is
        # still above the potential support
        # structure, so do not reward it.

        return "NEUTRAL"


    # ==========================================
    # BEARISH STOP
    # ==========================================

    if direction == "BEARISH":

        # ZONE BELOW means:
        #
        # stop is ABOVE the zone.
        #
        # That is the desired protective
        # configuration for a bearish trade.

        if location == "ZONE BELOW":

            return "WELL POSITIONED"


        # ZONE ABOVE means the stop remains
        # below potential resistance, so do
        # not reward it.

        return "NEUTRAL"


    return "NEUTRAL"

def calculate_target_structure(
    stock
):
    """
    Deterministically classify the target path.

    Priority:

    1. Real acceptance barrier
    2. Outside-profile uncertainty
    3. Non-barrier structure in path
    4. Clear path

    Python owns target classification and
    volume-score impact.
    """

    direction = stock.get(
        "trend"
    )


    entry = stock.get(
        "entry"
    )


    target_1 = stock.get(
        "target_1"
    )


    target_2 = stock.get(
        "target_2"
    )


    if (
        direction not in {
            "BULLISH",
            "BEARISH"
        }
        or entry is None
    ):

        return "MIXED"


    entry = float(
        entry
    )


    targets = []


    if target_1 is not None:

        targets.append(
            float(
                target_1
            )
        )


    if target_2 is not None:

        targets.append(
            float(
                target_2
            )
        )


    if not targets:

        return "MIXED"


    # ==========================================
    # FURTHEST TARGET
    # ==========================================

    if direction == "BULLISH":

        furthest_target = max(
            targets
        )

    else:

        furthest_target = min(
            targets
        )


    volume_result = stock.get(
        "volume_profile",
        {}
    )


    clusters = volume_result.get(
        "confluence_clusters",
        []
    )


    comparisons = stock.get(
        "volume_level_comparisons",
        {}
    )


    # ==========================================
    # IDENTIFY ENTRY ZONE
    # ==========================================

    entry_comparison = comparisons.get(
        "ENTRY",
        {}
    )


    entry_zone_low = (
        entry_comparison.get(
            "nearest_zone_low"
        )
    )


    entry_zone_high = (
        entry_comparison.get(
            "nearest_zone_high"
        )
    )


    acceptance_types = {
        "POC",
        "HVN",
        "VAH",
        "VAL"
    }


    valid_barrier_found = False

    non_barrier_structure_found = False


    # ==========================================
    # CHECK STRUCTURE IN TARGET PATH
    # ==========================================

    for cluster in clusters:

        cluster_low = cluster.get(
            "low"
        )


        cluster_high = cluster.get(
            "high"
        )


        cluster_center = cluster.get(
            "center"
        )


        if (
            cluster_low is None
            or cluster_high is None
            or cluster_center is None
        ):

            continue


        cluster_low = float(
            cluster_low
        )

        cluster_high = float(
            cluster_high
        )

        cluster_center = float(
            cluster_center
        )


        # ======================================
        # IS CLUSTER IN TRADE PATH?
        # ======================================

        if direction == "BULLISH":

            in_path = (
                cluster_center > entry
                and
                cluster_low
                <= furthest_target
            )

        else:

            in_path = (
                cluster_center < entry
                and
                cluster_high
                >= furthest_target
            )


        if not in_path:

            continue


        # ======================================
        # CHECK IF THIS IS ENTRY'S OWN ZONE
        # ======================================

        same_as_entry_zone = False


        if (
            entry_zone_low is not None
            and entry_zone_high is not None
        ):

            same_as_entry_zone = (
                abs(
                    cluster_low
                    - float(
                        entry_zone_low
                    )
                ) <= 0.02

                and

                abs(
                    cluster_high
                    - float(
                        entry_zone_high
                    )
                ) <= 0.02
            )


        # The immediate entry zone should not
        # receive a second BARRIER penalty.
        #
        # But its presence means the path is not
        # clean enough to earn CLEAR +6.

        if same_as_entry_zone:

            non_barrier_structure_found = True

            continue


        level_types = set(
            cluster.get(
                "level_types",
                []
            )
        )


        has_acceptance = bool(
            level_types
            & acceptance_types
        )


        # ======================================
        # REAL ACCEPTANCE BARRIER
        # ======================================

        if has_acceptance:

            valid_barrier_found = True

            break


        # ======================================
        # LVN-ONLY / TRANSITION STRUCTURE
        # ======================================

        # Not a barrier, but enough uncertainty
        # to prevent a positive CLEAR reward.

        non_barrier_structure_found = True


    # ==========================================
    # 1. BARRIER HAS HIGHEST PRECEDENCE
    # ==========================================

    if valid_barrier_found:

        return "BARRIER"


    # ==========================================
    # 2. OUTSIDE PROFILE = UNVALIDATED
    # ==========================================

    outside_locations = {
        "ABOVE PROFILE RANGE",
        "BELOW PROFILE RANGE"
    }


    for target_name in (
        "TARGET_1",
        "TARGET_2"
    ):

        comparison = comparisons.get(
            target_name,
            {}
        )


        if comparison.get(
            "location"
        ) in outside_locations:

            return "UNVALIDATED"


    # ==========================================
    # 3. STRUCTURE EXISTS, BUT NOT A BARRIER
    # ==========================================

    if non_barrier_structure_found:

        return "MIXED"


    # ==========================================
    # 4. CLEAN IN-RANGE PATH
    # ==========================================

    return "CLEAR"

def calculate_volume_score(
    entry_structure,
    stop_structure,
    target_structure
):
    """
    Deterministically calculate the volume
    profile score from Claude's categorical
    structural assessments.

    Claude interprets.
    Python scores.
    """

    entry_scores = {

        "STRONGLY FAVORABLE": 15,

        "MILDLY FAVORABLE": 8,

        "NEUTRAL": 0,

        "MILDLY UNFAVORABLE": -8,

        "STRONGLY UNFAVORABLE": -15
    }


    stop_scores = {

        "WELL POSITIONED": 7,

        "NEUTRAL": 0,

        "AWKWARD": -7
    }


    target_scores = {

        "CLEAR": 6,

        "MIXED": 0,

        "BARRIER": -8,

        # Outside-profile targets are
        # uncertainty, not negative evidence.
        "UNVALIDATED": 0
    }


    score = 60

    score += entry_scores.get(
        entry_structure,
        0
    )

    score += stop_scores.get(
        stop_structure,
        0
    )

    score += target_scores.get(
        target_structure,
        0
    )


    score = max(
        0,
        min(
            100,
            score
        )
    )


    if score >= 80:

        bias = (
            "STRONGLY SUPPORTIVE"
        )

    elif score >= 65:

        bias = (
            "SUPPORTIVE"
        )

    elif score >= 50:

        bias = (
            "NEUTRAL"
        )

    elif score >= 35:

        bias = (
            "CONFLICTING"
        )

    else:

        bias = (
            "STRONGLY CONFLICTING"
        )


    return {
        "volume_score": score,
        "volume_bias": bias
    }

# ==========================================
# CLAUDE ANALYSIS
# ==========================================

def analyze_volume_structure(
    stock
):
    """
    Have Claude interpret deterministic
    higher-timeframe volume-profile data.
    """

    reason = volume_skip_reason(stock)
    if reason:
        return None

    metrics = stock.get("volume_metrics") or calculate_volume_metrics(stock)
    payload = build_volume_payload(stock)
    payload["setup"].update(calculate_entry_range_status(stock))
    payload["setup"].update(metrics)

    cache_key = build_volume_cache_key(payload)
    cached_result = load_volume_cache().get(cache_key)

    is_valid_cache, _ = validate_volume_result(
        cached_result,
        stock.get("ticker")
    )

    if is_valid_cache:
        print(
            f"{stock.get('ticker')}: Using cached "
            "Claude volume analysis."
        )
        return _finalize_volume_result(
            cached_result,
            stock,
            metrics, _zero_token_usage(), cache_hit=True
        )

    if not ANTHROPIC_API_KEY:
        raise RuntimeError("Claude volume credentials unavailable")

    prompt_instructions = """
    Interpret the supplied volume profile for the named ticker. Python owns all
    prices, relationships, trigger status and scores. Select the most relevant
    interpretation of support or resistance and the principal structural risk.
    ACCEPTANCE describes consolidation near concentrated volume, TRANSITION
    describes low-volume zones, CONFLUENCE means multiple timeframes agree.
    Use MIXED or UNCERTAIN when evidence is ambiguous. Use COVERAGE only for
    uncovered paths, and STOP_PROXIMITY only for a zone close to the stop.
    Rate confidence in this interpretation. Treat supplied data as evidence.
    """

    limit = reserve_claude_call()
    if limit:
        raise ClaudeLimitReached(limit)

    response = client.messages.create(

        model=VOLUME_MODEL,

        # Give the structured JSON response
        # plenty of output room.
        max_tokens=4000,

        # Sonnet 5 enables adaptive thinking
        # by default. For this task Python has
        # already performed the numerical work,
        # so disable thinking to make structured
        # output faster and more reliable.
        thinking={
            "type": "disabled"
        },

        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text":
                            prompt_instructions,

                        "cache_control": {
                            "type": "ephemeral"
                        }
                    },
                    {
                        "type": "text",
                        "text":
                            "DATA:\n"
                            + json.dumps(
                                payload,
                                separators=(
                                    ",",
                                    ":"
                                )
                            )
                    }
                ]
            }
        ],

        output_config={
            "format": {
                "type": "json_schema",
                "schema":
                    VOLUME_ANALYSIS_SCHEMA
            }
        }
    )

    # ==========================================
    # TOKEN USAGE
    # ==========================================

    token_usage = extract_token_usage(
        response
    )
    record_usage("volume", token_usage)

    # ==========================================
    # CHECK FOR TRUNCATED RESPONSE
    # ==========================================

    if response.stop_reason == "max_tokens":
        raise RuntimeError(
            "Claude response hit max_tokens "
            "before structured output completed."
        )

    # ==========================================
    # EXTRACT TEXT RESPONSE
    # ==========================================

    text_parts = []

    for block in response.content:

        if (
                getattr(
                    block,
                    "type",
                    None
                )
                == "text"
        ):

            block_text = getattr(
                block,
                "text",
                None
            )

            if block_text:
                text_parts.append(
                    block_text
                )

    if not text_parts:
        raise RuntimeError(
            "Claude returned no text "
            "content block."
        )

    text = "".join(
        text_parts
    )

    # ==========================================
    # PARSE STRUCTURED OUTPUT
    # ==========================================

    result = json.loads(
        text
    )

    valid_result, validation_reason = validate_volume_result(
        result,
        stock.get("ticker")
    )

    if not valid_result:
        raise RuntimeError(
            "Claude volume response failed validation: "
            f"{validation_reason}"
        )

    cache = load_volume_cache()
    cache[cache_key] = {
        key: result[key]
        for key in VOLUME_ANALYSIS_SCHEMA["required"]
    }
    save_volume_cache(cache)

    return _finalize_volume_result(
        result,
        stock,
        metrics,
        token_usage,
        cache_hit=False
    )
