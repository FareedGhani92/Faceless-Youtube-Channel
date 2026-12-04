"""Tests for the features ported from YAAS (no network)."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from src import captions, pipeline, script_writer, seo, topics, visuals


def _resp(status=200, payload=None):
    r = MagicMock(status_code=status, text=json.dumps(payload or {}))
    r.json.return_value = payload or {}
    r.raise_for_status = MagicMock()
    return r


class LLMFallbackTests(unittest.TestCase):
    def test_providers_skip_without_keys(self):
        with patch("src.config.env", return_value=None):
            self.assertIsNone(script_writer._gemini([{"role": "user", "content": "x"}]))
            self.assertIsNone(script_writer._openrouter([{"role": "user", "content": "x"}]))

    def test_gemini_parses_and_falls_through_on_429(self):
        ok = {"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}
        calls = [_resp(429), _resp(429), _resp(200, ok)]
        with patch("src.config.env", return_value="k"), \
             patch("src.script_writer.requests.post", side_effect=calls) as post, \
             patch("src.script_writer.time.sleep"):
            out = script_writer._gemini([{"role": "system", "content": "s"},
                                         {"role": "user", "content": "u"}])
        self.assertEqual(out, '{"a": 1}')
        body = post.call_args.kwargs["json"]
        self.assertIn("systemInstruction", body)
        self.assertEqual(body["contents"][0]["role"], "user")

    def test_truncated_json_repaired(self):
        self.assertEqual(script_writer._extract_json('{"title": "A", "tags": ["x", "y'),
                         {"title": "A", "tags": ["x", "y"]})


class SeoTests(unittest.TestCase):
    def test_score_flags_missing_hashtags(self):
        r = seo.score("Why Komodo Dragons Have Venom", "no tags here", ["a"], "Komodo dragon")
        self.assertLess(r["score"], 85)
        self.assertTrue(any("hashtags" in f for f in r["failed"]))

    def test_title_lab_picks_better_and_rejects_drift(self):
        script = {"title": "Komodo Dragon", "narration": "Komodo dragons have venom glands."}
        reply = json.dumps({"titles": ["Why Komodo Dragon Bites Are Deadly",
                                       "The Secret of Ancient Egypt"]})
        with patch("src.seo._searches", return_value=["komodo dragon bite"]), \
             patch("src.script_writer._chat", return_value=reply):
            lab = seo.title_lab(script, "Komodo dragon venom")
        self.assertEqual(lab["title"], "Why Komodo Dragon Bites Are Deadly")
        self.assertNotIn("Egypt", " ".join(c["title"] for c in lab["candidates"]))

    def test_title_lab_keeps_title_on_failure(self):
        with patch("src.seo._searches", return_value=[]), \
             patch("src.script_writer._chat", side_effect=RuntimeError("down")):
            lab = seo.title_lab({"title": "Keep Me", "narration": ""}, "Keep")
        self.assertEqual(lab["title"], "Keep Me")


class VisualTests(unittest.TestCase):
    def test_nasa_only_for_space(self):
        with patch("src.visuals.requests.get") as get:
            self.assertIsNone(visuals._nasa("lion hunting", Path("/tmp/x")))
            get.assert_not_called()

    def test_openverse_returns_credit(self):
        payload = {"results": [{"url": "https://img/1.jpg", "creator": "Ann",
                                "license": "by", "license_version": "4.0",
                                "title": "Lion", "foreign_landing_url": "https://f/1"}]}
        with TemporaryDirectory() as d, \
             patch("src.visuals.requests.get", return_value=_resp(200, payload)), \
             patch("src.visuals._download", return_value=True), \
             patch("src.visuals._image_ok", return_value=True):
            r = visuals._openverse("lion", Path(d) / "clip")
        self.assertEqual(r["credit"]["license"], "CC BY 4.0")
        self.assertEqual(r["credit"]["author"], "Ann")


class DescriptionAndBrandingTests(unittest.TestCase):
    def test_description_credits_and_schedule(self):
        script = {"title": "T", "source_title": "Lion facts", "hook": "Lions roar.",
                  "niche": "wildlife", "sources": ["https://w/1"],
                  "credits": [{"source": "Openverse", "author": "Ann", "title": "Lion",
                               "license": "CC BY 4.0", "link": "https://f/1"},
                              {"source": "Pexels", "author": "Bo", "link": ""}]}
        with patch("src.engagement.subscribe_url", return_value="https://sub"):
            d = pipeline._build_description(script)
        self.assertIn("Visuals: Openverse, Pexels", d)
        self.assertIn("Ann — CC BY 4.0 — https://f/1", d)
        self.assertIn("daily at 6 PM PKT", d)
        self.assertNotIn("11 AM", d)

    def test_watermark_style_in_header(self):
        self.assertIn("Style: Mark,", captions._ass_header({"fontsize": 66}))

    def test_banned_topics(self):
        with patch("src.topics.banned_words", return_value=["gta 6"]):
            self.assertTrue(topics.is_banned("Why GTA 6 Has Two Leads"))
            self.assertEqual(topics._available("x", {"x": ["GTA 6 map", "Lions"]}, set()),
                             ["Lions"])


if __name__ == "__main__":
    unittest.main()
