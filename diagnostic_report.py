"""Human-readable report rendering, independent of live scanner execution."""

import textwrap
from datetime import datetime
from pathlib import Path

from config import ALPACA_HISTORY_DELAY_MINUTES
from reporting import build_candidate_summary_lines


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


def describe_market_regime_alignment(
    trade_direction,
    regime_result
):
    if (
        not isinstance(regime_result, dict)
        or regime_result.get("status")
        != "AVAILABLE"
    ):
        return "UNAVAILABLE"

    direction = str(
        trade_direction or ""
    ).upper()
    regime = str(
        regime_result.get("regime") or ""
    ).upper()

    if (
        direction not in {"BULLISH", "BEARISH"}
        or regime not in {"BULLISH", "BEARISH"}
    ):
        return "NEUTRAL"

    if direction == regime:
        return "ALIGNED"

    return "OPPOSED"


def format_score_diagnostics(stock):
    """Keep the console and saved report's score diagnostics identical."""
    diagnostics = stock.get("score_diagnostics") or {}
    return (
        "Score Caps: "
        f"Technical {'YES' if diagnostics.get('technical_cap_applied') else 'NO'} | "
        f"Catalyst-Adjusted {'YES' if diagnostics.get('final_cap_applied') else 'NO'} | "
        f"Trade Quality {'YES' if diagnostics.get('trade_quality_cap_applied') else 'NO'}",
        "Raw Score Path: "
        f"Technical Pre-Structure {diagnostics.get('technical_raw_before_structure', 'N/A')} | "
        f"Technical Pre-Final-Bounds {diagnostics.get('technical_before_final_bounds', 'N/A')} | "
        f"Catalyst-Adjusted {diagnostics.get('catalyst_adjusted_raw', 'N/A')} | "
        f"Trade Quality Before Regime {format_report_value(diagnostics.get('trade_quality_before_regime'))} | "
        f"Trade Quality {format_report_value(diagnostics.get('trade_quality_raw'))}"
    )


def format_history_warning(result):
    if not result or result.get("status") not in {"FAILED", "UNAVAILABLE"}:
        return None
    detail = (
        "Prior plan status unavailable."
        if result["status"] == "UNAVAILABLE"
        else "Lifecycle updates were not saved."
    )
    return f"Validation History: {result['status']} | {result.get('reason', 'UNKNOWN')} | {detail}"


def write_diagnostic_report(
    final_candidates,
    integrity_summary=None,
    lifecycle_updates=None,
    market_regime_result=None,
    lifecycle_result=None
):
    """Write full setup details and integrity diagnostics for the scan."""

    report_path = Path(
        __file__
    ).with_name(
        "diagnostic_report.txt"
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
            "OPTIONS SWING DIAGNOSTIC REPORT\n"
        )

        report.write(
            "=" * 88
            + "\n"
        )

        report.write(
            f"Generated: "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        )

        report_final_candidates = [
            stock for stock in final_candidates
            if stock.get("candidate_bucket") == "FINAL_OPTIONS"
        ]
        report_deferred_candidates = [
            stock for stock in final_candidates
            if stock.get("candidate_bucket") != "FINAL_OPTIONS"
        ]

        report.write(
            f"Evaluated Setups: {len(final_candidates)}\n"
        )
        report.write(
            "Final Option Candidates: "
            f"{len(report_final_candidates)}\n"
        )
        report.write(
            "Deferred / Excluded Setups: "
            f"{len(report_deferred_candidates)}\n"
        )

        report.write(
            f"Alpaca Basic | Historical data delayed at least {ALPACA_HISTORY_DELAY_MINUTES} minutes | "
            "Indicative option quotes for screening only (no live OPRA)\n"
        )
        report.write("\n" + "\n".join(build_candidate_summary_lines(final_candidates)) + "\n")

        report_regime = (
            market_regime_result
            or {}
        )
        report_regime_volatility = (
            report_regime.get(
                "volatility",
                {}
            )
        )
        report_regime_votes = ", ".join(
            f"{symbol}={details.get('vote', 'N/A')}"
            for symbol, details in (
                report_regime.get(
                    "benchmarks",
                    {}
                ).items()
            )
        )

        report.write("\nMARKET REGIME\n")
        report.write("-" * 40 + "\n")
        report.write(
            "Status: "
            f"{report_regime.get('status', 'UNAVAILABLE')} | "
            "Regime "
            f"{report_regime.get('regime', 'UNKNOWN')} | "
            "Confidence "
            f"{report_regime.get('confidence', 'NONE')}\n"
        )
        report.write(
            "Session: "
            f"{report_regime.get('as_of_session') or 'N/A'} | "
            "Ruleset v"
            f"{report_regime.get('ruleset_version', 'N/A')} | "
            "Source "
            f"{report_regime.get('source', 'N/A')}\n"
        )
        report.write(
            "Benchmark Votes: "
            f"{report_regime_votes or 'UNAVAILABLE'}\n"
        )
        report.write(
            "SPY Volatility: "
            f"{report_regime_volatility.get('context', 'UNKNOWN')} | "
            "ATR "
            f"{format_report_value(report_regime_volatility.get('atr_pct'))}% | "
            "Percentile "
            f"{format_report_value(report_regime_volatility.get('atr_percentile'), decimals=1)}\n"
        )

        if report_regime.get("reason"):
            report.write(
                "Reason: "
                f"{report_regime.get('reason')}\n"
            )

        report.write(
            "\n"
            + "=" * 88
            + "\n\n"
        )

        report.write("PRIOR ENTRY PLAN LIFECYCLE\n")
        report.write("-" * 40 + "\n")

        history_warning = format_history_warning(lifecycle_result)
        if history_warning:
            report.write(history_warning + "\n")

        for warning in (lifecycle_result or {}).get("warnings", []):
            report.write(f"Validation history warning | {warning}\n")

        if lifecycle_updates:
            for update in lifecycle_updates:
                report.write(
                    f"{update.get('ticker')} | "
                    f"Plan {update.get('plan_id')} | "
                    f"Generated {update.get('generated_session')} | "
                    f"Status {update.get('status')} | "
                    f"Entry {update.get('entry_date') or 'NOT_REACHED'} | "
                    f"Event {update.get('event_date') or 'NONE'}\n"
                )
        elif not history_warning:
            report.write("No prior plan status changes.\n")

        report.write("\n" + "=" * 88 + "\n\n")

        integrity_summary = (
            integrity_summary
            or {}
        )

        candidate_counts = (
            integrity_summary.get(
                "candidate_counts",
                {}
            )
        )

        daily_counts = (
            integrity_summary.get(
                "daily_counts",
                {}
            )
        )

        report.write(
            "DATA INTEGRITY SUMMARY\n"
        )

        report.write(
            "-" * 40
            + "\n"
        )

        report.write(
            "Overall: "
            f"{integrity_summary.get('status', 'UNKNOWN')} | "
            "Ruleset: v"
            f"{integrity_summary.get('ruleset_version', 'N/A')}\n"
        )

        report.write(
            "Scan As Of: "
            f"{integrity_summary.get('scan_as_of_utc', 'N/A')}\n"
        )

        report.write(
            "Stale Data Used In Scoring: "
            f"{'YES' if integrity_summary.get('stale_data_used') else 'NO'}\n"
        )

        report.write(
            "Evaluated Setups: "
            f"PASS {candidate_counts.get('PASS', 0)} | "
            "DEGRADED "
            f"{candidate_counts.get('DEGRADED', 0)} | "
            f"FAIL {candidate_counts.get('FAIL', 0)}\n"
        )

        report.write(
            "Daily Coverage: "
            f"Aligned {daily_counts.get('ALIGNED', 0)}/"
            f"{daily_counts.get('TOTAL', 0)} | "
            f"Rejected {daily_counts.get('REJECTED', 0)} | "
            "Unavailable "
            f"{daily_counts.get('UNAVAILABLE', 0)} | "
            f"Errors {daily_counts.get('ERROR', 0)}\n"
        )

        news_counts = integrity_summary.get(
            "news_counts",
            {}
        )

        report.write(
            "News Articles: "
            f"Retrieved {news_counts.get('RETRIEVED', 0)} | "
            f"Accepted {news_counts.get('ACCEPTED', 0)} | "
            f"Missing {news_counts.get('MISSING', 0)} | "
            f"Malformed {news_counts.get('MALFORMED', 0)} | "
            f"Future {news_counts.get('FUTURE', 0)} | "
            f"Stale {news_counts.get('STALE', 0)}\n"
        )

        quote_counts = integrity_summary.get(
            "option_quote_counts",
            {}
        )

        report.write(
            "Option Quotes: "
            f"Fresh {quote_counts.get('FRESH', 0)} | "
            f"Stale {quote_counts.get('STALE', 0)} | "
            f"Missing {quote_counts.get('MISSING', 0)} | "
            f"Malformed {quote_counts.get('MALFORMED', 0)} | "
            f"Future {quote_counts.get('FUTURE', 0)} | "
            "Session Mismatch "
            f"{quote_counts.get('SESSION_MISMATCH', 0)}\n"
        )

        open_interest_counts = integrity_summary.get(
            "open_interest_counts",
            {}
        )

        report.write(
            "Open Interest: "
            f"Fresh {open_interest_counts.get('FRESH', 0)} | "
            f"Stale {open_interest_counts.get('STALE', 0)} | "
            f"Missing {open_interest_counts.get('MISSING', 0)} | "
            f"Malformed {open_interest_counts.get('MALFORMED', 0)} | "
            f"Future {open_interest_counts.get('FUTURE', 0)} | "
            "Below Minimum "
            f"{open_interest_counts.get('BELOW_MINIMUM', 0)}\n"
        )

        oi_date_counts = integrity_summary.get(
            "open_interest_date_counts",
            {}
        )
        oi_age_counts = integrity_summary.get(
            "open_interest_age_session_counts",
            {}
        )

        report.write(
            "Open Interest Dates: "
            + (
                ", ".join(
                    f"{value}={count}"
                    for value, count in sorted(oi_date_counts.items())
                )
                or "NONE"
            )
            + "\n"
        )
        report.write(
            "Open Interest Age (Sessions): "
            + (
                ", ".join(
                    f"{value}={count}"
                    for value, count in sorted(oi_age_counts.items())
                )
                or "NONE"
            )
            + "\n"
        )

        option_volume_counts = integrity_summary.get(
            "daily_option_volume_counts",
            {}
        )

        report.write(
            "Daily Option Volume: "
            f"Fresh {option_volume_counts.get('FRESH', 0)} | "
            "Unavailable "
            f"{option_volume_counts.get('UNAVAILABLE', 0)} | "
            f"Stale {option_volume_counts.get('STALE', 0)} | "
            f"Malformed {option_volume_counts.get('MALFORMED', 0)} | "
            f"Future {option_volume_counts.get('FUTURE', 0)}\n"
        )

        earnings_counts = integrity_summary.get(
            "earnings_counts",
            {}
        )

        report.write(
            "Earnings Coverage: "
            f"Confirmed {earnings_counts.get('CONFIRMED', 0)} | "
            "Recent Event "
            f"{earnings_counts.get('RECENT_EVENT_CONFIRMED', 0)} | "
            "Unconfirmed "
            f"{earnings_counts.get('DATE_UNCONFIRMED', 0)} | "
            "Stale Calendar "
            f"{earnings_counts.get('STALE_CALENDAR', 0)} | "
            "Unavailable "
            f"{earnings_counts.get('CALENDAR_UNAVAILABLE', 0)} | "
            f"Other {earnings_counts.get('OTHER', 0)}\n"
        )

        for component_name, counts in (
            integrity_summary.get(
                "component_counts",
                {}
            ).items()
        ):
            report.write(
                f"{component_name.title()}: "
                f"PASS {counts.get('PASS', 0)} | "
                "DEGRADED "
                f"{counts.get('DEGRADED', 0)} | "
                f"FAIL {counts.get('FAIL', 0)}\n"
            )

        summary_reasons = (
            integrity_summary.get(
                "reason_codes",
                []
            )
        )

        report.write(
            "Reasons: "
            + (
                ", ".join(
                    summary_reasons
                )
                if summary_reasons
                else "NONE"
            )
            + "\n\n"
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
                "Candidate Bucket: "
                f"{stock.get('candidate_bucket', 'UNCLASSIFIED')}\n"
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

            actionability = stock.get(
                "actionability",
                {}
            ) or {}

            report.write(
                "Actionability: "
                f"{actionability.get('status', 'UNKNOWN')} | "
                f"{actionability.get('reason', 'UNAVAILABLE')}\n"
            )

            report.write(
                "Next Step: "
                f"{actionability.get('next_step', 'Run a fresh scan.')}\n"
            )

            action_warnings = actionability.get(
                "warnings",
                []
            )

            report.write(
                "Action Warnings: "
                + (
                    ", ".join(action_warnings)
                    if action_warnings
                    else "NONE"
                )
                + "\n"
            )

            report.write("\n")


            # ==================================
            # DATA INTEGRITY
            # ==================================

            candidate_integrity = stock.get(
                "data_integrity",
                {}
            ) or {}

            report.write(
                "DATA INTEGRITY\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            report.write(
                "Overall: "
                f"{candidate_integrity.get('status', 'UNKNOWN')} | "
                "Stale Data Used: "
                f"{'YES' if candidate_integrity.get('stale_data_used') else 'NO'}\n"
            )

            candidate_reasons = (
                candidate_integrity.get(
                    "reason_codes",
                    []
                )
            )

            report.write(
                "Reasons: "
                + (
                    ", ".join(
                        candidate_reasons
                    )
                    if candidate_reasons
                    else "NONE"
                )
                + "\n"
            )

            for component_name, component in (
                candidate_integrity.get(
                    "components",
                    {}
                ).items()
            ):
                report.write(
                    f"{component_name.title()}: "
                    f"{component.get('status', 'UNKNOWN')} | "
                    "Reason "
                    f"{component.get('reason_code') or 'NONE'} | "
                    "Used In Scoring "
                    f"{'YES' if component.get('used_in_scoring') else 'NO'}\n"
                )

            candidate_warnings = (
                candidate_integrity.get(
                    "warning_codes",
                    []
                )
            )

            if candidate_warnings:
                report.write(
                    "Warnings: "
                    + ", ".join(
                        candidate_warnings
                    )
                    + "\n"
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
                "Catalyst Analysis Status: "
                f"{catalyst.get('analysis_status', 'AVAILABLE')} | "
                "Cache Hit "
                f"{'YES' if catalyst.get('cache_hit') else 'NO'}\n"
            )

            if catalyst.get("failure_reason"):
                report.write(f"Catalyst unavailable | {catalyst['failure_reason']}\n")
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
                f"{volume.get('confidence', 'N/A')} | "
                "Claude Cache Hit "
                f"{'YES' if volume.get('cache_hit') else 'NO'}\n"
            )

            if not volume and stock.get("volume_metrics"):
                report.write(f"Python volume score {stock['volume_metrics']['volume_score']} (diagnostic only)\n")
            if stock.get("volume_analysis_skip_reason"):
                report.write(
                    "Claude Volume Status: SKIPPED | "
                    f"{stock.get('volume_analysis_skip_reason')}\n"
                )

            report.write(
                f"Volume Adjustment: "
                f"{stock.get('volume_adjustment', 0):+d}\n"
            )

            candidate_regime = (
                stock.get("market_regime")
                or {}
            )

            report.write(
                "Market Regime: "
                f"{candidate_regime.get('regime', 'UNKNOWN')} | "
                "Confidence "
                f"{candidate_regime.get('confidence', 'NONE')} | "
                "Alignment "
                f"{describe_market_regime_alignment(stock.get('trend'), candidate_regime)}\n"
            )

            report.write(
                "Market Regime Adjustment: "
                f"{stock.get('market_regime_adjustment', 0):+d}\n"
            )

            report.write(
                f"Trade Quality Score: "
                f"{format_report_value(stock.get('trade_quality'), decimals=1)}/100\n"
            )

            for diagnostic_line in format_score_diagnostics(stock):
                report.write(diagnostic_line + "\n")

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
                f"Entry Method: "
                f"{stock.get('entry_method', 'N/A')}\n"
            )

            if stock.get("entry_breakout_level") is not None:
                report.write(
                    "Breakout / Breakdown Level: "
                    f"${format_report_value(stock.get('entry_breakout_level'))}\n"
                )

            report.write(
                "Entry Range: "
                f"${format_report_value(stock.get('entry_range_low'))} - "
                f"${format_report_value(stock.get('entry_range_high'))}\n"
            )

            report.write(
                "Entry Reference (Risk): "
                f"${format_report_value(stock.get('entry_reference'))}\n"
            )

            report.write(
                f"Entry Status: "
                f"{stock.get('entry_status', 'N/A')}\n"
            )

            entry_lifecycle = stock.get(
                "entry_lifecycle",
                {}
            ) or {}

            report.write(
                "Entry Plan Lifecycle: "
                f"{entry_lifecycle.get('status', 'UNKNOWN')} | "
                "Generated Session "
                f"{entry_lifecycle.get('generated_session', 'N/A')} | "
                "Age "
                f"{entry_lifecycle.get('age_sessions', 'N/A')} sessions | "
                "Plan "
                f"{entry_lifecycle.get('plan_id', 'N/A')}\n"
            )

            prior_lifecycle = stock.get(
                "prior_plan_lifecycle",
                {}
            ) or {}

            if prior_lifecycle:
                report.write(
                    "Prior Plan Lifecycle: "
                    f"{prior_lifecycle.get('status', 'UNKNOWN')} | "
                    "Generated "
                    f"{prior_lifecycle.get('generated_session', 'N/A')} | "
                    "Entry "
                    f"{prior_lifecycle.get('entry_date') or 'NOT_REACHED'} | "
                    "Plan "
                    f"{prior_lifecycle.get('plan_id', 'N/A')}\n"
                )

            report.write(
                "Fresh Entry/Option Recheck Required: "
                f"{'YES' if entry_lifecycle.get('fresh_rescan_required', True) else 'NO'}\n"
            )

            report.write(
                f"Distance to Range: "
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
            # TARGET PATH VALIDATION
            # ==================================

            target_validation = stock.get(
                "volume_target_validation",
                {}
            ) or {}

            report.write(
                "VOLUME TARGET VALIDATION\n"
            )

            report.write(
                "-" * 40
                + "\n"
            )

            report.write(
                "Overall: "
                f"{target_validation.get('overall_status', 'INVALID')} | "
                "Coverage: "
                f"{target_validation.get('coverage_status', 'INVALID')} | "
                "Barriers: "
                f"{target_validation.get('barrier_status', 'UNASSESSED')} | "
                "Mode: "
                f"{target_validation.get('mode', 'REPORT_ONLY')}\n"
            )

            report.write(
                "Extended History Fetch: "
                f"{target_validation.get('extension_fetch_status', target_validation.get('extension_status', 'NOT_REQUESTED'))} | "
                "Sessions Used: "
                f"{target_validation.get('extension_sessions_used') or 'N/A'} | "
                "Coverage Gain: "
                f"{', '.join(target_validation.get('extension_coverage_gain_targets', [])) or 'NONE'} | "
                "Base Range: "
                f"${format_report_value(target_validation.get('base_profile_low'))}-"
                f"${format_report_value(target_validation.get('base_profile_high'))} | "
                "Validation Range: "
                f"${format_report_value(target_validation.get('profile_low'))}-"
                f"${format_report_value(target_validation.get('profile_high'))}\n"
            )

            validation_reason = (
                target_validation.get("reason")
            )

            if validation_reason:
                report.write(
                    f"Reason: {validation_reason}\n"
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
                    report.write(
                        f"{target_name}: N/A\n"
                    )
                    continue

                report.write(
                    f"{target_name}: "
                    f"{target_result.get('status', 'INVALID')} | "
                    "Coverage Status "
                    f"{target_result.get('coverage_status', 'INVALID')} | "
                    "Barrier Status "
                    f"{target_result.get('barrier_status', 'UNASSESSED')} | "
                    "Coverage Base/Final "
                    f"{target_result.get('base_coverage_pct', 0)}%/"
                    f"{target_result.get('coverage_pct', 0)}% | "
                    "Source "
                    f"{target_result.get('coverage_source', 'NONE')} | "
                    "Extension "
                    f"{target_result.get('extension_status', 'NOT_REQUIRED')} | "
                    "Barriers "
                    f"{target_result.get('barrier_count', 0)} | "
                    "Reason "
                    f"{target_result.get('reason', 'N/A')}\n"
                )

                for barrier_number, barrier in enumerate(
                    target_result.get("barriers", []),
                    start=1
                ):
                    report.write(
                        f"   Barrier {barrier_number}: "
                        f"${format_report_value(barrier.get('low'))} - "
                        f"${format_report_value(barrier.get('high'))} | "
                        f"{barrier.get('strength', 'N/A')} | "
                        f"Source {barrier.get('profile_source', 'N/A')} | "
                        f"TF {', '.join(barrier.get('timeframes', [])) or 'N/A'} | "
                        f"Types {', '.join(barrier.get('level_types', [])) or 'N/A'}\n"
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

                earnings_data_status = stock.get(
                    "earnings_data_status",
                    "UNKNOWN"
                )

                if (
                        earnings_data_status
                        == "DATE_UNCONFIRMED"
                ):
                    earnings_date_text = (
                        "Unconfirmed in current "
                        "3-month calendar"
                    )

                elif (
                        earnings_data_status
                        == "CALENDAR_UNAVAILABLE"
                ):
                    earnings_date_text = (
                        "Calendar unavailable"
                    )

                elif (
                        earnings_data_status
                        == "STALE_CALENDAR"
                ):
                    earnings_date_text = (
                        "Calendar stale; date unavailable"
                    )

                else:
                    earnings_date_text = "Unknown"

                report.write(
                    "Earnings Date: "
                    f"{earnings_date_text}\n"
                )

            else:

                report.write(
                    f"Earnings Date: "
                    f"{earnings_date}\n"
                )

                earnings_day_label = (
                    "Days Since Earnings"
                    if stock.get("earnings_risk") == "POST_EVENT"
                    else "Days Until Earnings"
                )
                earnings_day_value = stock.get(
                    "days_until_earnings"
                )
                if stock.get("earnings_risk") == "POST_EVENT":
                    earnings_day_value = abs(earnings_day_value or 0)

                report.write(
                    f"{earnings_day_label}: "
                    f"{earnings_day_value}\n"
                )


            report.write(
                f"Earnings Risk: "
                f"{stock.get('earnings_risk', 'N/A')}\n"
            )

            report.write(
                f"Earnings Penalty: "
                f"-{stock.get('earnings_penalty', 0)}\n"
            )

            report.write(
                "Earnings Data: "
                f"{stock.get('earnings_data_status', 'UNKNOWN')} | "
                "Calendar: "
                f"{stock.get('earnings_calendar_status', 'UNKNOWN')}\n"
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

            report.write(
                "Calendar Fetched: "
                f"{calendar_fetched_at} | "
                "Age: "
                f"{calendar_age_text}m | "
                "Source: "
                f"{earnings_source}\n"
            )

            report.write(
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
                f"{stock.get('earnings_calendar_refresh_reason') or 'NONE'}\n"
            )

            report.write(
                "Calendar Continuity: "
                f"{stock.get('earnings_event_continuity_status') or 'UNKNOWN'} | "
                "Timing "
                f"{stock.get('earnings_event_timing') or 'UNKNOWN'} | "
                "Prior Confirmed "
                f"{stock.get('earnings_prior_confirmed_date') or 'NONE'} | "
                "Previous Date "
                f"{stock.get('earnings_previous_date') or 'NONE'} | "
                "Date Changed "
                f"{'YES' if stock.get('earnings_date_changed') else 'NO'}\n"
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

            daily_integrity = stock.get(
                "daily_integrity",
                {}
            ) or {}

            report.write(
                "Daily Session Alignment: "
                f"{daily_integrity.get('status', 'UNKNOWN')} | "
                f"{daily_integrity.get('aligned_session_count', 0)}/"
                f"{daily_integrity.get('expected_session_count', 0)} | "
                "From "
                f"{daily_integrity.get('first_validated_session', 'N/A')} | "
                "Through "
                f"{daily_integrity.get('actual_session', 'N/A')}\n"
            )

            rs_alignment = stock.get(
                "relative_strength_alignment",
                {}
            ) or {}

            report.write(
                "Relative-Strength Sessions: "
                f"{rs_alignment.get('status', 'UNKNOWN')} | "
                f"{rs_alignment.get('aligned_session_count', 0)} aligned | "
                f"{rs_alignment.get('first_aligned_session', 'N/A')} to "
                f"{rs_alignment.get('last_aligned_session', 'N/A')}\n"
            )

            option_freshness = stock.get(
                "option_freshness",
                {}
            ) or {}

            freshness_counts = (
                option_freshness.get(
                    "counts",
                    {}
                )
                or {}
            )

            report.write(
                "Option Data: "
                f"{option_freshness.get('status', 'UNKNOWN')} | "
                "Source: "
                f"{option_freshness.get('source', 'N/A')} | "
                "Reason: "
                f"{option_freshness.get('reason') or 'NONE'}\n"
            )

            report.write(
                "Quote Session: "
                f"{option_freshness.get('expected_session', 'N/A')} | "
                "Official Close: "
                f"{option_freshness.get('market_session_close', 'N/A')} | "
                "Chain Latest: "
                f"{option_freshness.get('chain_latest_timestamp', 'N/A')} | "
                "Close Lag: "
                f"{option_freshness.get('chain_close_lag_minutes', 'N/A')}m\n"
            )

            report.write(
                "Quote Counts: "
                f"Fresh {freshness_counts.get('FRESH', 0)} | "
                f"Stale {freshness_counts.get('STALE', 0)} | "
                f"Missing {freshness_counts.get('MISSING', 0)} | "
                f"Malformed {freshness_counts.get('MALFORMED', 0)} | "
                f"Future {freshness_counts.get('FUTURE', 0)} | "
                "Session Mismatch "
                f"{freshness_counts.get('SESSION_MISMATCH', 0)}\n\n"
            )

            liquidity = option_freshness.get(
                "liquidity",
                {}
            ) or {}
            oi_counts = liquidity.get(
                "open_interest_counts",
                {}
            ) or {}
            daily_volume_counts = liquidity.get(
                "daily_volume_counts",
                {}
            ) or {}

            report.write(
                "Liquidity Integrity: "
                f"{liquidity.get('status', 'UNKNOWN')} | "
                "Minimum OI "
                f"{liquidity.get('minimum_open_interest', 'N/A')} | "
                "Accepted OI Sessions "
                f"{', '.join(liquidity.get('acceptable_open_interest_sessions', [])) or 'N/A'}\n"
            )

            report.write(
                "Liquidity Counts: "
                f"OI Fresh {oi_counts.get('FRESH', 0)} | "
                f"OI Stale {oi_counts.get('STALE', 0)} | "
                f"OI Missing {oi_counts.get('MISSING', 0)} | "
                "OI Below Minimum "
                f"{oi_counts.get('BELOW_MINIMUM', 0)} | "
                "Daily Volume Fresh "
                f"{daily_volume_counts.get('FRESH', 0)} | "
                "Unavailable "
                f"{daily_volume_counts.get('UNAVAILABLE', 0)}\n"
            )

            oi_date_counts = liquidity.get(
                "open_interest_date_counts",
                {}
            ) or {}
            oi_age_counts = liquidity.get(
                "open_interest_age_session_counts",
                {}
            ) or {}

            report.write(
                "OI Provenance: Dates "
                + (
                    ", ".join(
                        f"{value}={count}"
                        for value, count in sorted(oi_date_counts.items())
                    )
                    or "NONE"
                )
                + " | Ages "
                + (
                    ", ".join(
                        f"{value} sessions={count}"
                        for value, count in sorted(oi_age_counts.items())
                    )
                    or "NONE"
                )
                + " | State "
                + str(liquidity.get("freshness_state", "UNKNOWN"))
                + "\n\n"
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
                        "OI Date/Freshness: "
                        f"{option.get('open_interest_date', 'N/A')}/"
                        f"{option.get('open_interest_freshness_status', 'N/A')} | "
                        f"Spread: "
                        f"{format_report_value(option.get('spread_percent'))}% | "
                        f"Bid/Ask: "
                        f"${format_report_value(option.get('bid'))}/"
                        f"${format_report_value(option.get('ask'))}\n"
                    )

                    report.write(
                        f"   Option Score: "
                        f"{option.get('option_score', 'N/A')}/100 | "
                        "Basis: "
                        f"{'+'.join(option.get('score_components_used', [])) or 'N/A'} | "
                        "Normalized: "
                        f"{'YES' if option.get('option_score_normalized') else 'NO'} | "
                        f"Earnings: "
                        f"{option.get('earnings_status', 'N/A')}\n"
                    )

                    report.write(
                        "   Daily Option Volume: "
                        f"{option.get('volume', 'N/A')} | "
                        f"Date {option.get('volume_date', 'N/A')} | "
                        "Freshness "
                        f"{option.get('daily_volume_freshness_status', 'N/A')} | "
                        "Used In Score "
                        f"{'YES' if option.get('daily_volume_used_in_score') else 'NO'}\n"
                    )

                    report.write(
                        "   Indicative Quote: "
                        f"{option.get('quote_timestamp', 'N/A')} | "
                        "Freshness: "
                        f"{option.get('quote_freshness_status', 'N/A')} | "
                        "Close Lag: "
                        f"{option.get('quote_close_lag_minutes', 'N/A')}m | "
                        "Chain Lag: "
                        f"{option.get('quote_lag_minutes', 'N/A')}m\n"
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
