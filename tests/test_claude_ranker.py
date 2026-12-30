import unittest
from datetime import datetime, timezone

from unittest.mock import patch

import claude_ranker

from claude_ranker import (
    analyze_candidate,
    build_unavailable_catalyst_result,
    calculate_final_score,
    validate_catalyst_result
)


def valid_result():
    return {
        "ticker": "MSFT",
        "catalyst_direction": "BULLISH",
        "catalyst_strength": "MODERATE",
        "primary_catalyst_materiality": "MEDIUM",
        "primary_catalyst_directness": "DIRECT",
        "independent_material_catalyst_count": 1,
        "contradictory_catalyst_materiality": "NONE",
        "supports_technical_setup": True,
        "summary": "A meaningful company catalyst supports the setup.",
        "main_catalyst": "A direct medium-materiality company update.",
        "main_risk": "The catalyst may already be reflected in price.",
        "catalyst_score": 65
    }


class ClaudeRankerIntegrityTests(unittest.TestCase):

    def test_validates_cached_derived_score(self):
        result = valid_result()
        valid, reason = validate_catalyst_result(result, "MSFT")

        self.assertTrue(valid, reason)

        result["catalyst_score"] = 85
        valid, reason = validate_catalyst_result(result, "MSFT")

        self.assertFalse(valid)
        self.assertIn("inconsistent", reason)

    def test_unavailable_fallback_keeps_score_technical_only(self):
        fallback = build_unavailable_catalyst_result(
            "MSFT",
            "RuntimeError"
        )
        result = calculate_final_score(
            {"score": 88, "trend": "BULLISH"},
            fallback
        )

        self.assertEqual(result["final_score"], 88)
        self.assertEqual(result["adjustment"], 0)
        self.assertEqual(fallback["analysis_status"], "UNAVAILABLE")

    def test_final_score_cap_diagnostic_preserves_existing_cap(self):
        catalyst = valid_result()
        result = calculate_final_score(
            {"score": 99, "trend": "BULLISH"},
            catalyst
        )

        self.assertEqual(result["final_score"], 100)
        self.assertGreater(result["raw_final_score"], 100)
        self.assertTrue(result["score_cap_applied"])

    def candidate(self):
        return {
            "ticker": "MSFT",
            "trend": "BULLISH",
            "structure": "BULLISH PULLBACK",
            "score": 90,
            "price": 500,
            "rsi": 55,
            "atr_pct": 2,
            "relative_volume": 1.2,
            "relative_strength_5d": 1,
            "relative_strength_20d": 2,
            "distance_from_ema20": 1,
            "distance_to_resistance": 2,
            "distance_to_support": 5,
            "ema20_slope": 1,
            "ema50_slope": 1,
            "market_session_date": "2026-12-28",
            "daily_integrity": {"status": "ALIGNED", "expected_session": "2026-12-28",
                                "actual_session": "2026-12-28", "aligned_session_count": 60},
            "relative_strength_alignment": {"status": "ALIGNED", "aligned_session_count": 60,
                                            "last_aligned_session": "2026-12-28"},
            "news_integrity": {"status": "FRESH"},
            "news": [{"title": "Microsoft reports earnings", "relevance_type": "DIRECT",
                      "published_utc": datetime.now(timezone.utc).isoformat()}]
        }

    def test_missing_or_unreliable_data_skips_even_cached_analysis(self):
        stock = self.candidate()
        direct = stock["news"][0]
        indirect = dict(direct, relevance_type="INDIRECT")
        with patch.object(claude_ranker.client.messages, "create") as send, patch.object(
                claude_ranker, "load_catalyst_cache") as cache:
            for change in (
                {"news": []}, {"news": [indirect, indirect]}, {"news": [dict(direct, title=" ")]},
                {"news": [dict(direct, published_utc="2026-12-29")]},
                {"news": [dict(direct, published_utc="2026-12-29T10:00:00")]},
                {"news": [dict(direct, published_utc="2000-01-01T10:00:00Z")]},
                {"news_integrity": {"status": "UNAVAILABLE"}}, {"rsi": float("nan")},
                {"daily_integrity": {}}, {"relative_strength_alignment": {}}
            ):
                with self.subTest(change=change):
                    result = analyze_candidate(stock | change)
                    self.assertEqual(result["analysis_status"], "UNAVAILABLE")
                    self.assertEqual(result["claude_attempts"], 0)
                    self.assertEqual(calculate_final_score(stock, result)["adjustment"], 0)
            send.assert_not_called()
            cache.assert_not_called()

    def test_two_distinct_indirect_stories_are_enough(self):
        stock = self.candidate()
        story = dict(stock["news"][0], relevance_type="INDIRECT")
        second = dict(story, title="New AI infrastructure investment includes Microsoft")
        self.assertEqual(claude_ranker.catalyst_skip_reason(dict(stock, news=[story])),
                         "INSUFFICIENT_INDIRECT_NEWS")
        self.assertIsNone(claude_ranker.catalyst_skip_reason(dict(stock, news=[story, second])))

    def test_zero_call_limit_blocks_paid_request_and_repair(self):
        from scan_controls import scan_controls
        with (patch("config.CLAUDE_MAX_CALLS", 0), scan_controls(),
              patch.object(claude_ranker, "load_catalyst_cache", return_value={}),
              patch.object(claude_ranker.client.messages, "create") as send):
            for attempt in (0, 1):
                result = analyze_candidate(self.candidate(), retry_attempt=attempt)
                self.assertEqual(result["failure_reason"], "CLAUDE_CALL_LIMIT")
            send.assert_not_called()

    def test_valid_cache_hit_skips_claude(self):
        from scan_controls import scan_controls
        cached = valid_result()
        cached["raw_catalyst_strength"] = "MODERATE"
        stock = self.candidate()
        with (
            patch("config.CLAUDE_MAX_CALLS", 0), scan_controls(),
            patch.object(
                claude_ranker,
                "build_catalyst_cache_key",
                return_value="cache-key"
            ),
            patch.object(
                claude_ranker,
                "load_catalyst_cache",
                return_value={"cache-key": cached}
            ),
            patch.object(
                claude_ranker.client.messages,
                "create"
            ) as create_message
        ):
            result = analyze_candidate(stock)

        self.assertTrue(result["cache_hit"])
        self.assertEqual(result["token_usage"]["total_tokens"], 0)
        create_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
