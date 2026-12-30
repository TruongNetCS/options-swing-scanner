import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

import pandas as pd
import requests

import config
import market_data as md
import scan_controls as controls


def bars(*days):
    return [{"t": f"2026-12-{d:02d}T05:00:00Z", "o": 10, "h": 12,
             "l": 9, "c": 11, "v": 100} for d in days]


def response(body, status=200):
    result = Mock(status_code=status, headers={})
    result.json.return_value = body
    return result


class BatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(md, "CACHE_DIR", Path(folder.name)))
        self.enterContext(patch.object(md, "is_daily_bar_complete", return_value=True))
        self.calendar = self.enterContext(patch.object(md, "get_recent_market_sessions"))
        self.get = self.enterContext(patch.object(controls.requests, "get"))
        self.stats = self.enterContext(controls.scan_controls())

    def fetch(self, symbols, *days):
        sessions = tuple(date(2026, 12, day) for day in days)
        self.calendar.return_value = sessions
        now = datetime(2026, 12, days[-1], 21, 30, tzinfo=timezone.utc)
        return md.get_daily_batch(symbols, sessions[-1], now, len(days), self.stats)

    def test_paginated_symbols_reuse_and_incremental_update(self):
        self.get.side_effect = [
            response({"bars": {"A": bars(28)}, "next_page_token": "more"}),
            response({"bars": {"A": bars(29, 30), "B": bars(28, 29, 30)}}),
            response({"bars": {"A": bars(30, 31)}}),
        ]
        cold = self.fetch(["A", "B", "A"], 28, 29, 30)
        warm = self.fetch(["A", "B"], 28, 29, 30)
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(self.get.call_args.kwargs["params"]["page_token"], "more")
        self.assertEqual(self.get.call_args.kwargs["params"]["end"], "2026-12-30T21:10:00+00:00")
        for ticker in ("A", "B"):
            pd.testing.assert_frame_equal(cold[ticker], warm[ticker])
        updated = self.fetch(["A"], 29, 30, 31)
        self.assertEqual(self.get.call_args.kwargs["params"]["start"], "2026-12-30")
        self.assertEqual(updated["A"].date.dt.day.tolist(), [29, 30, 31])
        self.assertEqual(self.stats.daily, {"full": 2, "reused": 2, "updated": 1})

    def test_revised_overlap_forces_full_reload(self):
        revised = bars(30, 31)
        revised[0]["c"] = 10.5
        self.get.side_effect = [
            response({"bars": {"A": bars(28, 29, 30)}}),
            response({"bars": {"A": revised}}),
            response({"bars": {"A": bars(29) + revised}}),
        ]
        self.fetch(["A"], 28, 29, 30)
        result = self.fetch(["A"], 29, 30, 31)
        self.assertEqual(self.get.call_args.kwargs["params"]["start"], "2026-12-29")
        self.assertEqual(result["A"].close.tolist(), [11, 10.5, 11])

    def test_bad_pages_and_stale_cache_never_qualify(self):
        self.get.return_value = response({"bars": {"A": bars(28, 29)}})
        self.fetch(["A"], 28, 29)
        for bad in ({}, {"bars": {}}, {"bars": {"A": bars(30)}, "next_page_token": "again"}):
            self.get.side_effect = [
                response({"bars": {"A": bars(29)}, "next_page_token": "again"}),
                response(bad)]
            self.assertEqual(self.fetch(["A"], 29, 30), {})
        self.assertEqual(max(md._load_daily("A", 2)), date(2026, 12, 29))

    def test_bad_symbol_isolated_and_bad_cache_refetched(self):
        md._cache_path("A", 2).write_text("broken")
        self.get.return_value = response({"bars": {"A": bars(28, 29), "B": bars(29)}})
        self.assertEqual(list(self.fetch(["A", "B"], 28, 29)), ["A"])
        self.assertEqual(self.stats.daily["excluded"], 1)

    @patch.object(md, "DAILY_BATCH_SIZE", 2)
    def test_split_batch_failure_keeps_other_symbols(self):
        self.get.side_effect = [requests.Timeout(), requests.Timeout(), requests.Timeout(),
                                response({"bars": {"C": bars(28, 29)}})]
        with patch.object(controls.time, "sleep"):
            frames = self.fetch(["A", "B", "C"], 28, 29)
        self.assertEqual(list(frames), ["C"])
        self.assertEqual(self.stats.daily["excluded"], 2)
        self.assertEqual(self.get.call_count, 4)

    def test_incomplete_session_not_requested(self):
        with patch.object(md, "is_daily_bar_complete", return_value=False):
            with self.assertRaises(ValueError):
                self.fetch(["A"], 28, 29)
        self.get.assert_not_called()


class ControlTests(unittest.TestCase):
    def test_throttle_counts_retries(self):
        clock = [0.]
        with (patch.object(config, "ALPACA_REQUESTS_PER_MINUTE", 2),
              patch.object(controls.time, "monotonic", side_effect=lambda: clock[0]),
              patch.object(controls.time, "sleep", side_effect=lambda t: clock.__setitem__(0, clock[0]+t)),
              patch.object(controls.requests, "get", side_effect=[
                  response({}, 429), requests.Timeout(), response({}, 200)]),
              controls.scan_controls() as stats):
            self.assertEqual(controls.alpaca_get("mock").status_code, 200)
            self.assertEqual(clock[0], 60)
            self.assertEqual(stats.requests["Alpaca"], 3)

    def test_missing_option_page_discards_partial_volume(self):
        import options_chain
        close = datetime(2026, 12, 29, 21, tzinfo=timezone.utc)
        with (patch.object(options_chain, "get_market_session_close", return_value=close),
              patch.object(controls.requests, "get", side_effect=[
                  response({"bars": {"A": bars(29)}, "next_page_token": "more"}),
                  response({})])):
            result = options_chain.get_daily_volume_map(["A", "B"], close.date(), now_utc=close.replace(minute=30))
        self.assertEqual(result, {})

    def test_caps_reset_and_thinking_is_not_double_counted(self):
        with patch.object(config, "CLAUDE_MAX_CALLS", 1), controls.scan_controls():
            self.assertIsNone(controls.reserve_claude_call())
            self.assertEqual(controls.reserve_claude_call(), "CLAUDE_CALL_LIMIT")
        with patch.object(config, "CLAUDE_TOKEN_THRESHOLD", 10), controls.scan_controls():
            controls.record_usage("volume", {"total_input_tokens": 5, "output_tokens": 4, "thinking_tokens": 3})
            self.assertIsNone(controls.reserve_claude_call())
            controls.record_usage("catalyst", {"output_tokens": 1})
            self.assertEqual(controls.reserve_claude_call(), "CLAUDE_TOKEN_THRESHOLD")
