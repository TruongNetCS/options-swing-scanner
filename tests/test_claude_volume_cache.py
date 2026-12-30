import json
import tempfile
import unittest
from types import SimpleNamespace
from reporting import build_entry_lifecycle
from historical_replay import build_validation_signal

from pathlib import Path
from unittest.mock import patch

import claude_volume

from claude_volume import (
    analyze_volume_structure,
    build_volume_cache_key,
    load_volume_cache,
    save_volume_cache,
    validate_volume_result
)


class ClaudeVolumeCacheTests(unittest.TestCase):

    def test_cache_key_is_order_independent(self):
        self.assertEqual(
            build_volume_cache_key({"a": 1, "b": 2}),
            build_volume_cache_key({"b": 2, "a": 1})
        )

    def test_invalid_cached_result_is_rejected(self):
        valid, reason = validate_volume_result(
            {"ticker": "MSFT", "confidence": "HIGH"},
            "MSFT"
        )

        self.assertFalse(valid)
        self.assertIn("invalid", reason)

    def test_cache_io_is_safe_and_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "volume.json"

            with patch.object(claude_volume, "VOLUME_CACHE_FILE", path):
                self.assertTrue(save_volume_cache({"key": {"value": 1}}))
                self.assertEqual(
                    load_volume_cache(),
                    {"key": {"value": 1}}
                )

                path.write_text("{bad", encoding="utf-8")
                self.assertEqual(load_volume_cache(), {})

    def candidate(self, ticker="AMZN"):
        if ticker == "AMZN":
            price, low, high, stop, first, second = 274.04, 275.90, 277.12, 261.33, 300.81, 316.60
            method = "TECHNICAL_BREAKOUT_RANGE"
        else:
            price, low, high, stop, first, second = 385.83, 377.68, 380.78, 374.08, 390.83, 397.53
            method = "VOLUME_SUPPORT_RANGE"
        session = "2026-12-28"
        return {
            "ticker": ticker, "market_session_date": session, "price": price,
            "trend": "BULLISH", "structure": "BREAKOUT CANDIDATE" if ticker == "AMZN" else "BULLISH PULLBACK",
            "entry_method": method, "entry_range_status": "VALIDATED",
            "entry_range_low": low, "entry_range_high": high, "entry_reference": high,
            "entry": high, "stop": stop, "target_1": first, "target_2": second,
            "daily_integrity": {"status": "ALIGNED", "expected_session": session,
                                "actual_session": session, "aligned_session_count": 60},
            "relative_strength_alignment": {"status": "ALIGNED", "aligned_session_count": 60,
                                            "last_aligned_session": "2026-12-28"},
            "option_candidates": [{"ticker": "TEST", "quote_freshness_status": "FRESH",
                                   "open_interest_freshness_status": "FRESH"}],
            "volume_integrity": {"status": "FRESH"},
            "volume_profile": {
                "session_complete": True, "ticker": ticker, "latest_session_date": session,
                "profiles": {f"{n}d": {"sessions": n, "profile_low": 200, "val": 220,
                                         "poc": 250, "vah": 280, "profile_high": 400}
                             for n in (20, 60, 120)}
            },
            "volume_level_comparisons": {k: {"location": "INSIDE PROFILE RANGE"}
                                         for k in ("ENTRY", "STOP", "TARGET_1", "TARGET_2")}
        }

    def test_volume_budget_only_blocks_uncached_requests(self):
        from scan_controls import scan_controls, ClaudeLimitReached
        with (patch("config.CLAUDE_MAX_CALLS", 0), scan_controls(),
              patch.object(claude_volume, "ANTHROPIC_API_KEY", "test"),
              patch.object(claude_volume, "load_volume_cache", return_value={}),
              patch.object(claude_volume.client.messages, "create") as send):
            with self.assertRaisesRegex(ClaudeLimitReached, "CLAUDE_CALL_LIMIT"):
                analyze_volume_structure(self.candidate("AMZN"))
            send.assert_not_called()

    def test_analysis_cache_hit_avoids_claude_call(self):
        for ticker, status in (("AMZN", "WAITING FOR BREAKOUT"), ("TSLA", "WAITING FOR SUPPORT RETEST")):
            stock = self.candidate(ticker)
            answer = {"ticker": ticker, "confidence": "HIGH", "interpretation": "MIXED", "risk": "UNCERTAIN"}
            response = SimpleNamespace(stop_reason="end_turn", content=[
                SimpleNamespace(type="text", text=json.dumps(answer))
            ])
            cache = {}
            with (patch.object(claude_volume, "ANTHROPIC_API_KEY", "test"),
                  patch.object(claude_volume, "load_volume_cache", return_value=cache),
                  patch.object(claude_volume, "save_volume_cache"),
                  patch.object(claude_volume.client.messages, "create", return_value=response) as send):
                initial = analyze_volume_structure(stock)
                from scan_controls import scan_controls
                with patch("scan_controls.config.CLAUDE_MAX_CALLS", 0), scan_controls():
                    cached = analyze_volume_structure(stock)
                send.assert_called_once()
                self.assertTrue(cached["cache_hit"])
                self.assertEqual(cached["entry_assessment"], initial["entry_assessment"])
                self.assertIn(status, cached["entry_assessment"])
                self.assertIn(status, str(send.call_args.kwargs["messages"]))
                stock["entry_lifecycle"] = build_entry_lifecycle(stock, stock["market_session_date"])
                self.assertEqual(build_validation_signal(stock)["entry_status"], status)
                self.assertFalse(validate_volume_result(
                    dict(answer, summary="Price currently sits inside the entry range."), ticker
                )[0])

    def test_incomplete_profile_skips_analysis(self):
        with patch.object(claude_volume.client.messages, "create") as send:
            for key, value in (("session_complete", False), ("latest_session_date", "2026-12-24"),
                               ("profiles", {}), ("ticker", "OTHER")):
                stock = self.candidate()
                stock["volume_profile"][key] = value
                self.assertIsNone(analyze_volume_structure(stock))
            stock = self.candidate()
            stock["volume_profile"]["profiles"]["120d"]["sessions"] = 119
            self.assertIsNone(analyze_volume_structure(stock))
            send.assert_not_called()

    def test_bearish_range_includes_both_edges(self):
        stock = self.candidate()
        stock.update(trend="BEARISH", entry_method="TECHNICAL_BREAKDOWN_RANGE",
                     entry=275.90, entry_reference=275.90, stop=285, target_1=265, target_2=260)
        cached = {"ticker": "AMZN", "confidence": "LOW", "interpretation": "MIXED", "risk": "UNCERTAIN"}
        with patch.object(claude_volume, "build_volume_cache_key", return_value="key"), patch.object(
                claude_volume, "load_volume_cache", return_value={"key": cached}):
            for price in (275.90, 277.12):
                stock["price"] = price
                self.assertIn("IN BREAKDOWN RANGE", analyze_volume_structure(stock)["entry_assessment"])


if __name__ == "__main__":
    unittest.main()
