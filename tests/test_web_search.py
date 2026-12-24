import json
import os
import unittest
from unittest.mock import patch

import web_search
from web_search import append_source_links, format_search_context, search_all, search_brave, should_search


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class WebSearchTests(unittest.TestCase):
    def test_explicit_and_freshness_queries_trigger_search(self):
        self.assertTrue(should_search("Please search the web for the latest release"))
        self.assertTrue(should_search("מה החדשות היום בנושא?"))
        self.assertFalse(should_search("היי, מה נשמע?"))

    @patch("web_search.urlopen")
    def test_search_uses_bearer_auth_and_bounded_basic_request(self, mock_urlopen):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        mock_urlopen.return_value = FakeResponse({
            "query": "latest release",
            "results": [{
                "title": "Release notes",
                "url": "https://example.com/release",
                "content": "The latest release is available.",
            }],
        })
        result = web_search.search_web("latest release")
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.get_header("Authorization"), "Bearer test-tavily-key")
        self.assertEqual(payload["search_depth"], "advanced")
        self.assertEqual(payload["max_results"], 5)
        self.assertEqual(len(result["results"]), 1)

    @patch("web_search.urlopen")
    def test_extract_reads_selected_page_content(self, mock_urlopen):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        mock_urlopen.return_value = FakeResponse({
            "results": [{
                "url": "https://example.com/article",
                "raw_content": "Full article text",
                "published_date": "2026-12-20",
            }],
            "failed_results": [],
        })

        result = web_search.extract_web(
            ["https://example.com/article"], "latest album release"
        )

        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.tavily.com/extract")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-tavily-key")
        self.assertEqual(payload["urls"], ["https://example.com/article"])
        self.assertEqual(payload["extract_depth"], "basic")
        self.assertEqual(
            result["https://example.com/article"]["content"], "Full article text"
        )
        self.assertEqual(
            result["https://example.com/article"]["published_date"], "2026-12-20"
        )

    def test_sources_are_passed_as_context_and_returned_as_links(self):
        sources = [{
            "title": "Example",
            "url": "https://example.com",
            "content": "Useful snippet",
        }]
        context, formatted = format_search_context({"results": sources})
        self.assertIn("untrusted source material", context)
        self.assertEqual(formatted, sources)
        answer = append_source_links("Answer", sources)
        self.assertIn("https://example.com", answer)
        self.assertIn("מקורות:", answer)

    @patch("web_search.urlopen")
    def test_brave_llm_context_maps_extracted_sources_and_metadata(self, mock_urlopen):
        os.environ["BRAVE_SEARCH_API_KEY"] = "test-brave-key"
        mock_urlopen.return_value = FakeResponse({
            "grounding": {"generic": [{
                "url": "https://example.com/artist",
                "title": "Official artist page",
                "snippets": ["Latest release: Example Song.", "Published in 2026."],
            }]},
            "sources": {"https://example.com/artist": {
                "title": "Official artist page",
                "age": ["December 20, 2026", "2026-12-20"],
                "hostname": "example.com",
            }},
        })

        result = search_brave("מה הסינגל האחרון של שולי רנד?")

        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.search.brave.com/res/v1/llm/context")
        self.assertEqual(request.get_header("X-subscription-token"), "test-brave-key")
        self.assertEqual(payload["context_threshold_mode"], "balanced")
        self.assertEqual(payload["maximum_number_of_urls"], 8)
        self.assertEqual(payload["country"], "IL")
        self.assertEqual(payload["search_lang"], "he")
        self.assertEqual(result["results"][0]["provider"], "brave")
        self.assertEqual(result["results"][0]["published_date"], "2026-12-20")
        self.assertIn("Latest release", result["results"][0]["content"])
        self.assertTrue(result["results"][0]["extracted"])

    @patch("web_search.search_brave")
    @patch("web_search.search_web")
    def test_search_all_merges_both_independent_indexes(self, tavily, brave):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        os.environ["BRAVE_SEARCH_API_KEY"] = "test-brave-key"
        tavily.return_value = {"results": [{"url": "https://tavily.example", "provider": "tavily"}]}
        brave.return_value = {"results": [{"url": "https://brave.example", "provider": "brave"}]}

        result = search_all("latest research")

        self.assertEqual({item["provider"] for item in result["results"]}, {"tavily", "brave"})
        self.assertEqual(set(result["providers"]), {"tavily", "brave"})

    @patch("web_search.search_brave", side_effect=web_search.WebSearchError("Brave unavailable"))
    @patch("web_search.search_web")
    def test_search_all_keeps_working_when_one_provider_fails(self, tavily, brave):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        os.environ["BRAVE_SEARCH_API_KEY"] = "test-brave-key"
        tavily.return_value = {"results": [{"url": "https://tavily.example", "provider": "tavily"}]}

        result = search_all("latest research")

        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["provider"], "tavily")
        self.assertEqual(len(result["failures"]), 1)


if __name__ == "__main__":
    unittest.main()
