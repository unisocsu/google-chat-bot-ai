"""Cloudflare Workers AI image generation."""
import base64
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen



IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
IMAGE_STEPS = 4
IMAGE_TIMEOUT_SECONDS = 90
MAX_PROMPT_LENGTH = 2048
MAX_IMAGE_BYTES = 10 * 1024 * 1024

_IMAGE_COMMAND = re.compile(
    r"^\s*(?:"
    r"תצייר(?:י)?(?:\s+לי)?|צייר(?:י)?(?:\s+לי)?|"
    r"צור(?:י)?(?:\s+לי)?\s+תמונה(?:\s+של)?|"
    r"תיצור(?:י)?(?:\s+לי)?\s+תמונה(?:\s+של)?|"
    r"תייצר(?:י)?(?:\s+לי)?\s+תמונה(?:\s+של)?|"
    r"generate\s+(?:an?\s+)?image(?:\s+of)?|"
    r"create\s+(?:an?\s+)?image(?:\s+of)?|"
    r"draw(?:\s+me)?|make\s+(?:an?\s+)?image(?:\s+of)?"
    r")\s*[:,-]?\s*",
    re.IGNORECASE,
)


class ImageGenerationError(RuntimeError):
    """Raised when Cloudflare image generation cannot complete."""


def extract_image_prompt(text):
    """Return the prompt for an explicit image command, or None for normal chat."""
    value = (text or "").strip()
    match = _IMAGE_COMMAND.match(value)
    if not match:
        return None
    return value[match.end():].strip()[:MAX_PROMPT_LENGTH]


def image_generation_configured():
    return bool(
        os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
        and os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    )


def generate_image(prompt):
    """Generate a JPEG with Cloudflare Workers AI FLUX.1 Schnell."""
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not account_id or not api_token:
        raise ImageGenerationError("Cloudflare image generation is not configured")
    if not re.fullmatch(r"[a-fA-F0-9]{32}", account_id):
        raise ImageGenerationError("CLOUDFLARE_ACCOUNT_ID must be a 32-character account ID")

    prompt = (prompt or "").strip()[:MAX_PROMPT_LENGTH]
    if not prompt:
        raise ImageGenerationError("Please provide an image description")

    url = (
        "https://api.cloudflare.com/client/v4/accounts/{}/ai/run/{}"
        .format(account_id, IMAGE_MODEL)
    )
    payload = json.dumps(
        {"prompt": prompt, "steps": IMAGE_STEPS}, ensure_ascii=False
    ).encode("utf-8")
    req = Request(
        url,
        data=payload,
        headers={
            "Authorization": "Bearer " + api_token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=IMAGE_TIMEOUT_SECONDS) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise ImageGenerationError(
            "Cloudflare image request failed with HTTP {}".format(exc.code)
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ImageGenerationError("Cloudflare image service is temporarily unavailable") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise ImageGenerationError("Cloudflare returned an invalid image response") from exc

    result = data.get("result") or {}
    encoded_image = result.get("image") or data.get("image")
    if not data.get("success", True) or not isinstance(encoded_image, str):
        raise ImageGenerationError("Cloudflare did not return an image")
    try:
        image_bytes = base64.b64decode(encoded_image, validate=True)
    except (ValueError, TypeError) as exc:
        raise ImageGenerationError("Cloudflare returned invalid image data") from exc
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("Generated image has an unsupported size")
    return image_bytes
