import unittest

from datetime import date, datetime, timezone

import pandas as pd

from market_data import (
    is_daily_bar_complete,
    validate_daily_session_alignment
)


def bars_for_dates(values):
    return pd.DataFrame({
        "date": pd.to_datetime(values),
        "close": range(1, len(values) + 1)
    })


class DailyMarketIntegrityTests(unittest.TestCase):

    def test_detects_internal_session_gap(self):
        spy = bars_for_dates([
            "2026-09-01",
            "2026-09-02",
            "2026-09-03",
            "2026-09-04"
        ])
        stock = bars_for_dates([
            "2026-09-01",
            "2026-09-03",
            "2026-09-04"
        ])

        result = validate_daily_session_alignment(
            stock,
            spy,
            lookback_sessions=4
        )

        self.assertEqual(result["status"], "REJECTED")
        self.assertEqual(result["reason"], "DAILY_SESSION_GAPS")
        self.assertEqual(result["missing_sessions"], ["2026-09-02"])

    def test_accepts_exact_recent_session_sequence(self):
        dates = [
            "2026-09-01",
            "2026-09-02",
            "2026-09-03",
            "2026-09-04"
        ]

        result = validate_daily_session_alignment(
            bars_for_dates(dates),
            bars_for_dates(dates),
            lookback_sessions=4
        )

        self.assertEqual(result["status"], "ALIGNED")
        self.assertEqual(result["aligned_session_count"], 4)

    def test_early_close_uses_official_close_plus_delay(self):
        early_close = datetime(
            2026, 11, 27, 18, 0, tzinfo=timezone.utc
        )

        self.assertFalse(is_daily_bar_complete(
            date(2026, 11, 27),
            now_utc=datetime(
                2026, 11, 27, 18, 15, tzinfo=timezone.utc
            ),
            market_session_close=early_close
        ))

        self.assertTrue(is_daily_bar_complete(
            date(2026, 11, 27),
            now_utc=datetime(
                2026, 11, 27, 18, 16, tzinfo=timezone.utc
            ),
            market_session_close=early_close
        ))


if __name__ == "__main__":
    unittest.main()
