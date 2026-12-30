import importlib
import io
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import earnings


class ScannerRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("dotenv.load_dotenv"), patch("anthropic.Anthropic"):
            cls.scanner = importlib.import_module("scanner")

    def test_fresh_import_does_not_run_scan_or_write_files(self):
        script = '''
import os
import sys
from unittest.mock import patch
import anthropic
import dotenv

def guard(event, args):
    if event == "open":
        path, mode, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise AssertionError("Import attempted a file write")
        if isinstance(path, str) and os.path.basename(path) == ".env":
            raise AssertionError("Import test must not read secrets")
    if event == "socket.connect":
        raise AssertionError("Import attempted a network connection")

sys.addaudithook(guard)
with patch("dotenv.load_dotenv"), patch("anthropic.Anthropic"):
    import scanner
assert callable(scanner.run_scan)
assert callable(scanner.main)
print("scanner import safe")
'''
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "scanner import safe")

    def test_main_enters_logging_context_before_running_scan(self):
        scanner = self.scanner
        with patch.object(scanner, "capture_scan_output") as capture, patch.object(
            scanner, "run_scan", return_value="finished"
        ) as run:
            def check_context():
                capture.return_value.__enter__.assert_called_once()
                return "finished"
            run.side_effect = check_context
            self.assertEqual(scanner.main(), "finished")
            capture.assert_called_once_with(Path(scanner.__file__).with_name("scan_output.txt"))
            capture.return_value.__exit__.assert_called_once()

    def test_stale_spy_stops_before_scanning(self):
        s = self.scanner
        frame = pd.DataFrame({"timestamp": pd.to_datetime(["2026-09-01"])})
        with (patch.object(s, "get_daily_batch", return_value={"SPY": frame, "TEST": frame}) as bars,
              patch.object(s, "add_indicators", return_value=frame),
              patch.object(s, "expected_completed_session", return_value=pd.Timestamp("2026-09-02").date()),
              redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "SPY session mismatch")):
            s.run_scan()
        bars.assert_called_once()

    def test_technical_failure_after_alignment_prevents_pass(self):
        s = self.scanner
        day = pd.Timestamp("2026-09-01")
        frame = pd.DataFrame({"timestamp": [day], "date": [day], "open": [1],
                              "close": [1], "low": [1], "high": [1]})
        with (patch.object(s, "get_daily_batch", return_value={"SPY": frame, "TEST": frame}),
              patch.object(s, "TICKERS", ["TEST"]),
              patch.object(s, "expected_completed_session", return_value=day.date()),
              patch.object(s, "add_indicators", return_value=frame),
              patch.object(s, "validate_daily_session_alignment", return_value={"status": "ALIGNED"}),
              patch.object(s, "build_market_regime", return_value={"status": "UNAVAILABLE"}),
              patch.object(s, "analyze_setup", side_effect=ValueError("forced")) as analyze,
              patch.object(s, "reconcile_saved_signals", return_value={}),
              patch.object(s, "save_validation_signals", return_value={"status": "SAVED", "saved_count": 0, "total_count": 0}),
              patch.object(s, "write_trade_report") as report,
              patch.object(s, "write_diagnostic_report"), redirect_stdout(io.StringIO())):
            s.run_scan()
        analyze.assert_called_once()
        result = report.call_args.kwargs["integrity_summary"]
        self.assertEqual(result["daily_counts"]["ERROR"], 1)
        self.assertNotEqual(result["status"], "PASS")

    def test_history_failures_are_visible_and_do_not_abort_pipeline(self):
        scanner = self.scanner
        history = {
            "status": "UNAVAILABLE", "reason": "VALIDATION_HISTORY_INVALID",
            "updates": [], "latest_by_ticker": {}, "total_count": None
        }
        frame = pd.DataFrame({"timestamp": pd.to_datetime(["2026-09-01"]), "close": [100]})
        stdout = io.StringIO()
        with (
            patch.object(scanner, "expected_completed_session", return_value=frame.timestamp.iloc[-1].date()),
            patch.object(scanner, "TICKERS", []),
            patch.object(scanner, "get_daily_batch", return_value={"SPY": frame, "TEST": frame}),
            patch.object(scanner, "add_indicators", side_effect=lambda value: value),
            patch.object(scanner, "validate_daily_session_alignment", return_value={"status": "ALIGNED"}),
            patch.object(scanner, "build_market_regime", return_value={"status": "UNAVAILABLE"}),
            patch.object(scanner, "reconcile_saved_signals", return_value=history),
            patch.object(scanner, "save_validation_signals", return_value={
                "status": "FAILED", "reason": "VALIDATION_HISTORY_INVALID",
                "saved_count": 0, "total_count": None
            }) as save,
            patch.object(scanner, "write_trade_report", side_effect=PermissionError) as report,
            patch.object(scanner, "write_diagnostic_report") as diagnostic,
            patch("socket.socket.connect", side_effect=AssertionError("Network disabled")),
            redirect_stdout(stdout)
        ):
            scanner.run_scan()
        text = stdout.getvalue()
        self.assertIn("Validation History: UNAVAILABLE", text)
        self.assertNotIn("No prior plan status changes", text)
        self.assertIn("Trade report writing failed", text)
        self.assertIn("Validation History Warning: VALIDATION_HISTORY_INVALID", text)
        self.assertIn("CLAUDE API TOKEN USAGE", text)
        self.assertIn("\n".join(scanner.build_candidate_summary_lines([])), text)
        self.assertNotIn("T/C/F", text)
        self.assertIs(report.call_args.kwargs["lifecycle_result"], history)
        diagnostic.assert_called_once()
        save.assert_called_once()

    def test_incomplete_inputs_skip_both_clients_and_keep_logs_safe(self):
        scanner = self.scanner
        dates = pd.bdate_range(end="2026-10-06", periods=120)
        closes = 100 + np.arange(120) * 0.02 + np.sin(np.arange(120) * 1.5) * 0.4
        closes[-1] = 103
        daily = pd.DataFrame({
            "date": dates, "timestamp": dates, "open": closes, "low": closes - 1.2,
            "high": closes + 1.2, "close": closes, "volume": [100] * 119 + [200]
        })
        response = earnings.requests.Response()
        response.status_code = 500
        response.url = "https://example.invalid/query?apikey=dummy-private-marker"
        terminal, error_output, report = io.StringIO(), io.StringIO(), io.StringIO()
        incomplete = {"latest_session_date": "2026-10-06", "session_complete": False}
        history = {"status": "SAVED", "saved_count": 0, "total_count": 0}
        with (
            patch.multiple(scanner, expected_completed_session=lambda now: dates[-1].date(), TICKERS=["TEST"]),
            patch.object(scanner, "get_daily_batch", return_value={"SPY": daily, "TEST": daily}),
            patch.object(scanner, "get_recent_news", return_value=[]),
            patch.object(scanner.time, "sleep"),
            patch.object(scanner, "get_option_chain", return_value={
                "contracts": [], "freshness": {"status": "REJECTED"}
            }),
            patch.object(scanner, "analyze_volume_profiles", return_value=incomplete),
            patch.object(scanner, "analyze_candidate") as news,
            patch.object(scanner, "analyze_volume_structure") as volume,
            patch.object(scanner, "save_validation_signals", return_value=history) as save,
            patch.object(scanner, "reconcile_saved_signals", return_value={}),
            patch("diagnostic_report.open") as report_open,
            patch("trade_report.open"),
            patch("scan_logging.open") as log_open,
            redirect_stdout(terminal), redirect_stderr(error_output)
        ):
            report_open.return_value.__enter__.return_value = report
            with (
                patch.object(earnings, "ALPHA_VANTAGE_API_KEY", "dummy-private-marker"),
                patch.object(earnings, "_calendar_cache", None),
                patch.object(earnings, "_calendar_failure", None),
                patch.object(earnings, "resolve_market_session_close", return_value=None),
                patch.object(earnings, "load_saved_cache", return_value=(None, "CACHE_MISSING")),
                patch.object(earnings.requests, "get", return_value=response)
            ):
                scanner.main()
            self.assertEqual(len(save.call_args.args[0]), 1)
            news.assert_not_called()
            volume.assert_not_called()
            self.assertIn("NO_VALID_NEWS_ARTICLES", report.getvalue())
            self.assertIn("EARNINGS_HTTP_500", terminal.getvalue())
            log = "".join(call.args[0] for call in log_open.return_value.write.call_args_list)
            self.assertIn("EARNINGS_HTTP_500", log)
            for output in (terminal.getvalue(), error_output.getvalue(), log, report.getvalue()):
                self.assertNotIn("dummy-private-marker", output)

    def test_option_first_matches_previous_scoring_for_viable_contracts(self):
        from tests.test_claude_ranker import valid_result
        s = self.scanner
        contract = {"abs_delta": 0.55, "dte": 35, "open_interest": 1000,
                    "spread_percent": 5, "daily_volume_freshness_status": "UNAVAILABLE"}
        def evaluate(stock, analysis):
            stock["final_score"] = s.calculate_final_score(stock, analysis)["final_score"]
            return s.calculate_trade_quality(stock)["trade_quality"]

        for score in (75, 85, 99):
            base = {"ticker": "MSFT", "trend": "BULLISH", "score": score, "risk_pct": 4}
            previous = dict(base)
            previous_analysis = valid_result()
            previous["option_candidates"] = s.rank_option_contracts([contract.copy()])
            current = dict(base, option_candidates=s.rank_option_contracts([contract.copy()]))
            with (patch.object(s, "catalyst_skip_reason", return_value=None),
                  patch.object(s, "analyze_candidate", return_value=valid_result()) as send):
                rejected = s.analyze_after_option_check(dict(base, option_candidates=[]))
                self.assertEqual(rejected["failure_reason"], "NO_VIABLE_OPTION")
                send.assert_not_called()
                analysis = s.analyze_after_option_check(current)
                send.assert_called_once_with(current)
            self.assertEqual(evaluate(current, analysis), evaluate(previous, previous_analysis))

    def test_market_regime_still_adjusts_production_trade_quality(self):
        for direction, regime, adjustment in (
            ("BULLISH", "BULLISH", 3), ("BULLISH", "BEARISH", -3),
            ("BEARISH", "BEARISH", 3), ("BEARISH", "BULLISH", -3),
            ("BULLISH", "NEUTRAL", 0)
        ):
            with self.subTest(direction=direction, regime=regime):
                stock = {
                    "trend": direction, "final_score": 80, "risk_pct": 4,
                    "option_candidates": [{"option_score": 80}],
                    "market_regime": {"status": "AVAILABLE", "regime": regime, "confidence": "HIGH"}
                }
                result = self.scanner.calculate_trade_quality(stock)
                self.assertEqual(result["pre_regime_trade_quality"], 83)
                self.assertEqual(result["trade_quality"], 83 + adjustment)
                self.assertEqual(stock["market_regime_adjustment"], adjustment)


if __name__ == "__main__":
    unittest.main()
