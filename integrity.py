from datetime import (
    datetime,
    timezone
)

import math


INTEGRITY_RULESET_VERSION = 3

INTEGRITY_COMPONENTS = (
    "daily",
    "news",
    "options",
    "earnings",
    "volume",
    "market_regime"
)

INTEGRITY_STATUSES = (
    "PASS",
    "DEGRADED",
    "FAIL"
)


def format_utc_timestamp(
    value
):
    """
    Return a stable UTC timestamp for reports.
    """

    if value is None:
        return None

    if isinstance(value, datetime):

        if value.tzinfo is None:
            raise ValueError(
                "Integrity timestamps must be "
                "timezone-aware."
            )

        return value.astimezone(
            timezone.utc
        ).isoformat().replace(
            "+00:00",
            "Z"
        )

    return str(value)


def build_component(
    status,
    reason_code=None,
    used_in_scoring=False,
    stale_data_used=False,
    details=None,
    warning_codes=None
):
    """
    Build one normalized integrity component.
    """

    if status not in INTEGRITY_STATUSES:
        raise ValueError(
            "Invalid integrity status: "
            f"{status}"
        )

    return {
        "status": status,
        "reason_code": reason_code,
        "used_in_scoring": bool(
            used_in_scoring
        ),
        "stale_data_used": bool(
            stale_data_used
        ),
        "warning_codes": list(
            warning_codes
            or []
        ),
        "details": dict(
            details
            or {}
        )
    }


def evaluate_daily_integrity(
    stock
):
    evidence = stock.get(
        "daily_integrity",
        {}
    ) or {}

    expected_session = evidence.get(
        "expected_session"
    )

    actual_session = evidence.get(
        "actual_session"
    )

    aligned = (
        evidence.get("status") == "ALIGNED"
        and expected_session is not None
        and actual_session == expected_session
    )

    if aligned:
        status = "PASS"
        reason_code = None

    else:
        status = "FAIL"
        reason_code = (
            evidence.get("reason")
            or "DAILY_SESSION_UNVERIFIED"
        )

    return build_component(
        status,
        reason_code=reason_code,
        used_in_scoring=True,
        stale_data_used=(
            not aligned
            and stock.get("score") is not None
        ),
        details=evidence
    )


def evaluate_news_integrity(
    stock
):
    evidence = stock.get(
        "news_integrity",
        {}
    ) or {}

    counts = evidence.get(
        "counts",
        {}
    ) or {}

    accepted_count = counts.get(
        "ACCEPTED",
        0
    )

    rejected_count = sum(
        counts.get(reason, 0)
        for reason in (
            "MISSING",
            "MALFORMED",
            "FUTURE",
            "STALE"
        )
    )

    warning_codes = []

    if rejected_count > 0:
        warning_codes.append(
            "NEWS_ARTICLES_QUARANTINED"
        )

    if evidence.get("reason") in ("NEWS_API_FAILED", "NO_VALID_NEWS_ARTICLES"):
        status = "DEGRADED"
        reason_code = evidence["reason"]
    elif (
            evidence.get("status") == "FRESH"
            and accepted_count > 0
            and (
                (stock.get("catalyst_analysis") or {}).get(
                    "analysis_status"
                ) != "UNAVAILABLE"
            )
    ):
        status = "PASS"
        reason_code = None

    elif (
            (stock.get("catalyst_analysis") or {}).get(
                "analysis_status"
            ) == "UNAVAILABLE"
    ):
        status = "DEGRADED"
        reason_code = "CATALYST_ANALYSIS_UNAVAILABLE"

    elif evidence:
        status = "DEGRADED"
        reason_code = (
            evidence.get("reason")
            or "NO_VALID_NEWS_ARTICLES"
        )

    else:
        status = "FAIL"
        reason_code = (
            "NEWS_INTEGRITY_UNVERIFIED"
        )

    return build_component(
        status,
        reason_code=reason_code,
        used_in_scoring=(
            stock.get("catalyst_analysis")
            is not None
            and (
                (stock.get("catalyst_analysis") or {}).get(
                    "analysis_status"
                ) != "UNAVAILABLE"
            )
        ),
        stale_data_used=False,
        details=evidence,
        warning_codes=warning_codes
    )


def evaluate_option_integrity(
    stock
):
    evidence = stock.get(
        "option_freshness",
        {}
    ) or {}

    options = stock.get(
        "option_candidates",
        []
    ) or []

    freshness_counts = evidence.get(
        "counts",
        {}
    ) or {}

    rejected_quote_count = sum(
        freshness_counts.get(reason, 0)
        for reason in (
            "MISSING",
            "MALFORMED",
            "FUTURE",
            "SESSION_MISMATCH",
            "STALE"
        )
    )

    warning_codes = []

    if rejected_quote_count > 0:
        warning_codes.append(
            "OPTION_QUOTES_QUARANTINED"
        )

    nonfresh_options = [
        option
        for option in options
        if option.get(
            "quote_freshness_status"
        ) != "FRESH"
    ]

    nonfresh_open_interest = [
        option
        for option in options
        if option.get(
            "open_interest_freshness_status"
        ) != "FRESH"
    ]

    stale_volume_used = [
        option
        for option in options
        if option.get("daily_volume_used_in_score")
        and option.get(
            "daily_volume_freshness_status"
        ) != "FRESH"
    ]

    if any(
        option.get("daily_volume_freshness_status")
        == "UNAVAILABLE"
        for option in options
    ):
        warning_codes.append(
            "OPTION_VOLUME_UNAVAILABLE_SCORE_NORMALIZED"
        )

    if nonfresh_options:
        status = "FAIL"
        reason_code = "NONFRESH_OPTION_USED"
        stale_data_used = True

    elif nonfresh_open_interest:
        status = "FAIL"
        reason_code = "NONFRESH_OPEN_INTEREST_USED"
        stale_data_used = True

    elif stale_volume_used:
        status = "FAIL"
        reason_code = "NONFRESH_OPTION_VOLUME_USED"
        stale_data_used = True

    elif evidence.get("status") != "FRESH":
        status = "FAIL"
        reason_code = (
            evidence.get("reason")
            or "OPTION_CHAIN_UNVERIFIED"
        )
        stale_data_used = False

    elif not options:
        status = "DEGRADED"
        liquidity = evidence.get(
            "liquidity",
            {}
        ) or {}
        reason_code = (
            "OPEN_INTEREST_REFRESH_PENDING"
            if liquidity.get("freshness_state")
            == "OI_PROVIDER_UPDATE_PENDING"
            else "NO_OPTION_CONTRACTS_PASSED"
        )
        warning_codes.append(
            "NO_OPTION_CONTRACTS_PASSED"
        )
        stale_data_used = False

    else:
        status = "PASS"
        reason_code = None
        stale_data_used = False

    details = dict(
        evidence
    )

    details[
        "ranked_contract_count"
    ] = len(options)

    return build_component(
        status,
        reason_code=reason_code,
        used_in_scoring=bool(options),
        stale_data_used=stale_data_used,
        details=details,
        warning_codes=warning_codes
    )


def evaluate_earnings_integrity(
    stock
):
    data_status = stock.get(
        "earnings_data_status",
        "UNKNOWN"
    )

    calendar_status = stock.get(
        "earnings_calendar_status",
        "UNKNOWN"
    )

    fresh_calendar_statuses = {
        "LIVE",
        "FRESH",
        "FRESH_CACHE",
        "MEMORY_CACHE"
    }

    calendar_is_fresh = (
        calendar_status
        in fresh_calendar_statuses
    )

    earnings_event = stock.get(
        "earnings"
    )

    stale_data_used = (
        earnings_event is not None
        and not calendar_is_fresh
    )
    warning_codes = []

    if stock.get("earnings_date_changed"):
        warning_codes.append("EARNINGS_DATE_CHANGED")

    if data_status == "RECENT_EVENT_CONFIRMED":
        warning_codes.append("POST_EARNINGS_COOLDOWN")

    if stale_data_used:
        status = "FAIL"
        reason_code = "NONFRESH_EARNINGS_USED"

    elif (
            calendar_is_fresh
            and data_status in {
                "CONFIRMED",
                "RECENT_EVENT_CONFIRMED"
            }
    ):
        status = "PASS"
        reason_code = None

    elif data_status == "DATE_UNCONFIRMED":
        status = "DEGRADED"
        reason_code = (
            "EARNINGS_DATE_UNCONFIRMED"
        )

    elif data_status == "STALE_CALENDAR" or calendar_status == "STALE":
        status = "DEGRADED"
        reason_code = (
            "EARNINGS_CALENDAR_STALE"
        )

    elif data_status == "CALENDAR_UNAVAILABLE" or calendar_status == "UNAVAILABLE":
        status = "DEGRADED"
        reason_code = (
            "EARNINGS_CALENDAR_UNAVAILABLE"
        )

    else:
        status = "DEGRADED"
        reason_code = (
            "EARNINGS_INTEGRITY_UNVERIFIED"
        )

    details = {
        "data_status": data_status,
        "calendar_status": calendar_status,
        "source": stock.get(
            "earnings_source"
        ),
        "scan_as_of_utc": stock.get(
            "earnings_scan_as_of_utc"
        ),
        "fetched_at_utc": stock.get(
            "earnings_calendar_fetched_at"
        ),
        "age_minutes": stock.get(
            "earnings_calendar_age_minutes"
        ),
        "market_date": stock.get(
            "earnings_market_date"
        ),
        "cache_window": stock.get(
            "earnings_cache_window"
        ),
        "market_session_close": stock.get(
            "earnings_market_session_close"
        ),
        "cache_rejection_reason": stock.get(
            "earnings_cache_rejection_reason"
        ),
        "refresh_reason": stock.get(
            "earnings_calendar_refresh_reason"
        ),
        "prior_confirmed_earnings_date": stock.get(
            "earnings_prior_confirmed_date"
        ),
        "previous_earnings_date": stock.get(
            "earnings_previous_date"
        ),
        "earnings_date_changed": stock.get(
            "earnings_date_changed",
            False
        ),
        "event_continuity_status": stock.get(
            "earnings_event_continuity_status"
        ),
        "event_timing": stock.get(
            "earnings_event_timing"
        )
    }

    return build_component(
        status,
        reason_code=reason_code,
        used_in_scoring=(
            earnings_event is not None
        ),
        stale_data_used=stale_data_used,
        details=details,
        warning_codes=warning_codes
    )


def evaluate_volume_integrity(
    stock
):
    evidence = stock.get(
        "volume_integrity",
        {}
    ) or {}

    profile = stock.get(
        "volume_profile"
    )

    analysis = stock.get(
        "volume_analysis"
    )

    volume_is_fresh = (
        evidence.get("status") == "FRESH"
    )

    stale_data_used = (
        not volume_is_fresh
        and (
            profile is not None
            or analysis is not None
        )
    )

    if stale_data_used:
        status = "FAIL"
        reason_code = "NONFRESH_VOLUME_USED"

    elif not volume_is_fresh:
        status = "DEGRADED"
        reason_code = (
            evidence.get("reason")
            or "VOLUME_PROFILE_UNAVAILABLE"
        )

    elif profile is None:
        status = "FAIL"
        reason_code = (
            "VOLUME_PROFILE_MISSING_AFTER_VALIDATION"
        )

    elif (
        analysis is None
        and stock.get("volume_analysis_skip_reason")
        in {"ENTRY_PLAN_INVALID", "OPTION_DATA_INCOMPLETE"}
    ):
        status = "PASS"
        reason_code = None

    elif analysis is None:
        status = "DEGRADED"
        reason_code = (
            "VOLUME_INTERPRETATION_UNAVAILABLE"
        )

    else:
        status = "PASS"
        reason_code = None

    details = dict(
        evidence
    )

    details[
        "profile_available"
    ] = profile is not None

    details[
        "interpretation_available"
    ] = analysis is not None

    details[
        "interpretation_skip_reason"
    ] = stock.get("volume_analysis_skip_reason")

    return build_component(
        status,
        reason_code=reason_code,
        used_in_scoring=(
            analysis is not None
        ),
        stale_data_used=stale_data_used,
        details=details
    )


def evaluate_market_regime_integrity(
    stock
):
    evidence = stock.get(
        "market_regime",
        {}
    ) or {}
    regime_status = evidence.get(
        "status"
    )
    expected_session = (
        stock.get("daily_integrity", {})
        or {}
    ).get(
        "expected_session"
    ) or stock.get(
        "market_session_date"
    )
    actual_session = evidence.get(
        "as_of_session"
    )
    adjustment_value = stock.get(
        "market_regime_adjustment",
        0
    )

    try:
        adjustment = float(
            adjustment_value
        )
    except (TypeError, ValueError):
        adjustment = float("nan")

    adjustment_valid = (
        math.isfinite(adjustment)
        and abs(adjustment) <= 3
    )
    adjustment_applied = (
        adjustment_valid
        and adjustment != 0
    )
    session_aligned = (
        expected_session is not None
        and actual_session is not None
        and str(expected_session)
        == str(actual_session)
    )

    if (
        regime_status != "AVAILABLE"
        and adjustment_applied
    ):
        status = "FAIL"
        reason_code = (
            "NONFRESH_MARKET_REGIME_USED"
        )
        stale_data_used = True

    elif (
        regime_status == "AVAILABLE"
        and not adjustment_valid
    ):
        status = "FAIL"
        reason_code = (
            "INVALID_MARKET_REGIME_ADJUSTMENT"
        )
        stale_data_used = True

    elif (
        regime_status == "AVAILABLE"
        and not session_aligned
        and adjustment_applied
    ):
        status = "FAIL"
        reason_code = (
            "NONFRESH_MARKET_REGIME_USED"
        )
        stale_data_used = True

    elif regime_status != "AVAILABLE":
        status = "DEGRADED"
        reason_code = (
            evidence.get("reason")
            or "MARKET_REGIME_UNAVAILABLE"
        )
        stale_data_used = False

    elif not session_aligned:
        status = "DEGRADED"
        reason_code = (
            "REGIME_SESSION_MISMATCH"
        )
        stale_data_used = False

    else:
        status = "PASS"
        reason_code = None
        stale_data_used = False

    details = dict(evidence)
    details.update({
        "expected_session": (
            str(expected_session)
            if expected_session is not None
            else None
        ),
        "actual_session": actual_session,
        "adjustment": (
            adjustment
            if adjustment_valid
            else adjustment_value
        ),
        "adjustment_applied":
            adjustment_applied
    })

    return build_component(
        status,
        reason_code=reason_code,
        used_in_scoring=(
            regime_status == "AVAILABLE"
            and session_aligned
            and adjustment_valid
        ),
        stale_data_used=stale_data_used,
        details=details
    )


def build_candidate_integrity(
    stock
):
    """
    Build a deterministic trust summary for
    one ranked candidate without changing any
    production score.
    """

    components = {
        "daily": evaluate_daily_integrity(
            stock
        ),
        "news": evaluate_news_integrity(
            stock
        ),
        "options": evaluate_option_integrity(
            stock
        ),
        "earnings": evaluate_earnings_integrity(
            stock
        ),
        "volume": evaluate_volume_integrity(
            stock
        ),
        "market_regime": (
            evaluate_market_regime_integrity(
                stock
            )
        )
    }

    component_statuses = {
        component["status"]
        for component in components.values()
    }

    stale_data_used = any(
        component["stale_data_used"]
        for component in components.values()
    )

    if stale_data_used or "FAIL" in component_statuses:
        status = "FAIL"

    elif "DEGRADED" in component_statuses:
        status = "DEGRADED"

    else:
        status = "PASS"

    reason_codes = []
    warning_codes = []

    for component in components.values():
        reason_code = component.get(
            "reason_code"
        )

        if (
                reason_code
                and reason_code
                not in reason_codes
        ):
            reason_codes.append(
                reason_code
            )

        for warning_code in component.get(
            "warning_codes",
            []
        ):

            if warning_code not in warning_codes:
                warning_codes.append(
                    warning_code
                )

    return {
        "ruleset_version":
            INTEGRITY_RULESET_VERSION,
        "status": status,
        "stale_data_used":
            stale_data_used,
        "reason_codes": reason_codes,
        "warning_codes": warning_codes,
        "components": components
    }


def build_scan_integrity_summary(
    candidates,
    daily_records,
    scan_as_of_utc
):
    """
    Aggregate candidate integrity and daily
    scan coverage into one scan-wide summary.
    """

    candidate_counts = {
        status: 0
        for status in INTEGRITY_STATUSES
    }

    component_counts = {
        component_name: {
            status: 0
            for status in INTEGRITY_STATUSES
        }
        for component_name in INTEGRITY_COMPONENTS
    }

    stale_data_used_count = 0
    reason_codes = []

    news_counts = {
        "RETRIEVED": 0,
        "ACCEPTED": 0,
        "MISSING": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "STALE": 0
    }

    option_quote_counts = {
        "FRESH": 0,
        "MISSING": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "SESSION_MISMATCH": 0,
        "STALE": 0
    }

    open_interest_counts = {
        "FRESH": 0,
        "MISSING": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "STALE": 0,
        "BELOW_MINIMUM": 0
    }

    open_interest_date_counts = {}
    open_interest_age_session_counts = {}

    daily_option_volume_counts = {
        "FRESH": 0,
        "UNAVAILABLE": 0,
        "MALFORMED": 0,
        "FUTURE": 0,
        "STALE": 0
    }

    earnings_counts = {
        "CONFIRMED": 0,
        "RECENT_EVENT_CONFIRMED": 0,
        "DATE_UNCONFIRMED": 0,
        "STALE_CALENDAR": 0,
        "CALENDAR_UNAVAILABLE": 0,
        "OTHER": 0
    }

    for candidate in candidates:
        integrity = candidate.get(
            "data_integrity"
        )

        if integrity is None:
            integrity = build_candidate_integrity(
                candidate
            )

            candidate[
                "data_integrity"
            ] = integrity

        candidate_counts[
            integrity["status"]
        ] += 1

        if integrity.get(
            "stale_data_used"
        ):
            stale_data_used_count += 1

        for reason_code in integrity.get(
            "reason_codes",
            []
        ):

            if reason_code not in reason_codes:
                reason_codes.append(
                    reason_code
                )

        for component_name in INTEGRITY_COMPONENTS:
            component_status = (
                integrity[
                    "components"
                ][component_name]["status"]
            )

            component_counts[
                component_name
            ][component_status] += 1

        candidate_components = integrity[
            "components"
        ]

        candidate_news_counts = (
            candidate_components[
                "news"
            ]["details"].get(
                "counts",
                {}
            )
            or {}
        )

        for count_name in news_counts:
            news_counts[count_name] += (
                candidate_news_counts.get(
                    count_name,
                    0
                )
            )

        candidate_option_counts = (
            candidate_components[
                "options"
            ]["details"].get(
                "counts",
                {}
            )
            or {}
        )

        for count_name in option_quote_counts:
            option_quote_counts[count_name] += (
                candidate_option_counts.get(
                    count_name,
                    0
                )
            )

        candidate_liquidity = (
            candidate_components["options"]["details"]
            .get("liquidity", {})
            or {}
        )

        candidate_oi_counts = (
            candidate_liquidity.get(
                "open_interest_counts",
                {}
            )
            or {}
        )

        for count_name in open_interest_counts:
            open_interest_counts[count_name] += (
                candidate_oi_counts.get(count_name, 0)
            )

        for value, count in (
            candidate_liquidity.get(
                "open_interest_date_counts",
                {}
            ) or {}
        ).items():
            open_interest_date_counts[value] = (
                open_interest_date_counts.get(value, 0)
                + count
            )

        for value, count in (
            candidate_liquidity.get(
                "open_interest_age_session_counts",
                {}
            ) or {}
        ).items():
            open_interest_age_session_counts[value] = (
                open_interest_age_session_counts.get(value, 0)
                + count
            )

        candidate_volume_counts = (
            candidate_liquidity.get(
                "daily_volume_counts",
                {}
            )
            or {}
        )

        for count_name in daily_option_volume_counts:
            daily_option_volume_counts[count_name] += (
                candidate_volume_counts.get(count_name, 0)
            )

        earnings_data_status = (
            candidate_components[
                "earnings"
            ]["details"].get(
                "data_status"
            )
        )

        if earnings_data_status in earnings_counts:
            earnings_counts[
                earnings_data_status
            ] += 1

        else:
            earnings_counts["OTHER"] += 1

    daily_records = list(
        daily_records
        or []
    )

    daily_counts = {
        "TOTAL": len(daily_records),
        "ALIGNED": 0,
        "REJECTED": 0,
        "UNAVAILABLE": 0,
        "ERROR": 0
    }

    for record in daily_records:
        record_status = record.get(
            "status",
            "ERROR"
        )

        if record_status == "ALIGNED":
            daily_counts["ALIGNED"] += 1

        elif record_status == "UNAVAILABLE":
            daily_counts["UNAVAILABLE"] += 1

        elif record_status in {
            "REJECTED",
            "INVALID"
        }:
            daily_counts["REJECTED"] += 1

        else:
            daily_counts["ERROR"] += 1

    daily_problem_count = (
        daily_counts["REJECTED"]
        + daily_counts["UNAVAILABLE"]
        + daily_counts["ERROR"]
    )

    if not daily_records:
        status = "FAIL"
        reason_codes.append(
            "DAILY_SCAN_INTEGRITY_MISSING"
        )

    elif (
            stale_data_used_count > 0
            or candidate_counts["FAIL"] > 0
    ):
        status = "FAIL"

    elif (
            candidate_counts["DEGRADED"] > 0
            or daily_problem_count > 0
    ):
        status = "DEGRADED"

    else:
        status = "PASS"

    if (
            daily_problem_count > 0
            and "DAILY_INPUTS_REJECTED"
            not in reason_codes
    ):
        reason_codes.append(
            "DAILY_INPUTS_REJECTED"
        )

    return {
        "ruleset_version":
            INTEGRITY_RULESET_VERSION,
        "status": status,
        "scan_as_of_utc":
            format_utc_timestamp(
                scan_as_of_utc
            ),
        "stale_data_used":
            stale_data_used_count > 0,
        "stale_data_used_count":
            stale_data_used_count,
        "candidate_count":
            len(candidates),
        "candidate_counts":
            candidate_counts,
        "component_counts":
            component_counts,
        "news_counts":
            news_counts,
        "option_quote_counts":
            option_quote_counts,
        "open_interest_counts":
            open_interest_counts,
        "open_interest_date_counts":
            open_interest_date_counts,
        "open_interest_age_session_counts":
            open_interest_age_session_counts,
        "daily_option_volume_counts":
            daily_option_volume_counts,
        "earnings_counts":
            earnings_counts,
        "daily_counts":
            daily_counts,
        "reason_codes":
            reason_codes
    }
