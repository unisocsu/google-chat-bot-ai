"""Live smoke test against a public ACE Music share page.

Never print the presigned MP3 URL: it is a temporary bearer credential.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ace_music_extractor.core import ExtractionError, extract_audio_url


def main() -> int:
    share_url = os.environ.get("ACE_MUSIC_SHARE_URL", "").strip()
    if not share_url:
        print("ERROR: ACE_MUSIC_SHARE_URL is not configured.", file=sys.stderr)
        return 2

    try:
        audio_url = extract_audio_url(share_url)
        parsed = urlparse(audio_url)
        request = Request(
            audio_url,
            headers={"Range": "bytes=0-0", "User-Agent": "ACE-Music-Live-Smoke-Test/0.1"},
        )
        with urlopen(request, timeout=20) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            first_byte = response.read(1)
            if not first_byte:
                raise ExtractionError("The MP3 object returned an empty response.")
            if "audio" not in content_type and "octet-stream" not in content_type:
                raise ExtractionError("The extracted object did not identify itself as audio.")

        # Deliberately omit the query string; it contains a temporary signature.
        print("LIVE EXTRACTION: PASS")
        print(f"Audio host: {parsed.hostname}")
        print(f"Audio object path: {parsed.path}")
        print(f"Content type: {content_type}")
        print("MP3 object is reachable and returned audio bytes.")
        return 0
    except Exception as exc:
        # Errors are designed not to include the signed audio URL.
        print(f"LIVE EXTRACTION: FAIL — {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
