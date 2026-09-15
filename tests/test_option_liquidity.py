import unittest
from unittest.mock import Mock, patch

from datetime import date

import options_chain

from options_chain import (
    evaluate_daily_option_volume_freshness,
    evaluate_open_interest_freshness,
    filter_options_by_liquidity,
    get_daily_volume_map,
    score_option_contract
)


class OptionLiquidityIntegrityTests(unittest.TestCase):

    def setUp(self):
        options_chain._daily_option_volume_access_denied = False

    def tearDown(self):
        options_chain._daily_option_volume_access_denied = False

    def test_daily_volume_403_is_requested_only_once_per_scan(self):
        denied = Mock()
        denied.status_code = 403

        with patch.object(
            options_chain.requests,
            "get",
            return_value=denied
        ) as request_get, patch.object(
            options_chain,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            options_chain,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ):
            first = get_daily_volume_map(["OPTION1"])
            second = get_daily_volume_map(["OPTION2"])

        self.assertEqual(first, {})
        self.assertEqual(second, {})
        request_get.assert_called_once()

    def test_zero_open_interest_is_distinct_from_missing(self):
        accepted = [date(2026, 9, 4), date(2026, 9, 8)]

        zero = evaluate_open_interest_freshness(
            0,
            "2026-09-04",
            "2026-09-08",
            acceptable_sessions=accepted
        )
        missing = evaluate_open_interest_freshness(
            None,
            None,
            "2026-09-08",
            acceptable_sessions=accepted
        )

        self.assertEqual(zero["status"], "FRESH")
        self.assertEqual(missing["status"], "MISSING")

    def test_stale_oi_and_below_minimum_are_filtered(self):
        options = [
            {
                "ticker": "FRESH",
                "open_interest": 500,
                "open_interest_freshness_status": "FRESH",
                "daily_volume_freshness_status": "UNAVAILABLE"
            },
            {
                "ticker": "STALE",
                "open_interest": 5000,
                "open_interest_date": "2026-09-03",
                "open_interest_age_sessions": 2,
                "open_interest_freshness_status": "STALE",
                "daily_volume_freshness_status": "UNAVAILABLE"
            },
            {
                "ticker": "THIN",
                "open_interest": 99,
                "open_interest_freshness_status": "FRESH",
                "daily_volume_freshness_status": "UNAVAILABLE"
            }
        ]

        filtered, diagnostics = filter_options_by_liquidity(options)

        self.assertEqual(
            [option["ticker"] for option in filtered],
            ["FRESH"]
        )
        self.assertEqual(
            diagnostics["open_interest_counts"]["BELOW_MINIMUM"],
            1
        )
        self.assertEqual(
            diagnostics["open_interest_counts"]["STALE"],
            1
        )

    def test_oi_age_uses_official_session_distance(self):
        sessions = [
            date(2026, 9, 3),
            date(2026, 9, 4),
            date(2026, 9, 8)
        ]

        result = evaluate_open_interest_freshness(
            500,
            "2026-09-03",
            "2026-09-08",
            acceptable_sessions=sessions[-2:],
            known_market_sessions=sessions
        )

        self.assertEqual(result["status"], "STALE")
        self.assertEqual(result["age_sessions"], 2)

    def test_all_stale_oi_reports_provider_refresh_pending(self):
        options = [{
            "ticker": "STALE",
            "open_interest": 5000,
            "open_interest_date": "2026-09-08",
            "open_interest_age_sessions": 2,
            "open_interest_freshness_status": "STALE",
            "daily_volume_freshness_status": "UNAVAILABLE"
        }]

        filtered, diagnostics = filter_options_by_liquidity(options)

        self.assertEqual(filtered, [])
        self.assertEqual(
            diagnostics["reason"],
            "OPEN_INTEREST_REFRESH_PENDING"
        )
        self.assertEqual(
            diagnostics["freshness_state"],
            "OI_PROVIDER_UPDATE_PENDING"
        )
        self.assertEqual(
            diagnostics["open_interest_date_counts"],
            {"2026-09-08": 1}
        )

    def test_only_current_session_daily_volume_is_fresh(self):
        stale = evaluate_daily_option_volume_freshness(
            1000,
            "2026-09-04T04:00:00Z",
            "2026-09-08"
        )
        fresh = evaluate_daily_option_volume_freshness(
            1000,
            "2026-09-08",
            "2026-09-08"
        )

        self.assertEqual(stale["status"], "STALE")
        self.assertEqual(fresh["status"], "FRESH")

    def test_unavailable_volume_is_excluded_and_disclosed(self):
        option = {
            "abs_delta": 0.55,
            "dte": 35,
            "open_interest": 1000,
            "spread_percent": 5,
            "volume": None,
            "daily_volume_freshness_status": "UNAVAILABLE"
        }

        score_option_contract(option)

        self.assertFalse(option["daily_volume_used_in_score"])
        self.assertTrue(option["option_score_normalized"])
        self.assertNotIn(
            "DAILY_VOLUME",
            option["score_components_used"]
        )


if __name__ == "__main__":
    unittest.main()
