import json
import unittest

import tempfile

from pathlib import Path
from unittest.mock import patch

import historical_replay

from historical_replay import (
    build_validation_signal,
    evaluate_saved_plan_lifecycle,
    reconcile_saved_signals,
    replay_trade_plan,
    save_validation_signals,
    summarize_replay_results
)


def signal():
    return {
        "trend": "BULLISH",
        "market_session_date": "2026-09-01",
        "entry_reference": 100,
        "stop": 95,
        "target_1": 107.5,
        "target_2": 112.5,
        "trade_quality": 92
    }


class HistoricalReplayTests(unittest.TestCase):

    def test_first_full_session_uses_eastern_open_and_session_calendar(self):
        days = ["2026-11-25", "2026-11-27", "2026-11-30"]
        bars = [dict(date=day, open=100, low=99, high=102, close=101) for day in days]
        for stamp, expected in (
            ("2026-11-25T22:00:00Z", days[1]), ("2026-11-27T14:29:00Z", days[1]),
            ("2026-11-27T14:30:00Z", days[2]), ("2026-11-27T17:55:00Z", days[2]),
            ("2026-11-27T18:30:00Z", days[2]), ("2026-11-28T16:00:00Z", days[2])
        ):
            with self.subTest(stamp=stamp):
                plan = dict(signal(), market_session_date=days[0], scan_as_of_utc=stamp)
                result = replay_trade_plan(plan, bars, session_dates=days)
                lifecycle = evaluate_saved_plan_lifecycle(plan, bars, days[-1], session_dates=days)
                self.assertEqual(result["entry_date"], expected)
                self.assertEqual(lifecycle["entry_date"], expected)

    def test_rolling_window_preserves_terminal_and_flags_unresolved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            records = {key: dict(signal(), ticker="TEST", lifecycle={"status": status})
                       for key, status in (("done", "TARGET_2_REACHED"), ("open", "WAITING"))}
            path.write_text(json.dumps(records))
            bars = [dict(date="2026-12-01", open=100, low=90, high=110, close=105)]
            result = reconcile_saved_signals({"TEST": bars}, "2026-12-01", path)
            saved = json.loads(path.read_text())
            self.assertEqual(saved["done"], records["done"])
            self.assertEqual(saved["open"]["history_warning"], "INSUFFICIENT_HISTORY")
            self.assertEqual(saved["open"]["lifecycle"], records["open"]["lifecycle"])
            self.assertEqual(result["updates"][0]["status"], "INSUFFICIENT_HISTORY")
            self.assertEqual(replay_trade_plan(records["open"], bars)["status"], "INSUFFICIENT_HISTORY")

    def test_repeated_plan_keeps_original_observation(self):
        stock = dict(signal(), ticker="TEST", entry_lifecycle={"plan_id": "plan"})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            save_validation_signals([stock], "2026-09-01T21:00:00Z", path)
            original = path.read_bytes()
            result = save_validation_signals([dict(stock, trade_quality=55)], "2026-09-02T10:00:00Z", path)
            self.assertEqual(result["saved_count"], 0)
            self.assertEqual(path.read_bytes(), original)

    def test_legacy_early_entry_warns_and_excluded_plan_stays_out_of_summary(self):
        original = {"status": "STOP_REACHED", "entry_date": "2026-09-02"}
        record = dict(signal(), ticker="TEST", lifecycle=original, actionability_status="EXCLUDE",
                      scan_as_of_utc="2026-09-02T19:56:00Z")
        bars = [{"date": "2026-09-03", "open": 100, "low": 99, "high": 103, "close": 102}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            path.write_text(json.dumps({"id": record}))
            result = reconcile_saved_signals({"TEST": bars}, "2026-09-03", path)
            self.assertIn("EVENT_BEFORE_ELIGIBLE_SESSION", result["warnings"][0])
            self.assertEqual(json.loads(path.read_text())["id"]["lifecycle"], original)
        results = historical_replay.replay_saved_signals([record], {"TEST": bars})
        self.assertEqual(summarize_replay_results(results)["90-100"]["signals"], 0)

    def test_invalid_saved_plan_fails_closed(self):
        for override in (
            {"trend": "UNKNOWN"}, {"entry_reference": float("nan")},
            {"stop": float("inf")}, {"target_1": 99},
            {"entry_range_low": float("nan")}, {"market_session_date": "bad"}
        ):
            with self.subTest(override=override):
                saved = signal() | override
                self.assertEqual(evaluate_saved_plan_lifecycle(
                    saved, [], current_session="2026-09-02"
                )["status"], "INVALID")
                with self.assertRaises(ValueError):
                    replay_trade_plan(saved, [])

    def test_gap_through_stop_cannot_turn_into_later_winner(self):
        for direction in ("BULLISH", "BEARISH"):
            with self.subTest(direction=direction):
                saved = signal()
                saved["trend"] = direction
                bars = [
                    {"date": "2026-09-02", "open": 100, "high": 101, "low": 99, "close": 100},
                    {"date": "2026-09-03", "open": 90, "high": 94, "low": 89, "close": 92},
                    {"date": "2026-09-04", "open": 102, "high": 114, "low": 98, "close": 113}
                ]
                if direction == "BEARISH":
                    saved.update(stop=105, target_1=92.5, target_2=87.5)
                    bars = [dict(bar, open=200-bar["open"], high=200-bar["low"],
                                 low=200-bar["high"], close=200-bar["close"]) for bar in bars]
                result = replay_trade_plan(saved, bars)
                for key in ("target_1", "target_2"):
                    self.assertEqual(result[key]["outcome"], "STOP")
                    self.assertEqual(result[key]["r_multiple"], -2.0)
                    self.assertTrue(result[key]["gap_exit"])
                    self.assertEqual(result[key]["event_date"], "2026-09-03")
                lifecycle = evaluate_saved_plan_lifecycle(saved, bars, current_session="2026-09-04")
                self.assertEqual(lifecycle["status"], "STOP_REACHED")
                self.assertEqual(lifecycle["event_date"], "2026-09-03")

    def test_gap_beyond_targets_is_detected_without_optimistic_fill(self):
        for direction in ("BULLISH", "BEARISH"):
            with self.subTest(direction=direction):
                saved = signal()
                bars = [
                    {"date": "2026-09-02", "open": 100, "high": 101, "low": 99, "close": 100},
                    {"date": "2026-09-03", "open": 120, "high": 122, "low": 119, "close": 121}
                ]
                if direction == "BEARISH":
                    saved.update(trend=direction, stop=105, target_1=92.5, target_2=87.5)
                    bars = [dict(bar, open=200-bar["open"], high=200-bar["low"],
                                 low=200-bar["high"], close=200-bar["close"]) for bar in bars]
                result = replay_trade_plan(saved, bars)
                self.assertEqual(result["target_1"]["r_multiple"], 1.5)
                self.assertEqual(result["target_2"]["r_multiple"], 2.5)
                self.assertEqual(evaluate_saved_plan_lifecycle(
                    saved, bars, current_session="2026-09-03"
                )["status"], "TARGET_2_REACHED")

    def test_partial_windows_remain_waiting_or_open(self):
        waiting = [{"date": "2026-09-02", "open": 104, "high": 105, "low": 103, "close": 104}]
        self.assertEqual(replay_trade_plan(signal(), waiting)["status"], "WAITING")
        self.assertEqual(replay_trade_plan(signal(), [])["status"], "WAITING")
        self.assertEqual(replay_trade_plan(signal(), waiting, max_entry_wait_sessions=1)["status"], "ENTRY_EXPIRED")

        bars = [{"date": "2026-09-02", "open": 100, "high": 102, "low": 99, "close": 101}]
        result = replay_trade_plan(signal(), bars)
        self.assertEqual(result["target_1"]["outcome"], "OPEN")
        self.assertIsNone(result["target_1"]["r_multiple"])
        summary = summarize_replay_results([result])["90-100"]["target_1"]
        self.assertEqual(summary["count"], 0)
        self.assertIsNone(summary["mean_r"])
        completed = replay_trade_plan(signal(), bars, max_holding_sessions=1)
        self.assertEqual(completed["target_1"]["outcome"], "TIME_EXIT")
        self.assertEqual(completed["target_1"]["r_multiple"], 0.2)

    def test_replay_and_lifecycle_share_range_entry(self):
        saved = signal() | {"entry_range_low": 99, "entry_range_high": 100}
        bars = [{"date": "2026-09-02", "open": 99.5, "high": 99.8, "low": 99, "close": 99.5}]
        self.assertEqual(replay_trade_plan(saved, bars)["status"], "ENTERED")
        self.assertTrue(evaluate_saved_plan_lifecycle(saved, bars, current_session="2026-09-02")["entry_reached"])

    def test_corrupt_history_is_preserved_by_save_and_reconcile(self):
        stock = signal() | {"ticker": "TEST", "entry_lifecycle": {"plan_id": "new-plan"}}
        for content in (b'{broken', b'[]', b'{"plan": 42}', b'\xff', b'{"plan":{"ticker":"TEST","market_session_date":"bad"}}'):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "signals.json"
                path.write_bytes(content)
                result = save_validation_signals([stock], path=path, scan_as_of_utc="2026-09-01T21:00:00Z")
                self.assertEqual(result["status"], "FAILED")
                self.assertEqual(result["reason"], "VALIDATION_HISTORY_INVALID")
                result = reconcile_saved_signals({}, "2026-09-02", path=path)
                self.assertEqual(result["status"], "UNAVAILABLE")
                self.assertEqual(path.read_bytes(), content)

    def test_read_failure_prevents_history_replacement(self):
        with patch.object(Path, "read_text", side_effect=PermissionError), patch.object(
            historical_replay, "_save_signal_records"
        ) as write:
            result = save_validation_signals([], path="unused.json")
            self.assertEqual(result["reason"], "VALIDATION_HISTORY_READ_FAILED")
            self.assertEqual(reconcile_saved_signals({}, "2026-09-02", path="unused.json")["status"], "UNAVAILABLE")
            write.assert_not_called()

    def test_write_failure_preserves_history_and_cleans_temporary_file(self):
        stock = signal() | {"ticker": "TEST", "entry_range_low": 99, "entry_range_high": 100,
                            "entry_lifecycle": {"plan_id": "old-plan"}}
        bars = [{"date": "2026-09-02", "open": 100, "high": 101, "low": 99, "close": 100}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "signals.json"
            save_validation_signals([stock], path=path, scan_as_of_utc="2026-09-01T21:00:00Z")
            original = path.read_bytes()
            with patch.object(Path, "replace", side_effect=PermissionError):
                result = reconcile_saved_signals({"TEST": bars}, "2026-09-02", path=path)
                self.assertEqual(result["status"], "FAILED")
                self.assertEqual(result["latest_by_ticker"]["TEST"]["status"], "ENTRY_RANGE_REACHED")
                stock["entry_lifecycle"]["plan_id"] = "new-plan"
                result = save_validation_signals([stock], path=path, scan_as_of_utc="2026-09-01T21:00:00Z")
                self.assertEqual(result["status"], "FAILED")
                self.assertEqual(result["total_count"], 1)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_ignores_signal_bar_and_resolves_collision_stop_first(self):
        bars = [
            {
                "date": "2026-09-01", "open": 99,
                "high": 120, "low": 90, "close": 110
            },
            {
                "date": "2026-09-02", "open": 100,
                "high": 108, "low": 94, "close": 106
            }
        ]

        result = replay_trade_plan(signal(), bars)

        self.assertEqual(result["entry_date"], "2026-09-02")
        self.assertEqual(result["target_1"]["outcome"], "STOP")
        self.assertTrue(result["target_1"]["same_bar_collision"])

    def test_score_band_summary_reports_r(self):
        result = replay_trade_plan(signal(), [
            {
                "date": "2026-09-02", "open": 100,
                "high": 108, "low": 99, "close": 108
            }
        ])

        summary = summarize_replay_results([result])

        self.assertEqual(
            summary["90-100"]["target_1"]["target_hit_rate_pct"],
            100.0
        )
        self.assertEqual(summary["90-100"]["target_1"]["mean_r"], 1.5)

    def test_validation_signal_history_round_trips(self):
        stock = signal()
        stock.update({
            "ticker": "TEST",
            "entry_lifecycle": {
                "plan_id": "plan-1",
                "generated_session": "2026-09-01"
            },
            "entry_method": "VOLUME_SUPPORT_RANGE",
            "entry_range_low": 99,
            "entry_range_high": 100,
            "catalyst_analysis": {"catalyst_score": 65},
            "market_regime": {
                "status": "AVAILABLE",
                "regime": "BULLISH",
                "confidence": "HIGH",
                "regime_score": 4,
                "as_of_session": "2026-09-01",
                "ruleset_version": 1,
                "volatility": {
                    "context": "NORMAL",
                    "atr_percentile": 50.0
                },
                "benchmarks": {
                    "SPY": {"vote": "BULLISH"},
                    "QQQ": {"vote": "BULLISH"},
                    "IWM": {"vote": "BULLISH"}
                }
            },
            "market_regime_adjustment": 3,
            "data_integrity": {"status": "PASS"},
            "actionability": {"status": "WATCH"}
        })

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "signals.json"
            result = save_validation_signals([stock], path=path, scan_as_of_utc="2026-09-01T21:00:00Z")

            self.assertEqual(result["status"], "SAVED")
            self.assertEqual(result["total_count"], 1)
            self.assertTrue(path.exists())

        record = build_validation_signal(stock)
        self.assertEqual(record["plan_id"], "plan-1")
        self.assertEqual(record["catalyst_score"], 65)
        self.assertEqual(record["market_regime"], "BULLISH")
        self.assertEqual(record["market_regime_adjustment"], 3)
        self.assertEqual(
            record["market_regime_benchmarks"]["SPY"],
            "BULLISH"
        )

    def test_saved_entry_range_is_reached_on_later_bar(self):
        saved = signal()
        saved.update({
            "entry_range_low": 99,
            "entry_range_high": 101
        })

        lifecycle = evaluate_saved_plan_lifecycle(
            saved,
            [{
                "date": "2026-09-02",
                "open": 103,
                "high": 103,
                "low": 100,
                "close": 101
            }],
            current_session="2026-09-02"
        )

        self.assertEqual(
            lifecycle["status"],
            "ENTRY_RANGE_REACHED"
        )
        self.assertEqual(lifecycle["entry_date"], "2026-09-02")

    def test_waiting_plan_does_not_expire_before_wait_window(self):
        saved = signal()
        saved.update({
            "entry_range_low": 99,
            "entry_range_high": 100
        })

        lifecycle = evaluate_saved_plan_lifecycle(
            saved,
            [{
                "date": "2026-09-02",
                "open": 104,
                "high": 105,
                "low": 103,
                "close": 104
            }],
            current_session="2026-09-02"
        )

        self.assertEqual(lifecycle["status"], "WAITING")

    def test_reconciliation_persists_lifecycle_update(self):
        stock = signal()
        stock.update({
            "ticker": "TEST",
            "entry_lifecycle": {
                "plan_id": "plan-1",
                "generated_session": "2026-09-01"
            },
            "entry_method": "VOLUME_SUPPORT_RANGE",
            "entry_range_low": 99,
            "entry_range_high": 101,
            "catalyst_analysis": {},
            "data_integrity": {},
            "actionability": {"status": "WATCH"}
        })

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "signals.json"
            save_validation_signals([stock], path=path, scan_as_of_utc="2026-09-01T21:00:00Z")
            result = reconcile_saved_signals(
                {
                    "TEST": [{
                        "date": "2026-09-02",
                        "open": 103,
                        "high": 103,
                        "low": 100,
                        "close": 101
                    }]
                },
                current_session="2026-09-02",
                path=path
            )

            persisted = json.loads(
                path.read_text(encoding="utf-8")
            )

        self.assertEqual(result["status"], "UPDATED")
        self.assertEqual(
            persisted["plan-1"]["lifecycle"]["status"],
            "ENTRY_RANGE_REACHED"
        )


if __name__ == "__main__":
    unittest.main()
