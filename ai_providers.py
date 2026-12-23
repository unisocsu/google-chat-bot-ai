"""Provider adapters for Gemini and Kado's OpenAI-compatible API."""
import hashlib
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


DEFAULT_SYSTEM_PROMPT = (
    "אתה עוזר מועיל, מדויק וידידותי. ענה בשפה שבה המשתמש פנה אליך, "
    "אלא אם ביקש אחרת. אם אינך יודע, אמור זאת בכנות."
)
TIMEOUT_SECONDS = 45
RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}
MAX_HTTP_ATTEMPTS = 4


class AIProviderError(RuntimeError):
    """Raised when an AI provider is misconfigured or returns an error."""


def _post_json(url, payload, headers=None):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})

    for attempt in range(1, MAX_HTTP_ATTEMPTS + 1):
        req = Request(url, data=body, headers=request_headers, method="POST")
        try:
            with urlopen(req, timeout=TIMEOUT_SECONDS) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                details = exc.read().decode("utf-8", errors="replace")
                parsed = json.loads(details)
                message = (
                    parsed.get("error", {}).get("message")
                    or parsed.get("message")
                    or "request rejected"
                )
            except (ValueError, AttributeError):
                message = "request rejected"

            if exc.code in RETRYABLE_HTTP_CODES and attempt < MAX_HTTP_ATTEMPTS:
                # Retry temporary rate-limit and server-overload failures.
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    delay = min(float(retry_after), 30.0) if retry_after else 2 ** (attempt - 1)
                except (TypeError, ValueError):
                    delay = 2 ** (attempt - 1)
                time.sleep(max(0.0, delay))
                continue

            raise AIProviderError(
                "{} returned HTTP {}: {}".format(
                    exc.code, exc.code, str(message)[:500]
                )
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            if attempt < MAX_HTTP_ATTEMPTS:
                time.sleep(2 ** (attempt - 1))
                continue
            raise AIProviderError("AI provider connection failed: {}".format(exc)) from exc
        except (ValueError, UnicodeDecodeError) as exc:
            raise AIProviderError("AI provider returned invalid JSON") from exc


def _opaque_user_id(sender_id):
    # Google Chat resource names are stable but should not be sent to Kado directly.
    source = sender_id or "google-chat-default-user"
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _generate_gemini(text, system_prompt, model):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise AIProviderError("GEMINI_API_KEY is not configured")

    model = model or "gemini-3.8-flash"
    url = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent".format(
        quote(model, safe="-._")
    )
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {"temperature": 0.7},
    }
    data = _post_json(url, payload, {"x-goog-api-key": api_key})
    candidates = data.get("candidates") or []
    if not candidates:
        raise AIProviderError("Gemini returned no response candidates")
    parts = candidates[0].get("content", {}).get("parts", [])
    answer = "".join(part.get("text", "") for part in parts if part.get("text"))
    if not answer.strip():
        raise AIProviderError("Gemini returned an empty response")
    return answer.strip()


def _generate_kado(text, system_prompt, model, sender_id):
    api_key = os.environ.get("KADO_API_KEY")
    if not api_key:
        raise AIProviderError("KADO_API_KEY is not configured")

    payload = {
        "model": model or "kado",
        "safety_identifier": _opaque_user_id(sender_id),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
    }
    data = _post_json(
        "https://api.kado.so/v1/chat/completions",
        payload,
        {"Authorization": "Bearer " + api_key},
    )
    choices = data.get("choices") or []
    if not choices:
        raise AIProviderError("Kado returned no response choices")
    message = choices[0].get("message", {})
    answer = message.get("content", "")
    if isinstance(answer, list):
        answer = "".join(
            item.get("text", "") for item in answer
            if isinstance(item, dict) and item.get("type") == "text"
        )
    if not isinstance(answer, str) or not answer.strip():
        raise AIProviderError("Kado returned an empty response")
    return answer.strip()


def generate_reply(incoming_text, sender_id=""):
    """Generate a reply using the provider selected by environment variables.

    AI_PROVIDER: gemini (default) or kado.
    AI_MODEL: optional provider-specific model ID.
    """
    provider = os.environ.get("AI_PROVIDER", "gemini").strip().lower()
    model = os.environ.get("AI_MODEL", "").strip() or None
    system_prompt = os.environ.get("AI_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT)

    if provider == "gemini":
        return _generate_gemini(incoming_text, system_prompt, model)
    if provider == "kado":
        return _generate_kado(incoming_text, system_prompt, model, sender_id)
    raise AIProviderError(
        "Unsupported AI_PROVIDER {!r}; choose 'gemini' or 'kado'".format(provider)
    )
