"""Cloudflare Workers AI image generation and PostgreSQL-backed quotas."""
import base64
import hashlib
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg


IMAGE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
IMAGE_STEPS = 4
IMAGE_TIMEOUT_SECONDS = 90
MAX_PROMPT_LENGTH = 2048
MAX_IMAGE_BYTES = 10 * 1024 * 1024

_IMAGE_COMMAND = re.compile(
    r"^\\s*(?:"
    r"תצייר(?:י)?(?:\\s+לי)?|צייר(?:י)?(?:\\s+לי)?|"
    r"צור(?:י)?(?:\\s+לי)?\\s+תמונה(?:\\s+של)?|"
    r"תיצור(?:י)?(?:\\s+לי)?\\s+תמונה(?:\\s+של)?|"
    r"תייצר(?:י)?(?:\\s+לי)?\\s+תמונה(?:\\s+של)?|"
    r"generate\\s+(?:an?\\s+)?image(?:\\s+of)?|"
    r"create\\s+(?:an?\\s+)?image(?:\\s+of)?|"
    r"draw(?:\\s+me)?|make\\s+(?:an?\\s+)?image(?:\\s+of)?"
    r")\\s*[:,-]?\\s*",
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


def _connect():
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        return None
    return psycopg.connect(database_url, connect_timeout=8)


def reserve_image_quota(space_name, sender_id):
    """Atomically reserve one image: 3 per sender and 25 per space per UTC day."""
    conn = _connect()
    if conn is None:
        return False, "database_unavailable", None

    user_limit = max(1, int(os.environ.get("IMAGE_DAILY_USER_LIMIT", "3")))
    space_limit = max(1, int(os.environ.get("IMAGE_DAILY_SPACE_LIMIT", "25")))
    sender_hash = hashlib.sha256((sender_id or "unknown").encode("utf-8")).hexdigest()

    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS chat_image_user_usage (
                    usage_date DATE NOT NULL DEFAULT CURRENT_DATE,
                    space_name TEXT NOT NULL,
                    sender_hash TEXT NOT NULL,
                    image_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (usage_date, space_name, sender_hash)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS chat_image_space_usage (
                    usage_date DATE NOT NULL DEFAULT CURRENT_DATE,
                    space_name TEXT NOT NULL,
                    image_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (usage_date, space_name)
                )
            """)
            user_row = conn.execute(
                """
                INSERT INTO chat_image_user_usage
                    (usage_date, space_name, sender_hash, image_count)
                VALUES (CURRENT_DATE, %s, %s, 1)
                ON CONFLICT (usage_date, space_name, sender_hash)
                DO UPDATE SET image_count = chat_image_user_usage.image_count + 1
                WHERE chat_image_user_usage.image_count < %s
                RETURNING usage_date
                """,
                (space_name, sender_hash, user_limit),
            ).fetchone()
            if not user_row:
                raise _QuotaReached("user_limit")

            space_row = conn.execute(
                """
                INSERT INTO chat_image_space_usage
                    (usage_date, space_name, image_count)
                VALUES (CURRENT_DATE, %s, 1)
                ON CONFLICT (usage_date, space_name)
                DO UPDATE SET image_count = chat_image_space_usage.image_count + 1
                WHERE chat_image_space_usage.image_count < %s
                RETURNING usage_date
                """,
                (space_name, space_limit),
            ).fetchone()
            if not space_row:
                raise _QuotaReached("space_limit")
            usage_date = space_row[0]
        return True, None, usage_date
    except _QuotaReached as exc:
        return False, str(exc), None
    finally:
        conn.close()


class _QuotaReached(Exception):
    pass


def release_image_quota(space_name, sender_id, usage_date):
    """Return a reserved slot after a generation or upload failure."""
    if usage_date is None:
        return
    conn = _connect()
    if conn is None:
        return
    sender_hash = hashlib.sha256((sender_id or "unknown").encode("utf-8")).hexdigest()
    try:
        with conn:
            conn.execute(
                """
                UPDATE chat_image_user_usage
                SET image_count = GREATEST(image_count - 1, 0)
                WHERE usage_date = %s AND space_name = %s AND sender_hash = %s
                """,
                (usage_date, space_name, sender_hash),
            )
            conn.execute(
                """
                UPDATE chat_image_space_usage
                SET image_count = GREATEST(image_count - 1, 0)
                WHERE usage_date = %s AND space_name = %s
                """,
                (usage_date, space_name),
            )
    finally:
        conn.close()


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
