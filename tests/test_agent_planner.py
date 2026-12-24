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
    @patch("ai_providers.extract_web", return_value={"https://example.com/discography": {"content": "Full page confirms the second album section was released on 2026-12-20.", "published_date": "2026-12-20"}})
    @patch("ai_providers.search_all")
    @patch("ai_providers._generate_gemini")
    def test_research_planner_fans_out_and_evaluator_accepts_evidence(
        self, mock_gemini, mock_search, mock_extract
    ):
        mock_gemini.side_effect = [
            '{"action":"search","queries":["בן צור הזמר אלבום הוויה חלק שני יצא","בן צור דיסקוגרפיה אלבומים 2026"],"rationale":"verify latest release"}',
            '{"enough":true,"assessment":"Two current independent sources corroborate the release status.","next_queries":[]}',
            "מצאתי את המידע המאומת.",
        ]
        mock_search.return_value = {
            "results": [{
                "title": "Official discography",
                "url": "https://example.com/discography",
                "content": "Album details.",
                "published_date": "2026-12-20",
                "score": 0.91,
            }]
        }

        result = ai_providers.generate_reply_with_metadata(
            "מה האלבום האחרון של בן צור?"
        )

        self.assertEqual(mock_search.call_count, 2)
        mock_extract.assert_called_once()
        self.assertIn("Full page confirms", mock_gemini.call_args_list[1].args[0])
        self.assertTrue(result["web_searched"])
        self.assertEqual(result["web_result_count"], 1)
        self.assertIn("https://example.com/discography", result["text"])
        self.assertIn("Published: 2026-12-20", mock_gemini.call_args_list[1].args[0]
                      if len(mock_gemini.call_args_list) > 1 else "")

    @patch.dict(os.environ, {
        "TAVILY_API_KEY": "test-key",
        "GEMINI_API_KEY": "test-gemini-key",
        "AGENT_PLANNER_MODEL": "planner-test",
    }, clear=True)
    @patch("ai_providers.search_all")
    @patch("ai_providers._generate_gemini")
    def test_planner_can_answer_without_search(self, mock_gemini, mock_search):
        mock_gemini.side_effect = [
            '{"action":"answer","queries":[],"rationale":"stable general knowledge"}',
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
    @patch("ai_providers.extract_web", return_value={})
    @patch("ai_providers.search_all")
    @patch("ai_providers._generate_gemini")
    @patch("ai_providers._generate_kado")
    @patch("ai_providers.time.sleep")
    def test_kado_can_plan_and_evaluate_if_gemini_is_unavailable(
        self, mock_sleep, mock_kado, mock_gemini, mock_search, mock_extract
    ):
        mock_gemini.side_effect = ai_providers.AIProviderError("Gemini unavailable")
        mock_kado.side_effect = [
            '{"action":"search","queries":["latest stable Python version","Python release notes latest"],"rationale":"version changes"}',
            '{"enough":true,"assessment":"Official release notes verify the current version.","next_queries":[]}',
            "The latest stable version is listed here.",
        ]
        mock_search.return_value = {
            "results": [{
                "title": "Python release notes",
                "url": "https://example.com/python",
                "content": "Version details.",
                "published_date": "2026-12-01",
            }]
        }

        result = ai_providers.generate_reply_with_metadata(
            "Which Python release is recommended for a new project?"
        )

        self.assertEqual(mock_search.call_count, 2)
        self.assertTrue(result["web_searched"])
        self.assertIn("https://example.com/python", result["text"])


if __name__ == "__main__":
    unittest.main()
