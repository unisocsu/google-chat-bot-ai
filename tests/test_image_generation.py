import base64
import json
import os
import unittest
from unittest.mock import patch

import image_generation


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class ImageGenerationTests(unittest.TestCase):
    def test_extracts_hebrew_image_commands(self):
        self.assertEqual(
            image_generation.extract_image_prompt("תצייר לי חתול בחלל"),
            "חתול בחלל",
        )
        self.assertEqual(
            image_generation.extract_image_prompt("צור תמונה של עיר עתידנית"),
            "עיר עתידנית",
        )
        self.assertEqual(
            image_generation.extract_image_prompt("תייצר לי תמונה של יער קסום"),
            "יער קסום",
        )

    def test_extracts_english_image_commands(self):
        self.assertEqual(
            image_generation.extract_image_prompt("generate an image of a red fox"),
            "a red fox",
        )
        self.assertEqual(
            image_generation.extract_image_prompt("draw me a tiny robot"),
            "a tiny robot",
        )

    def test_normal_chat_is_not_treated_as_image_request(self):
        self.assertIsNone(image_generation.extract_image_prompt("מה מזג האוויר היום?"))
        self.assertIsNone(image_generation.extract_image_prompt("איך מציירים חתול?"))

    def test_empty_image_command_returns_empty_prompt(self):
        self.assertEqual(image_generation.extract_image_prompt("תצייר לי"), "")

    @patch.dict(os.environ, {
        "CLOUDFLARE_ACCOUNT_ID": "a" * 32,
        "CLOUDFLARE_API_TOKEN": "test-token",
    }, clear=True)
    @patch("image_generation.urlopen")
    def test_generates_image_with_flux_schnell(self, mock_urlopen):
        image_bytes = b"fake-jpeg-data"
        mock_urlopen.return_value = FakeResponse({
            "success": True,
            "result": {"image": base64.b64encode(image_bytes).decode("ascii")},
        })

        result = image_generation.generate_image("a watercolor cat")

        self.assertEqual(result, image_bytes)
        request = mock_urlopen.call_args.args[0]
        self.assertIn(image_generation.IMAGE_MODEL, request.full_url)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["prompt"], "a watercolor cat")
        self.assertEqual(payload["steps"], 4)

    @patch.dict(os.environ, {
        "CLOUDFLARE_ACCOUNT_ID": "invalid",
        "CLOUDFLARE_API_TOKEN": "test-token",
    }, clear=True)
    @patch("image_generation.urlopen")
    def test_rejects_invalid_account_id_without_request(self, mock_urlopen):
        with self.assertRaises(image_generation.ImageGenerationError):
            image_generation.generate_image("a cat")
        mock_urlopen.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    def test_quota_is_disabled_without_database_url(self):
        allowed, reason, usage_date = image_generation.reserve_image_quota(
            "spaces/test", "users/test"
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "database_unavailable")
        self.assertIsNone(usage_date)


if not __name__ == "__main__":
    unittest.main()
