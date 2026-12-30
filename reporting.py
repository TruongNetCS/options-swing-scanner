import hashlib
import json
import math

from datetime import date, datetime

from volume_targets import calculate_entry_range_status


ENTRY_PLAN_MAX_AGE_SESSIONS = 5


def _normalize_session(value):
    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    if value is None:
        return None

    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _entry_plan_fingerprint(stock, generated_session):
    fields = {
        "ticker": stock.get("ticker"),
        "direction": stock.get("trend"),
        "method": stock.get("entry_method"),
        "entry_range_low": stock.get("entry_range_low"),
        "entry_range_high": stock.get("entry_range_high"),
        "entry_reference": stock.get("entry_reference"),
        "stop": stock.get("stop"),
        "target_1": stock.get("target_1"),
        "target_2": stock.get("target_2"),
        "generated_session": (
            generated_session.isoformat()
            if generated_session is not None
            else None
        )
    }

    canonical = json.dumps(
        fields,
        sort_keys=True,
        separators=(",", ":"),
        default=str
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()[:16]


def build_entry_lifecycle(
    stock,
    current_session,
    generated_session=None,
    session_dates=None,
    max_age_sessions=ENTRY_PLAN_MAX_AGE_SESSIONS
):
    """
    Describe the lifecycle of a generated entry plan.

    The result is report-only. It does not alter entry geometry,
    production scores, or option selection.
    """

    current_session = _normalize_session(current_session)
    generated_session = _normalize_session(
        generated_session
        or stock.get("entry_plan_generated_session")
        or current_session
    )

    normalized_sessions = sorted({
        normalized
        for normalized in (
            _normalize_session(value)
            for value in (session_dates or [])
        )
        if normalized is not None
    })

    if generated_session is None or current_session is None:
        age_sessions = None
    elif normalized_sessions:
        age_sessions = sum(
            generated_session < session <= current_session
            for session in normalized_sessions
        )
    else:
        age_sessions = max(
            (current_session - generated_session).days,
            0
        )

    entry_info = calculate_entry_range_status(stock)
    entry_status = entry_info["entry_status"]

    if stock.get("entry_range_status") != "VALIDATED":
        lifecycle_status = "INVALID"
    elif age_sessions is not None and age_sessions > max_age_sessions:
        lifecycle_status = "EXPIRED"
    elif "FAILED" in entry_status:
        lifecycle_status = "FAILED"
    elif "PASSED" in entry_status:
        lifecycle_status = "PASSED"
    elif entry_status.startswith("IN "):
        lifecycle_status = "ACTIVE"
    else:
        lifecycle_status = "VALID"

    return {
        "plan_id": _entry_plan_fingerprint(
            stock,
            generated_session
        ),
        "generated_session": (
            generated_session.isoformat()
            if generated_session is not None
            else None
        ),
        "current_session": (
            current_session.isoformat()
            if current_session is not None
            else None
        ),
        "age_sessions": age_sessions,
        "max_age_sessions": max_age_sessions,
        "status": lifecycle_status,
        "entry_status": entry_status,
        "entry_distance_pct": entry_info[
            "entry_distance_pct"
        ],
        "fresh_rescan_required": True,
        "rescan_reason": (
            "ENTRY_AND_OPTION_DATA_MUST_BE_REVALIDATED"
        )
    }


def _target_geometry_invalid(stock, target_key):
    try:
        entry = float(stock.get("entry_reference"))
        target = float(stock.get(target_key))
    except (TypeError, ValueError):
        return False

    if stock.get("trend") == "BULLISH":
        return target <= entry

    if stock.get("trend") == "BEARISH":
        return target >= entry

    return False


def build_candidate_actionability(stock):
    """
    Produce a deterministic, report-only next-step summary.

    This is deliberately advisory scanner state, not an execution
    recommendation.
    """

    lifecycle = stock.get("entry_lifecycle", {}) or {}
    integrity = stock.get("data_integrity", {}) or {}
    target_validation = (
        stock.get("volume_target_validation", {}) or {}
    )
    option_integrity = (
        integrity.get("components", {}).get("options", {})
        or {}
    )
    option_reason = option_integrity.get("reason_code")
    option_incomplete = option_reason in {
        "NO_OPTION_CONTRACTS_PASSED",
        "OPEN_INTEREST_REFRESH_PENDING"
    }
    prior_plan_lifecycle = (
        stock.get("prior_plan_lifecycle", {}) or {}
    )
    earnings_reason = (
        integrity.get("components", {}).get("earnings", {})
        or {}
    ).get("reason_code")

    warnings = []

    if integrity.get("status") == "DEGRADED":
        warnings.extend(integrity.get("reason_codes", []))

    warnings.extend(integrity.get("warning_codes", []))

    target_status = target_validation.get("overall_status")
    if target_status in {
        "BARRIER",
        "MIXED",
        "UNVALIDATED",
        "PARTIALLY_VALIDATED"
    }:
        warnings.append(f"TARGET_PATH_{target_status}")

    if _target_geometry_invalid(stock, "target_1"):
        warnings.append("TARGET_1_GEOMETRY_INVALID")

    lifecycle_status = lifecycle.get("status", "INVALID")
    integrity_status = integrity.get("status", "FAIL")
    earnings_risk = stock.get("earnings_risk", "UNKNOWN")

    if integrity_status == "FAIL":
        status = "EXCLUDE"
        reason = "DATA_INTEGRITY_FAILED"
        next_step = "Resolve integrity failures and run a new scan."
    elif earnings_risk in {"EXTREME", "POST_EVENT"}:
        status = "EXCLUDE"
        reason = (
            "POST_EARNINGS_COOLDOWN"
            if earnings_risk == "POST_EVENT"
            else "EARNINGS_IMMINENT"
        )
        next_step = "Wait until the earnings event risk is resolved."
    elif earnings_reason in {
        "EARNINGS_DATE_UNCONFIRMED", "EARNINGS_CALENDAR_STALE",
        "EARNINGS_CALENDAR_UNAVAILABLE", "EARNINGS_INTEGRITY_UNVERIFIED"
    }:
        status = "WAIT_FOR_EARNINGS_DATA"
        reason = earnings_reason
        next_step = (
            "Confirm the earnings date before treating the setup as complete."
        )
    elif lifecycle_status in {"INVALID", "FAILED", "EXPIRED"}:
        status = "REBUILD_PLAN"
        reason = f"ENTRY_PLAN_{lifecycle_status}"
        next_step = "Generate a new entry plan from fresh market data."
    elif lifecycle_status == "PASSED":
        status = "REBUILD_PLAN"
        reason = "ENTRY_RANGE_PASSED"
        next_step = "Do not chase; wait for a newly validated setup."
    elif "TARGET_1_GEOMETRY_INVALID" in warnings:
        status = "REBUILD_PLAN"
        reason = "TARGET_GEOMETRY_INVALID"
        next_step = "Recalculate entry, risk, and targets before review."
    elif option_incomplete:
        status = "WAIT_FOR_OPTION_DATA"
        reason = (
            "OPEN_INTEREST_REFRESH_PENDING"
            if option_reason == "OPEN_INTEREST_REFRESH_PENDING"
            else "NO_OPTION_CONTRACTS_PASSED"
        )
        next_step = (
            "Rerun after current option liquidity data is available."
        )
    elif prior_plan_lifecycle.get("status") == "ENTRY_RANGE_REACHED":
        status = "RECHECK_REQUIRED"
        reason = "PRIOR_PLAN_ENTRY_RANGE_REACHED"
        next_step = (
            "Refresh the entry plan and option chain before review."
        )
    elif lifecycle_status == "ACTIVE":
        status = "RECHECK_REQUIRED"
        reason = "PRICE_IN_ENTRY_RANGE"
        next_step = (
            "Refresh the scanner and option chain before using the setup."
        )
    else:
        status = "WATCH"
        reason = lifecycle.get("entry_status", "WAITING_FOR_ENTRY")
        next_step = (
            "Wait for the validated range and run a fresh confirmation scan."
        )

    return {
        "status": status,
        "reason": reason,
        "next_step": next_step,
        "warnings": list(dict.fromkeys(warnings))
    }


def get_summary_rank_score(stock):
    """Use the most complete score available for display ordering."""

    for key in ("trade_quality", "final_score", "score"):
        value = stock.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue

    return float("-inf")


def get_summary_grade(stock):
    """Return the grade that corresponds to the displayed final score."""

    if stock.get("trade_quality") is not None:
        return stock.get("trade_grade", "N/A")

    if "option_candidates" in stock:
        return "N/A"

    return stock.get("grade", "N/A")


def is_complete_option_candidate(stock):
    """Return True only for complete, reviewable options setups."""

    action_status = (
        stock.get("actionability", {}) or {}
    ).get("status")

    return bool(stock.get("option_candidates")) and action_status in {
        "WATCH",
        "RECHECK_REQUIRED"
    }


def get_candidate_bucket(stock):
    """Separate final option candidates from incomplete stock setups."""

    if is_complete_option_candidate(stock):
        return "FINAL_OPTIONS"

    if not stock.get("option_candidates"):
        return "OPTION_DATA_INCOMPLETE"

    return "DEFERRED_OR_EXCLUDED"


def format_scan_summary_row(stock):
    """Show only final trade quality and the current review action."""
    try:
        quality = float(stock.get("trade_quality"))
    except (TypeError, ValueError):
        quality = float("nan")
    quality_text = (
        f"{quality:.1f}/100 ({get_summary_grade(stock)})"
        if math.isfinite(quality)
        else "Not scored"
    )

    action = stock.get("actionability") or {}
    status = action.get("status", "UNRANKED")
    reason = action.get("reason") or ""
    if status == "WATCH":
        action_text = reason.replace("_", " ").capitalize() or "Watch; await confirmation"
    elif status == "RECHECK_REQUIRED":
        action_text = {
            "PRIOR_PLAN_ENTRY_RANGE_REACHED": "Recheck: prior entry reached",
            "PRICE_IN_ENTRY_RANGE": "Recheck: price in entry range"
        }.get(reason, "Recheck required")
    else:
        action_text = {
            "WAIT_FOR_EARNINGS_DATA": {
                "EARNINGS_CALENDAR_STALE": "Wait: earnings calendar stale",
                "EARNINGS_CALENDAR_UNAVAILABLE": "Wait: earnings calendar unavailable",
            }.get(reason, "Wait: earnings unconfirmed"),
            "WAIT_FOR_OPTION_DATA": "Wait: option data incomplete",
            "REBUILD_PLAN": "Rebuild entry plan",
            "EXCLUDE": "Excluded",
            "UNRANKED": "Not fully evaluated"
        }.get(status, status.replace("_", " ").capitalize())

    top = (stock.get("option_candidates") or [{}])[0]
    if top.get("option_score_normalized") and not top.get("daily_volume_used_in_score"):
        action_text += " | Daily option volume unavailable (normalized)"

    return (
        f"{stock.get('ticker', 'UNKNOWN'):6} | "
        f"{str(stock.get('trend') or 'UNKNOWN').capitalize():7} | "
        f"{quality_text} | {action_text}"
    )


def build_candidate_summary_lines(candidates):
    """Use the same concise candidate summary in terminal and saved reports."""
    ranked = sorted(candidates, key=get_summary_rank_score, reverse=True)
    final = []
    deferred = []
    for stock in ranked:
        bucket = stock.get("candidate_bucket") or get_candidate_bucket(stock)
        (final if bucket == "FINAL_OPTIONS" else deferred).append(stock)

    lines = ["CANDIDATE SUMMARY | Final trade-quality score (grade)"]
    for title, stocks in (
        ("Final option candidates", final),
        ("Deferred / incomplete", deferred)
    ):
        lines.append(f"{title} ({len(stocks)})")
        lines.extend(format_scan_summary_row(stock) for stock in stocks)
    lines.extend([
        "High scores are not entry signals; fresh confirmation is required.",
        "Entry levels, earnings risk, and target-path warnings are in the details."
    ])
    return lines
