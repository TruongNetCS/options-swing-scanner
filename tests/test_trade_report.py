import io
import unittest
from unittest.mock import patch

import diagnostic_report
import trade_report
from reporting import build_candidate_summary_lines


class DiagnosticReportTests(unittest.TestCase):
    def render(self, stocks, **kwargs):
        report = io.StringIO()
        with patch("diagnostic_report.open") as open_report:
            open_report.return_value.__enter__.return_value = report
            diagnostic_report.write_diagnostic_report(stocks, **kwargs)
        return report.getvalue()

    def test_basic_feed_disclosure(self):
        report = self.render([])
        self.assertIn("Alpaca Basic", report)
        self.assertIn("Indicative option quotes for screening only", report)

    def test_history_failure_is_not_presented_as_unchanged(self):
        for status in ("UNAVAILABLE", "FAILED"):
            with self.subTest(status=status):
                report = self.render([], lifecycle_result={
                    "status": status, "reason": "VALIDATION_HISTORY_INVALID"
                })
                self.assertIn(f"Validation History: {status}", report)
                self.assertNotIn("No prior plan status changes", report)

    def test_candidate_uses_shared_score_diagnostics(self):
        stock = {
            "ticker": "TEST", "trend": "BULLISH", "candidate_bucket": "FINAL_OPTIONS",
            "score_diagnostics": {
                "technical_cap_applied": True, "final_cap_applied": False,
                "trade_quality_cap_applied": False, "technical_raw_before_structure": 105,
                "technical_before_final_bounds": 90, "catalyst_adjusted_raw": 92,
                "trade_quality_before_regime": 93, "trade_quality_raw": 96
            }
        }
        report = self.render([stock])
        self.assertIn("\n".join(build_candidate_summary_lines([stock])), report)
        self.assertLess(report.index("CANDIDATE SUMMARY"), report.index("MARKET REGIME"))
        for line in diagnostic_report.format_score_diagnostics(stock):
            self.assertIn(line + "\n", report)
        self.assertIn("Final Option Candidates: 1", report)
        self.assertIn("Technical YES | Catalyst-Adjusted NO | Trade Quality NO", report)
        self.assertIn("Trade Quality Before Regime 93.00 | Trade Quality 96.00", report)

    def test_empty_report_retains_summary_and_market_regime(self):
        report = self.render([], market_regime_result={
            "status": "AVAILABLE", "regime": "BULLISH", "confidence": "HIGH",
            "benchmarks": {"SPY": {"vote": "BULLISH"}}
        })
        self.assertIn("Evaluated Setups: 0", report)
        self.assertIn("Status: AVAILABLE | Regime BULLISH | Confidence HIGH", report)
        self.assertIn("SPY=BULLISH", report)
        self.assertIn("No prior plan status changes", report)

    def test_summary_does_not_hide_high_scoring_incomplete_candidate_or_warnings(self):
        report = self.render([{
            "ticker": "BLOCKED", "trade_quality": 97, "trade_grade": "A+",
            "candidate_bucket": "DEFERRED_OR_EXCLUDED",
            "actionability": {
                "status": "WAIT_FOR_EARNINGS_DATA", "reason": "EARNINGS_DATE_UNCONFIRMED",
                "warnings": ["TARGET_PATH_BARRIER"]
            }
        }])
        self.assertIn("Final option candidates (0)", report)
        self.assertIn("Deferred / incomplete (1)", report)
        self.assertIn("Wait: earnings unconfirmed", report)
        self.assertIn("Action Warnings: TARGET_PATH_BARRIER", report)
        self.assertIn("Actionability: WAIT_FOR_EARNINGS_DATA | EARNINGS_DATE_UNCONFIRMED", report)


class CompactReportTests(unittest.TestCase):
    def render(self, stocks, **summary):
        return trade_report.render_trade_report(stocks, summary, {}, "2026-12-29 04:34:23")

    def test_failed_scan_has_reasons_without_trade_plans(self):
        stock = {
            "ticker": "TEST", "trend": "BULLISH", "market_session_date": "2026-12-28",
            "option_freshness": {"chain_latest_timestamp": "2026-12-29T12:34:22+00:00"},
            "actionability": {"status": "EXCLUDE", "reason": "DATA_INTEGRITY_FAILED"},
            "data_integrity": {"reason_codes": ["CHAIN_SESSION_MISMATCH"]},
        }
        result = self.render([stock], status="FAIL", option_quote_counts={"SESSION_MISMATCH": 108})
        self.assertIn("108 option quotes rejected", result)
        self.assertIn("Option quotes from a different session", result)
        self.assertEqual(result.count("TEST"), 1)
        self.assertNotIn("STOCK LEVELS", result)
        self.assertLess(len(result.splitlines()), 25)

    def test_recheck_first_only_best_contract_and_directional_r(self):
        watch = {
            "ticker": "TEST", "trend": "BULLISH", "trade_quality": 95,
            "entry_reference": 100, "stop": 95, "target_1": 110, "target_2": 115,
            "actionability": {"status": "WATCH", "warnings": ["TARGET_PATH_PARTIALLY_VALIDATED"]},
            "option_candidates": [{"ticker": "TEST270129C00100000", "volume": 0}, {"ticker": "OTHER"}]
        }
        recheck = dict(watch, ticker="CHECK", trend="BEARISH", trade_quality=85,
                       stop=102, target_1=95, target_2=93,
                       option_candidates=[{"ticker": "CHECK270129P00100000"}],
                       actionability={"status": "RECHECK_REQUIRED", "reason": "PRICE_IN_ENTRY_RANGE"})
        result = self.render([watch, recheck])
        self.assertLess(result.index("#1  CHECK"), result.index("#2  TEST"))
        self.assertIn("2.50R", result)
        self.assertIn("3.00R", result)
        self.assertIn("Volume 0", result)
        self.assertIn("Volume N/A", result)
        self.assertIn("only part of the target path", result)
        self.assertNotIn("OTHER", result)
        self.assertNotIn("READY", result)

    def test_empty_and_deferred(self):
        self.assertIn("NO QUALIFIED CANDIDATES", self.render([]))
        result = self.render([{"ticker": "HOLD", "actionability": {
            "status": "WAIT_FOR_EARNINGS_DATA", "reason": "EARNINGS_DATE_UNCONFIRMED"}}])
        self.assertIn("Deferred 1", result)
        self.assertIn("Earnings date unconfirmed", result)
        self.assertNotIn("TOP CONTRACT", result)


if __name__ == "__main__":
    unittest.main()
