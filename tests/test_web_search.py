import json
import os
import unittest
from unittest.mock import patch

import web_search
from web_search import (
    append_source_links, format_search_context, search_all, search_brave,
    search_exa, search_firecrawl, search_parallel, search_tinyfish, should_search,
)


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
    def test_tavily_search_uses_advanced_depth(self, mock_urlopen):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        mock_urlopen.return_value = FakeResponse({"query": "latest release", "results": [{
            "title": "Release notes", "url": "https://example.com/release",
            "content": "The latest release is available.",
        }]})
        result = web_search.search_web("latest release")
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.get_header("Authorization"), "Bearer test-tavily-key")
        self.assertEqual(payload["search_depth"], "advanced")
        self.assertEqual(len(result["results"]), 1)

    @patch("web_search.urlopen")
    def test_tavily_extract_reads_selected_page_content(self, mock_urlopen):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        mock_urlopen.return_value = FakeResponse({
            "results": [{
                "url": "https://example.com/article",
                "raw_content": "Full article text",
                "published_date": "2026-12-20",
            }], "failed_results": [],
        })
        result = web_search.extract_web(["https://example.com/article"], "latest album release")
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.tavily.com/extract")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-tavily-key")
        self.assertEqual(payload["urls"], ["https://example.com/article"])
        self.assertEqual(result["https://example.com/article"]["content"], "Full article text")

    @patch("web_search.urlopen")
    def test_exa_maps_highlights_and_published_date(self, mock_urlopen):
        os.environ["EXA_API_KEY"] = "test-exa-key"
        mock_urlopen.return_value = FakeResponse({"results": [{
            "title": "Official release", "url": "https://example.com/exa",
            "publishedDate": "2026-12-20", "highlights": ["Relevant paragraph"],
            "score": 0.9,
        }]})
        result = search_exa("latest release")
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.exa.ai/search")
        self.assertEqual(request.get_header("X-api-key"), "test-exa-key")
        self.assertEqual(result["results"][0]["provider"], "exa")
        self.assertIn("Relevant paragraph", result["results"][0]["content"])

    @patch("web_search.urlopen")
    def test_firecrawl_supports_keyless_search_and_markdown(self, mock_urlopen):
        mock_urlopen.return_value = FakeResponse({"success": True, "data": {"web": [{
            "title": "Page title", "url": "https://example.com/firecrawl",
            "description": "Short description", "markdown": "# Full page\nContent",
        }]}})
        result = search_firecrawl("research topic")
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.firecrawl.dev/v2/search")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(result["results"][0]["provider"], "firecrawl")
        self.assertTrue(result["results"][0]["extracted"])
        self.assertIn("Full page", result["results"][0]["content"])

    @patch("web_search.urlopen")
    def test_parallel_maps_excerpts(self, mock_urlopen):
        os.environ["PARALLEL_API_KEY"] = "test-parallel-key"
        mock_urlopen.return_value = FakeResponse({"results": [{
            "title": "Parallel result", "url": "https://example.com/parallel",
            "excerpts": ["Parallel excerpt"],
        }]})
        result = search_parallel("latest news")
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.parallel.ai/v1/search")
        self.assertEqual(request.get_header("X-api-key"), "test-parallel-key")
        self.assertNotEqual(payload["objective"], payload["search_queries"][0])
        self.assertEqual(result["results"][0]["provider"], "parallel")

    @patch("web_search.urlopen")
    def test_tinyfish_maps_snippets_and_hebrew_locale(self, mock_urlopen):
        os.environ["TINYFISH_API_KEY"] = "test-tinyfish-key"
        mock_urlopen.return_value = FakeResponse({"results": [{
            "title": "Hebrew result", "url": "https://example.com/tinyfish",
            "snippet": "קטע רלוונטי",
        }]})
        result = search_tinyfish("מה חדש היום?")
        request = mock_urlopen.call_args.args[0]
        self.assertIn("language=he", request.full_url)
        self.assertEqual(request.get_header("X-api-key"), "test-tinyfish-key")
        self.assertEqual(result["results"][0]["provider"], "tinyfish")

    @patch("web_search.urlopen")
    def test_brave_llm_context_maps_extracted_sources_and_metadata(self, mock_urlopen):
        os.environ["BRAVE_SEARCH_API_KEY"] = "test-brave-key"
        mock_urlopen.return_value = FakeResponse({
            "grounding": {"generic": [{
                "url": "https://example.com/brave", "title": "Official page",
                "snippets": ["Latest release: Example Song."],
            }]},
            "sources": {"https://example.com/brave": {
                "title": "Official page", "age": ["December 20, 2026", "2026-12-20"],
            }},
        })
        result = search_brave("מה הסינגל האחרון?")
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "https://api.search.brave.com/res/v1/llm/context")
        self.assertEqual(request.get_header("X-subscription-token"), "test-brave-key")
        self.assertEqual(payload["country"], "IL")
        self.assertEqual(payload["search_lang"], "he")
        self.assertEqual(result["results"][0]["published_date"], "2026-12-20")

    @patch("web_search.search_brave")
    @patch("web_search.search_tinyfish")
    @patch("web_search.search_parallel")
    @patch("web_search.search_firecrawl")
    @patch("web_search.search_exa")
    @patch("web_search.search_web")
    def test_search_all_merges_every_configured_provider(
        self, tavily, exa, firecrawl, parallel, tinyfish, brave
    ):
        for key in ("TAVILY_API_KEY", "EXA_API_KEY", "PARALLEL_API_KEY",
                    "TINYFISH_API_KEY", "BRAVE_SEARCH_API_KEY"):
            os.environ[key] = "test-key"
        tavily.return_value = {"results": [{"url": "https://a.example", "provider": "tavily"}]}
        exa.return_value = {"results": [{"url": "https://b.example", "provider": "exa"}]}
        firecrawl.return_value = {"results": [{"url": "https://c.example", "provider": "firecrawl"}]}
        parallel.return_value = {"results": [{"url": "https://d.example", "provider": "parallel"}]}
        tinyfish.return_value = {"results": [{"url": "https://e.example", "provider": "tinyfish"}]}
        brave.return_value = {"results": [{"url": "https://f.example", "provider": "brave"}]}
        result = search_all("latest research")
        self.assertEqual(
            {item["provider"] for item in result["results"]},
            {"tavily", "exa", "firecrawl", "parallel", "tinyfish", "brave"},
        )

    @patch.dict(os.environ, {"TAVILY_API_KEY": "test-tavily-key", "BRAVE_SEARCH_API_KEY": "test-brave-key"}, clear=True)
    @patch("web_search.search_brave", side_effect=web_search.WebSearchError("Brave unavailable"))
    @patch("web_search.search_firecrawl", return_value={"results": []})
    @patch("web_search.search_web")
    def test_search_all_keeps_working_when_one_provider_fails(self, tavily, firecrawl, brave):
        os.environ["TAVILY_API_KEY"] = "test-tavily-key"
        os.environ["BRAVE_SEARCH_API_KEY"] = "test-brave-key"
        tavily.return_value = {"results": [{"url": "https://tavily.example", "provider": "tavily"}]}
        result = search_all("latest research")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["provider"], "tavily")
        self.assertEqual(len(result["failures"]), 1)

    def test_firecrawl_is_available_without_any_api_key(self):
        with patch.dict(os.environ, {}, clear=True):
            providers = web_search.configured_search_providers()
            self.assertEqual([name for name, _ in providers], ["firecrawl"])
            self.assertTrue(web_search.has_search_provider())

    def test_sources_are_passed_as_context_and_returned_as_links(self):
        sources = [{
            "title": "Example", "url": "https://example.com",
            "content": "Useful snippet",
        }]
        context, formatted = format_search_context({"results": sources})
        self.assertIn("untrusted source material", context)
        self.assertEqual(formatted, sources)
        answer = append_source_links("Answer", sources)
        self.assertIn("https://example.com", answer)
        self.assertIn("מקורות:", answer)


if __name__ == "__main__":
    unittest.main()
