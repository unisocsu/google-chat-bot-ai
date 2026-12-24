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

    @patch.dict(os.environ, {
        "CLOUDFLARE_ACCOUNT_ID": "a" * 32,
        "CLOUDFLARE_API_TOKEN": "test-token",
    }, clear=True)
    @patch("image_generation.urlopen")
    def test_edits_uploaded_image_with_flux_kontext(self, mock_urlopen):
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

        mock_urlopen.side_effect = [
            FakeResponse({
                "success": True,
                "result": {"image": "https://images.example.test/edited.jpg"},
            }),
            BinaryResponse(),
        ]

        result = image_generation.edit_image(
            original, "image/png", "add a blue hat"
        )

        self.assertEqual(result, edited)
        request = mock_urlopen.call_args_list[0].args[0]
        self.assertIn(image_generation.IMAGE_EDIT_MODEL, request.full_url)
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["prompt"], "add a blue hat")
        self.assertTrue(payload["input_image"].startswith("data:image/png;base64,"))
        self.assertEqual(payload["output_format"], "jpeg")
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch.dict(os.environ, {}, clear=True)
    def test_image_edit_requires_cloudflare_configuration(self):
        with self.assertRaises(image_generation.ImageGenerationError):
            image_generation.edit_image(b"image", "image/jpeg", "add a hat")


if __name__ == "__main__":
    unittest.main()
