import unittest

from reporting import (
    build_candidate_actionability,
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

        self.assertIn("T/C/F: 91/65/100", row)
        self.assertIn("Grade: A+", row)
        self.assertIn("Action: WATCH", row)


if __name__ == "__main__":
    unittest.main()
