from __future__ import annotations

import argparse
import json
import sys

from .core import ExtractionError, extract_audio_url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract the temporary MP3 URL from a public ACE Music share page."
    )
    parser.add_argument("share_url", help="https://acemusic.ai/song/...")
    args = parser.parse_args()

    try:
        audio_url = extract_audio_url(args.share_url)
    except ExtractionError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    # The URL may contain a temporary bearer signature. Do not log it.
    print(json.dumps({"ok": True, "audio_url": audio_url}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
