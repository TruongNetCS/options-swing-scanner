import os
import json

from claude_usage import (
    extract_token_usage
)

from anthropic import Anthropic
from dotenv import load_dotenv


load_dotenv()


ANTHROPIC_API_KEY = os.getenv(
    "ANTHROPIC_API_KEY"
)


client = Anthropic(
    api_key=ANTHROPIC_API_KEY
)


# ==========================================
# STRUCTURED OUTPUT SCHEMA
# ==========================================

VOLUME_ANALYSIS_SCHEMA = {
    "type": "object",

    "properties": {

        "ticker": {
            "type": "string"
        },

        "confidence": {
            "type": "string",
            "enum": [
                "HIGH",
                "MODERATE",
                "LOW"
            ]
        },

        "summary": {
            "type": "string"
        },

        "entry_assessment": {
            "type": "string"
        },

        "main_volume_risk": {
            "type": "string"
        }
    },

    "required": [
        "ticker",
        "confidence",
        "summary",
        "entry_assessment",
        "main_volume_risk"
    ],

    "additionalProperties": False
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
            claude_comparisons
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

    if not ANTHROPIC_API_KEY:

        raise RuntimeError(
            "ANTHROPIC_API_KEY "
            "not found in .env"
        )

    entry_structure = (
        calculate_entry_structure(
            stock
        )
    )

    target_structure = (
        calculate_target_structure(
            stock
        )
    )

    payload = build_volume_payload(
        stock
    )

    if payload is None:

        raise RuntimeError(
            "No volume profile data "
            "available."
        )

    payload[
        "setup"
    ][
        "entry_structure"
    ] = entry_structure

    payload[
        "setup"
    ][
        "target_structure"
    ] = target_structure

    prompt_instructions = """
    You are interpreting higher-timeframe volume
    structure for an options swing trade.

    Python already calculated all numerical
    relationships and will calculate:
    - stop_structure
    - volume_score
    - volume_bias

    You classify ONLY:
    - confidence

    Python supplies:
    - setup.entry_structure
    - setup.target_structure

    Both are deterministic.

    Do NOT reclassify either one.

    Your written analysis must agree with both.

    Your entry_assessment must agree with the
    supplied setup.entry_structure.

    Use only supplied data. Do not invent levels,
    events, probabilities, or future movement.

    GEOMETRY
    ========

    reference_position is authoritative.

    REFERENCE ABOVE ZONE
    = reference price is above the zone.

    REFERENCE BELOW ZONE
    = reference price is below the zone.

    REFERENCE INSIDE ZONE
    = reference price is inside the zone.

    REFERENCE ABOVE PROFILE RANGE
    = reference is above the analyzed range.

    REFERENCE BELOW PROFILE RANGE
    = reference is below the analyzed range.

    Never reverse or recompute these relationships.


    VOLUME STRUCTURE
    ================

    POC, HVN, VAH, and VAL represent historical
    acceptance/value.

    LVN represents low acceptance / transition.

    LVN RULE
    ========

    LVN alone means low historical acceptance,
    thin volume, transition structure, or
    structural uncertainty.

    An LVN-only zone is NOT support, resistance,
    or an acceptance barrier.

    Never say or imply an LVN-only zone may
    support, resist, cap, block, obstruct,
    slow, or stall price.

    If LVN is combined with POC, HVN, VAH,
    or VAL, interpret the acceptance-bearing
    level normally.

    This rule applies to all written fields.

    Multi-timeframe confluence matters:
    3 timeframes > 2 timeframes.
    STRONG > MODERATE.
    Near entry matters more than distant structure.

    TARGET
    ======

    Allowed:
    CLEAR
    MIXED
    BARRIER
    UNVALIDATED

    CLEAR:
    No meaningful acceptance barrier obstructs
    the trade path.

    MIXED:
    Competing structure exists without a dominant
    acceptance barrier.

    BARRIER:
    A meaningful POC, HVN, VAH, VAL, or supported
    acceptance zone obstructs the trade path.

    UNVALIDATED:
    The important target path extends beyond the
    supplied profile range without a dominant
    in-range acceptance barrier.

    Outside-range targets are uncertainty, not
    negative evidence.

    Never classify an LVN alone as BARRIER.

    Do not double-count the immediate entry zone as
    a target barrier unless another meaningful
    obstacle exists farther along the path.


    CONFIDENCE
    ==========

    HIGH:
    Clear structure with strong multi-timeframe
    confirmation.

    MODERATE:
    Useful structure with some ambiguity.

    LOW:
    Important areas are outside the profile or
    structure is insufficient.

    Missing historical information lowers
    confidence; it is not negative evidence.


    OUTPUT
    ======

    Keep every written field concise.

    Summary, entry_assessment, and main_volume_risk
    must agree with entry_structure and
    target_structure.

    For target-path discussion, only call a zone an
    obstacle if it lies between entry and the target
    in the trade direction.

    A zone behind entry may provide context or
    support/resistance, but it is NOT a target-path
    barrier.

    Use cautious language and never imply certainty.

    """

    response = client.messages.create(

        model="claude-sonnet-5",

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

    # ==========================================
    # DETERMINISTIC ENTRY CLASSIFICATION
    # ==========================================

    result[
        "entry_structure"
    ] = entry_structure

    result[
        "target_structure"
    ] = target_structure

    # ==========================================
    # VALIDATE VOLUME SCORE
    # ==========================================

    # ==========================================
    # DETERMINISTIC VOLUME SCORE
    # ==========================================

    # ==========================================
    # DETERMINISTIC STOP CLASSIFICATION
    # ==========================================

    stop_structure = (
        calculate_stop_structure(
            stock
        )
    )

    result[
        "stop_structure"
    ] = stop_structure

    result[
        "target_structure"
    ] = target_structure

    # ==========================================
    # DETERMINISTIC VOLUME SCORE
    # ==========================================

    volume_scoring = (
        calculate_volume_score(

            result[
                "entry_structure"
            ],

            stop_structure,

            target_structure
        )
    )

    result[
        "volume_score"
    ] = volume_scoring[
        "volume_score"
    ]

    result[
        "volume_bias"
    ] = volume_scoring[
        "volume_bias"
    ]

    result[
        "token_usage"
    ] = token_usage

    return result