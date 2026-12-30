import unittest

import numpy as np
import pandas as pd

from market_regime import (
    build_market_regime,
    calculate_market_regime_adjustment
)


def make_benchmark(
    vote,
    periods=90,
    current_atr_pct=1.0,
    start="2026-01-02"
):
    dates = pd.bdate_range(
        start,
        periods=periods
    )

    if vote == "BULLISH":
        close = 100.0
        ema20 = 95.0
        ema50 = 90.0
        ema20_slope = 0.50
        ema50_slope = 0.20
    elif vote == "BEARISH":
        close = 90.0
        ema20 = 95.0
        ema50 = 100.0
        ema20_slope = -0.50
        ema50_slope = -0.20
    else:
        close = 100.0
        ema20 = 100.0
        ema50 = 100.0
        ema20_slope = 0.0
        ema50_slope = 0.0

    atr_percent_history = np.linspace(
        0.5,
        1.5,
        periods
    )
    atr_percent_history[-1] = (
        current_atr_pct
    )

    return pd.DataFrame({
        "date": dates,
        "close": [close] * periods,
        "ema20": [ema20] * periods,
        "ema50": [ema50] * periods,
        "ema20_slope_pct":
            [ema20_slope] * periods,
        "ema50_slope_pct":
            [ema50_slope] * periods,
        "atr14": (
            atr_percent_history
            * close
            / 100.0
        )
    })


class MarketRegimeTests(unittest.TestCase):

    def test_malformed_spy_fails_closed_with_or_without_expected_session(self):
        valid = make_benchmark("BULLISH")
        malformed_frames = [
            [], {}, pd.DataFrame(),
            valid.drop(columns=["date"]),
            valid.assign(date="not a date"),
            pd.concat([valid, valid[["date"]]], axis=1)
        ]
        for frame in malformed_frames:
            for expected in (None, valid.iloc[-1]["date"].date()):
                with self.subTest(type=type(frame).__name__, expected=expected):
                    result = build_market_regime(
                        {"SPY": frame, "QQQ": valid, "IWM": valid},
                        expected_session=expected
                    )
                    self.assertEqual(result["status"], "UNAVAILABLE")
                    self.assertEqual(calculate_market_regime_adjustment("BULLISH", result), 0)

    def test_invalid_expected_session_fails_closed(self):
        frames = {symbol: make_benchmark("BULLISH") for symbol in ("SPY", "QQQ", "IWM")}
        for expected in ("bad date", "NaT", pd.NaT):
            with self.subTest(expected=expected):
                result = build_market_regime(frames, expected_session=expected)
                self.assertEqual(result["status"], "UNAVAILABLE")
                self.assertEqual(result["reason"], "REGIME_SESSION_INVALID")

    def test_confirmed_bullish_regime_is_high_confidence(self):
        frames = {
            "SPY": make_benchmark("BULLISH"),
            "QQQ": make_benchmark("BULLISH"),
            "IWM": make_benchmark("BULLISH")
        }

        result = build_market_regime(frames)

        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["regime"], "BULLISH")
        self.assertEqual(result["confidence"], "HIGH")
        self.assertEqual(result["regime_score"], 4)
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BULLISH",
                result
            ),
            3
        )
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BEARISH",
                result
            ),
            -3
        )

    def test_confirmed_bearish_regime_is_symmetric(self):
        frames = {
            "SPY": make_benchmark("BEARISH"),
            "QQQ": make_benchmark("BEARISH"),
            "IWM": make_benchmark("BEARISH")
        }

        result = build_market_regime(frames)

        self.assertEqual(result["regime"], "BEARISH")
        self.assertEqual(result["regime_score"], -4)
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BEARISH",
                result
            ),
            3
        )

    def test_mixed_benchmarks_produce_neutral_regime(self):
        frames = {
            "SPY": make_benchmark("BULLISH"),
            "QQQ": make_benchmark("BEARISH"),
            "IWM": make_benchmark("NEUTRAL")
        }

        result = build_market_regime(frames)

        self.assertEqual(result["regime"], "NEUTRAL")
        self.assertEqual(result["regime_score"], 1)
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BULLISH",
                result
            ),
            0
        )

    def test_extreme_volatility_reduces_confidence_not_direction(self):
        frames = {
            "SPY": make_benchmark(
                "BULLISH",
                current_atr_pct=5.0
            ),
            "QQQ": make_benchmark("BULLISH"),
            "IWM": make_benchmark("BULLISH")
        }

        result = build_market_regime(frames)

        self.assertEqual(result["regime"], "BULLISH")
        self.assertEqual(
            result["volatility"]["context"],
            "EXTREME"
        )
        self.assertEqual(result["confidence"], "LOW")
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BULLISH",
                result
            ),
            1
        )

    def test_session_mismatch_disables_adjustment(self):
        spy = make_benchmark("BULLISH")
        qqq = make_benchmark("BULLISH")
        iwm = make_benchmark("BULLISH")
        iwm.loc[iwm.index[-1], "date"] = (
            iwm.iloc[-1]["date"]
            + pd.Timedelta(days=1)
        )

        result = build_market_regime({
            "SPY": spy,
            "QQQ": qqq,
            "IWM": iwm
        })

        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(
            result["reason"],
            "REGIME_SESSION_MISMATCH"
        )
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BULLISH",
                result
            ),
            0
        )

    def test_missing_benchmark_fails_closed(self):
        result = build_market_regime({
            "SPY": make_benchmark("BULLISH"),
            "QQQ": make_benchmark("BULLISH")
        })

        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(
            result["reason"],
            "REGIME_BENCHMARK_MISSING"
        )
        self.assertEqual(
            calculate_market_regime_adjustment(
                "BULLISH",
                result
            ),
            0
        )

    def test_expected_session_prevents_look_ahead(self):
        frames = {
            "SPY": make_benchmark("BULLISH"),
            "QQQ": make_benchmark("BULLISH"),
            "IWM": make_benchmark("BULLISH")
        }
        expected_session = frames[
            "SPY"
        ].iloc[-2]["date"].date()

        point_in_time = build_market_regime(
            {
                symbol: frame.iloc[:-1].copy()
                for symbol, frame in frames.items()
            },
            expected_session=expected_session
        )
        full_history = build_market_regime(
            frames,
            expected_session=expected_session
        )

        self.assertEqual(full_history, point_in_time)


if __name__ == "__main__":
    unittest.main()
