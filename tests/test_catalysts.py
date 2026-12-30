import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import catalysts

from catalysts import (
    classify_title_relevance,
    clean_news_text,
    deduplicate_news_articles,
    text_mentions_target
)


class CatalystInputIntegrityTests(unittest.TestCase):

    @patch("catalysts.requests.get")
    def test_bad_dates_cannot_displace_valid_duplicate(self, get):
        now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
        title = "Microsoft expands its cloud platform"
        rows = [{"title": title, "tickers": ["MSFT"], "published_utc": stamp}
                for stamp in ("2026-12-29", "2026-12-29T10:00:00", "2026-12-29T12Z",
                              "2026-12-30T01:00:00Z", "2026-11-10T01:00:00Z", "2026-12-29T10:00:00Z")]
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"results": rows}
        rejected = {}
        articles = catalysts.get_recent_news("MSFT", limit=1, now_utc=now, rejected=rejected)
        self.assertEqual([a["published_utc"] for a in articles], [rows[-1]["published_utc"]])
        self.assertEqual(rejected, {"MALFORMED": 3, "FUTURE": 1, "STALE": 1})
        get.return_value.json.return_value = {"results": []}
        self.assertEqual(catalysts.get_recent_news("MSFT"), [])
        get.return_value.json.return_value = {"status": "ERROR"}
        with self.assertRaises(RuntimeError):
            catalysts.get_recent_news("MSFT")

    def test_repairs_common_mojibake(self):
        self.assertEqual(
            clean_news_text("Nvidiaâ€™s AI push â€” expands"),
            "Nvidia’s AI push — expands"
        )

    def test_deduplicates_tracking_url_and_similar_title(self):
        articles = [
            {
                "title": "Nvidia announces major AI platform update",
                "article_url": "https://example.com/story?utm_source=x"
            },
            {
                "title": "Nvidia announces a major AI platform update",
                "article_url": "https://example.com/story?utm_source=y"
            },
            {
                "title": "Microsoft opens a new cloud region",
                "article_url": "https://example.com/other"
            }
        ]

        result = deduplicate_news_articles(articles)

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["title"], articles[0]["title"])

    def test_ticker_alias_matching_does_not_match_substrings(self):
        self.assertFalse(text_mentions_target("Metadata platform", "META"))
        self.assertTrue(text_mentions_target("Meta launches a tool", "META"))

    def test_company_led_headline_is_direct(self):
        self.assertEqual(
            classify_title_relevance(
                "Microsoft expands its cloud platform",
                "MSFT"
            ),
            "DIRECT"
        )


if __name__ == "__main__":
    unittest.main()
