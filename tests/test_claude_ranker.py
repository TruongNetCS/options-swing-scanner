import unittest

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

    def test_valid_cache_hit_skips_claude(self):
        cached = valid_result()
        cached["raw_catalyst_strength"] = "MODERATE"

        stock = {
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
            "news": []
        }

        with (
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
