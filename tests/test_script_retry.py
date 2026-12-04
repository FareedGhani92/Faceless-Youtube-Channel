import json
import unittest
from unittest.mock import patch

from src import script_writer

GOOD = json.dumps({"title": "Why Greenland Sharks Live 400 Years",
                   "hook": "Greenland sharks can live 400 years.",
                   "narration": "Greenland sharks can live 400 years. " + "word " * 70,
                   "description": "d", "tags": ["a"], "visual_keywords": ["shark"] * 13,
                   "engagement_question": "Guess?"})
FACTS = {"found": True, "facts": "Greenland sharks live long.", "sources": ["https://w/1"]}


class ScriptRetryTests(unittest.TestCase):
    def test_bad_reply_is_retried(self):
        with patch("src.research.research", return_value=FACTS), \
             patch("src.script_writer._chat", side_effect=['{"title": "no script here"}', GOOD]) as chat:
            out = script_writer.write_script("Greenland shark lifespan", "wildlife")
        self.assertFalse(out.get("is_fallback"))
        self.assertEqual(chat.call_count, 2)

    def test_two_bad_replies_give_reasoned_fallback(self):
        with patch("src.research.research", return_value=FACTS), \
             patch("src.script_writer._chat", return_value='{"title": "x"}'):
            out = script_writer.write_script("Greenland shark lifespan", "wildlife")
        self.assertTrue(out["is_fallback"])
        self.assertIn("narration", out["fallback_reason"])


if __name__ == "__main__":
    unittest.main()
