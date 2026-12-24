import unittest

from ace_music_extractor.core import (
    ExtractionError,
    extract_from_html,
    validate_share_url,
)


GOOD_URL = (
    "https://abc123.r2.cloudflarestorage.com/bucket/user/audio/song.mp3"
    "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=example"
)


class ExtractFromHtmlTests(unittest.TestCase):
    def test_extracts_signed_r2_mp3_url(self):
        page = f'<audio src="{GOOD_URL}"></audio>'
        self.assertEqual(extract_from_html(page), GOOD_URL)

    def test_extracts_json_escaped_url(self):
        escaped = GOOD_URL.replace("/", r"\/").replace("&", r"\u0026")
        page = '{"audio_url":"' + escaped + '"}'
        self.assertEqual(extract_from_html(page), GOOD_URL)

    def test_extracts_public_mp3_from_cover_identifier(self):
        page = '<img src="https://acemusic.ai/data/so_abc123-cover.jpg?v=123&s=shareid">'
        self.assertEqual(extract_from_html(page), "https://acemusic.ai/data/so_abc123.mp3")

    def test_extracts_direct_public_acemusic_mp3(self):
        url = "https://acemusic.ai/data/so_abc123.mp3"
        self.assertEqual(extract_from_html('<audio src="' + url + '"></audio>'), url)

    def test_rejects_non_r2_mp3_host(self):
        with self.assertRaises(ExtractionError):
            extract_from_html('<audio src="https://example.com/song.mp3"></audio>')

    def test_rejects_non_mp3_object(self):
        url = "https://abc123.r2.cloudflarestorage.com/bucket/song.wav"
        with self.assertRaises(ExtractionError):
            extract_from_html(f'<audio src="{url}"></audio>')


class ShareUrlValidationTests(unittest.TestCase):
    def test_accepts_share_page(self):
        url = "https://acemusic.ai/song/abc123?sh=public"
        self.assertEqual(validate_share_url(url), url)

    def test_rejects_other_hosts(self):
        with self.assertRaises(ExtractionError):
            validate_share_url("https://example.com/song/abc123")

    def test_rejects_non_song_paths(self):
        with self.assertRaises(ExtractionError):
            validate_share_url("https://acemusic.ai/login")


if __name__ == "__main__":
    unittest.main()
