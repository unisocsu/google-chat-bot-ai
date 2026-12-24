import os
import unittest
from unittest.mock import patch

import ai_providers
from web_search import should_consider_agent_search, should_search


class AgentPlannerTests(unittest.TestCase):
    def test_planner_is_skipped_for_small_talk(self):
        self.assertFalse(should_consider_agent_search("שלום"))
        self.assertFalse(should_consider_agent_search("תודה רבה"))
        self.assertTrue(should_consider_agent_search("מה ההבדל בין DNS ל-DHCP?"))

    def test_hebrew_latest_word_triggers_search_without_explicit_request(self):
        self.assertTrue(should_search("מה האלבום האחרון של בן צור?"))
        self.assertTrue(should_search("מה הגרסה החדשה ביותר של Python?"))

    @patch.dict(os.environ, {
        "TAVILY_API_KEY": "test-key",
        "GEMINI_API_KEY": "test-gemini-key",
        "AGENT_PLANNER_MODEL": "planner-test",
    }, clear=True)
    @patch("ai_providers.search_web")
    @patch("ai_providers._generate_gemini")
    def test_model_planner_can_choose_search_without_search_keyword(
        self, mock_gemini, mock_search
    ):
        mock_gemini.side_effect = [
            '{"action":"search","query":"בן צור האלבום האחרון דיסקוגרפיה","reason":"discography may change"}',
            "האלבום האחרון שמצאתי הוא אלבום X.",
        ]
        mock_search.return_value = {
            "query": "בן צור האלבום האחרון דיסקוגרפיה",
            "results": [{
                "title": "Discography",
                "url": "https://example.com/discography",
                "content": "Album X was released recently.",
            }],
        }

        result = ai_providers.generate_reply_with_metadata(
            "מה אתה יודע על הדיסקוגרפיה של בן צור?"
        )

        mock_search.assert_called_once_with("בן צור האלבום האחרון דיסקוגרפיה")
        self.assertTrue(result["web_searched"])
        self.assertEqual(result["web_result_count"], 1)
        self.assertIn("https://example.com/discography", result["text"])

    @patch.dict(os.environ, {
        "TAVILY_API_KEY": "test-key",
        "GEMINI_API_KEY": "test-gemini-key",
        "AGENT_PLANNER_MODEL": "planner-test",
    }, clear=True)
    @patch("ai_providers.search_web")
    @patch("ai_providers._generate_gemini")
    def test_model_planner_can_answer_without_search(
        self, mock_gemini, mock_search
    ):
        mock_gemini.side_effect = [
            '{"action":"answer","query":"","reason":"stable general knowledge"}',
            "DNS translates domain names into IP addresses.",
        ]

        result = ai_providers.generate_reply_with_metadata(
            "Explain what DNS does in simple terms."
        )

        mock_search.assert_not_called()
        self.assertFalse(result["web_searched"])
        self.assertIn("DNS", result["text"])

    @patch.dict(os.environ, {
        "TAVILY_API_KEY": "test-key",
        "GEMINI_API_KEY": "test-gemini-key",
        "KADO_API_KEY": "test-kado-key",
        "KADO_MODEL": "kado-test",
    }, clear=True)
    @patch("ai_providers.search_web")
    @patch("ai_providers._generate_gemini")
    @patch("ai_providers._generate_kado")
    @patch("ai_providers.time.sleep")
    def test_kado_can_make_planning_decision_if_gemini_is_unavailable(
        self, mock_sleep, mock_kado, mock_gemini, mock_search
    ):
        mock_gemini.side_effect = ai_providers.AIProviderError("Gemini unavailable")
        mock_kado.side_effect = [
            '{"action":"search","query":"latest stable Python version","reason":"version changes"}',
            "The latest stable version is listed here.",
        ]
        mock_search.return_value = {
            "query": "latest stable Python version",
            "results": [{
                "title": "Python",
                "url": "https://example.com/python",
                "content": "Version details.",
            }],
        }

        result = ai_providers.generate_reply_with_metadata(
            "Which Python release is recommended for a new project?"
        )

        mock_search.assert_called_once_with("What is the latest stable version of Python?")
        self.assertTrue(result["web_searched"])


if __name__ == "__main__":
    unittest.main()
