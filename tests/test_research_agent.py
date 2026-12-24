import unittest
from unittest.mock import Mock

from research_agent import run_research


class ResearchAgentTests(unittest.TestCase):
    def test_evaluator_requests_second_round_and_agent_refines_search(self):
        planner = Mock(return_value=(
            '{"action":"search","queries":["initial query one","initial query two"],'
            '"rationale":"need current information"}'
        ))
        evaluator = Mock(side_effect=[
            '{"enough":false,"assessment":"The sources are old and do not confirm the release.",'
            '"next_queries":["official release announcement","artist discography 2026"]}',
            '{"enough":true,"assessment":"Official and independent current sources agree.",'
            '"next_queries":[]}',
        ])
        search = Mock(side_effect=lambda query: {
            "results": [{
                "title": "Result " + query,
                "url": "https://example.com/" + query.replace(" ", "-"),
                "content": "Evidence for " + query,
                "published_date": "2026-12-20",
            }]
        })

        result = run_research(
            "What is the latest release?",
            "",
            planner,
            evaluator,
            search,
        )

        self.assertEqual(search.call_count, 4)
        self.assertEqual(evaluator.call_count, 2)
        self.assertEqual(result["rounds"], 2)
        self.assertTrue(result["enough"])
        self.assertEqual(len(result["results"]), 4)
        self.assertIn("official release announcement", result["queries"])

    def test_explicit_search_forces_research_even_if_planner_says_answer(self):
        planner = Mock(return_value=(
            '{"action":"answer","queries":[],"rationale":"planner mistake"}'
        ))
        evaluator = Mock(return_value=(
            '{"enough":true,"assessment":"Verified.","next_queries":[]}'
        ))
        search = Mock(return_value={
            "results": [{
                "title": "Source",
                "url": "https://example.com/source",
                "content": "Evidence",
            }]
        })

        result = run_research(
            "Search for this exact thing",
            "",
            planner,
            evaluator,
            search,
            force_search=True,
        )

        search.assert_called_once()
        self.assertEqual(len(result["results"]), 1)

    def test_planner_can_skip_search_for_stable_question(self):
        planner = Mock(return_value=(
            '{"action":"answer","queries":[],"rationale":"stable common knowledge"}'
        ))
        evaluator = Mock()
        search = Mock()

        result = run_research(
            "What is 2 + 2?",
            "",
            planner,
            evaluator,
            search,
        )

        search.assert_not_called()
        evaluator.assert_not_called()
        self.assertEqual(result["rounds"], 0)
        self.assertTrue(result["enough"])


if __name__ == "__main__":
    unittest.main()
