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
TIMEOUT_SECONDS = 20
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_FALLBACK_MODEL = "gemini-3.5-flash-lite"


class AIProviderError(RuntimeError):
    """Raised when an AI provider is misconfigured or returns an error."""


def _post_json(url, payload, headers=None):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    req = Request(url, data=body, headers=request_headers, method="POST")
    try:
        with urlopen(req, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            details = exc.read().decode("utf-8", errors="replace")
            parsed = json.loads(details)
            message = (parsed.get("error", {}).get("message")
                       or parsed.get("message") or "request rejected")
        except (ValueError, AttributeError):
            message = "request rejected"
        raise AIProviderError(
            "{} returned HTTP {}: {}".format(exc.code, exc.code, str(message)[:500])
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise AIProviderError("AI provider connection failed: {}".format(exc)) from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise AIProviderError("AI provider returned invalid JSON") from exc


def _opaque_user_id(sender_id):
    # Google Chat resource names are stable but should not be sent to Kado directly.
    source = sender_id or "google-chat-default-user"
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _generate_gemini(text, system_prompt, model, history=None):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise AIProviderError("GEMINI_API_KEY is not configured")

    model = model or DEFAULT_GEMINI_MODEL
    url = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent".format(
        quote(model, safe="-._")
    )
    contents = []
    for item in history or []:
        role = "model" if item.get("role") == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": item.get("content", "")}]})
    contents.append({"role": "user", "parts": [{"text": text}]})
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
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


def _generate_kado(text, system_prompt, model, sender_id, history=None):
    api_key = os.environ.get("KADO_API_KEY")
    if not api_key:
        raise AIProviderError("KADO_API_KEY is not configured")

    payload = {
        "model": model or "kado",
        "safety_identifier": _opaque_user_id(sender_id),
        "messages": ([{"role": "system", "content": system_prompt}]
                     + [{"role": item.get("role", "user"), "content": item.get("content", "")}
                        for item in (history or [])]
                     + [{"role": "user", "content": text}]),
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


def generate_reply_with_metadata(incoming_text, sender_id="", history=None):
    """Try Gemini, retry Gemini after five seconds, then Kado, then Gemini Flash-Lite."""
    system_prompt = os.environ.get("AI_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT)
    primary_model = os.environ.get("AI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
    fallback_model = (os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()
                      or DEFAULT_GEMINI_FALLBACK_MODEL)
    failures = []

    def attempt(provider, model, callback):
        try:
            answer = callback()
            return {"text": answer, "provider": provider, "model": model,
                    "fallback_errors": failures}
        except Exception as exc:
            failures.append({"provider": provider, "model": model, "error": str(exc)})
            return None

    result = attempt("gemini", primary_model,
                     lambda: _generate_gemini(incoming_text, system_prompt, primary_model, history))
    if result:
        return result

    time.sleep(5)
    result = attempt("gemini", primary_model,
                     lambda: _generate_gemini(incoming_text, system_prompt, primary_model))
    if result:
        return result

    kado_model = os.environ.get("KADO_MODEL", "").strip() or "kado"
    result = attempt("kado", kado_model,
                     lambda: _generate_kado(incoming_text, system_prompt, kado_model, sender_id, history))
    if result:
        return result

    result = attempt("gemini", fallback_model,
                     lambda: _generate_gemini(incoming_text, system_prompt, fallback_model, history))
    if result:
        return result

    summary = "; ".join("{}({}): {}".format(item["provider"], item["model"], item["error"])
                        for item in failures)
    raise AIProviderError("All AI fallback attempts failed: " + summary[:1200])


def generate_reply(incoming_text, sender_id=""):
    """Compatibility wrapper returning only the generated text."""
    return generate_reply_with_metadata(incoming_text, sender_id)["text"]
