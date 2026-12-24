"""Optional yt-dlp extractor plugin for ACE Music public share pages."""

from __future__ import annotations

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import ExtractorError

from ace_music_extractor.core import ExtractionError, extract_audio_url


class AceMusicIE(InfoExtractor):
    IE_NAME = "acemusic"
    IE_DESC = "ACE Music public song shares"
    _VALID_URL = r"https?://(?:www\.)?acemusic\.ai/song/(?P<id>[A-Za-z0-9_-]+)/?(?:\?[^#]*)?$"

    def _real_extract(self, url):
        song_id = self._match_id(url)
        try:
            audio_url = extract_audio_url(url)
        except ExtractionError as exc:
            raise ExtractorError(str(exc))

        return {
            "id": song_id,
            "title": f"ACE Music song {song_id}",
            "formats": [
                {
                    "format_id": "public-mp3",
                    "url": audio_url,
                    "ext": "mp3",
                    "vcodec": "none",
                    "acodec": "mp3",
                }
            ],
        }
