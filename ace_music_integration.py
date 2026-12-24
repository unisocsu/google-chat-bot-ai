"""Google Chat integration for public ACE Music share links."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urlparse

_EXTRACTOR_DIR = Path(__file__).resolve().parent / "tools" / "ace-music-extractor"
if str(_EXTRACTOR_DIR) not in sys.path:
    sys.path.insert(0, str(_EXTRACTOR_DIR))

from ace_music_extractor import ExtractionError, extract_audio_url, validate_share_url  # noqa: E402

_SHARE_LINK_RE = re.compile(
    r"https?://(?:www\.)?acemusic\.ai/song/[A-Za-z0-9_-]+(?:\?[^\s<>\"']*)?",
    re.IGNORECASE,
)


def find_share_url(message_text: str) -> str | None:
    """Return the first valid ACE Music share URL contained in a chat message."""
    for match in _SHARE_LINK_RE.finditer(message_text or ""):
        candidate = match.group(0).rstrip(".,;:!?)]}")
        try:
            return validate_share_url(candidate)
        except ExtractionError:
            continue
    return None


def resolve_share_message(message_text: str) -> tuple[str, str] | None:
    """Return (share_url, public_audio_url) for a message containing a share link."""
    share_url = find_share_url(message_text)
    if not share_url:
        return None
    return share_url, extract_audio_url(share_url)


def format_audio_reply(audio_url: str) -> str:
    """Build a concise Google Chat reply containing the direct audio link."""
    parsed = urlparse(audio_url)
    if (
        parsed.scheme != "https"
        or not parsed.path.lower().endswith(".mp3")
        or not (
            (parsed.hostname == "acemusic.ai" and parsed.path.startswith("/data/"))
            or (parsed.hostname or "").endswith(".r2.cloudflarestorage.com")
            or parsed.hostname == "r2.cloudflarestorage.com"
        )
    ):
        raise ExtractionError("The resolved audio URL did not pass the public ACE Music URL check.")
    return "🎵 הנה קישור ישיר לשיר:\n" + audio_url
