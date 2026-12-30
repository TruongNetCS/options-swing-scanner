import unittest

from unittest.mock import (
    Mock,
    patch
)

from datetime import (
    date,
    datetime,
    timezone
)

import options_chain

from options_chain import (
    evaluate_option_quote_freshness,
    filter_option_contracts,
    get_market_session_close,
    rank_option_contracts
)


class OptionQuoteFreshnessTests(
    unittest.TestCase
):

    TODAY = date(
        2026,
        8,
        31
    )

    MARKET_SESSION = TODAY

    NOW_UTC = datetime(
        2026,
        8,
        31,
        21,
        0,
        tzinfo=timezone.utc
    )

    SESSION_CLOSE_UTC = datetime(
        2026,
        8,
        31,
        20,
        0,
        tzinfo=timezone.utc
    )

    def setUp(self):

        options_chain._market_session_close_cache.clear()

    @staticmethod
    def snapshot(
        timestamp,
        bid=5.0,
        ask=5.2,
        delta=0.55
    ):

        quote = {
            "bp": bid,
            "ap": ask
        }

        if timestamp is not None:
            quote["t"] = timestamp

        return {
            "greeks": {
                "delta": delta
            },
            "latestQuote": quote,
            "impliedVolatility": 0.30
        }

    def test_bad_prices_do_not_remove_valid_neighbor(self):
        timestamp = "2026-08-31T19:59:38Z"
        snapshots = {"MSFT261002C00500000": self.snapshot(timestamp)}
        bad = [(2.1, 2), (0, 1), (1, -1), (float("nan"), 1),
               (1, float("inf")), (True, 1), ("bad", 2)]
        for i, (bid, ask) in enumerate(bad, 1):
            snapshots[f"MSFT261002C{500000 + i * 1000:08d}"] = self.snapshot(timestamp, bid, ask)
        options = filter_option_contracts(
            snapshots, self.TODAY, self.MARKET_SESSION, ticker="MSFT",
            now_utc=self.NOW_UTC, market_session_close=self.SESSION_CLOSE_UTC)
        self.assertEqual([o["ticker"] for o in options], ["MSFT261002C00500000"])

    def test_preserves_fresh_nanosecond_timestamp(
        self
    ):

        raw_timestamp = (
            "2026-08-31T19:59:38.897261568Z"
        )

        snapshots = {
            "MSFT261002C00500000":
                self.snapshot(
                    raw_timestamp
                )
        }

        options = filter_option_contracts(
            snapshots,
            self.TODAY,
            self.MARKET_SESSION,
            ticker="MSFT",
            now_utc=self.NOW_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        self.assertEqual(
            len(options),
            1
        )

        option = options[0]

        self.assertEqual(
            option["quote_timestamp"],
            raw_timestamp
        )

        self.assertEqual(
            option["quote_session_date"],
            "2026-08-31"
        )

        self.assertEqual(
            option["quote_freshness_status"],
            "FRESH"
        )

    def test_classifies_invalid_and_stale_quotes(
        self
    ):

        snapshots = {
            "MSFT261002C00480000":
                self.snapshot(
                    "2026-08-31T20:00:00Z"
                ),
            "MSFT261002C00490000":
                self.snapshot(
                    "2026-08-31T19:29:00Z"
                ),
            "MSFT261002C00500000":
                self.snapshot(
                    "2026-08-31T19:30:00Z"
                ),
            "MSFT261002C00510000":
                self.snapshot(
                    "2026-08-28T20:00:00Z"
                ),
            "MSFT261002C00520000":
                self.snapshot(None),
            "MSFT261002C00530000":
                self.snapshot("not-a-time"),
            "MSFT261002C00540000":
                self.snapshot(
                    "2026-08-31T21:06:00Z"
                )
        }

        metadata, counts, _, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                self.MARKET_SESSION,
                now_utc=self.NOW_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertEqual(
            metadata[
                "MSFT261002C00480000"
            ]["status"],
            "FRESH"
        )

        self.assertEqual(
            metadata[
                "MSFT261002C00490000"
            ]["status"],
            "STALE"
        )

        self.assertEqual(
            metadata[
                "MSFT261002C00500000"
            ]["status"],
            "FRESH"
        )

        self.assertEqual(
            counts,
            {
                "FRESH": 2,
                "MISSING": 1,
                "MALFORMED": 1,
                "FUTURE": 1,
                "SESSION_MISMATCH": 1,
                "STALE": 1
            }
        )

        self.assertEqual(
            summary["status"],
            "FRESH"
        )

    def test_weekend_scan_accepts_friday_session(
        self
    ):

        friday = date(
            2026,
            9,
            4
        )

        sunday_utc = datetime(
            2026,
            9,
            6,
            18,
            0,
            tzinfo=timezone.utc
        )

        snapshots = {
            "MSFT261009C00500000":
                self.snapshot(
                    "2026-09-04T20:00:00Z"
                )
        }

        friday_close_utc = datetime(
            2026,
            9,
            4,
            20,
            0,
            tzinfo=timezone.utc
        )

        metadata, counts, _, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                friday,
                now_utc=sunday_utc,
                market_session_close=
                    friday_close_utc
            )
        )

        self.assertEqual(
            counts["FRESH"],
            1
        )

        self.assertEqual(
            metadata[
                "MSFT261009C00500000"
            ]["status"],
            "FRESH"
        )

        self.assertEqual(
            summary["status"],
            "FRESH"
        )

    def test_rejects_chain_session_mismatch(
        self
    ):

        snapshots = {
            "MSFT261002C00500000":
                self.snapshot(
                    "2026-08-28T20:00:00Z"
                )
        }

        metadata, counts, _, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                self.MARKET_SESSION,
                now_utc=self.NOW_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertEqual(
            summary["status"],
            "REJECTED"
        )

        self.assertEqual(
            summary["reason"],
            "CHAIN_SESSION_MISMATCH"
        )

        self.assertEqual(
            counts["SESSION_MISMATCH"],
            1
        )

        self.assertEqual(
            metadata[
                "MSFT261002C00500000"
            ]["status"],
            "SESSION_MISMATCH"
        )

    def test_rejects_uniformly_stale_chain(
        self
    ):

        snapshots = {
            "MSFT261002C00500000":
                self.snapshot(
                    "2026-08-31T14:00:00Z"
                )
        }

        metadata, counts, _, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                self.MARKET_SESSION,
                now_utc=self.NOW_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertEqual(
            summary["status"],
            "REJECTED"
        )

        self.assertEqual(
            summary["reason"],
            "CHAIN_STALE"
        )

        self.assertEqual(
            summary[
                "chain_close_lag_minutes"
            ],
            360.0
        )

        self.assertEqual(
            counts["STALE"],
            1
        )

        self.assertEqual(
            metadata[
                "MSFT261002C00500000"
            ]["status"],
            "STALE"
        )

        filter_result = filter_option_contracts(
            snapshots,
            self.TODAY,
            self.MARKET_SESSION,
            ticker="MSFT",
            now_utc=self.NOW_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC,
            include_freshness=True
        )

        self.assertEqual(
            filter_result["contracts"],
            []
        )

        self.assertEqual(
            filter_result[
                "freshness"
            ]["reason"],
            "CHAIN_STALE"
        )

    def test_rejects_contract_old_at_session_close(
        self
    ):

        snapshots = {
            "MSFT261002C00500000":
                self.snapshot(
                    "2026-08-31T19:45:00Z"
                ),
            "MSFT261002C00510000":
                self.snapshot(
                    "2026-08-31T19:20:00Z"
                )
        }

        metadata, counts, _, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                self.MARKET_SESSION,
                now_utc=self.NOW_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertEqual(
            summary["status"],
            "FRESH"
        )

        self.assertEqual(
            counts["FRESH"],
            1
        )

        self.assertEqual(
            counts["STALE"],
            1
        )

        stale_metadata = metadata[
            "MSFT261002C00510000"
        ]

        self.assertEqual(
            stale_metadata[
                "quote_lag_minutes"
            ],
            25.0
        )

        self.assertEqual(
            stale_metadata[
                "quote_close_lag_minutes"
            ],
            40.0
        )

        self.assertEqual(
            stale_metadata["status"],
            "STALE"
        )

        filter_result = filter_option_contracts(
            snapshots,
            self.TODAY,
            self.MARKET_SESSION,
            ticker="MSFT",
            now_utc=self.NOW_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC,
            include_freshness=True
        )

        self.assertEqual(
            [
                option["ticker"]
                for option
                in filter_result["contracts"]
            ],
            [
                "MSFT261002C00500000"
            ]
        )

    def test_uses_early_close_session_time(
        self
    ):

        early_close_session = date(
            2026,
            11,
            27
        )

        early_close_utc = datetime(
            2026,
            11,
            27,
            18,
            0,
            tzinfo=timezone.utc
        )

        snapshots = {
            "MSFT270108C00500000":
                self.snapshot(
                    "2026-11-27T17:59:00Z"
                )
        }

        _, counts, _, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                early_close_session,
                now_utc=datetime(
                    2026,
                    11,
                    27,
                    19,
                    0,
                    tzinfo=timezone.utc
                ),
                market_session_close=
                    early_close_utc
            )
        )

        self.assertEqual(
            summary["status"],
            "FRESH"
        )

        self.assertEqual(
            summary[
                "chain_close_lag_minutes"
            ],
            1.0
        )

        self.assertEqual(
            counts["FRESH"],
            1
        )

    def test_rejects_chain_with_no_valid_timestamps(
        self
    ):

        snapshots = {
            "MSFT261002C00500000":
                self.snapshot(None),
            "MSFT261002C00510000":
                self.snapshot("not-a-time"),
            "MSFT261002C00520000":
                self.snapshot(
                    "2026-08-31T21:06:00Z"
                )
        }

        _, counts, latest, summary = (
            evaluate_option_quote_freshness(
                snapshots,
                self.MARKET_SESSION,
                now_utc=self.NOW_UTC,
                market_session_close=
                    self.SESSION_CLOSE_UTC
            )
        )

        self.assertIsNone(
            latest
        )

        self.assertEqual(
            summary["reason"],
            "NO_VALID_QUOTE_TIMESTAMPS"
        )

        self.assertEqual(
            counts["MISSING"],
            1
        )

        self.assertEqual(
            counts["MALFORMED"],
            1
        )

        self.assertEqual(
            counts["FUTURE"],
            1
        )

    def test_market_calendar_supplies_early_close(
        self
    ):

        response = Mock()
        response.json.return_value = [
            {
                "date": "2026-11-27",
                "open": "09:30",
                "close": "13:00"
            }
        ]

        with (
            patch.object(
                options_chain,
                "ALPACA_API_KEY",
                "test-key"
            ),
            patch.object(
                options_chain,
                "ALPACA_SECRET_KEY",
                "test-secret"
            ),
            patch.object(
                options_chain.requests,
                "get",
                return_value=response
            ) as request_get
        ):
            session_close = (
                get_market_session_close(
                    date(
                        2026,
                        11,
                        27
                    )
                )
            )

        self.assertEqual(
            session_close,
            datetime(
                2026,
                11,
                27,
                18,
                0,
                tzinfo=timezone.utc
            )
        )

        request_get.assert_called_once()

    def test_freshness_fields_do_not_change_score(
        self
    ):

        snapshots = {
            "MSFT261002C00500000":
                self.snapshot(
                    "2026-08-31T20:00:00Z"
                )
        }

        options = filter_option_contracts(
            snapshots,
            self.TODAY,
            self.MARKET_SESSION,
            ticker="MSFT",
            now_utc=self.NOW_UTC,
            market_session_close=
                self.SESSION_CLOSE_UTC
        )

        ranked = rank_option_contracts(
            options
        )

        self.assertEqual(
            ranked[0]["option_score"],
            73.8
        )


if __name__ == "__main__":
    unittest.main()
