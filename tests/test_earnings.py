import json
import tempfile
import unittest

from datetime import (
    datetime,
    timezone
)
from pathlib import Path
from unittest.mock import patch

import earnings


class FakeResponse:

    def __init__(
        self,
        text
    ):
        self.text = text

    def raise_for_status(self):
        return None

    def json(self):
        return json.loads(
            self.text
        )


class EarningsFreshnessTests(
    unittest.TestCase
):

    POST_CLOSE_UTC = datetime(
        2026,
        9,
        1,
        20,
        30,
        tzinfo=timezone.utc
    )

    SESSION_CLOSE_UTC = datetime(
        2026,
        9,
        1,
        20,
        0,
        tzinfo=timezone.utc
    )

    def setUp(self):

        self.temporary_directory = (
            tempfile.TemporaryDirectory()
        )

        self.cache_path = (
            Path(
                self.temporary_directory.name
            )
            / "earnings_cache.json"
        )

        self.cache_patcher = patch.object(
            earnings,
            "CACHE_FILE",
            self.cache_path
        )

        self.cache_patcher.start()

        earnings._calendar_cache = None
        earnings._calendar_metadata = None
        earnings._calendar_failure = None

    def tearDown(self):

        earnings._calendar_cache = None
        earnings._calendar_metadata = None
        earnings._calendar_failure = None

        self.cache_patcher.stop()
        self.temporary_directory.cleanup()

    @staticmethod
    def events():
        return {
            "AAPL": [
                {
                    "ticker": "AAPL",
                    "earnings_date":
                        "2026-10-29",
                    "fiscal_date_ending":
                        "2026-09-30",
                    "eps_estimate": "1.85",
                    "currency": "USD"
                }
            ]
        }

    def metadata(
        self,
        fetched_at=
        "2026-09-01T20:30:00Z",
        cache_window="POST_CLOSE",
        market_date="2026-09-01",
        market_session_close=
            "2026-09-01T20:00:00Z"
    ):
        return {
            "schema_version":
                earnings.CACHE_SCHEMA_VERSION,
            "source":
                earnings.CACHE_SOURCE,
            "horizon":
                earnings.CACHE_HORIZON,
            "fetched_at_utc":
                fetched_at,
            "market_date":
                market_date,
            "market_session_close_utc":
                market_session_close,
            "cache_window":
                cache_window,
            "event_count": 1,
            "total_row_count": 1,
            "malformed_row_count": 0,
            "past_row_count": 0,
            "age_minutes": 0.0,
            "status": "LIVE"
        }

    def test_fresh_post_close_cache_is_loaded(
        self
    ):

        earnings.save_cache(
            self.events(),
            self.metadata()
        )

        snapshot, reason = (
            earnings.load_saved_cache(
                now_utc=self.POST_CLOSE_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertIsNone(
            reason
        )

        self.assertEqual(
            snapshot[
                "metadata"
            ]["status"],
            "FRESH_CACHE"
        )

        self.assertEqual(
            snapshot[
                "metadata"
            ]["event_count"],
            1
        )

    def test_pre_close_cache_is_rejected_post_close(
        self
    ):

        payload = self.metadata(
            fetched_at=
                "2026-09-01T16:00:00Z",
            cache_window="PRE_CLOSE"
        )

        payload["events"] = self.events()

        snapshot, reason = (
            earnings.validate_cache_payload(
                payload,
                now_utc=self.POST_CLOSE_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertIsNone(
            snapshot
        )

        self.assertEqual(
            reason,
            "CACHE_WINDOW_MISMATCH"
        )

    def test_future_cache_timestamp_is_rejected(
        self
    ):

        payload = self.metadata(
            fetched_at=
                "2026-09-01T20:36:00Z"
        )

        payload["events"] = self.events()

        snapshot, reason = (
            earnings.validate_cache_payload(
                payload,
                now_utc=self.POST_CLOSE_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertIsNone(
            snapshot
        )

        self.assertEqual(
            reason,
            "FUTURE_FETCH_TIMESTAMP"
        )

    def test_lookup_recalculates_days_until_event(
        self
    ):

        earnings.save_cache(
            self.events(),
            self.metadata()
        )

        lookup = earnings.get_earnings_lookup(
            "AAPL",
            now_utc=self.POST_CLOSE_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        self.assertEqual(
            lookup[
                "earnings_data_status"
            ],
            "CONFIRMED"
        )

        self.assertEqual(
            lookup[
                "event"
            ]["days_until_earnings"],
            58
        )

    def test_memory_cache_is_revalidated_after_close(
        self
    ):

        earnings._calendar_cache = self.events()
        earnings._calendar_metadata = self.metadata(
            fetched_at=
                "2026-09-01T16:00:00Z",
            cache_window="PRE_CLOSE"
        )

        fresh_metadata = self.metadata(
            fetched_at=
                "2026-09-01T20:20:00Z"
        )

        earnings.save_cache(
            self.events(),
            fresh_metadata
        )

        snapshot = earnings.get_calendar_snapshot(
            now_utc=self.POST_CLOSE_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        self.assertEqual(
            snapshot[
                "metadata"
            ]["status"],
            "FRESH_CACHE"
        )

        self.assertEqual(
            snapshot[
                "metadata"
            ]["fetched_at_utc"],
            "2026-09-01T20:20:00Z"
        )

    def test_missing_symbol_is_unconfirmed_not_safe(
        self
    ):

        earnings.save_cache(
            self.events(),
            self.metadata()
        )

        lookup = earnings.get_earnings_lookup(
            "MSFT",
            now_utc=self.POST_CLOSE_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        risk = earnings.classify_earnings_risk(
            lookup[
                "event"
            ]
        )

        self.assertEqual(
            lookup[
                "earnings_data_status"
            ],
            "DATE_UNCONFIRMED"
        )

        self.assertEqual(
            risk,
            {
                "earnings_risk": "UNKNOWN",
                "earnings_penalty": 0
            }
        )

    def test_stale_cache_and_failed_refresh_are_reported(
        self
    ):

        earnings.save_cache(
            self.events(),
            self.metadata(
                fetched_at=
                    "2026-09-01T16:00:00Z",
                cache_window="PRE_CLOSE"
            )
        )

        with patch.object(
            earnings,
            "fetch_earnings_calendar_snapshot",
            side_effect=RuntimeError(
                "provider unavailable"
            )
        ) as fetch_mock:
            lookup = earnings.get_earnings_lookup(
                "AAPL",
                now_utc=self.POST_CLOSE_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )

            second_lookup = (
                earnings.get_earnings_lookup(
                    "MSFT",
                    now_utc=self.POST_CLOSE_UTC,
                    market_session_close=
                        self.SESSION_CLOSE_UTC
                )
            )

        self.assertEqual(
            lookup[
                "earnings_data_status"
            ],
            "STALE_CALENDAR"
        )

        self.assertEqual(
            lookup[
                "calendar_metadata"
            ]["cache_rejection_reason"],
            "CACHE_WINDOW_MISMATCH"
        )

        self.assertEqual(
            second_lookup[
                "earnings_data_status"
            ],
            "STALE_CALENDAR"
        )

        fetch_mock.assert_called_once()

    def test_early_close_uses_official_session_close(
        self
    ):

        early_close = datetime(
            2026,
            11,
            27,
            18,
            0,
            tzinfo=timezone.utc
        )

        before_close = datetime(
            2026,
            11,
            27,
            17,
            59,
            tzinfo=timezone.utc
        )

        at_close = datetime(
            2026,
            11,
            27,
            18,
            0,
            tzinfo=timezone.utc
        )

        self.assertEqual(
            earnings.get_cache_window(
                before_close,
                market_session_close=
                    early_close
            ),
            "PRE_CLOSE"
        )

        self.assertEqual(
            earnings.get_cache_window(
                at_close,
                market_session_close=
                    early_close
            ),
            "POST_CLOSE"
        )

    def test_non_trading_weekday_uses_calendar_day_window(
        self
    ):

        holiday_now = datetime(
            2026,
            7,
            3,
            15,
            0,
            tzinfo=timezone.utc
        )

        with patch.object(
            earnings,
            "get_market_session_close",
            return_value=None
        ) as close_mock:
            cache_window = earnings.get_cache_window(
                holiday_now
            )

        self.assertEqual(
            cache_window,
            "CALENDAR_DAY"
        )

        close_mock.assert_called_once_with(
            holiday_now.astimezone(
                earnings.MARKET_TIMEZONE
            ).date(),
            allow_missing=True
        )

    def test_changed_official_close_rejects_cache(
        self
    ):

        payload = self.metadata(
            market_session_close=
                "2026-09-01T21:00:00Z"
        )

        payload["events"] = self.events()

        snapshot, reason = (
            earnings.validate_cache_payload(
                payload,
                now_utc=self.POST_CLOSE_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertIsNone(
            snapshot
        )

        self.assertEqual(
            reason,
            "MARKET_SESSION_CLOSE_MISMATCH"
        )

    def test_fixed_as_of_timestamp_reaches_each_lookup(
        self
    ):

        earnings.save_cache(
            self.events(),
            self.metadata()
        )

        first_lookup = earnings.get_earnings_lookup(
            "AAPL",
            now_utc=self.POST_CLOSE_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        second_lookup = earnings.get_earnings_lookup(
            "MSFT",
            now_utc=self.POST_CLOSE_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        expected_as_of = (
            "2026-09-01T20:30:00Z"
        )

        self.assertEqual(
            first_lookup[
                "calendar_metadata"
            ]["scan_as_of_utc"],
            expected_as_of
        )

        self.assertEqual(
            second_lookup[
                "calendar_metadata"
            ]["scan_as_of_utc"],
            expected_as_of
        )

        self.assertEqual(
            first_lookup[
                "calendar_metadata"
            ]["market_session_close_utc"],
            "2026-09-01T20:00:00Z"
        )

    def test_market_calendar_failure_fails_closed_once(
        self
    ):

        with patch.object(
            earnings,
            "get_market_session_close",
            side_effect=RuntimeError(
                "calendar unavailable"
            )
        ) as close_mock:
            first_lookup = earnings.get_earnings_lookup(
                "AAPL",
                now_utc=self.POST_CLOSE_UTC
            )

            second_lookup = earnings.get_earnings_lookup(
                "MSFT",
                now_utc=self.POST_CLOSE_UTC
            )

        self.assertEqual(
            first_lookup[
                "earnings_data_status"
            ],
            "CALENDAR_UNAVAILABLE"
        )

        self.assertEqual(
            first_lookup[
                "calendar_metadata"
            ]["cache_rejection_reason"],
            "MARKET_SESSION_CLOSE_UNAVAILABLE"
        )

        self.assertEqual(
            second_lookup[
                "earnings_data_status"
            ],
            "CALENDAR_UNAVAILABLE"
        )

        close_mock.assert_called_once()

    def test_invalid_download_does_not_replace_cache(
        self
    ):

        original_text = "preserve this cache"

        self.cache_path.write_text(
            original_text,
            encoding="utf-8"
        )

        response = FakeResponse(
            "symbol,reportDate,fiscalDateEnding,"
            "estimate,currency\n"
        )

        with (
            patch.object(
                earnings,
                "ALPHA_VANTAGE_API_KEY",
                "test-key"
            ),
            patch.object(
                earnings.requests,
                "get",
                return_value=response
            )
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "no valid future earnings events"
            ):
                earnings.fetch_earnings_calendar_snapshot(
                    now_utc=self.POST_CLOSE_UTC,
                    market_session_close=
                        self.SESSION_CLOSE_UTC
                )

        self.assertEqual(
            self.cache_path.read_text(
                encoding="utf-8"
            ),
            original_text
        )

    def test_http_error_is_safe_on_first_and_cached_lookup(self):
        response = earnings.requests.Response()
        response.status_code = 500
        response.url = "https://example.invalid/query?apikey=dummy-private-value"
        with patch.object(earnings, "ALPHA_VANTAGE_API_KEY", "dummy-private-value"), patch.object(
                earnings.requests, "get", return_value=response) as request:
            for symbol in ("MSFT", "AMZN"):
                result = earnings.get_earnings_lookup(
                    symbol, self.POST_CLOSE_UTC, self.SESSION_CLOSE_UTC
                )
                self.assertEqual(result["error"], "EARNINGS_HTTP_500")
                self.assertNotIn("dummy-private-value", str(result))
                self.assertNotIn("dummy-private-value", str(earnings._calendar_failure))
            request.assert_called_once()

    def test_recent_confirmed_event_survives_live_calendar_omission(self):
        confirmed_at = datetime(
            2026, 9, 10, 20, 30,
            tzinfo=timezone.utc
        )
        earnings.record_confirmed_event(
            "ORCL",
            {
                "ticker": "ORCL",
                "earnings_date": "2026-09-10"
            },
            confirmed_at
        )

        next_day = datetime(
            2026, 9, 11, 20, 30,
            tzinfo=timezone.utc
        )
        empty_snapshot = {
            "events": {},
            "metadata": {
                "status": "LIVE",
                "source": earnings.CACHE_SOURCE,
                "scan_as_of_utc": "2026-09-11T20:30:00Z"
            }
        }

        with patch.object(
            earnings,
            "get_calendar_snapshot",
            return_value=empty_snapshot
        ):
            lookup = earnings.get_earnings_lookup(
                "ORCL",
                now_utc=next_day
            )

        self.assertEqual(
            lookup["earnings_data_status"],
            "RECENT_EVENT_CONFIRMED"
        )
        self.assertEqual(
            lookup["event"]["event_context"],
            "POST_EARNINGS_WINDOW"
        )
        self.assertEqual(
            earnings.classify_earnings_risk(lookup["event"]),
            {
                "earnings_risk": "POST_EVENT",
                "earnings_penalty": 20
            }
        )

    def test_quarter_rollover_is_not_a_date_revision(self):
        def record(day, period):
            return earnings.record_confirmed_event(
                "TEST", {"earnings_date": day, "fiscal_date_ending": period}, self.POST_CLOSE_UTC)
        record("2026-10-28", "2026-09-30")
        self.assertTrue(record("2026-10-29", "2026-09-30")["earnings_date_changed"])
        result = record("2027-01-28", "2026-12-31")
        self.assertTrue(result["new_fiscal_period"])
        self.assertFalse(result["earnings_date_changed"])

    def test_confirmed_date_revision_is_disclosed(self):
        first = earnings.record_confirmed_event(
            "GOOGL",
            {
                "ticker": "GOOGL",
                "earnings_date": "2026-10-28"
            },
            self.POST_CLOSE_UTC
        )
        second = earnings.record_confirmed_event(
            "GOOGL",
            {
                "ticker": "GOOGL",
                "earnings_date": "2026-11-04"
            },
            self.POST_CLOSE_UTC
        )

        self.assertFalse(first["earnings_date_changed"])
        self.assertTrue(second["earnings_date_changed"])
        self.assertEqual(
            second["prior_confirmed_earnings_date"],
            "2026-10-28"
        )

    def test_valid_download_tracks_row_quality(
        self
    ):

        response = FakeResponse(
            "symbol,reportDate,fiscalDateEnding,"
            "estimate,currency\n"
            "AAPL,2026-10-29,2026-09-30,1.85,USD\n"
            "BAD,not-a-date,2026-09-30,1.00,USD\n"
            "OLD,2026-08-01,2026-06-30,1.00,USD\n"
        )

        with (
            patch.object(
                earnings,
                "ALPHA_VANTAGE_API_KEY",
                "test-key"
            ),
            patch.object(
                earnings.requests,
                "get",
                return_value=response
            )
        ):
            snapshot = (
                earnings
                .fetch_earnings_calendar_snapshot(
                    now_utc=self.POST_CLOSE_UTC,
                    market_session_close=
                        self.SESSION_CLOSE_UTC
                )
            )

        metadata = snapshot[
            "metadata"
        ]

        self.assertEqual(
            metadata[
                "event_count"
            ],
            1
        )

        self.assertEqual(
            metadata[
                "malformed_row_count"
            ],
            1
        )

        self.assertEqual(
            metadata[
                "past_row_count"
            ],
            1
        )


if __name__ == "__main__":
    unittest.main()
