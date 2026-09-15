import unittest

import pandas as pd

from technicals import (
    calculate_relative_strength,
    calculate_setup_score
)


class TechnicalIntegrityTests(unittest.TestCase):

    def test_relative_strength_joins_exact_sessions(self):
        common_dates = pd.bdate_range("2026-07-01", periods=21)
        stock = pd.DataFrame({
            "date": list(common_dates) + [pd.Timestamp("2026-08-03")],
            "close": list(range(100, 121)) + [999]
        })
        spy = pd.DataFrame({
            "date": common_dates,
            "close": list(range(200, 221))
        })

        result = calculate_relative_strength(stock, spy)

        self.assertEqual(result["alignment_status"], "ALIGNED")
        self.assertEqual(result["aligned_session_count"], 21)
        self.assertEqual(
            result["last_aligned_session"],
            common_dates[-1].date().isoformat()
        )
        self.assertLess(result["stock_return_5d"], 10)

    def test_score_cap_is_reported_without_changing_score(self):
        result = calculate_setup_score({
            "trend": "BULLISH",
            "rsi": 55,
            "atr_pct": 3,
            "relative_volume": 2,
            "structure": "BULLISH BREAKOUT",
            "distance_from_ema20": 1,
            "distance_from_high20": 1,
            "relative_strength_5d": 5,
            "relative_strength_20d": 8
        })

        self.assertEqual(result["score"], 100)
        self.assertTrue(result["score_cap_applied"])
        self.assertGreater(result["raw_score_before_structure"], 100)


if __name__ == "__main__":
    unittest.main()
