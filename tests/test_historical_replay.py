import json
import unittest

import tempfile

from pathlib import Path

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
            result = save_validation_signals([stock], path=path)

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
            save_validation_signals([stock], path=path)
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
