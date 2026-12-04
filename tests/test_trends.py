import json
import unittest
from unittest.mock import patch

from src import trends

ITEMS = [{"title": "Cristiano Ronaldo", "detail": "Al Nassr", "source": "Google Trends PK"},
         {"title": "Komodo dragon", "detail": "", "source": "Wikipedia most-read"}]


class TrendTests(unittest.TestCase):
    @patch("src.trends.trending_items", return_value=ITEMS)
    def test_trend_title_accepts_real_trend(self, _):
        reply = json.dumps({"trend": "Komodo dragon",
                            "title": "Why Komodo Dragon Saliva Was Misunderstood"})
        with patch("src.script_writer._chat", return_value=reply), \
             patch("src.trends._log_pick"):
            self.assertEqual(trends.trend_title("wildlife", set()),
                             "Why Komodo Dragon Saliva Was Misunderstood")

    @patch("src.trends.trending_items", return_value=ITEMS)
    def test_trend_title_rejects_invented_or_null(self, _):
        for reply in ({"trend": "Made Up Thing", "title": "Some Title"},
                      {"trend": None, "title": None}):
            with patch("src.script_writer._chat", return_value=json.dumps(reply)):
                self.assertIsNone(trends.trend_title("wildlife", set()))

    def test_unknown_niche_skipped(self):
        self.assertIsNone(trends.trend_title("gta6", set()))

    def test_seo_tags_relevant_and_budgeted(self):
        sugg = ["ronaldo free kick", "ronaldo 2008", "funny cats", "x" * 70]
        with patch("src.trends.youtube_suggestions", return_value=sugg):
            out = trends.seo_tags("How Cristiano Ronaldo Mastered the Knuckleball",
                                  ["football"], char_budget=60)
        self.assertIn("ronaldo free kick", out)
        self.assertNotIn("funny cats", out)
        self.assertLessEqual(len(", ".join(out)), 60)

    def test_seo_tags_survive_network_failure(self):
        with patch("src.trends.youtube_suggestions", side_effect=OSError("offline")):
            self.assertEqual(trends.seo_tags("Komodo Dragon Facts", ["a"]), ["a"])


if __name__ == "__main__":
    unittest.main()


class TrendFilterTests(unittest.TestCase):
    def test_generic_trends_dropped(self):
        self.assertFalse(trends._specific({"title": "car"}))
        self.assertFalse(trends._specific({"title": "wa"}))
        self.assertTrue(trends._specific({"title": "england under-19 cricket team"}))

    @patch("src.trends.trending_items", return_value=[{"title": "car", "detail": ""}])
    def test_only_generic_means_no_pick(self, _):
        self.assertIsNone(trends.trend_title("wildlife", set()))
