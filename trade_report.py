"""Compact daily review. All decisions and scores come from the scanner."""
import math
import textwrap
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from reporting import format_scan_summary_row, get_summary_rank_score, is_complete_option_candidate


def _label(value):
    return str(value or "Unavailable").replace("_", " ").capitalize()


def _number(value, spec=".2f", prefix="", suffix=""):
    try:
        number = float(value)
    except (ValueError, TypeError):
        return "N/A"
    return f"{prefix}{number:{spec}}{suffix}" if math.isfinite(number) else "N/A"


def _price(value):
    return _number(value, prefix="$")


def _reward(stock, target):
    """Underlying reward in R from the validated reference, never option P&L."""
    try:
        direction = {"BULLISH": 1, "BEARISH": -1}[stock["trend"]]
        entry = float(stock["entry_reference"])
        risk = direction * (entry - float(stock["stop"]))
        reward = direction * (float(stock[target]) - entry)
    except (KeyError, TypeError, ValueError):
        return "N/A"
    if not (0 < risk < math.inf and reward > 0):
        return "N/A"
    return _number(reward / risk, suffix="R")


def _details(stock, rank):
    action = stock["actionability"]
    option = stock["option_candidates"][0]
    catalyst = stock.get("catalyst_analysis") or {}
    volume = stock.get("volume_analysis") or {}
    symbol = option.get("ticker") or ""
    kind = {"C": "CALL", "P": "PUT"}.get(symbol[-9:-8], "")
    lines = [
        "", "-" * 76,
        f"#{rank}  {stock['ticker']}  |  {_label(stock.get('structure'))}  |  "
        f"{'RECHECK' if action['status'] == 'RECHECK_REQUIRED' else 'WATCH'}",
        action.get("next_step") or "Fresh confirmation required.",
        "", "STOCK LEVELS",
        f"  Close {_price(stock.get('price'))}    Entry {_price(stock.get('entry_range_low'))}"
        f" to {_price(stock.get('entry_range_high'))}    Stop {_price(stock.get('stop'))}",
        f"  T1 {_price(stock.get('target_1'))} ({_reward(stock, 'target_1')})    "
        f"T2 {_price(stock.get('target_2'))} ({_reward(stock, 'target_2')})    "
        f"R measured from {_price(stock.get('entry_reference'))}",
        "", "TOP CONTRACT",
        f"  {option.get('expiration') or 'N/A'}  {_price(option.get('strike'))} {kind}  |  "
        f"{option.get('dte', 'N/A')} DTE  |  {symbol or 'N/A'}",
        f"  Bid / ask {_price(option.get('bid'))} / {_price(option.get('ask'))}    "
        f"Spread {_number(option.get('spread_percent'), suffix='%')}",
        f"  Delta {_number(option.get('delta'), '.3f')}    IV {_number(option.get('iv_percent'), suffix='%')}    "
        f"OI {_number(option.get('open_interest'), ',.0f')}    Volume {_number(option.get('volume'), ',.0f')}",
        f"  Earnings {stock.get('earnings_date') or 'unconfirmed'}  |  "
        f"{_label(option.get('earnings_status') or stock.get('earnings_risk'))}",
        "", "SETUP QUALITY  / 100",
        "  " + "    ".join(f"{label} {_number(score, 'g')}" for label, score in (
            ("Technical", stock.get("score")), ("Catalyst", catalyst.get("catalyst_score")),
            ("Volume", volume.get("volume_score")), ("Option", option.get("option_score")))),
    ]
    for label, detail in (
        ("Catalyst", catalyst.get("main_catalyst") or catalyst.get("summary") or catalyst.get("failure_reason")),
        ("Volume", volume.get("summary") or stock.get("volume_analysis_skip_reason")),
    ):
        lines.append(textwrap.fill(f"{label}  " + textwrap.shorten(str(detail or "Unavailable"), 140),
                                   width=76, subsequent_indent="    "))
    descriptions = {
        "OPTION_VOLUME_UNAVAILABLE_SCORE_NORMALIZED": "Daily option volume unavailable. Score normalized.",
        "TARGET_PATH_PARTIALLY_VALIDATED": "Historical volume covers only part of the target path.",
    }
    risks = [descriptions.get(code, _label(code)) for code in action.get("warnings", [])]
    risks.extend([catalyst.get("main_risk"), volume.get("main_volume_risk")])
    if any(risks):
        lines.extend(["", "RISKS"])
        for risk in filter(None, risks):
            lines.append(textwrap.fill(textwrap.shorten(str(risk), 140), width=76,
                                       initial_indent="  ! ", subsequent_indent="    "))
    return lines


def _blocked_row(stock):
    action = stock.get("actionability") or {}
    integrity = stock.get("data_integrity") or {}
    reasons = integrity.get("reason_codes") or []
    reason = action.get("reason")
    if reasons and reason in (None, "DATA_INTEGRITY_FAILED"):
        reason = reasons[0]
    reason = {"CHAIN_SESSION_MISMATCH": "Option quotes from a different session"}.get(reason, _label(reason))
    return f"{stock.get('ticker', '?'):6} | {_label(stock.get('trend')):7} | {reason}"


def render_trade_report(candidates, integrity_summary, market_regime, generated):
    groups = {"RECHECK": [], "WATCH": [], "DEFERRED": [], "EXCLUDED": []}
    for stock in candidates:
        status = (stock.get("actionability") or {}).get("status")
        if is_complete_option_candidate(stock):
            group = "WATCH" if status == "WATCH" else "RECHECK"
        else:
            group = "EXCLUDED" if status == "EXCLUDE" else "DEFERRED"
        groups[group].append(stock)

    qualified = []
    for group in ("RECHECK", "WATCH"):
        qualified.extend(sorted(groups[group], key=get_summary_rank_score, reverse=True))

    daily = integrity_summary.get("daily_counts") or {}
    session = market_regime.get("as_of_session") or next(
        (s["market_session_date"] for s in candidates if s.get("market_session_date")), "N/A")
    volatility = market_regime.get("volatility") or {}
    lines = [
        f"OPTIONS SWING SCANNER    {generated}    |    Stock session {session}",
        "=" * 76,
        f"Market {_label(market_regime.get('regime'))}    Confidence {_label(market_regime.get('confidence'))}"
        f"    Volatility {_label(volatility.get('context'))}",
        f"Integrity {integrity_summary.get('status', 'UNKNOWN')}    Scanned {daily.get('TOTAL', 'N/A')}"
        f"    Qualified {len(qualified)}",
        "    ".join(f"{key.title()} {len(rows)}" for key, rows in groups.items()),
    ]
    mismatch = (integrity_summary.get("option_quote_counts") or {}).get("SESSION_MISMATCH")
    if mismatch:
        dates = set()
        for stock in candidates:
            latest = (stock.get("option_freshness") or {}).get("chain_latest_timestamp")
            if latest:
                try:
                    stamp = datetime.fromisoformat(str(latest))
                    if stamp.tzinfo:
                        dates.add(str(stamp.astimezone(ZoneInfo("America/New_York")).date()))
                except ValueError:
                    continue
        lines.extend(["", f"{mismatch} option quotes rejected for session mismatch."])
        if dates:
            lines.append("Latest option quote dates (ET)  " + ", ".join(sorted(dates)))
    other = [_label(code) for code in integrity_summary.get("reason_codes", [])
             if not (mismatch and code == "CHAIN_SESSION_MISMATCH")]
    if other:
        lines.append("Data issues  " + ", ".join(other))
    if qualified:
        lines.extend(["", "WATCHLIST    Fresh confirmation required"])
        lines.extend(format_scan_summary_row(stock) for stock in qualified)
    else:
        lines.extend(["", "NO QUALIFIED CANDIDATES"])
    for group in ("DEFERRED", "EXCLUDED"):
        if groups[group]:
            lines.extend(["", group])
            lines.extend(_blocked_row(stock) for stock in groups[group])
    for rank, stock in enumerate(qualified, start=1):
        lines.extend(_details(stock, rank))
    lines.extend(["", "-" * 76, "Alpaca Basic | Indicative option quotes for screening only",
                  "Full details and validation history in diagnostic_report.txt"])
    return "\n".join(lines) + "\n"


def write_trade_report(final_candidates, integrity_summary=None, lifecycle_updates=None,
                       market_regime_result=None, lifecycle_result=None):
    text = render_trade_report(final_candidates, integrity_summary or {}, market_regime_result or {},
                               datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    with open(Path(__file__).with_name("trade_report.txt"), "w", encoding="utf-8") as report:
        report.write(text)
