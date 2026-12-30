import unittest

from reporting import (
    build_candidate_actionability,
    build_candidate_summary_lines,
    build_entry_lifecycle,
    format_scan_summary_row,
    get_candidate_bucket,
    get_summary_grade,
    get_summary_rank_score
)


def candidate():
    return {
        "ticker": "TEST",
        "trend": "BULLISH",
        "price": 101,
        "entry_method": "VOLUME_SUPPORT_RANGE",
        "entry_range_status": "VALIDATED",
        "entry_range_low": 99,
        "entry_range_high": 100,
        "entry_reference": 100,
        "stop": 95,
        "target_1": 107.5,
        "target_2": 112.5,
        "market_session_date": "2026-09-08"
    }


class ReportingTests(unittest.TestCase):

    def test_required_data_precedes_prior_entry_recheck(self):
        for component, reason, expected in (
            ("earnings", "EARNINGS_DATE_UNCONFIRMED", "WAIT_FOR_EARNINGS_DATA"),
            ("options", "OPEN_INTEREST_REFRESH_PENDING", "WAIT_FOR_OPTION_DATA")
        ):
            with self.subTest(component=component):
                stock = candidate() | {
                    "option_candidates": [{"ticker": "TEST_OPTION"}] if component == "earnings" else [],
                    "earnings_risk": "UNKNOWN",
                    "entry_lifecycle": {"status": "VALID", "entry_status": "WAITING FOR SUPPORT RETEST"},
                    "prior_plan_lifecycle": {"status": "ENTRY_RANGE_REACHED"},
                    "data_integrity": {
                        "status": "DEGRADED", "reason_codes": [reason],
                        "components": {component: {"reason_code": reason}}
                    }
                }
                stock["actionability"] = build_candidate_actionability(stock)
                self.assertEqual(stock["actionability"]["status"], expected)
                self.assertNotEqual(get_candidate_bucket(stock), "FINAL_OPTIONS")

    def test_prior_entry_still_requires_recheck_when_data_is_complete(self):
        stock = candidate() | {
            "option_candidates": [{"ticker": "TEST_OPTION"}],
            "earnings_risk": "CLEAR",
            "entry_lifecycle": {"status": "VALID"},
            "prior_plan_lifecycle": {"status": "ENTRY_RANGE_REACHED"},
            "data_integrity": {"status": "PASS", "components": {}}
        }
        stock["actionability"] = build_candidate_actionability(stock)
        self.assertEqual(stock["actionability"]["status"], "RECHECK_REQUIRED")
        self.assertEqual(get_candidate_bucket(stock), "FINAL_OPTIONS")

    def test_entry_plan_expires_by_session_age(self):
        stock = candidate()
        result = build_entry_lifecycle(
            stock,
            current_session="2026-09-08",
            generated_session="2026-08-31",
            session_dates=[
                "2026-09-01", "2026-09-02", "2026-09-03",
                "2026-09-04", "2026-09-07", "2026-09-08"
            ]
        )

        self.assertEqual(result["status"], "EXPIRED")
        self.assertTrue(result["fresh_rescan_required"])

    def test_untriggered_pullback_above_target_remains_watch(self):
        stock = candidate()
        stock["price"] = 108
        stock["entry_lifecycle"] = {
            "status": "VALID",
            "entry_status": "WAITING FOR SUPPORT RETEST"
        }
        stock["data_integrity"] = {
            "status": "PASS",
            "reason_codes": []
        }
        stock["volume_target_validation"] = {
            "overall_status": "CLEAR"
        }

        result = build_candidate_actionability(stock)

        self.assertEqual(result["status"], "WATCH")
        self.assertNotIn(
            "TARGET_1_ALREADY_REACHED",
            result["warnings"]
        )

    def test_target_on_wrong_side_of_entry_rebuilds_plan(self):
        stock = candidate()
        stock["target_1"] = 99
        stock["entry_lifecycle"] = {
            "status": "VALID",
            "entry_status": "WAITING FOR SUPPORT RETEST"
        }
        stock["data_integrity"] = {
            "status": "PASS",
            "reason_codes": [],
            "components": {}
        }
        stock["volume_target_validation"] = {
            "overall_status": "CLEAR"
        }

        result = build_candidate_actionability(stock)

        self.assertEqual(result["status"], "REBUILD_PLAN")
        self.assertEqual(result["reason"], "TARGET_GEOMETRY_INVALID")

    def test_unverified_earnings_cannot_qualify(self):
        from integrity import evaluate_earnings_integrity
        for data, calendar in (("DATE_UNCONFIRMED", "LIVE"), ("STALE_CALENDAR", "STALE"),
                               ("CALENDAR_UNAVAILABLE", "UNAVAILABLE")):
            stock = dict(candidate(), earnings_data_status=data, earnings_calendar_status=calendar,
                         option_candidates=[{}], entry_lifecycle={"status": "VALID"})
            component = evaluate_earnings_integrity(stock)
            stock["data_integrity"] = {"status": component["status"], "components": {"earnings": component}}
            stock["actionability"] = build_candidate_actionability(stock)
            self.assertEqual(stock["actionability"]["status"], "WAIT_FOR_EARNINGS_DATA")
            self.assertNotEqual(get_candidate_bucket(stock), "FINAL_OPTIONS")

    def test_normalized_volume_is_visible_in_summary(self):
        stock = dict(candidate(), option_candidates=[{"option_score_normalized": True,
                                                     "daily_volume_used_in_score": False}])
        self.assertIn("Daily option volume unavailable (normalized)", format_scan_summary_row(stock))

    def test_missing_option_contracts_waits_for_option_data(self):
        stock = candidate()
        stock["option_candidates"] = []
        stock["entry_lifecycle"] = {
            "status": "VALID",
            "entry_status": "WAITING FOR SUPPORT RETEST"
        }
        stock["data_integrity"] = {
            "status": "DEGRADED",
            "reason_codes": ["OPEN_INTEREST_REFRESH_PENDING"],
            "warning_codes": ["NO_OPTION_CONTRACTS_PASSED"],
            "components": {
                "options": {
                    "reason_code": "OPEN_INTEREST_REFRESH_PENDING"
                }
            }
        }
        stock["volume_target_validation"] = {
            "overall_status": "CLEAR"
        }

        result = build_candidate_actionability(stock)

        self.assertEqual(result["status"], "WAIT_FOR_OPTION_DATA")
        self.assertEqual(
            result["reason"],
            "OPEN_INTEREST_REFRESH_PENDING"
        )
        self.assertEqual(
            get_candidate_bucket(stock | {"actionability": result}),
            "OPTION_DATA_INCOMPLETE"
        )

    def test_summary_uses_trade_quality_and_matching_grade(self):
        stock = {
            "score": 99,
            "grade": "A",
            "trade_quality": 91.5,
            "trade_grade": "A+"
        }

        self.assertEqual(get_summary_rank_score(stock), 91.5)
        self.assertEqual(get_summary_grade(stock), "A+")

    def test_compact_row_labels_final_grade_and_actionability(self):
        stock = {
            "ticker": "MU",
            "trend": "BULLISH",
            "structure": "BULLISH CONTINUATION",
            "score": 91,
            "catalyst_analysis": {"catalyst_score": 65},
            "trade_quality": 100,
            "trade_grade": "A+",
            "grade": "A",
            "actionability": {"status": "WATCH"},
            "price": 1000.26,
            "rsi": 60.3
        }

        row = format_scan_summary_row(stock)

        self.assertIn("100.0/100 (A+)", row)
        self.assertIn("Bullish", row)
        self.assertIn("Watch; await confirmation", row)
        self.assertNotIn("T/C/F", row)
        self.assertNotIn("RSI", row)

    def test_summary_never_substitutes_technical_grade_for_missing_final_score(self):
        for quality in (None, float("nan"), "invalid"):
            row = format_scan_summary_row({
                "ticker": "TEST", "score": 99, "grade": "A", "trade_quality": quality
            })
            self.assertIn("Not scored", row)
            self.assertNotIn("99", row)
            self.assertNotIn("(A)", row)

    def test_summary_preserves_data_blockers_and_rechecks(self):
        for status, reason, expected in (
            ("WAIT_FOR_EARNINGS_DATA", "EARNINGS_CALENDAR_STALE", "Wait: earnings calendar stale"),
            ("WAIT_FOR_EARNINGS_DATA", "EARNINGS_CALENDAR_UNAVAILABLE", "Wait: earnings calendar unavailable"),
            ("WAIT_FOR_EARNINGS_DATA", "EARNINGS_DATE_UNCONFIRMED", "Wait: earnings unconfirmed"),
            ("WAIT_FOR_OPTION_DATA", "OPEN_INTEREST_REFRESH_PENDING", "Wait: option data incomplete"),
            ("RECHECK_REQUIRED", "PRICE_IN_ENTRY_RANGE", "Recheck: price in entry range"),
            ("RECHECK_REQUIRED", "PRIOR_PLAN_ENTRY_RANGE_REACHED", "Recheck: prior entry reached"),
            ("WATCH", "WAITING FOR SUPPORT RETEST", "Waiting for support retest"),
            ("REBUILD_PLAN", "ENTRY_PLAN_INVALID", "Rebuild entry plan")
        ):
            with self.subTest(status=status, reason=reason):
                row = format_scan_summary_row({"actionability": {"status": status, "reason": reason}})
                self.assertIn(expected, row)

    def test_summary_groups_deferred_separately_and_sorts_without_mutating(self):
        stocks = [
            {"ticker": "LOWER", "trade_quality": 90, "candidate_bucket": "FINAL_OPTIONS"},
            {"ticker": "BLOCKED", "trade_quality": 99, "candidate_bucket": "DEFERRED_OR_EXCLUDED"},
            {"ticker": "HIGHER", "trade_quality": 95, "candidate_bucket": "FINAL_OPTIONS"}
        ]
        text = "\n".join(build_candidate_summary_lines(stocks))
        self.assertIn("Final option candidates (2)", text)
        self.assertIn("Deferred / incomplete (1)", text)
        self.assertLess(text.index("HIGHER"), text.index("LOWER"))
        self.assertLess(text.index("Deferred / incomplete"), text.index("BLOCKED"))
        self.assertEqual([stock["ticker"] for stock in stocks], ["LOWER", "BLOCKED", "HIGHER"])


if __name__ == "__main__":
    unittest.main()
