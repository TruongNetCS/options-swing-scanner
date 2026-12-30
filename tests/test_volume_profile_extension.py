import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

import volume_profile

from volume_profile import (
    PROFILE_BINS,
    TARGET_VALIDATION_MAX_BINS,
    build_target_validation_context_from_hourly,
    build_volume_profile,
    calculate_adaptive_profile_bins,
    cluster_volume_levels,
    get_intraday_bars,
    load_intraday_cache
)


def make_hourly_history(session_count):
    dates = pd.bdate_range(
        "2024-01-02",
        periods=session_count
    )

    centers = np.linspace(
        50.0,
        150.0,
        session_count
    )

    return pd.DataFrame(
        {
            "session_date": dates.date,
            "datetime": dates.tz_localize(
                "America/New_York"
            ) + pd.Timedelta(hours=9, minutes=30),
            "open": centers - 0.5,
            "high": centers + 2.0,
            "low": centers - 2.0,
            "close": centers + 0.5,
            "volume": np.linspace(
                1000.0,
                2000.0,
                session_count
            )
        }
    )


def make_base_result(hourly):
    return {
        "profiles": {
            f"{period}d": build_volume_profile(
                hourly,
                session_count=period
            )
            for period in (20, 60, 120)
        }
    }


class ExtendedVolumeProfileTests(unittest.TestCase):
    def test_volume_only_enters_overlapping_bins(self):
        # The first bar fixes three $1 bins and contributes 10 to each.
        for low, high, expected in (
            (100.00, 100.20, [90, 0, 0]),
            (100.00, 101.00, [90, 0, 0]),
            (101.00, 102.00, [0, 90, 0]),
            (100.75, 101.25, [45, 45, 0]),
            (100.50, 103.00, [30, 30, 30]),
            (100.00, 100.00, [90, 0, 0]),
            (100.50, 100.50, [90, 0, 0]),
            (101.00, 101.00, [0, 90, 0]),
            (103.00, 103.00, [0, 0, 90]),
        ):
            with self.subTest(low=low, high=high):
                bars = pd.DataFrame({
                    "session_date": [datetime(2026, 1, 5).date()] * 2,
                    "low": [100, low], "high": [103, high],
                    "close": [102, high], "volume": [30, 90],
                })
                result = build_volume_profile(bars, session_count=1, bin_count=3)
                volumes = result["profile"]["volume"].to_numpy()
                np.testing.assert_allclose(volumes, np.array(expected) + 10)
                self.assertAlmostEqual(volumes.sum(), bars["volume"].sum())

    def test_last_session_requires_every_slot_until_official_close(self):
        for hour, slots in ((16, 13), (13, 7)):
            times = pd.date_range("2025-11-28 09:30", periods=slots, freq="30min",
                                  tz="America/New_York")
            close = times[0].replace(hour=hour, minute=0).to_pydatetime()
            bars = pd.DataFrame({"datetime": times, "session_date": times.date, "volume": 20,
                                 "open": 100, "low": 99, "high": 101, "close": 100})
            check = volume_profile.latest_session_complete
            self.assertTrue(check(bars, close.date(), close))
            self.assertFalse(check(bars.iloc[:-1], close.date(), close))
            self.assertFalse(check(bars.drop(index=2), close.date(), close))
            self.assertFalse(check(bars.assign(volume=0), close.date(), close))


    def test_recent_incomplete_cache_refreshes_before_profile_calculation(self):
        times = pd.date_range("2025-11-28 09:30", periods=7, freq="30min", tz="America/New_York")
        close = times[0].replace(hour=13, minute=0).to_pydatetime()
        bars = pd.DataFrame({"datetime": times, "timestamp": times.astype(str), "volume": 20,
                             "open": 100, "low": 99, "high": 101, "close": 100})
        bars.attrs.update(intraday_cache_expired=False, requested_start_utc="2020-01-01T00:00:00Z")
        last = {"t": times[-1].isoformat(), "o": 100, "h": 101, "l": 99, "c": 100, "v": 20}
        v = volume_profile
        with (patch.object(v, "get_market_session_close", return_value=close),
              patch.object(v, "load_intraday_cache", return_value=bars.iloc[:-1]),
              patch.object(v, "save_intraday_cache") as save,
              patch.object(v, "download_intraday_window", side_effect=[[], [last]]) as download,
              patch.object(v, "get_intraday_http_session"),
              patch.object(v, "ALPACA_API_KEY", "test"), patch.object(v, "ALPACA_SECRET_KEY", "test"),
              patch.object(v, "build_hourly_bars") as build):
            result = v.analyze_volume_profiles("TEST", expected_session=close.date())
            self.assertFalse(result["session_complete"])
            build.assert_not_called()
            save.assert_not_called()
            repaired = v.get_intraday_bars("TEST", expected_close=close)
            self.assertTrue(v.latest_session_complete(v.filter_regular_session(repaired), close.date(), close))
            self.assertEqual(download.call_count, 2)

    def test_adaptive_bins_preserve_resolution_with_cap(self):
        hourly = make_hourly_history(300)

        expanded = calculate_adaptive_profile_bins(
            hourly,
            session_count=300,
            reference_bin_width=0.50
        )

        capped = calculate_adaptive_profile_bins(
            hourly,
            session_count=300,
            reference_bin_width=0.01
        )

        self.assertGreater(expanded, PROFILE_BINS)
        self.assertLessEqual(
            expanded,
            TARGET_VALIDATION_MAX_BINS
        )
        self.assertEqual(
            capped,
            TARGET_VALIDATION_MAX_BINS
        )

    def test_context_builds_252_and_available_depth_profiles(self):
        hourly = make_hourly_history(300)

        result = (
            build_target_validation_context_from_hourly(
                hourly,
                make_base_result(hourly)
            )
        )

        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["sessions_used"], 300)
        self.assertEqual(
            set(result["profiles"]),
            {"252d", "300d"}
        )
        self.assertTrue(
            all(
                profile["validation_only"]
                for profile
                in result["profiles"].values()
            )
        )
        self.assertLess(
            result["profile_low"],
            make_base_result(hourly)["profiles"][
                "120d"
            ]["profile_low"]
        )

    def test_context_is_insufficient_without_deeper_sessions(self):
        hourly = make_hourly_history(120)

        result = (
            build_target_validation_context_from_hourly(
                hourly,
                make_base_result(hourly)
            )
        )

        self.assertEqual(
            result["status"],
            "INSUFFICIENT"
        )
        self.assertEqual(
            result["reason"],
            "NO_SESSIONS_BEYOND_BASE_PROFILE"
        )

    def test_validation_clustering_can_retain_single_timeframe(self):
        levels = [
            {
                "timeframe": "252D",
                "type": "POC",
                "price": 100.0,
                "weight": 3.0
            }
        ]

        production = cluster_volume_levels(
            levels,
            current_price=100.0
        )

        validation = cluster_volume_levels(
            levels,
            current_price=100.0,
            max_clusters=None,
            include_single_timeframe=True
        )

        self.assertEqual(production, [])
        self.assertEqual(len(validation), 1)
        self.assertEqual(
            validation[0]["timeframes"],
            ["252D"]
        )


class IntradayCoverageCacheTests(unittest.TestCase):

    def test_expired_cache_can_be_loaded_as_refresh_base(self):
        with TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            cached = pd.DataFrame({
                "datetime": [
                    pd.Timestamp(
                        "2026-09-12T20:00:00Z"
                    )
                ]
            })

            with patch.object(
                volume_profile,
                "INTRADAY_CACHE_DIR",
                cache_dir
            ):
                cache_path = (
                    volume_profile.get_intraday_cache_path(
                        "TEST"
                    )
                )
                cache_dir.mkdir(
                    parents=True,
                    exist_ok=True
                )
                cached.to_pickle(cache_path)

                old_timestamp = (
                    datetime.now(timezone.utc)
                    - timedelta(days=2)
                ).timestamp()
                volume_profile.os.utime(
                    cache_path,
                    (old_timestamp, old_timestamp)
                )

                self.assertIsNone(
                    load_intraday_cache("TEST")
                )

                refresh_base = load_intraday_cache(
                    "TEST",
                    allow_expired=True
                )

        self.assertIsNotNone(refresh_base)
        self.assertTrue(
            refresh_base.attrs[
                "intraday_cache_expired"
            ]
        )

    def test_expired_covered_cache_fetches_only_recent_tail(self):
        now = pd.Timestamp.now(tz="UTC")
        cached = pd.DataFrame({
            "datetime": [
                now - pd.Timedelta(days=220),
                now - pd.Timedelta(days=2)
            ]
        })
        cached.attrs["requested_start_utc"] = (
            now - pd.Timedelta(days=810)
        ).isoformat()
        cached.attrs[
            "intraday_cache_expired"
        ] = True

        response = Mock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "bars": [],
            "next_page_token": None
        }

        session = Mock()
        session.get.return_value = response

        with patch.object(
            volume_profile,
            "load_intraday_cache",
            return_value=cached
        ), patch.object(
            volume_profile,
            "load_intraday_checkpoint",
            return_value=None
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ), patch.object(
            volume_profile,
            "get_intraday_http_session",
            return_value=session
        ), patch.object(
            volume_profile,
            "save_intraday_cache"
        ) as save_cache:
            result = get_intraday_bars("TEST")

        request_start = pd.Timestamp(
            session.get.call_args.kwargs[
                "params"
            ]["start"]
        )

        self.assertGreater(
            request_start,
            now - pd.Timedelta(days=4)
        )
        pd.testing.assert_frame_equal(
            result.reset_index(drop=True),
            cached.reset_index(drop=True)
        )
        save_cache.assert_not_called()

    def test_successful_tail_refresh_preserves_deep_coverage(self):
        now = pd.Timestamp.now(tz="UTC")
        timestamps = [
            now - pd.Timedelta(days=220),
            now - pd.Timedelta(days=2)
        ]
        cached = pd.DataFrame({
            "open": [100.0, 101.0],
            "high": [101.0, 102.0],
            "low": [99.0, 100.0],
            "close": [100.5, 101.5],
            "volume": [1000, 1100],
            "timestamp": [
                value.isoformat()
                for value in timestamps
            ],
            "datetime": [
                value.tz_convert(
                    "America/New_York"
                )
                for value in timestamps
            ]
        })
        deep_start = (
            now - pd.Timedelta(days=810)
        )
        cached.attrs["requested_start_utc"] = (
            deep_start.isoformat()
        )
        cached.attrs[
            "intraday_cache_expired"
        ] = True

        new_timestamp = (
            now - pd.Timedelta(hours=1)
        )
        response = Mock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "bars": [{
                "o": 102.0,
                "h": 103.0,
                "l": 101.0,
                "c": 102.5,
                "v": 1200,
                "t": new_timestamp.isoformat()
            }],
            "next_page_token": None
        }

        session = Mock()
        session.get.return_value = response

        with patch.object(
            volume_profile,
            "load_intraday_cache",
            return_value=cached
        ), patch.object(
            volume_profile,
            "load_intraday_checkpoint",
            return_value=None
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ), patch.object(
            volume_profile,
            "get_intraday_http_session",
            return_value=session
        ), patch.object(
            volume_profile,
            "save_intraday_cache"
        ) as save_cache:
            result = get_intraday_bars("TEST")

        self.assertEqual(len(result), 3)
        saved_start = pd.Timestamp(
            save_cache.call_args.kwargs[
                "requested_start_utc"
            ]
        )
        self.assertLessEqual(
            saved_start,
            deep_start
        )

    def test_failed_tail_refresh_does_not_promote_stale_cache(self):
        now = pd.Timestamp.now(tz="UTC")
        cached = pd.DataFrame({
            "datetime": [
                now - pd.Timedelta(days=220),
                now - pd.Timedelta(days=2)
            ]
        })
        cached.attrs["requested_start_utc"] = (
            now - pd.Timedelta(days=230)
        ).isoformat()
        cached.attrs[
            "intraday_cache_expired"
        ] = True

        session = Mock()
        session.get.side_effect = (
            volume_profile.requests.exceptions.ConnectionError(
                "reset"
            )
        )

        with patch.object(
            volume_profile,
            "load_intraday_cache",
            return_value=cached
        ), patch.object(
            volume_profile,
            "load_intraday_checkpoint",
            return_value=None
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ), patch.object(
            volume_profile,
            "get_intraday_http_session",
            return_value=session
        ), patch.object(
            volume_profile.time,
            "sleep"
        ), patch.object(
            volume_profile,
            "save_intraday_cache"
        ) as save_cache:
            with self.assertRaises(
                volume_profile.requests.exceptions.ConnectionError
            ):
                get_intraday_bars("TEST")

        save_cache.assert_not_called()

    def test_pagination_checkpoint_resumes_after_failure(self):
        start_time = datetime(
            2026, 1, 1, tzinfo=timezone.utc
        )
        end_time = datetime(
            2026, 9, 1, tzinfo=timezone.utc
        )

        first_page = Mock()
        first_page.status_code = 200
        first_page.raise_for_status.return_value = None
        first_page.json.return_value = {
            "bars": [{"t": "first"}],
            "next_page_token": "page-2"
        }

        second_page = Mock()
        second_page.status_code = 200
        second_page.raise_for_status.return_value = None
        second_page.json.return_value = {
            "bars": [{"t": "second"}],
            "next_page_token": None
        }

        with TemporaryDirectory() as temp_dir, patch.object(
            volume_profile,
            "INTRADAY_CACHE_DIR",
            Path(temp_dir)
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ), patch.object(
            volume_profile.time,
            "sleep"
        ):
            failed_session = Mock()
            failed_session.get.side_effect = [
                first_page,
                *(
                    [
                        volume_profile.requests.exceptions.ConnectionError(
                            "reset"
                        )
                    ]
                    * volume_profile.INTRADAY_MAX_REQUEST_ATTEMPTS
                )
            ]

            with self.assertRaises(
                volume_profile.requests.exceptions.ConnectionError
            ):
                volume_profile.download_intraday_window(
                    "TEST",
                    start_time,
                    end_time,
                    failed_session
                )

            checkpoint = (
                volume_profile.load_intraday_checkpoint(
                    "TEST"
                )
            )
            self.assertEqual(
                checkpoint["next_page_token"],
                "page-2"
            )

            resumed_session = Mock()
            resumed_session.get.return_value = second_page
            results = volume_profile.download_intraday_window(
                "TEST",
                start_time,
                end_time,
                resumed_session
            )

            self.assertEqual(
                [bar["t"] for bar in results],
                ["first", "second"]
            )
            resumed_session.get.assert_called_once()
            self.assertIsNone(
                volume_profile.load_intraday_checkpoint(
                    "TEST"
                )
            )

    def test_retry_after_header_controls_retry_delay(self):
        limited = Mock()
        limited.status_code = 429
        limited.headers = {"Retry-After": "7"}

        success = Mock()
        success.status_code = 200
        success.raise_for_status.return_value = None
        success.json.return_value = {
            "bars": [],
            "next_page_token": None
        }

        session = Mock()
        session.get.side_effect = [limited, success]

        with TemporaryDirectory() as temp_dir, patch.object(
            volume_profile,
            "INTRADAY_CACHE_DIR",
            Path(temp_dir)
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ), patch.object(
            volume_profile.time,
            "sleep"
        ) as sleep:
            volume_profile.download_intraday_window(
                "TEST",
                datetime(
                    2026, 1, 1,
                    tzinfo=timezone.utc
                ),
                datetime(
                    2026, 1, 2,
                    tzinfo=timezone.utc
                ),
                session
            )

        sleep.assert_called_once_with(7.0)

    def test_permanent_http_error_is_not_retried(self):
        denied = Mock()
        denied.status_code = 403
        denied.headers = {}
        denied.raise_for_status.side_effect = (
            volume_profile.requests.exceptions.HTTPError(
                "forbidden"
            )
        )

        session = Mock()
        session.get.return_value = denied

        with TemporaryDirectory() as temp_dir, patch.object(
            volume_profile,
            "INTRADAY_CACHE_DIR",
            Path(temp_dir)
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ):
            with self.assertRaises(
                volume_profile.requests.exceptions.HTTPError
            ):
                volume_profile.download_intraday_window(
                    "TEST",
                    datetime(
                        2026, 1, 1,
                        tzinfo=timezone.utc
                    ),
                    datetime(
                        2026, 1, 2,
                        tzinfo=timezone.utc
                    ),
                    session
                )

        session.get.assert_called_once()

    def test_requested_coverage_reuses_short_history_cache(self):
        now = pd.Timestamp.now(tz="UTC")
        cached = pd.DataFrame(
            {
                "datetime": [
                    now - pd.Timedelta(days=200)
                ]
            }
        )
        cached.attrs["requested_start_utc"] = (
            now - pd.Timedelta(days=810)
        ).isoformat()

        session = Mock()
        session.get.side_effect = AssertionError(
            "covered cache should avoid a request"
        )

        with patch.object(
            volume_profile,
            "load_intraday_cache",
            return_value=cached
        ), patch.object(
            volume_profile,
            "get_intraday_http_session",
            return_value=session
        ):
            result = get_intraday_bars(
                "TEST",
                calendar_days=800
            )

        self.assertIs(result, cached)

    def test_empty_older_window_is_saved_as_requested_coverage(self):
        now = pd.Timestamp.now(tz="UTC")
        cached = pd.DataFrame(
            {
                "datetime": [
                    now - pd.Timedelta(days=200)
                ]
            }
        )
        cached.attrs["requested_start_utc"] = (
            now - pd.Timedelta(days=220)
        ).isoformat()

        response = Mock()
        response.status_code = 200
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "bars": [],
            "next_page_token": None
        }

        session = Mock()
        session.get.return_value = response

        with patch.object(
            volume_profile,
            "load_intraday_cache",
            return_value=cached
        ), patch.object(
            volume_profile,
            "ALPACA_API_KEY",
            "test-key"
        ), patch.object(
            volume_profile,
            "ALPACA_SECRET_KEY",
            "test-secret"
        ), patch.object(
            volume_profile,
            "get_intraday_http_session",
            return_value=session
        ), patch.object(
            volume_profile,
            "save_intraday_cache"
        ) as save_cache:
            result = get_intraday_bars(
                "TEST",
                calendar_days=800
            )

        self.assertIs(result, cached)
        save_cache.assert_called_once()
        self.assertEqual(
            save_cache.call_args.kwargs[
                "requested_start_utc"
            ].tzinfo,
            now.to_pydatetime().tzinfo
        )


if __name__ == "__main__":
    unittest.main()
