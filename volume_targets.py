ACCEPTANCE_LEVEL_TYPES = {
    "POC",
    "HVN",
    "VAH",
    "VAL"
}

BULLISH_BREAKOUT_STRUCTURES = {
    "BREAKOUT CANDIDATE",
    "BULLISH BREAKOUT",
    "BREAKOUT - LOW VOLUME"
}

BEARISH_BREAKOUT_STRUCTURES = {
    "BREAKDOWN CANDIDATE",
    "BEARISH BREAKDOWN",
    "BREAKDOWN - LOW VOLUME"
}

ENTRY_RANGE_MIN_ATR_MULTIPLE = 0.20
ENTRY_RANGE_MAX_ATR_MULTIPLE = 0.50
ENTRY_RANGE_MAX_PRICE_PCT = 0.01
BREAKOUT_RANGE_ATR_MULTIPLE = 0.20
BREAKOUT_RANGE_MAX_PRICE_PCT = 0.005
STOP_BUFFER_ATR_MULTIPLE = 0.25


def get_profile_price_range(
    volume_result
):
    """
    Return the full price range represented by
    the available volume profiles.
    """

    profiles = volume_result.get(
        "profiles",
        {}
    ) or {}

    valid_profiles = [
        profile
        for profile in profiles.values()
        if (
            profile
            and profile.get("profile_low")
            is not None
            and profile.get("profile_high")
            is not None
        )
    ]

    if not valid_profiles:
        return None, None

    profile_low = min(
        float(profile["profile_low"])
        for profile in valid_profiles
    )

    profile_high = max(
        float(profile["profile_high"])
        for profile in valid_profiles
    )

    return profile_low, profile_high


def build_unavailable_entry_plan(
    direction,
    reason,
    method=None
):
    """
    Return an explicit no-entry result for the
    intended setup method.
    """

    if method is None:
        method = (
            "VOLUME_SUPPORT_RANGE"
            if direction == "BULLISH"
            else "VOLUME_REJECTION_RANGE"
            if direction == "BEARISH"
            else "VOLUME_RANGE"
        )

    return {
        "entry_method": method,
        "entry_range_status": reason,
        "entry_range_low": None,
        "entry_range_high": None,
        "entry_reference": None,
        "entry": None,
        "stop": None,
        "target_1": None,
        "target_2": None,
        "risk_per_share": None,
        "risk_pct": None,
        "reward_risk_1": None,
        "reward_risk_2": None,
        "entry_volume_zone": None,
        "entry_breakout_level": None
    }


def build_unavailable_target_validation(
    reason
):
    """
    Return an explicit report-only result when
    target paths cannot be evaluated.
    """

    return {
        "mode": "REPORT_ONLY",
        "overall_status": "INVALID",
        "coverage_status": "INVALID",
        "barrier_status": "UNASSESSED",
        "reason": reason,
        "extension_required": False,
        "extension_status": "NOT_REQUESTED",
        "extension_fetch_status": "NOT_REQUESTED",
        "extension_coverage_gain_targets": [],
        "profile_low": None,
        "profile_high": None,
        "targets": {}
    }


def _get_breakout_method(
    direction,
    structure
):
    if (
            direction == "BULLISH"
            and structure
            in BULLISH_BREAKOUT_STRUCTURES
    ):
        return "TECHNICAL_BREAKOUT_RANGE"

    if (
            direction == "BEARISH"
            and structure
            in BEARISH_BREAKOUT_STRUCTURES
    ):
        return "TECHNICAL_BREAKDOWN_RANGE"

    return None


def _build_breakout_entry_plan(
    stock,
    direction,
    atr,
    method
):
    """
    Convert the existing technical breakout or
    breakdown trigger into a tight confirmation
    range. The range never begins before the
    technical trigger.
    """

    try:
        breakout_level = float(
            stock.get("technical_entry")
        )

        stop = float(
            stock.get("technical_stop")
        )

    except (
        TypeError,
        ValueError
    ):
        return build_unavailable_entry_plan(
            direction,
            "MISSING_BREAKOUT_LEVELS",
            method=method
        )

    if breakout_level <= 0:
        return build_unavailable_entry_plan(
            direction,
            "INVALID_BREAKOUT_LEVEL",
            method=method
        )

    range_width = min(
        atr * BREAKOUT_RANGE_ATR_MULTIPLE,
        breakout_level
        * BREAKOUT_RANGE_MAX_PRICE_PCT
    )

    range_width = max(
        range_width,
        0.01
    )

    if direction == "BULLISH":
        range_low = breakout_level
        range_high = (
            breakout_level
            + range_width
        )
        entry_reference = range_high
        valid_stop = stop < entry_reference

    else:
        range_low = (
            breakout_level
            - range_width
        )
        range_high = breakout_level
        entry_reference = range_low
        valid_stop = stop > entry_reference

    entry_reference = round(
        entry_reference,
        2
    )

    stop = round(
        stop,
        2
    )

    if not valid_stop:
        return build_unavailable_entry_plan(
            direction,
            "NO_VALID_INVALIDATION_LEVEL",
            method=method
        )

    risk_per_share = abs(
        entry_reference - stop
    )

    if risk_per_share <= 0:
        return build_unavailable_entry_plan(
            direction,
            "INVALID_RISK_DISTANCE",
            method=method
        )

    if direction == "BULLISH":
        target_1 = (
            entry_reference
            + (risk_per_share * 1.5)
        )

        target_2 = (
            entry_reference
            + (risk_per_share * 2.5)
        )

    else:
        target_1 = (
            entry_reference
            - (risk_per_share * 1.5)
        )

        target_2 = (
            entry_reference
            - (risk_per_share * 2.5)
        )

    risk_pct = (
        risk_per_share
        / entry_reference
    ) * 100

    return {
        "entry_method": method,
        "entry_range_status": "VALIDATED",
        "entry_range_low": round(
            range_low,
            2
        ),
        "entry_range_high": round(
            range_high,
            2
        ),
        "entry_reference": entry_reference,
        "entry": entry_reference,
        "stop": stop,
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
        "reward_risk_2": 2.5,
        "entry_volume_zone": None,
        "entry_breakout_level": round(
            breakout_level,
            2
        )
    }


def build_entry_plan(
    stock,
    volume_result,
    missing_volume_reason=
        "VOLUME_PROFILE_UNAVAILABLE"
):
    """
    Build the entry range appropriate to the
    classified technical setup.

    Explicit breakout/breakdown structures use a
    tight technical confirmation range. Other
    structures use strong volume support or
    rejection.

    Bullish ranges must be at or below price so
    they can act as support. Bearish ranges must
    be at or above price so they can act as a
    rejection area.
    """

    direction = stock.get(
        "trend"
    )

    structure = stock.get(
        "structure"
    )

    breakout_method = _get_breakout_method(
        direction,
        structure
    )

    if direction not in {
        "BULLISH",
        "BEARISH"
    }:
        return build_unavailable_entry_plan(
            direction,
            "INVALID_DIRECTION"
        )

    try:
        price = float(
            stock.get("price")
        )

        atr = float(
            stock.get("atr")
        )

    except (
        TypeError,
        ValueError
    ):
        return build_unavailable_entry_plan(
            direction,
            "MISSING_PRICE_OR_ATR",
            method=breakout_method
        )

    if price <= 0 or atr <= 0:
        return build_unavailable_entry_plan(
            direction,
            "INVALID_PRICE_OR_ATR",
            method=breakout_method
        )

    if breakout_method is not None:
        return _build_breakout_entry_plan(
            stock,
            direction,
            atr,
            breakout_method
        )

    if not volume_result:
        return build_unavailable_entry_plan(
            direction,
            missing_volume_reason
        )

    clusters = volume_result.get(
        "confluence_clusters",
        []
    ) or []

    candidates = []

    for cluster in clusters:
        try:
            zone_low = float(
                cluster.get("low")
            )

            zone_high = float(
                cluster.get("high")
            )

            zone_center = float(
                cluster.get("center")
            )

        except (
            TypeError,
            ValueError
        ):
            continue

        level_types = set(
            cluster.get(
                "level_types",
                []
            )
        )

        if (
                cluster.get("strength")
                != "STRONG"
                or not (
                    level_types
                    & ACCEPTANCE_LEVEL_TYPES
                )
        ):
            continue

        if direction == "BULLISH":

            # The zone's accepted center must be
            # at or below price to qualify as
            # support, rather than overhead value.

            if zone_center > price:
                continue

            distance = max(
                price - zone_high,
                0
            )

        else:

            # The zone's accepted center must be
            # at or above price to qualify as a
            # bearish rejection area.

            if zone_center < price:
                continue

            distance = max(
                zone_low - price,
                0
            )

        candidates.append(
            (
                distance,
                abs(zone_center - price),
                cluster,
                zone_low,
                zone_high,
                zone_center
            )
        )

    if not candidates:
        reason = (
            "NO_STRONG_SUPPORT_ZONE"
            if direction == "BULLISH"
            else "NO_STRONG_REJECTION_ZONE"
        )

        return build_unavailable_entry_plan(
            direction,
            reason
        )

    (
        _,
        _,
        selected,
        raw_low,
        raw_high,
        center
    ) = min(
        candidates,
        key=lambda item: (
            item[0],
            item[1]
        )
    )

    raw_width = max(
        raw_high - raw_low,
        0
    )

    minimum_width = min(
        atr * ENTRY_RANGE_MIN_ATR_MULTIPLE,
        center * 0.005
    )

    maximum_width = min(
        atr * ENTRY_RANGE_MAX_ATR_MULTIPLE,
        center * ENTRY_RANGE_MAX_PRICE_PCT
    )

    range_width = min(
        max(
            raw_width,
            minimum_width
        ),
        maximum_width
    )

    range_low = center - (
        range_width / 2
    )

    range_high = center + (
        range_width / 2
    )

    technical_stop = stock.get(
        "technical_stop"
    )

    try:
        technical_stop = float(
            technical_stop
        )

    except (
        TypeError,
        ValueError
    ):
        technical_stop = None

    if direction == "BULLISH":
        entry_reference = range_high

        zone_stop = (
            range_low
            - (
                atr
                * STOP_BUFFER_ATR_MULTIPLE
            )
        )

        valid_stops = [
            stop
            for stop in (
                technical_stop,
                zone_stop
            )
            if (
                stop is not None
                and stop < entry_reference
            )
        ]

        stop = (
            min(valid_stops)
            if valid_stops
            else None
        )

    else:
        entry_reference = range_low

        zone_stop = (
            range_high
            + (
                atr
                * STOP_BUFFER_ATR_MULTIPLE
            )
        )

        valid_stops = [
            stop
            for stop in (
                technical_stop,
                zone_stop
            )
            if (
                stop is not None
                and stop > entry_reference
            )
        ]

        stop = (
            max(valid_stops)
            if valid_stops
            else None
        )

    if stop is None:
        return build_unavailable_entry_plan(
            direction,
            "NO_VALID_INVALIDATION_LEVEL"
        )

    # All displayed trade levels are cent-based.
    # Calculate risk and targets from those same
    # rounded references so the reported values
    # remain internally consistent.

    entry_reference = round(
        entry_reference,
        2
    )

    stop = round(
        stop,
        2
    )

    risk_per_share = abs(
        entry_reference - stop
    )

    if risk_per_share <= 0:
        return build_unavailable_entry_plan(
            direction,
            "INVALID_RISK_DISTANCE"
        )

    if direction == "BULLISH":
        target_1 = (
            entry_reference
            + (risk_per_share * 1.5)
        )

        target_2 = (
            entry_reference
            + (risk_per_share * 2.5)
        )

    else:
        target_1 = (
            entry_reference
            - (risk_per_share * 1.5)
        )

        target_2 = (
            entry_reference
            - (risk_per_share * 2.5)
        )

    risk_pct = (
        risk_per_share
        / entry_reference
    ) * 100

    return {
        "entry_method": (
            "VOLUME_SUPPORT_RANGE"
            if direction == "BULLISH"
            else "VOLUME_REJECTION_RANGE"
        ),
        "entry_range_status": "VALIDATED",
        "entry_range_low": round(
            range_low,
            2
        ),
        "entry_range_high": round(
            range_high,
            2
        ),
        "entry_reference": round(
            entry_reference,
            2
        ),
        "entry": round(
            entry_reference,
            2
        ),
        "stop": round(
            stop,
            2
        ),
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
        "reward_risk_2": 2.5,
        "entry_breakout_level": None,
        "entry_volume_zone": {
            "low": round(
                raw_low,
                2
            ),
            "high": round(
                raw_high,
                2
            ),
            "center": round(
                center,
                2
            ),
            "strength": selected.get(
                "strength"
            ),
            "timeframes": selected.get(
                "timeframes",
                []
            ),
            "level_types": selected.get(
                "level_types",
                []
            )
        }
    }


def calculate_entry_range_status(
    stock
):
    """
    Classify price relative to the selected
    support, rejection, breakout, or breakdown
    entry range.
    """

    try:
        price = float(
            stock.get("price")
        )

        range_low = float(
            stock.get("entry_range_low")
        )

        range_high = float(
            stock.get("entry_range_high")
        )

    except (
        TypeError,
        ValueError
    ):
        return {
            "entry_distance_pct": None,
            "entry_status": (
                stock.get(
                    "entry_range_status"
                )
                or "NO VALIDATED ENTRY RANGE"
            )
        }

    if range_low > range_high or price <= 0:
        return {
            "entry_distance_pct": None,
            "entry_status":
                "INVALID ENTRY RANGE"
        }

    direction = stock.get(
        "trend"
    )

    method = stock.get(
        "entry_method"
    )

    if range_low <= price <= range_high:
        distance_pct = 0.0

        if method == "TECHNICAL_BREAKOUT_RANGE":
            status = "IN BREAKOUT RANGE"

        elif method == "TECHNICAL_BREAKDOWN_RANGE":
            status = "IN BREAKDOWN RANGE"

        else:
            status = (
                "IN SUPPORT RANGE"
                if direction == "BULLISH"
                else "IN REJECTION RANGE"
                if direction == "BEARISH"
                else "IN ENTRY RANGE"
            )

    elif direction == "BULLISH":

        if price > range_high:
            distance_pct = (
                (price - range_high)
                / price
            ) * 100

            status = (
                "BREAKOUT RANGE PASSED"
                if method
                == "TECHNICAL_BREAKOUT_RANGE"
                else "WAITING FOR SUPPORT RETEST"
            )

        else:
            distance_pct = (
                (range_low - price)
                / price
            ) * 100

            status = (
                "WAITING FOR BREAKOUT"
                if method
                == "TECHNICAL_BREAKOUT_RANGE"
                else "SUPPORT RANGE FAILED"
            )

    elif direction == "BEARISH":

        if price < range_low:
            distance_pct = (
                (range_low - price)
                / price
            ) * 100

            status = (
                "BREAKDOWN RANGE PASSED"
                if method
                == "TECHNICAL_BREAKDOWN_RANGE"
                else "WAITING FOR REJECTION RETEST"
            )

        else:
            distance_pct = (
                (price - range_high)
                / price
            ) * 100

            status = (
                "WAITING FOR BREAKDOWN"
                if method
                == "TECHNICAL_BREAKDOWN_RANGE"
                else "REJECTION RANGE FAILED"
            )

    else:
        return {
            "entry_distance_pct": None,
            "entry_status": "UNKNOWN"
        }

    return {
        "entry_distance_pct": round(
            max(distance_pct, 0),
            2
        ),
        "entry_status": status
    }


def _same_zone(
    cluster,
    zone_low,
    zone_high,
    zone_center=None
):
    if zone_low is None or zone_high is None:
        return False

    try:
        exact_match = (
            abs(
                float(cluster.get("low"))
                - float(zone_low)
            ) <= 0.02
            and abs(
                float(cluster.get("high"))
                - float(zone_high)
            ) <= 0.02
        )

        if exact_match:
            return True

        if zone_center is None:
            return False

        cluster_low = float(
            cluster.get("low")
        )

        cluster_high = float(
            cluster.get("high")
        )

        cluster_center = float(
            cluster.get("center")
        )

        return (
            cluster_low
            <= float(zone_center)
            <= cluster_high
            or float(zone_low)
            <= cluster_center
            <= float(zone_high)
        )

    except (
        TypeError,
        ValueError
    ):
        return False


def _calculate_path_coverage(
    entry,
    target,
    profile_low,
    profile_high
):
    path_low = min(entry, target)
    path_high = max(entry, target)
    path_distance = path_high - path_low

    if (
            path_distance <= 0
            or profile_low is None
            or profile_high is None
    ):
        return 0.0

    covered_distance = max(
        0.0,
        min(path_high, profile_high)
        - max(path_low, profile_low)
    )

    return round(
        min(
            covered_distance
            / path_distance,
            1.0
        ) * 100,
        1
    )


def plan_target_profile_extension(
    stock,
    volume_result
):
    """
    Determine whether either target path extends
    beyond the base 20D/60D/120D profile range.
    """

    direction = stock.get(
        "trend"
    )

    try:
        entry = float(
            stock.get("entry_reference")
        )

    except (
        TypeError,
        ValueError
    ):
        entry = None

    profile_low, profile_high = (
        get_profile_price_range(
            volume_result
        )
    )

    targets = {}
    uncovered_targets = []

    for target_key, stock_key in (
        ("TARGET_1", "target_1"),
        ("TARGET_2", "target_2")
    ):
        try:
            target = float(
                stock.get(stock_key)
            )

        except (
            TypeError,
            ValueError
        ):
            target = None

        valid_direction = (
            direction == "BULLISH"
            and entry is not None
            and target is not None
            and target > entry
        ) or (
            direction == "BEARISH"
            and entry is not None
            and target is not None
            and target < entry
        )

        coverage_pct = (
            _calculate_path_coverage(
                entry,
                target,
                profile_low,
                profile_high
            )
            if valid_direction
            else 0.0
        )

        targets[target_key] = {
            "target": target,
            "valid_direction": valid_direction,
            "base_coverage_pct": coverage_pct
        }

        if valid_direction and coverage_pct < 100:
            uncovered_targets.append(
                target_key
            )

    if entry is None:
        reason = "NO_VALID_ENTRY_REFERENCE"

    elif not any(
        target["valid_direction"]
        for target in targets.values()
    ):
        reason = "NO_VALID_TARGET_PATH"

    elif uncovered_targets:
        reason = "TARGET_PATH_OUTSIDE_BASE_PROFILE"

    else:
        reason = "ALL_TARGET_PATHS_COVERED_BY_BASE"

    return {
        "required": bool(
            uncovered_targets
        ),
        "reason": reason,
        "base_profile_low": profile_low,
        "base_profile_high": profile_high,
        "uncovered_targets": uncovered_targets,
        "targets": targets
    }


def validate_target_paths(
    stock,
    volume_result,
    comparisons,
    validation_context=None
):
    """
    Validate Entry-to-T1 and Entry-to-T2
    independently using deterministic geometry.

    This result is report-only during the first
    rollout and does not change volume scoring.
    """

    direction = stock.get(
        "trend"
    )

    try:
        entry = float(
            stock.get("entry_reference")
        )

    except (
        TypeError,
        ValueError
    ):
        entry = None

    base_profile_low, base_profile_high = (
        get_profile_price_range(
            volume_result
        )
    )

    extension_plan = plan_target_profile_extension(
        stock,
        volume_result
    )

    validation_context = (
        validation_context
        or {}
    )

    context_available = (
        validation_context.get("status")
        == "AVAILABLE"
        and validation_context.get("profile_low")
        is not None
        and validation_context.get("profile_high")
        is not None
    )

    if context_available:
        profile_low = float(
            validation_context["profile_low"]
        )

        profile_high = float(
            validation_context["profile_high"]
        )

        clusters = validation_context.get(
            "validation_clusters",
            []
        ) or []

    else:
        profile_low = base_profile_low
        profile_high = base_profile_high

        clusters = volume_result.get(
            "confluence_clusters",
            []
        ) or []

    selected_entry_zone = stock.get(
        "entry_volume_zone"
    ) or {}

    entry_zone_low = selected_entry_zone.get(
        "low"
    )

    entry_zone_high = selected_entry_zone.get(
        "high"
    )

    entry_zone_center = selected_entry_zone.get(
        "center"
    )

    target_results = {}

    for target_key, stock_key in (
        ("TARGET_1", "target_1"),
        ("TARGET_2", "target_2")
    ):
        try:
            target = float(
                stock.get(stock_key)
            )

        except (
            TypeError,
            ValueError
        ):
            target = None

        result = {
            "entry": entry,
            "target": target,
            "status": "INVALID",
            "reason": "INVALID_TARGET_PATH",
            "base_coverage_pct": 0.0,
            "coverage_pct": 0.0,
            "coverage_source": "NONE",
            "coverage_status": "INVALID",
            "barrier_status": "UNASSESSED",
            "extension_status": "NOT_REQUIRED",
            "base_profile_low": base_profile_low,
            "base_profile_high": base_profile_high,
            "base_profile_boundary": None,
            "profile_low": profile_low,
            "profile_high": profile_high,
            "profile_boundary": None,
            "barrier_count": 0,
            "barriers": [],
            "nearest_barrier": None,
            "transition_zone_count": 0,
            "low_confidence_acceptance_count": 0
        }

        valid_direction = (
            direction == "BULLISH"
            and entry is not None
            and target is not None
            and target > entry
        ) or (
            direction == "BEARISH"
            and entry is not None
            and target is not None
            and target < entry
        )

        if not valid_direction:
            target_results[target_key] = result
            continue

        base_coverage_pct = _calculate_path_coverage(
            entry,
            target,
            base_profile_low,
            base_profile_high
        )

        result[
            "base_coverage_pct"
        ] = base_coverage_pct

        coverage_pct = _calculate_path_coverage(
            entry,
            target,
            profile_low,
            profile_high
        )

        result["coverage_pct"] = coverage_pct

        if coverage_pct >= 100:
            result["coverage_status"] = "FULLY_COVERED"
        elif coverage_pct > 0:
            result["coverage_status"] = "PARTIALLY_COVERED"
        else:
            result["coverage_status"] = "UNCOVERED"

        if base_coverage_pct >= 100:
            result["coverage_source"] = "BASE"

        elif (
                context_available
                and coverage_pct
                > base_coverage_pct
        ):
            result[
                "coverage_source"
            ] = "EXTENDED"

        elif base_coverage_pct > 0:
            result["coverage_source"] = "BASE"

        if base_coverage_pct < 100:
            context_status = validation_context.get(
                "status"
            )

            if context_available:
                result["extension_status"] = (
                    "APPLIED"
                    if coverage_pct
                    > base_coverage_pct
                    else "INSUFFICIENT"
                )

            elif context_status in {
                "INSUFFICIENT",
                "REJECTED"
            }:
                result["extension_status"] = (
                    "INSUFFICIENT"
                )

            elif context_status == "FAILED":
                result["extension_status"] = "FAILED"

            else:
                result["extension_status"] = "NOT_ATTEMPTED"

        target_comparison = comparisons.get(
            target_key,
            {}
        ) or {}

        result[
            "base_profile_boundary"
        ] = target_comparison.get(
            "profile_boundary"
        )

        if (
                profile_high is not None
                and target > profile_high
        ):
            result["profile_boundary"] = round(
                profile_high,
                2
            )

        elif (
                profile_low is not None
                and target < profile_low
        ):
            result["profile_boundary"] = round(
                profile_low,
                2
            )

        barriers = []
        transition_zone_count = 0
        low_confidence_acceptance_count = 0

        for cluster in clusters:
            try:
                cluster_low = float(
                    cluster.get("low")
                )

                cluster_high = float(
                    cluster.get("high")
                )

                cluster_center = float(
                    cluster.get("center")
                )

            except (
                TypeError,
                ValueError
            ):
                continue

            if _same_zone(
                cluster,
                entry_zone_low,
                entry_zone_high,
                entry_zone_center
            ):
                continue

            if direction == "BULLISH":
                in_path = (
                    cluster_high > entry
                    and cluster_low <= target
                )

            else:
                in_path = (
                    cluster_low < entry
                    and cluster_high >= target
                )

            if not in_path:
                continue

            level_types = set(
                cluster.get(
                    "level_types",
                    []
                )
            )

            if not (
                level_types
                & ACCEPTANCE_LEVEL_TYPES
            ):
                transition_zone_count += 1
                continue

            cluster_timeframes = set(
                cluster.get(
                    "timeframes",
                    []
                )
            )

            # A lone extended-timeframe POC/HVN
            # is useful context, but does not meet
            # the existing multi-timeframe barrier
            # standard.

            if len(cluster_timeframes) < 2:
                low_confidence_acceptance_count += 1
                continue

            barriers.append(
                {
                    "low": round(
                        cluster_low,
                        2
                    ),
                    "high": round(
                        cluster_high,
                        2
                    ),
                    "center": round(
                        cluster_center,
                        2
                    ),
                    "strength": cluster.get(
                        "strength"
                    ),
                    "timeframes": cluster.get(
                        "timeframes",
                        []
                    ),
                    "level_types": cluster.get(
                        "level_types",
                        []
                    ),
                    "profile_source": (
                        "MIXED"
                        if (
                            cluster_timeframes
                            & {"20D", "60D", "120D"}
                            and cluster_timeframes
                            - {"20D", "60D", "120D"}
                        )
                        else "EXTENDED"
                        if cluster_timeframes
                        - {"20D", "60D", "120D"}
                        else "BASE"
                    ),
                    "distance_from_entry_pct":
                        round(
                            abs(
                                cluster_center
                                - entry
                            )
                            / entry
                            * 100,
                            2
                        )
                }
            )

        barriers.sort(
            key=lambda barrier:
                barrier[
                    "distance_from_entry_pct"
                ]
        )

        result["barriers"] = barriers
        result["barrier_count"] = len(
            barriers
        )
        result["nearest_barrier"] = (
            barriers[0]
            if barriers
            else None
        )
        result[
            "transition_zone_count"
        ] = transition_zone_count

        result[
            "low_confidence_acceptance_count"
        ] = low_confidence_acceptance_count

        if barriers:
            result["barrier_status"] = "BARRIER"
            result["status"] = "BARRIER"
            result["reason"] = (
                "ACCEPTANCE_BARRIER_IN_PATH"
            )

        elif coverage_pct <= 0:
            result["barrier_status"] = "UNASSESSED"
            result["status"] = "UNVALIDATED"

            if result["extension_status"] == "FAILED":
                result["reason"] = (
                    "EXTENDED_HISTORY_UNAVAILABLE"
                )

            else:
                result["reason"] = (
                    "PATH_BEYOND_AVAILABLE_HISTORY"
                )

        elif coverage_pct < 100:
            result["barrier_status"] = "UNASSESSED"
            result[
                "status"
            ] = "PARTIALLY_VALIDATED"

            if result["extension_status"] == "FAILED":
                result["reason"] = (
                    "EXTENDED_HISTORY_UNAVAILABLE"
                )

            else:
                result["reason"] = (
                    "PATH_PARTIALLY_OUTSIDE_AVAILABLE_HISTORY"
                )

        elif (
                transition_zone_count > 0
                or low_confidence_acceptance_count > 0
        ):
            result["barrier_status"] = "MIXED"
            result["status"] = "MIXED"

            if low_confidence_acceptance_count > 0:
                result["reason"] = (
                    "LOW_CONFIDENCE_ACCEPTANCE_IN_PATH"
                )

            else:
                result["reason"] = (
                    "TRANSITION_STRUCTURE_IN_PATH"
                )

        else:
            result["barrier_status"] = "CLEAR"
            result["status"] = "CLEAR"

            result["reason"] = (
                "NO_ACCEPTANCE_BARRIER_IN_EXTENDED_PATH"
                if result["coverage_source"]
                == "EXTENDED"
                else "NO_ACCEPTANCE_BARRIER_IN_PATH"
            )

        target_results[target_key] = result

    statuses = {
        result["status"]
        for result in target_results.values()
    }

    if "BARRIER" in statuses:
        overall_status = "BARRIER"

    elif "INVALID" in statuses:
        overall_status = "INVALID"

    elif "UNVALIDATED" in statuses:
        overall_status = "UNVALIDATED"

    elif "PARTIALLY_VALIDATED" in statuses:
        overall_status = "PARTIALLY_VALIDATED"

    elif "MIXED" in statuses:
        overall_status = "MIXED"

    else:
        overall_status = "CLEAR"

    coverage_statuses = {
        result["coverage_status"]
        for result in target_results.values()
    }

    if "INVALID" in coverage_statuses:
        overall_coverage_status = "INVALID"
    elif "UNCOVERED" in coverage_statuses:
        overall_coverage_status = "UNCOVERED"
    elif "PARTIALLY_COVERED" in coverage_statuses:
        overall_coverage_status = "PARTIALLY_COVERED"
    else:
        overall_coverage_status = "FULLY_COVERED"

    barrier_statuses = {
        result["barrier_status"]
        for result in target_results.values()
    }

    if "BARRIER" in barrier_statuses:
        overall_barrier_status = "BARRIER"
    elif "UNASSESSED" in barrier_statuses:
        overall_barrier_status = "UNASSESSED"
    elif "MIXED" in barrier_statuses:
        overall_barrier_status = "MIXED"
    else:
        overall_barrier_status = "CLEAR"

    coverage_gain_targets = [
        target_name
        for target_name, result in target_results.items()
        if result["coverage_pct"] > result["base_coverage_pct"]
    ]

    return {
        "mode": "REPORT_ONLY",
        "overall_status": overall_status,
        "coverage_status": overall_coverage_status,
        "barrier_status": overall_barrier_status,
        "reason": None,
        "extension_required":
            extension_plan["required"],
        "extension_request_reason":
            extension_plan["reason"],
        "extension_status": (
            validation_context.get("status")
            or "NOT_REQUESTED"
        ),
        "extension_fetch_status": (
            validation_context.get("status")
            or "NOT_REQUESTED"
        ),
        "extension_coverage_gain_targets":
            coverage_gain_targets,
        "extension_reason":
            validation_context.get("reason"),
        "extension_sessions_requested":
            validation_context.get(
                "sessions_requested"
            ),
        "extension_sessions_available":
            validation_context.get(
                "sessions_available"
            ),
        "extension_sessions_used":
            validation_context.get(
                "sessions_used"
            ),
        "base_profile_low": base_profile_low,
        "base_profile_high": base_profile_high,
        "profile_low": profile_low,
        "profile_high": profile_high,
        "targets": target_results
    }
