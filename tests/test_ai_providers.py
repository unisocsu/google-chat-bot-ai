import hashlib
import json
import os
import unittest
from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import patch

import ai_providers
from ai_providers import AIProviderError, generate_reply


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()

    @patch("ai_providers.urlopen")
    def test_gemini_default_provider_and_model(self, mock_urlopen):
        os.environ["GEMINI_API_KEY"] = "test-gemini-key"
        mock_urlopen.return_value = FakeResponse({
            "candidates": [{
                "content": {"parts": [{"text": "שלום!"}]}
            }]
        })

        self.assertEqual(generate_reply("היי"), "שלום!")
        request = mock_urlopen.call_args.args[0]
        self.assertIn("gemini-3.8-flash:generateContent", request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), "test-gemini-key")

    @patch("ai_providers.urlopen")
    def test_kado_uses_selected_model_and_hashed_sender(self, mock_urlopen):
        os.environ["AI_PROVIDER"] = "kado"
        os.environ["AI_MODEL"] = "kado"
        os.environ["KADO_API_KEY"] = "test-kado-key"
        mock_urlopen.return_value = FakeResponse({
            "choices": [{"message": {"content": "Hello from Kado"}}]
        })

        self.assertEqual(
            generate_reply("hello", "users/123456"), "Hello from Kado"
        )
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "kado")
        self.assertEqual(
            payload["safety_identifier"],
            hashlib.sha256(b"users/123456").hexdigest(),
        )
        self.assertNotIn("users/123456", request.data.decode("utf-8"))
        self.assertEqual(request.get_header("Authorization"), "Bearer test-kado-key")

    @patch("ai_providers.time.sleep")
    @patch("ai_providers.urlopen")
    def test_gemini_retries_temporary_503(self, mock_urlopen, mock_sleep):
        os.environ["GEMINI_API_KEY"] = "test-gemini-key"
        mock_urlopen.side_effect = [
            HTTPError(
                "https://example.test", 503, "overloaded", {},
                BytesIO(b'{"error":{"message":"temporarily overloaded"}}'),
            ),
            FakeResponse({
                "candidates": [{
                    "content": {"parts": [{"text": "ניסיתי שוב והצלחתי"}]}
                }]
            }),
        ]

        self.assertEqual(
            generate_reply("היי"), "ניסיתי שוב והצלחתי"
        )
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1)

    def test_missing_api_key_is_reported(self):
        with self.assertRaisesRegex(AIProviderError, "GEMINI_API_KEY"):
            generate_reply("hello")

    def test_unknown_provider_is_rejected(self):
        os.environ["AI_PROVIDER"] = "unknown"
        with self.assertRaisesRegex(AIProviderError, "Unsupported AI_PROVIDER"):
            generate_reply("hello")

    @patch("ai_providers.urlopen")
    def test_empty_provider_response_is_reported(self, mock_urlopen):
        os.environ["GEMINI_API_KEY"] = "test-key"
        mock_urlopen.return_value = FakeResponse({"candidates": []})
        with self.assertRaisesRegex(AIProviderError, "no response candidates"):
            generate_reply("hello")


if __name__ == "__main__":
    unittest.main()
