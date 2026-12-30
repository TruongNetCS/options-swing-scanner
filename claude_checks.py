"""Checks shared by the scanner and the Claude API entry points."""

import math
from numbers import Real
from datetime import datetime, timedelta, timezone

from catalysts import deduplicate_news_articles, parse_publication_time
from config import NEWS_LOOKBACK_DAYS
from market_data import DAILY_ALIGNMENT_LOOKBACK_SESSIONS
from volume_profile import PROFILE_PERIODS


def _finite(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _daily_problem(stock):
    daily = stock.get("daily_integrity") or {}
    relative = stock.get("relative_strength_alignment") or {}
    session = stock.get("market_session_date")
    if (not session or daily.get("status") != "ALIGNED"
            or str(daily.get("expected_session")) != str(session)
            or str(daily.get("actual_session")) != str(session)
            or (daily.get("aligned_session_count") or 0) < DAILY_ALIGNMENT_LOOKBACK_SESSIONS):
        return "DAILY_HISTORY_INCOMPLETE"
    if (relative.get("status") != "ALIGNED"
            or (relative.get("aligned_session_count") or 0) < 21
            or str(relative.get("last_aligned_session")) != str(session)):
        return "RELATIVE_STRENGTH_INCOMPLETE"
    if stock.get("trend") not in ("BULLISH", "BEARISH") or not stock.get("structure"):
        return "TECHNICAL_SETUP_INCOMPLETE"
    if not _finite(stock.get("price")) or stock["price"] <= 0:
        return "INVALID_PRICE"
    return None


def catalyst_skip_reason(stock):
    news = stock.get("news") or []
    evidence = stock.get("news_integrity") or {}
    if evidence.get("status") != "FRESH" or not news:
        return evidence.get("reason") or "NO_VALID_NEWS_ARTICLES"
    problem = _daily_problem(stock)
    if problem:
        return problem
    fields = ("score", "rsi", "atr_pct", "relative_volume", "relative_strength_5d",
              "relative_strength_20d", "distance_from_ema20", "distance_to_resistance",
              "distance_to_support", "ema20_slope", "ema50_slope")
    if (not all(_finite(stock.get(key)) for key in fields)
            or stock["atr_pct"] <= 0 or stock["relative_volume"] <= 0
            or not 0 <= stock["rsi"] <= 100):
        return "TECHNICAL_DATA_INCOMPLETE"

    now = datetime.now(timezone.utc)
    for article in news:
        if (not isinstance(article, dict) or not isinstance(article.get("title"), str)
                or not article["title"].strip() or not isinstance(article.get("description", ""), str)
                or not isinstance(article.get("publisher", ""), str)
                or article.get("relevance_type") not in ("DIRECT", "INDIRECT")):
            return "MALFORMED_NEWS"
        try:
            published = parse_publication_time(article.get("published_utc"))
        except (ValueError, OverflowError):
            return "MALFORMED_NEWS_TIMESTAMP"
        if not now - timedelta(days=NEWS_LOOKBACK_DAYS) <= published <= now:
            return "NEWS_OUTSIDE_LOOKBACK"
    if not any(item["relevance_type"] == "DIRECT" for item in news):
        if len(deduplicate_news_articles(news)) < 2:
            return "INSUFFICIENT_INDIRECT_NEWS"
    return None


def profile_problem(profile, session):
    if not isinstance(profile, dict) or str(profile.get("latest_session_date")) != str(session):
        return "VOLUME_SESSION_MISMATCH"
    if profile.get("session_complete") is not True:
        return "VOLUME_SESSION_INCOMPLETE"
    profiles = profile.get("profiles")
    if not isinstance(profiles, dict):
        return "VOLUME_HISTORY_INCOMPLETE"
    for days in PROFILE_PERIODS:
        window = profiles.get(f"{days}d") or {}
        if not isinstance(window, dict) or window.get("sessions") != days:
            return "VOLUME_HISTORY_INCOMPLETE"
        if not all(_finite(window.get(key)) for key in ("profile_low", "val", "poc", "vah", "profile_high")):
            return "VOLUME_LEVELS_INCOMPLETE"
        if not 0 < window["profile_low"] <= window["val"] <= window["poc"] <= window["vah"] <= window["profile_high"]:
            return "VOLUME_LEVELS_INVALID"
    return None


def volume_skip_reason(stock):
    if stock.get("entry_range_status") != "VALIDATED":
        evidence = stock.get("volume_integrity") or {}
        return evidence.get("reason") or "ENTRY_PLAN_INVALID"
    options = stock.get("option_candidates")
    if (not options or options[0].get("quote_freshness_status") != "FRESH"
            or options[0].get("open_interest_freshness_status") != "FRESH"):
        return "OPTION_DATA_INCOMPLETE"
    problem = _daily_problem(stock)
    if problem:
        return problem
    evidence = stock.get("volume_integrity") or {}
    if evidence.get("status") != "FRESH":
        return evidence.get("reason") or "VOLUME_UNVERIFIED"
    profile = stock.get("volume_profile")
    problem = profile_problem(profile, stock["market_session_date"])
    if problem:
        return problem
    if profile.get("ticker") != stock.get("ticker"):
        return "VOLUME_TICKER_MISMATCH"
    levels = ("entry_range_low", "entry_range_high", "entry", "entry_reference", "stop",
              "target_1", "target_2")
    if not all(_finite(stock.get(key)) and stock[key] > 0 for key in levels):
        return "ENTRY_LEVELS_INCOMPLETE"
    if not stock["entry_range_low"] <= stock["entry"] == stock["entry_reference"] <= stock["entry_range_high"]:
        return "ENTRY_PLAN_INVALID"
    prices = [stock[key] for key in ("stop", "entry", "target_1", "target_2")]
    if stock["trend"] == "BEARISH":
        prices.reverse()
    if any(a >= b for a, b in zip(prices, prices[1:])):
        return "ENTRY_PLAN_INVALID"
    comparisons = stock.get("volume_level_comparisons") or {}
    if not all((comparisons.get(key) or {}).get("location")
               for key in ("ENTRY", "STOP", "TARGET_1", "TARGET_2")):
        return "VOLUME_COMPARISONS_INCOMPLETE"
    return None
