"""ACE Music share-page audio URL extractor."""

from .core import ExtractionError, extract_audio_url, extract_from_html, validate_share_url

__all__ = ["ExtractionError", "extract_audio_url", "extract_from_html", "validate_share_url"]
