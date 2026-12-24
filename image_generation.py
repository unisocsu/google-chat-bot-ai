"""Cloudflare Workers AI image generation."""
import base64
import json
import os
import re
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen



IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
IMAGE_EDIT_MODEL = "black-forest-labs/flux-1-kontext-pro"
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


_IMAGE_EDIT_COMMAND = re.compile(
    r"^\s*(?:(?:please\s+)?(?:edit|modify|change|transform)\s+"
    r"(?:this\s+)?(?:image|photo|picture)|"
    r"(?:תערוך|תערכי|ערוך|ערכי|תשנה|תשני|שנה|שני|תוסיף|תוסיפי|הוסף|"
    r"תסיר|תסירי|הסר|תהפוך|תהפכי|הפוך|הפכי)\b)",
    re.IGNORECASE,
)
_IMAGE_EDIT_PREFIX = re.compile(
    r"^\s*(?:(?:please\s+)?(?:edit|modify|change|transform)\s+"
    r"(?:this\s+)?(?:image|photo|picture)\s*(?:to|:|-)?|"
    r"(?:תערוך|תערכי|ערוך|ערכי)\s*(?:לי\s*)?(?:את\s*)?(?:התמונה|התצלום)?\s*"
    r"(?:כך ש|כדי ש|:|-)?|"
    r"(?:תשנה|תשני|שנה|שני|תוסיף|תוסיפי|הוסף|תסיר|תסירי|הסר|"
    r"תהפוך|תהפכי|הפוך|הפכי)\s*(?:(?:לתמונה|בתמונה|לתצלום|בתצלום)\s*)?)",
    re.IGNORECASE,
)


def extract_image_edit_prompt(text):
    """Return an explicit edit instruction, or None when this is not an edit request."""
    value = (text or "").strip()
    if not _IMAGE_EDIT_COMMAND.match(value):
        return None
    return _IMAGE_EDIT_PREFIX.sub("", value, count=1).strip()[:MAX_PROMPT_LENGTH]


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



def image_editing_configured():
    """Return whether the Photoroom image-editing API key is configured."""
    return bool(os.environ.get("PHOTOROOM_API_KEY", "").strip())


def _multipart_form_data(fields, file_field, filename, mime_type, file_bytes):
    """Build a multipart/form-data body without an extra dependency."""
    boundary = "----ChatBotPhotoroom" + uuid.uuid4().hex
    crlf = bytes((13, 10))
    chunks = []
    for name, value in fields:
        chunks.extend([
            ("--" + boundary).encode("ascii") + crlf,
            ('Content-Disposition: form-data; name="{}"'.format(name)).encode("utf-8") + crlf + crlf,
            str(value).encode("utf-8"),
            crlf,
        ])
    chunks.extend([
        ("--" + boundary).encode("ascii") + crlf,
        ('Content-Disposition: form-data; name="{}"; filename="{}"'.format(file_field, filename)).encode("utf-8") + crlf,
        ("Content-Type: {}".format(mime_type)).encode("ascii") + crlf + crlf,
        bytes(file_bytes),
        crlf,
        ("--" + boundary + "--").encode("ascii") + crlf,
    ])
    return boundary, b"".join(chunks)


def edit_image(image_bytes, mime_type, prompt):
    """Edit an uploaded image with Photoroom Edit With AI Sandbox and return JPEG bytes."""
    api_key = os.environ.get("PHOTOROOM_API_KEY", "").strip()
    if not api_key:
        raise ImageGenerationError("Photoroom image editing is not configured")
    if mime_type not in ("image/jpeg", "image/png", "image/webp"):
        raise ImageGenerationError("Only JPEG, PNG, and WebP images can be edited")
    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
        raise ImageGenerationError("The uploaded image is empty")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("The uploaded image is too large")
    prompt = (prompt or "").strip()[:MAX_PROMPT_LENGTH]
    if not prompt:
        raise ImageGenerationError("Please describe the requested image change")

    fields = [
        ("removeBackground", "false"),
        ("referenceBox", "originalImage"),
        ("editWithAI.mode", "ai.auto"),
        ("editWithAI.prompt", prompt),
        ("export.format", "jpeg"),
    ]
    filename = {
        "image/jpeg": "input.jpg",
        "image/png": "input.png",
        "image/webp": "input.webp",
    }[mime_type]
    boundary, body = _multipart_form_data(
        fields, "imageFile", filename, mime_type, image_bytes
    )
    req = Request(
        "https://image-api.photoroom.com/v2/edit",
        data=body,
        headers={
            "x-api-key": api_key,
            "Content-Type": "multipart/form-data; boundary=" + boundary,
            "Accept": "image/*",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=180) as response:
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            edited_bytes = response.read(MAX_IMAGE_BYTES + 1)
    except HTTPError as exc:
        # Do not include the response body or API key in logs or user-facing errors.
        if exc.code == 429:
            raise ImageGenerationError(
                "Photoroom Sandbox quota limit reached (daily or monthly)"
            ) from exc
        raise ImageGenerationError(
            "Photoroom image edit request failed with HTTP {}".format(exc.code)
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ImageGenerationError("Photoroom image editing is temporarily unavailable") from exc

    if not content_type.startswith("image/"):
        raise ImageGenerationError("Photoroom returned a non-image response")
    if not edited_bytes or len(edited_bytes) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("Photoroom returned an image with an unsupported size")
    return bytes(edited_bytes)
