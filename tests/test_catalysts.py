import unittest

from catalysts import (
    classify_title_relevance,
    clean_news_text,
    deduplicate_news_articles,
    text_mentions_target
)


class CatalystInputIntegrityTests(unittest.TestCase):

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
