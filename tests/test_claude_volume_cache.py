import json
import tempfile
import unittest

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

    def test_analysis_cache_hit_avoids_claude_call(self):
        payload = {"setup": {}}
        cached = {
            "ticker": "MSFT",
            "confidence": "HIGH",
            "summary": "Strong volume structure supports the setup.",
            "entry_assessment": "The entry range has useful confirmation.",
            "main_volume_risk": "Acceptance overhead may slow the move."
        }

        with (
            patch.object(claude_volume, "ANTHROPIC_API_KEY", "test"),
            patch.object(
                claude_volume,
                "build_volume_payload",
                return_value=payload
            ),
            patch.object(
                claude_volume,
                "calculate_entry_structure",
                return_value="STRONGLY FAVORABLE"
            ),
            patch.object(
                claude_volume,
                "calculate_target_structure",
                return_value="CLEAR"
            ),
            patch.object(
                claude_volume,
                "calculate_stop_structure",
                return_value="STRONGLY FAVORABLE"
            ),
            patch.object(
                claude_volume,
                "load_volume_cache",
                return_value={
                    build_volume_cache_key({
                        "setup": {
                            "entry_structure": "STRONGLY FAVORABLE",
                            "target_structure": "CLEAR"
                        }
                    }): cached
                }
            ),
            patch.object(
                claude_volume.client.messages,
                "create"
            ) as create_message
        ):
            result = analyze_volume_structure({"ticker": "MSFT"})

        self.assertTrue(result["cache_hit"])
        self.assertEqual(result["token_usage"]["total_tokens"], 0)
        create_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
