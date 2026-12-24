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
            '{"enough":false,"coverage_complete":false,"missing_aspects":["official confirmation"],"assessment":"The sources are old and do not confirm the release.",'
            '"next_queries":["official release announcement","artist discography 2026"]}',
            '{"enough":true,"coverage_complete":true,"missing_aspects":[],"assessment":"Official and independent current sources agree.",'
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

        self.assertEqual(len(search_calls), 4)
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
            '{"enough":true,"coverage_complete":true,"missing_aspects":[],"assessment":"Verified.","next_queries":[]}'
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


    def test_source_selection_balances_queries_and_providers(self):
        planner = Mock(return_value=(
            '{"action":"search","queries":["topic one","topic two"],"rationale":"multi-part"}'
        ))
        evaluator = Mock(return_value=(
            '{"enough":true,"coverage_complete":true,"missing_aspects":[],'
            '"assessment":"All aspects covered.","next_queries":[]}'
        ))

        def search(query):
            providers = ["exa", "firecrawl", "parallel", "tavily", "tinyfish"]
            return {"results": [
                {
                    "title": "{} {} {}".format(provider, query, index),
                    "url": "https://example.com/{}/{}/{}".format(
                        provider, query.replace(" ", "-"), index
                    ),
                    "content": "Evidence",
                    "provider": provider,
                }
                for provider in providers
                for index in range(2)
            ]}

        result = run_research("Compare both topics and explain the differences.", "", planner,
                              evaluator, search)
        self.assertEqual(len(result["results"]), 20)
        selected_queries = [item["query"] for item in result["results"]]
        self.assertEqual(selected_queries.count("topic one"), 10)
        self.assertEqual(selected_queries.count("topic two"), 10)
        self.assertEqual(
            {item["provider"] for item in result["results"]},
            {"exa", "firecrawl", "parallel", "tavily", "tinyfish"},
        )


    def test_second_research_round_keeps_its_own_source_budget(self):
        planner = Mock(return_value=(
            '{"action":"search","queries":["initial one","initial two"],"rationale":"verify coverage"}'
        ))
        evaluator = Mock(side_effect=[
            '{"enough":false,"coverage_complete":false,'
            '"missing_aspects":["official documentation"],"assessment":"Need direct docs.",'
            '"next_queries":["refined one","refined two"]}',
            '{"enough":true,"coverage_complete":true,"missing_aspects":[],'
            '"assessment":"All aspects covered.","next_queries":[]}',
        ])

        search_calls = []

        def search(query):
            search_calls.append(query)
            return {"results": [
                {
                    "title": "{} result {}".format(query, index),
                    "url": "https://example.com/{}/{}".format(query.replace(" ", "-"), index),
                    "content": "Evidence " + query,
                    "provider": ["exa", "firecrawl", "parallel", "tavily", "tinyfish"][index % 5],
                }
                for index in range(5)
            ]}

        result = run_research("Compare two features and verify the details.", "",
                              planner, evaluator, search)
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(len(result["results"]), 20)
        self.assertEqual(search.call_count, 4)
        self.assertTrue(result["enough"])

    def test_evaluator_cannot_mark_research_enough_without_explicit_coverage(self):
        planner = Mock(return_value=(
            '{"action":"search","queries":["initial question"],"rationale":"verify"}'
        ))
        evaluator = Mock(return_value=(
            '{"enough":true,"assessment":"Looks good.","next_queries":[]}'
        ))
        search = Mock(return_value={"results": [{
            "title": "Source", "url": "https://example.com/source", "content": "Evidence",
            "provider": "exa",
        }]})
        result = run_research("Is this feature supported?", "", planner, evaluator, search)
        self.assertFalse(result["enough"])
        self.assertIn("Coverage incomplete", result["assessment"])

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
