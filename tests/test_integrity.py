import unittest

from copy import deepcopy
from datetime import (
    datetime,
    timezone
)

from integrity import (
    build_candidate_integrity,
    build_scan_integrity_summary
)


class IntegritySummaryTests(
    unittest.TestCase
):

    SCAN_AS_OF_UTC = datetime(
        2026,
        9,
        3,
        6,
        52,
        tzinfo=timezone.utc
    )

    @staticmethod
    def candidate():
        return {
            "ticker": "AAPL",
            "score": 90,
            "daily_integrity": {
                "status": "ALIGNED",
                "reason": None,
                "expected_session": "2026-09-02",
                "actual_session": "2026-09-02"
            },
            "news": [
                {
                    "title": "Valid article"
                }
            ],
            "news_integrity": {
                "status": "FRESH",
                "reason": None,
                "counts": {
                    "RETRIEVED": 1,
                    "ACCEPTED": 1,
                    "MISSING": 0,
                    "MALFORMED": 0,
                    "FUTURE": 0,
                    "STALE": 0
                }
            },
            "catalyst_analysis": {
                "catalyst_score": 60
            },
            "option_freshness": {
                "status": "FRESH",
                "reason": None,
                "counts": {
                    "FRESH": 1,
                    "MISSING": 0,
                    "MALFORMED": 0,
                    "FUTURE": 0,
                    "SESSION_MISMATCH": 0,
                    "STALE": 0
                },
                "liquidity": {
                    "status": "FRESH",
                    "open_interest_counts": {
                        "FRESH": 1,
                        "MISSING": 0,
                        "MALFORMED": 0,
                        "FUTURE": 0,
                        "STALE": 0,
                        "BELOW_MINIMUM": 0
                    },
                    "daily_volume_counts": {
                        "FRESH": 0,
                        "UNAVAILABLE": 1,
                        "MALFORMED": 0,
                        "FUTURE": 0,
                        "STALE": 0
                    }
                }
            },
            "option_candidates": [
                {
                    "ticker": "AAPL_CALL",
                    "quote_freshness_status":
                        "FRESH",
                    "open_interest_freshness_status":
                        "FRESH",
                    "daily_volume_freshness_status":
                        "UNAVAILABLE",
                    "daily_volume_used_in_score": False,
                    "option_score": 90
                }
            ],
            "earnings": {
                "earnings_date": "2026-10-29"
            },
            "earnings_data_status": "CONFIRMED",
            "earnings_calendar_status": "LIVE",
            "earnings_source": "ALPHA_VANTAGE",
            "volume_integrity": {
                "status": "FRESH",
                "reason": None,
                "expected_session": "2026-09-02",
                "actual_session": "2026-09-02"
            },
            "volume_profile": {
                "latest_session_date":
                    "2026-09-02"
            },
            "volume_analysis": {
                "volume_score": 70
            },
            "market_regime": {
                "status": "AVAILABLE",
                "reason": None,
                "as_of_session": "2026-09-02",
                "regime": "BULLISH",
                "confidence": "HIGH",
                "ruleset_version": 1
            },
            "market_regime_adjustment": 3
        }

    def test_unavailable_market_regime_degrades_without_scoring(self):
        candidate = self.candidate()
        candidate["market_regime"] = {
            "status": "UNAVAILABLE",
            "reason": "REGIME_BENCHMARK_MISSING",
            "as_of_session": None,
            "regime": "UNKNOWN",
            "confidence": "NONE",
            "ruleset_version": 1
        }
        candidate["market_regime_adjustment"] = 0

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["components"][
                "market_regime"
            ]["status"],
            "DEGRADED"
        )
        self.assertFalse(
            integrity["components"][
                "market_regime"
            ]["used_in_scoring"]
        )
        self.assertFalse(
            integrity["stale_data_used"]
        )

    def test_mismatched_market_regime_cannot_affect_score(self):
        candidate = self.candidate()
        candidate["market_regime"][
            "as_of_session"
        ] = "2026-09-01"

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(integrity["status"], "FAIL")
        self.assertTrue(integrity["stale_data_used"])
        self.assertIn(
            "NONFRESH_MARKET_REGIME_USED",
            integrity["reason_codes"]
        )

    def test_all_verified_components_pass(
        self
    ):
        integrity = build_candidate_integrity(
            self.candidate()
        )

        self.assertEqual(
            integrity["status"],
            "PASS"
        )

        self.assertFalse(
            integrity["stale_data_used"]
        )

        self.assertEqual(
            integrity["reason_codes"],
            []
        )

    def test_unconfirmed_earnings_degrades_candidate(
        self
    ):
        candidate = self.candidate()
        candidate["earnings"] = None
        candidate[
            "earnings_data_status"
        ] = "DATE_UNCONFIRMED"

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["status"],
            "DEGRADED"
        )

        self.assertIn(
            "EARNINGS_DATE_UNCONFIRMED",
            integrity["reason_codes"]
        )

        self.assertFalse(
            integrity["stale_data_used"]
        )

    def test_recent_confirmed_earnings_event_is_fresh_with_warning(self):
        candidate = self.candidate()
        candidate["earnings_data_status"] = "RECENT_EVENT_CONFIRMED"
        candidate["earnings_date_changed"] = False

        integrity = build_candidate_integrity(candidate)

        self.assertEqual(
            integrity["components"]["earnings"]["status"],
            "PASS"
        )
        self.assertIn(
            "POST_EARNINGS_COOLDOWN",
            integrity["warning_codes"]
        )

    def test_stale_oi_only_reports_refresh_pending(self):
        candidate = self.candidate()
        candidate["option_candidates"] = []
        liquidity = candidate["option_freshness"]["liquidity"]
        liquidity["status"] = "REJECTED"
        liquidity["freshness_state"] = "OI_PROVIDER_UPDATE_PENDING"

        integrity = build_candidate_integrity(candidate)

        self.assertEqual(integrity["status"], "DEGRADED")
        self.assertIn(
            "OPEN_INTEREST_REFRESH_PENDING",
            integrity["reason_codes"]
        )
        self.assertIn(
            "NO_OPTION_CONTRACTS_PASSED",
            integrity["warning_codes"]
        )

    def test_news_failure_and_no_stories_have_distinct_reasons(self):
        for reason in ("NEWS_API_FAILED", "NO_VALID_NEWS_ARTICLES"):
            stock = self.candidate()
            stock["news_integrity"] = {"status": "UNAVAILABLE", "reason": reason}
            stock["catalyst_analysis"]["analysis_status"] = "UNAVAILABLE"
            news = build_candidate_integrity(stock)["components"]["news"]
            self.assertEqual(news["reason_code"], reason)
            self.assertFalse(news["used_in_scoring"])

    def test_unavailable_catalyst_fallback_is_degraded_not_scored(self):
        candidate = self.candidate()
        candidate["catalyst_analysis"]["analysis_status"] = "UNAVAILABLE"

        integrity = build_candidate_integrity(candidate)

        self.assertEqual(integrity["status"], "DEGRADED")
        self.assertEqual(
            integrity["components"]["news"]["reason_code"],
            "CATALYST_ANALYSIS_UNAVAILABLE"
        )
        self.assertFalse(
            integrity["components"]["news"]["used_in_scoring"]
        )

    def test_nonfresh_ranked_option_is_hard_failure(
        self
    ):
        candidate = self.candidate()
        candidate[
            "option_candidates"
        ][0][
            "quote_freshness_status"
        ] = "STALE"

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["status"],
            "FAIL"
        )

        self.assertTrue(
            integrity["stale_data_used"]
        )

        self.assertIn(
            "NONFRESH_OPTION_USED",
            integrity["reason_codes"]
        )

    def test_rejected_option_chain_cannot_be_averaged_away(
        self
    ):
        candidate = self.candidate()
        candidate["option_candidates"] = []
        candidate[
            "option_freshness"
        ]["status"] = "REJECTED"
        candidate[
            "option_freshness"
        ]["reason"] = "CHAIN_STALE"

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["status"],
            "FAIL"
        )

        self.assertEqual(
            integrity[
                "components"
            ]["options"]["status"],
            "FAIL"
        )

    def test_quarantined_option_quote_is_warning_only(
        self
    ):
        candidate = self.candidate()
        candidate[
            "option_freshness"
        ]["counts"]["STALE"] = 1

        original_trade_quality = 91.5
        candidate[
            "trade_quality"
        ] = original_trade_quality

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["status"],
            "PASS"
        )

        self.assertIn(
            "OPTION_QUOTES_QUARANTINED",
            integrity["warning_codes"]
        )

        self.assertEqual(
            candidate["trade_quality"],
            original_trade_quality
        )

    def test_quarantined_volume_mismatch_is_degraded(
        self
    ):
        candidate = self.candidate()
        candidate["volume_profile"] = None
        candidate["volume_analysis"] = None
        candidate[
            "volume_integrity"
        ] = {
            "status": "REJECTED",
            "reason": "VOLUME_SESSION_MISMATCH",
            "expected_session": "2026-09-02",
            "actual_session": "2026-09-01"
        }

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["status"],
            "DEGRADED"
        )

        self.assertFalse(
            integrity["stale_data_used"]
        )

    def test_rejected_news_rows_are_reported_not_used(
        self
    ):
        candidate = self.candidate()
        candidate[
            "news_integrity"
        ]["counts"]["RETRIEVED"] = 2
        candidate[
            "news_integrity"
        ]["counts"]["MALFORMED"] = 1

        integrity = build_candidate_integrity(
            candidate
        )

        self.assertEqual(
            integrity["status"],
            "PASS"
        )

        self.assertIn(
            "NEWS_ARTICLES_QUARANTINED",
            integrity["warning_codes"]
        )

    def test_scan_summary_aggregates_coverage(
        self
    ):
        confirmed = self.candidate()

        unconfirmed = deepcopy(
            confirmed
        )

        unconfirmed["ticker"] = "MSFT"
        unconfirmed["earnings"] = None
        unconfirmed[
            "earnings_data_status"
        ] = "DATE_UNCONFIRMED"

        for candidate in (
            confirmed,
            unconfirmed
        ):
            candidate[
                "data_integrity"
            ] = build_candidate_integrity(
                candidate
            )

        daily_records = [
            {
                "status": "ALIGNED"
            },
            {
                "status": "REJECTED"
            }
        ]

        summary = build_scan_integrity_summary(
            [confirmed, unconfirmed],
            daily_records,
            self.SCAN_AS_OF_UTC
        )

        self.assertEqual(
            summary["status"],
            "DEGRADED"
        )

        self.assertEqual(
            summary["candidate_counts"],
            {
                "PASS": 1,
                "DEGRADED": 1,
                "FAIL": 0
            }
        )

        self.assertEqual(
            summary[
                "news_counts"
            ]["ACCEPTED"],
            2
        )

        self.assertEqual(
            summary[
                "option_quote_counts"
            ]["FRESH"],
            2
        )

        self.assertEqual(
            summary[
                "earnings_counts"
            ]["DATE_UNCONFIRMED"],
            1
        )

        self.assertIn(
            "DAILY_INPUTS_REJECTED",
            summary["reason_codes"]
        )


if __name__ == "__main__":
    unittest.main()
