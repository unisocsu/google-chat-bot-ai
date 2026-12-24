# ACE Music Share Extractor

A small Python utility that resolves a **public ACE Music song share page** to
the temporary MP3 URL exposed by that page.

It is designed as a standalone library/CLI first, with an optional yt-dlp
extractor plugin. It does not use account cookies, private APIs, or bypass
subscription checks. It only parses the public page returned to an anonymous
visitor.

## Status

**Live verified (2026-12-24).** GitHub Actions successfully loaded a public share page in headless Chromium, observed the player request the MP3, and verified that the audio endpoint returned HTTP 206 with content type `audio/mpeg`.

## Requirements

- Python 3.11+
- No runtime dependencies for standalone use
- yt-dlp only if you want the optional plugin

## Standalone use

From this directory:

```bash
python -m ace_music_extractor "https://acemusic.ai/song/SONG_ID?sh=SHARE_TOKEN"
```

Success prints JSON with `ok: true` and `audio_url`. The MP3 URL may contain
a presigned query signature and should be treated as a temporary bearer link:
do not publish it or write it to logs.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Optional yt-dlp plugin

Install yt-dlp:

```bash
python -m pip install -U yt-dlp
```

Add this directory to `PYTHONPATH`, then run yt-dlp from this directory:

```bash
PYTHONPATH=. yt-dlp "https://acemusic.ai/song/SONG_ID?sh=SHARE_TOKEN"
```

On Windows PowerShell:

```powershell
$env:PYTHONPATH = (Get-Location).Path
yt-dlp "https://acemusic.ai/song/SONG_ID?sh=SHARE_TOKEN"
```

## Safety and limitations

- Only HTTPS share URLs on `acemusic.ai` are accepted.
- Redirects are restricted to ACE Music hosts.
- Public MP3 URLs on `acemusic.ai/data/` and signed MP3 URLs on Cloudflare R2 are supported.
- The share page is capped at 5 MiB and requests time out after 20 seconds.
- The resulting MP3 link is temporary; resolve it again whenever a fresh link
  is needed.
- ACE Music may change its page/player implementation. The share-page HTML exposes a song identifier in its cover image path; the resolver maps that identifier to the public player MP3 path. A headless Chromium diagnostic independently verifies the live page/player behavior.
