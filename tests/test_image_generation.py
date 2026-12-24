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

    def test_extracts_image_edit_commands(self):
        self.assertEqual(
            image_generation.extract_image_edit_prompt("תערוך את התמונה ותוסיף כובע כחול"),
            "ותוסיף כובע כחול",
        )
        self.assertEqual(
            image_generation.extract_image_edit_prompt("edit this image to add a red scarf"),
            "add a red scarf",
        )
        self.assertEqual(
            image_generation.extract_image_edit_prompt("תוסיף לתמונה כובע כחול"),
            "כובע כחול",
        )
        self.assertIsNone(
            image_generation.extract_image_edit_prompt("מה מזג האוויר היום?")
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

    @patch.dict(os.environ, {"PHOTOROOM_API_KEY": "sandbox_test-key"}, clear=True)
    @patch("image_generation.urlopen")
    def test_edits_uploaded_image_with_photoroom_sandbox(self, mock_urlopen):
        original = b"original-image-bytes"
        edited = b"edited-jpeg-bytes"

        class BinaryResponse:
            headers = {"Content-Type": "image/jpeg"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, size=-1):
                return edited if size < 0 else edited[:size]

        mock_urlopen.return_value = BinaryResponse()
        result = image_generation.edit_image(
            original, "image/png", "add a blue hat"
        )

        self.assertEqual(result, edited)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://image-api.photoroom.com/v2/edit")
        self.assertEqual(request.get_header("X-api-key"), "sandbox_test-key")
        self.assertIn("multipart/form-data; boundary=", request.get_header("Content-type"))
        body = request.data
        self.assertIn(b'name="imageFile"; filename="input.png"', body)
        self.assertIn(b'name="removeBackground"\\r\\n\\r\\nfalse', body)
        self.assertIn(b'name="referenceBox"\\r\\n\\r\\noriginalImage', body)
        self.assertIn(b'name="editWithAI.mode"\\r\\n\\r\\nai.auto', body)
        self.assertIn(b'name="editWithAI.prompt"\\r\\n\\r\\nadd a blue hat', body)
        self.assertIn(b'name="export.format"\\r\\n\\r\\njpeg', body)
        self.assertIn(original, body)
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch.dict(os.environ, {}, clear=True)
    @patch("image_generation.urlopen")
    def test_image_edit_requires_photoroom_configuration(self, mock_urlopen):
        with self.assertRaises(image_generation.ImageGenerationError):
            image_generation.edit_image(b"image", "image/jpeg", "add a hat")
        mock_urlopen.assert_not_called()

    @patch.dict(os.environ, {"PHOTOROOM_API_KEY": "sandbox_test-key"}, clear=True)
    @patch("image_generation.urlopen")
    def test_photoroom_quota_error_is_reported(self, mock_urlopen):
        from urllib.error import HTTPError
        mock_urlopen.side_effect = HTTPError(
            "https://image-api.photoroom.com/v2/edit", 429,
            "quota", {}, None
        )
        with self.assertRaisesRegex(
            image_generation.ImageGenerationError, "quota limit reached"
        ):
            image_generation.edit_image(b"image", "image/jpeg", "add a hat")

    @patch.dict(os.environ, {"PHOTOROOM_API_KEY": "sandbox_test-key"}, clear=True)
    def test_image_editing_configured_uses_photoroom_key(self):
        self.assertTrue(image_generation.image_editing_configured())



if __name__ == "__main__":
    unittest.main()
