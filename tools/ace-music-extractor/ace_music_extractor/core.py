"""Extract temporary MP3 URLs from public ACE Music share pages.

This intentionally does not call private APIs, use account cookies, or bypass
subscription checks. It reads the public share page and looks for an audio URL
that the page itself exposes to an anonymous visitor.
"""

from __future__ import annotations

import html
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_PAGE_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 20
PAGE_HOSTS = {"acemusic.ai", "www.acemusic.ai"}
AUDIO_HOST_SUFFIX = ".r2.cloudflarestorage.com"


class ExtractionError(RuntimeError):
    """Raised when an ACE Music share page cannot be resolved."""


def validate_share_url(url: str) -> str:
    """Validate and normalize an ACE Music song share URL."""
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in PAGE_HOSTS:
        raise ExtractionError("Expected an HTTPS link on acemusic.ai.")
    if not re.fullmatch(r"/song/[A-Za-z0-9_-]+/?", parsed.path):
        raise ExtractionError("Expected an ACE Music song share page (/song/...).")
    return url.strip()


def _is_allowed_audio_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and (host.endswith(AUDIO_HOST_SUFFIX) or host == "r2.cloudflarestorage.com" or (host in PAGE_HOSTS and parsed.path.lower().startswith("/data/")) )
        and parsed.path.lower().endswith(".mp3")
    )


def extract_from_html(page_html: str, page_url: str = "https://acemusic.ai/") -> str:
    """Find an MP3 URL embedded in page HTML or its serialized page data."""
    text = html.unescape(page_html)
    text = (
        text.replace(r"\/", "/")
        .replace(r"\u0026", "&")
        .replace(r"\u003d", "=")
        .replace(r"\u003f", "?")
    )

    # Match absolute MP3 URLs. Query strings are retained because R2 URLs may
    # be presigned and the signature is required to access the object.
    candidates = re.findall(
        r"""https://[^\s"'<>\\]+?\.mp3(?:\?[^\s"'<>\\]*)?""",
        text,
        flags=re.IGNORECASE,
    )

    # Also support relative MP3 paths if the page ever uses one.
    candidates += re.findall(
        r"""(?<![A-Za-z0-9])(/[^\s"'<>\\]+?\.mp3(?:\?[^\s"'<>\\]*)?)""",
        text,
        flags=re.IGNORECASE,
    )

    for candidate in candidates:
        candidate = candidate.rstrip(").,;]")
        absolute = urljoin(page_url, candidate)
        if _is_allowed_audio_url(absolute):
            return absolute

    # Public share pages expose the song identifier in their cover image path.
    # The same identifier maps to the public MP3 path used by the page player.
    cover_ids = re.findall(
        r"""(?:https://(?:www\\.)?acemusic\\.ai)?/data/(so_[A-Za-z0-9_-]+)-cover\\.jpg(?:\\?[^\\s'"<>]*)?""",
        text,
        flags=re.IGNORECASE,
    )
    for cover_id in cover_ids:
        candidate = f"https://acemusic.ai/data/{cover_id}.mp3"
        if _is_allowed_audio_url(candidate):
            return candidate

    raise ExtractionError(
        "No public MP3 URL was found in the share page. "
        "The page may require login, or ACE Music may have changed its player."
    )


class _SafeRedirectHandler(HTTPRedirectHandler):
    """Allow redirects only within the ACE Music website."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlparse(urljoin(req.full_url, newurl))
        if target.scheme != "https" or (target.hostname or "").lower() not in PAGE_HOSTS:
            raise ExtractionError("The share page redirected outside acemusic.ai.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def extract_audio_url(share_url: str) -> str:
    """Fetch a public ACE Music share page and return its temporary MP3 URL."""
    normalized = validate_share_url(share_url)
    request = Request(
        normalized,
        headers={
            "User-Agent": "ACE-Music-Share-Extractor/0.1 (+public-page parser)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    opener = build_opener(_SafeRedirectHandler())
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            final_host = (urlparse(final_url).hostname or "").lower()
            if final_host not in PAGE_HOSTS:
                raise ExtractionError("The final page URL is not an ACE Music share page.")
            content_type = response.headers.get("Content-Type", "")
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                raise ExtractionError("ACE Music did not return an HTML share page.")
            page_html = response.read(MAX_PAGE_BYTES + 1)
            if len(page_html) > MAX_PAGE_BYTES:
                raise ExtractionError("The share page exceeded the 5 MiB safety limit.")
    except ExtractionError:
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        status = getattr(exc, "code", None)
        detail = f" (HTTP {status})" if status else ""
        raise ExtractionError(f"Could not load the ACE Music share page{detail}.") from exc

    encoding = "utf-8"
    return extract_from_html(page_html.decode(encoding, errors="replace"), final_url)
