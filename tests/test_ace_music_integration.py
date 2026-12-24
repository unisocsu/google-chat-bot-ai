import unittest
from unittest.mock import patch

from ace_music_integration import (
    ExtractionError,
    find_share_url,
    format_audio_reply,
    resolve_share_message,
)


class FindShareUrlTests(unittest.TestCase):
    def test_finds_link_inside_hebrew_message(self):
        url = "https://acemusic.ai/song/abc123?sh=public"
        self.assertEqual(find_share_url("תשלח לי את השיר " + url), url)

    def test_ignores_untrusted_hosts(self):
        self.assertIsNone(find_share_url("https://example.com/song/abc123"))

    def test_ignores_non_song_pages(self):
        self.assertIsNone(find_share_url("https://acemusic.ai/login"))

    def test_trims_sentence_punctuation(self):
        url = "https://acemusic.ai/song/abc123?sh=public"
        self.assertEqual(find_share_url(url + "."), url)


class ResolveShareMessageTests(unittest.TestCase):
    @patch("ace_music_integration.extract_audio_url")
    def test_resolves_share_link(self, extract):
        share = "https://acemusic.ai/song/abc123?sh=public"
        audio = "https://acemusic.ai/data/so_abc123.mp3"
        extract.return_value = audio
        self.assertEqual(resolve_share_message("הנה " + share), (share, audio))
        extract.assert_called_once_with(share)

    @patch("ace_music_integration.extract_audio_url")
    def test_returns_none_without_share_link(self, extract):
        self.assertIsNone(resolve_share_message("שלום"))
        extract.assert_not_called()


class FormatAudioReplyTests(unittest.TestCase):
    def test_formats_public_audio_link(self):
        audio = "https://acemusic.ai/data/so_abc123.mp3"
        self.assertIn(audio, format_audio_reply(audio))

    def test_formats_signed_r2_fallback_link(self):
        audio = "https://bucket.r2.cloudflarestorage.com/audio/song.mp3?X-Amz-Signature=test"
        self.assertIn(audio, format_audio_reply(audio))

    def test_rejects_non_ace_audio_host(self):
        with self.assertRaises(ExtractionError):
            format_audio_reply("https://example.com/data/song.mp3")


if __name__ == "__main__":
    unittest.main()
