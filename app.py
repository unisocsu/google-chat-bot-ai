import os
import json
import time
import threading
import datetime
import io
import re
from urllib.parse import quote
from flask import Flask, request, jsonify
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleAuthRequest
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from image_generation import (
    extract_image_prompt,
    generate_image,
    edit_image,
    extract_image_edit_prompt,
    ImageGenerationError,
    image_generation_configured,
    image_editing_configured,
    IMAGE_MODEL,
)
from ai_providers import (
    AIProviderError,
    generate_image_prompt as generate_flux_prompt,
    generate_reply_with_metadata as generate_ai_reply,
)
from conversation_store import get_history, save_exchange

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
CLIENT_SECRET = os.environ["GOOGLE_CLIENT_SECRET"]
REFRESH_TOKEN = os.environ["GOOGLE_REFRESH_TOKEN"]
SPACE_NAME = os.environ["CHAT_SPACE_NAME"]
RUN_SECRET = os.environ["RUN_SECRET"]

STATE_FILE = "/tmp/last_check.json"  # ephemeral on Render; use a database later
SCOPES = ["https://www.googleapis.com/auth/chat.messages"]

IDLE_POLL_SECONDS = int(os.environ.get("IDLE_POLL_SECONDS", "60"))
ACTIVE_POLL_SECONDS = int(os.environ.get("ACTIVE_POLL_SECONDS", "10"))
ACTIVE_WINDOW_SECONDS = int(os.environ.get("ACTIVE_WINDOW_SECONDS", "300"))
# Re-read a short overlap to tolerate delayed Google Chat indexing.
MESSAGE_OVERLAP_SECONDS = int(os.environ.get("MESSAGE_OVERLAP_SECONDS", "120"))
MAX_PROCESSED_MESSAGE_IDS = 1000

_check_lock = threading.Lock()
_poller_thread = None
_poller_start_lock = threading.Lock()
_last_activity_monotonic = 0.0
_processed_message_names = set()


def get_chat_service():
    creds = Credentials(
        token=None,
        refresh_token=REFRESH_TOKEN,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        scopes=SCOPES,
    )
    creds.refresh(GoogleAuthRequest())
    return build("chat", "v1", credentials=creds)


def load_state():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
            return (
                state.get("last_check"),
                state.get("processed_message_names", []),
            )
    except Exception:
        return None, []


def load_last_check():
    last_check, processed_names = load_state()
    _processed_message_names.update(processed_names)
    if last_check:
        return last_check
    # On first run (or after a restart), look back only two minutes.
    return (datetime.datetime.utcnow() - datetime.timedelta(minutes=2)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def save_last_check(timestamp: str):
    # Keep a bounded de-duplication window alongside the time checkpoint.
    processed_names = sorted(_processed_message_names)[-MAX_PROCESSED_MESSAGE_IDS:]
    with open(STATE_FILE, "w") as f:
        json.dump({
            "last_check": timestamp,
            "processed_message_names": processed_names,
        }, f)


def generate_reply(incoming_text: str, sender_id: str = "") -> str:
    """Generate a reply through the configured AI fallback chain."""
    return generate_ai_reply(incoming_text, sender_id=sender_id)["text"]


def _send_image_status(service, text, sender_id, incoming_text):
    created = service.spaces().messages().create(
        parent=SPACE_NAME, body={"text": text}
    ).execute()
    try:
        save_exchange(SPACE_NAME, sender_id, incoming_text, text)
    except Exception:
        app.logger.exception("Could not save image-command conversation exchange")
    return created


def _image_followup_prompt(history, current_text):
    """Turn a clear follow-up to the last generated image into a new FLUX request.

    The conversation store records a private assistant marker only after the image
    was successfully attached. This prevents unrelated chat messages from being
    mistaken for image edits.
    """
    if not history or len(history) < 2:
        return None

    last = history[-1]
    previous_user = next(
        (item for item in reversed(history[:-1]) if item.get("role") == "user"),
        None,
    )
    if (
        last.get("role") != "assistant"
        or "[נוצרה תמונה לפי הבקשה]" not in (last.get("content") or "")
        or previous_user is None
    ):
        return None

    followup = (current_text or "").strip()
    if not followup:
        return None

    # Only route recognizable image revisions/retries; ordinary conversation
    # after an image must continue through the normal AI response pipeline.
    followup_pattern = re.compile(
        r"(אבל|יותר|פחות|תוסיף|תוסיפי|תשנה|תשני|שנה|שני|תעשה|תעשי|"
        r"שיהיה|שיהיו|שיראה|שתראה|כזה|כזאת|אותו|אותה|הפעם|במקום|"
        r"יורק|יורקת|אש|צבע|רקע|תמונה|תצייר|תיצור|תייצר|"
        r"לא קיבלתי|לא הגיע|לא רואה|איפה התמונה|"
        r"make it|more|less|add|change|same|instead|this time|"
        r"didn.t get|haven.t received|not showing|where is the image)",
        re.IGNORECASE,
    )
    if not followup_pattern.search(followup):
        return None

    previous_request = (previous_user.get("content") or "").strip()
    previous_prompt = extract_image_prompt(previous_request) or previous_request
    if not previous_prompt:
        return None

    # A delivery complaint means retry the same request; a visual revision
    # combines the original subject with the requested changes.
    retry_only = re.search(
        r"(לא קיבלתי|לא הגיע|לא רואה|איפה התמונה|didn.t get|"
        r"haven.t received|not showing|where is the image)",
        followup,
        re.IGNORECASE,
    )
    if retry_only:
        return previous_prompt[:1800]

    return (
        "Create a revised image based on the user's previous request. "
        "Preserve the original subject and its defining characteristics. "
        "Apply this requested change: " + followup + "\n"
        "Original image request: " + previous_prompt
    )[:1800]


def _download_uploaded_image(service, attachments):
    """Download the first supported uploaded image attachment from a Chat message."""
    supported_types = {"image/jpeg", "image/png", "image/webp"}
    for attachment in attachments or []:
        mime_type = (attachment.get("contentType") or "").lower()
        if mime_type not in supported_types:
            continue
        data_ref = attachment.get("attachmentDataRef") or {}
        resource_name = data_ref.get("resourceName")
        if not resource_name:
            continue
        # The generated Chat API client's media.download() helper resets alt
        # to "json" internally. Use the already-authorized transport directly
        # so the required alt=media query parameter is preserved.
        media_url = (
            "https://chat.googleapis.com/v1/media/"
            + quote(resource_name, safe="/")
            + "?alt=media"
        )
        response, image_bytes = service._http.request(media_url, method="GET")
        status = int(response.status)
        if status != 200:
            raise RuntimeError(
                "Google Chat media download failed with HTTP {}".format(status)
            )
        if len(image_bytes) > 10 * 1024 * 1024:
            raise ValueError("Uploaded image exceeds the 10 MB limit")
        if not image_bytes:
            raise ValueError("Uploaded image is empty")
        return image_bytes, mime_type
    return None, None


def handle_uploaded_image_edit(service, incoming_text, sender_id, attachments, prompt):
    """Edit an image attached to the incoming Google Chat message."""
    if not prompt:
        status = (
            "קיבלתי תמונה. כדי לערוך אותה, שלח אותה שוב ובאותה הודעה כתוב "
            "מה תרצה לשנות — למשל: 'תערוך את התמונה ותוסיף כובע כחול'."
        )
        created = _send_image_status(service, status, sender_id, incoming_text)
        return created, {"provider": "none", "model": "image-edit-instructions"}

    if not image_editing_configured():
        created = _send_image_status(
            service,
            "עריכת התמונות עדיין לא הופעלה. צריך להגדיר ב-Render את "
            "PHOTOROOM_API_KEY.",
            sender_id, incoming_text,
        )
        return created, {"provider": "none", "model": "image-edit-not-configured"}

    try:
        original_bytes, mime_type = _download_uploaded_image(service, attachments)
        if not original_bytes:
            created = _send_image_status(
                service,
                "לא הצלחתי לקרוא את התמונה המצורפת. בשלב זה אפשר לערוך תמונות "
                "שהועלו ישירות ל-Google Chat בפורמט JPEG, PNG או WebP.",
                sender_id, incoming_text,
            )
            return created, {"provider": "none", "model": "image-edit-attachment-unavailable"}

        # Kado translates and clarifies the requested change; Photoroom receives
        # the original image bytes and performs an actual image-to-image edit.
        try:
            edit_prompt = generate_flux_prompt(
                "Edit the supplied image. Preserve its main subject, composition, "
                "and all details not mentioned in this requested change. "
                "Apply only this change: " + prompt,
                sender_id=sender_id,
            )
        except Exception as exc:
            edit_prompt = prompt
            app.logger.warning(
                "Image edit prompt enhancement unavailable; using original request (error_type=%s)",
                type(exc).__name__,
            )

        edited_bytes = edit_image(original_bytes, mime_type, edit_prompt)
        media = MediaIoBaseUpload(
            io.BytesIO(edited_bytes), mimetype="image/jpeg", resumable=False
        )
        uploaded = service.media().upload(
            parent=SPACE_NAME,
            body={"filename": "ai-edited-image.jpg"},
            media_body=media,
        ).execute()
        created = service.spaces().messages().create(
            parent=SPACE_NAME,
            body={
                "text": "הנה התמונה לאחר העריכה שביקשת.",
                "attachment": [uploaded],
            },
        ).execute()
        try:
            save_exchange(
                SPACE_NAME, sender_id, incoming_text,
                "[התמונה המצורפת נערכה בהצלחה]",
            )
        except Exception:
            app.logger.exception("Could not save uploaded-image edit exchange")
        return created, {"provider": "photoroom", "model": "edit-with-ai-sandbox"}
    except ImageGenerationError as exc:
        app.logger.warning(
            "Photoroom image editing failed (error_type=%s)", type(exc).__name__
        )
        if "quota limit reached" in str(exc).lower():
            status = (
                "מכסת העריכות החינמית של Photoroom נוצלה כרגע "
                "(עד 100 ביום ועד 1,000 בחודש). אפשר לנסות שוב לאחר חידוש המכסה."
            )
        else:
            status = (
                "מצטער, שירות עריכת התמונות לא הצליח להשלים את הבקשה כרגע. "
                "אפשר לנסות שוב עם תמונה אחרת או בקשת שינוי קצרה יותר."
            )
        created = _send_image_status(service, status, sender_id, incoming_text)
        return created, {"provider": "photoroom", "model": "edit-with-ai-sandbox"}
    except Exception as exc:
        app.logger.exception(
            "Uploaded image editing failed (provider=photoroom, error_type=%s)", type(exc).__name__
        )
        created = _send_image_status(
            service,
            "מצטער, לא הצלחתי לערוך את התמונה כרגע. אפשר לנסות שוב עם תמונה אחרת או בקשת שינוי קצרה יותר.",
            sender_id, incoming_text,
        )
        return created, {"provider": "photoroom", "model": "edit-with-ai-sandbox"}


def handle_image_request(service, incoming_text, sender_id, prompt):
    """Generate and attach an image, or send a short user-facing status message."""
    if not prompt:
        created = _send_image_status(
            service, "בשמחה! איזו תמונה תרצה שאצור? תאר לי אותה במילים.",
            sender_id, incoming_text,
        )
        return created, {"provider": "none", "model": "image-prompt-needed"}

    if not image_generation_configured():
        created = _send_image_status(
            service,
            "יצירת התמונות עדיין לא הופעלה. צריך להגדיר ב-Render את "
            "CLOUDFLARE_ACCOUNT_ID ואת CLOUDFLARE_API_TOKEN.",
            sender_id, incoming_text,
        )
        return created, {"provider": "none", "model": "image-not-configured"}

    # DeepSeek (through Kado's managed model) expands the Hebrew idea into
    # a detailed English prompt before FLUX. Fall back to the original request
    # if prompt enhancement is temporarily unavailable.
    try:
        flux_prompt = generate_flux_prompt(prompt, sender_id=sender_id)
        app.logger.info(
            "Image prompt prepared: provider=kado model=kado chars=%s",
            len(flux_prompt),
        )
    except Exception as exc:
        flux_prompt = prompt
        app.logger.warning(
            "Image prompt enhancement unavailable; using original request (error_type=%s)",
            type(exc).__name__,
        )

    try:
        image_bytes = generate_image(flux_prompt)
        media = MediaIoBaseUpload(
            io.BytesIO(image_bytes), mimetype="image/jpeg", resumable=False
        )
        uploaded = service.media().upload(
            parent=SPACE_NAME,
            body={"filename": "ai-generated-image.jpg"},
            media_body=media,
        ).execute()
        created = service.spaces().messages().create(
            parent=SPACE_NAME,
            body={
                "text": "הנה התמונה שביקשת 🎨",
                "attachment": [uploaded],
            },
        ).execute()
        try:
            save_exchange(
                SPACE_NAME, sender_id, incoming_text, "[נוצרה תמונה לפי הבקשה]"
            )
        except Exception:
            app.logger.exception("Could not save generated-image conversation exchange")
        return created, {"provider": "cloudflare", "model": IMAGE_MODEL}
    except Exception:
        app.logger.exception("Image generation or Google Chat attachment upload failed")
        created = _send_image_status(
            service,
            "מצטער, לא הצלחתי ליצור או לשלוח את התמונה כרגע. אפשר לנסות שוב בעוד רגע.",
            sender_id, incoming_text,
        )
        return created, {"provider": "cloudflare", "model": IMAGE_MODEL}


def run_check_cycle():
    """Fetch new Chat messages and reply. Shared by /check and the poller."""
    global _last_activity_monotonic

    if not _check_lock.acquire(blocking=False):
        app.logger.warning("Chat check skipped: another check cycle is already running")
        return {"status": "already_running", "replied_to": []}

    cycle_started = time.monotonic()
    app.logger.info("Chat check cycle started")
    try:
        app.logger.info("Chat check: refreshing Google credentials and connecting to Chat API")
        service = get_chat_service()
        last_check = load_last_check()
        now = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        filter_start = (
            datetime.datetime.strptime(last_check, "%Y-%m-%dT%H:%M:%SZ")
            - datetime.timedelta(seconds=MESSAGE_OVERLAP_SECONDS)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        app.logger.info(
            "Chat check: fetching messages newer than %s (checkpoint=%s overlap=%ss) in space %s",
            filter_start, last_check, MESSAGE_OVERLAP_SECONDS, SPACE_NAME,
        )

        # Read every page; otherwise a busy space can silently truncate results.
        messages = []
        page_token = None
        while True:
            list_args = {
                "parent": SPACE_NAME,
                "filter": f'createTime > "{filter_start}"',
                "orderBy": "createTime asc",
                "pageSize": 1000,
            }
            if page_token:
                list_args["pageToken"] = page_token
            result = service.spaces().messages().list(**list_args).execute()
            messages.extend(result.get("messages", []))
            page_token = result.get("nextPageToken")
            if not page_token:
                break

        app.logger.info("Chat check: Google Chat returned %s message(s) across all pages", len(messages))
        if messages:
            _last_activity_monotonic = time.monotonic()

        replied_to = []
        ai_used = []
        for msg in messages:
            sender = msg.get("sender", {})
            sender_id = sender.get("name", "")
            text = msg.get("text", "")
            attachments = msg.get("attachment") or msg.get("attachments") or []

            # Avoid reprocessing messages returned by the overlap window.
            message_name = msg.get("name", "<unknown>")
            if message_name in _processed_message_names:
                app.logger.info("Chat message skipped (already processed): %s", message_name)
                continue

            # Google Chat identifies actual Chat app messages with sender.type=BOT.
            # Messages created with user OAuth have sender.type=HUMAN and may share
            # the same sender ID as the person chatting; never filter by sender ID.
            if sender.get("type") == "BOT":
                _processed_message_names.add(message_name)
                app.logger.info("Chat message skipped (Google Chat BOT sender): %s", message_name)
                continue
            if not text.strip() and not attachments:
                app.logger.info("Chat message skipped (empty text and no attachments): %s", message_name)
                _processed_message_names.add(message_name)
                continue

            app.logger.info("New incoming Chat message found: %s; generating AI reply", message_name)
            # Load the sender's history before routing so a clear follow-up to a
            # successfully generated image (e.g. "make it breathe fire") is also
            # handled by FLUX rather than answered as ordinary text.
            history = get_history(SPACE_NAME, sender_id)
            app.logger.info("Conversation history loaded: messages=%s", len(history))

            # Uploaded-image edits are handled before ordinary chat or text-to-image routing.
            image_edit_prompt = extract_image_edit_prompt(text)
            if attachments and (image_edit_prompt is not None or not text.strip()):
                created, image_result = handle_uploaded_image_edit(
                    service, text, sender_id, attachments, image_edit_prompt
                )
                created_message_name = created.get("name")
                if created_message_name:
                    _processed_message_names.add(created_message_name)
                _processed_message_names.add(message_name)
                replied_to.append(msg.get("name"))
                ai_used.append(image_result)
                app.logger.info(
                    "Uploaded image edit handled: provider=%s model=%s",
                    image_result["provider"], image_result["model"],
                )
                continue

            # Explicit image commands and contextual image revisions both use FLUX.
            image_prompt = extract_image_prompt(text)
            if image_prompt is None:
                image_prompt = _image_followup_prompt(history, text)
            if image_prompt is not None:
                created, image_result = handle_image_request(
                    service, text, sender_id, image_prompt
                )
                created_message_name = created.get("name")
                if created_message_name:
                    _processed_message_names.add(created_message_name)
                _processed_message_names.add(message_name)
                replied_to.append(msg.get("name"))
                ai_used.append(image_result)
                app.logger.info(
                    "Image request handled: provider=%s model=%s",
                    image_result["provider"], image_result["model"],
                )
                continue

            # Normal chat continues through the configured AI/research pipeline.
            ai_result = generate_ai_reply(text, sender_id=sender_id, history=history)
            reply_text = ai_result["text"]
            app.logger.info(
                "AI reply generated with provider=%s model=%s web_searched=%s web_results=%s",
                ai_result["provider"], ai_result["model"],
                ai_result.get("web_searched", False),
                ai_result.get("web_result_count", 0),
            )
            created = service.spaces().messages().create(
                parent=SPACE_NAME,
                body={"text": reply_text},
            ).execute()
            created_message_name = created.get("name")
            if created_message_name:
                _processed_message_names.add(created_message_name)
            _processed_message_names.add(message_name)
            replied_to.append(msg.get("name"))
            ai_used.append({"provider": ai_result["provider"], "model": ai_result["model"]})
            # Persist only completed exchanges; the next message will include both turns.
            save_exchange(SPACE_NAME, sender_id, text, reply_text)
            app.logger.info("Conversation exchange saved for message %s", message_name)
            app.logger.info("Reply successfully sent to Google Chat for message %s", message_name)

        save_last_check(now)
        app.logger.info(
            "Chat check cycle completed: found=%s replied=%s duration=%.2fs",
            len(messages), len(replied_to), time.monotonic() - cycle_started,
        )
        return {
            "checked_since": last_check,
            "replied_to": replied_to,
            "ai_used": ai_used,
        }
    except Exception:
        app.logger.exception("Chat check cycle failed")
        raise
    finally:
        _check_lock.release()


def _poll_loop():
    app.logger.info(
        "Adaptive Chat polling started: idle=%ss active=%ss active_window=%ss",
        IDLE_POLL_SECONDS, ACTIVE_POLL_SECONDS, ACTIVE_WINDOW_SECONDS,
    )
    while True:
        active = (
            _last_activity_monotonic > 0
            and time.monotonic() - _last_activity_monotonic < ACTIVE_WINDOW_SECONDS
        )
        interval = ACTIVE_POLL_SECONDS if active else IDLE_POLL_SECONDS
        mode = "active" if active else "idle"
        app.logger.info("Poller sleeping for %ss before next check (mode=%s)", interval, mode)
        time.sleep(interval)
        try:
            app.logger.info("Poller waking up; starting scheduled Chat check")
            run_check_cycle()
        except AIProviderError:
            app.logger.exception("Background poll: AI provider request failed")
        except Exception:
            app.logger.exception("Background poll: Google Chat check failed")


def start_background_poller():
    """Start one adaptive poller in the single Gunicorn worker."""
    global _poller_thread
    with _poller_start_lock:
        if _poller_thread and _poller_thread.is_alive():
            return
        _poller_thread = threading.Thread(
            target=_poll_loop, name="google-chat-poller", daemon=True
        )
        _poller_thread.start()
        app.logger.info("Background polling thread launched (thread=%s)", _poller_thread.name)


@app.route("/ping")
def ping():
    return "ok"


@app.route("/check", methods=["POST", "GET"])
def check():
    # Never place secrets in query strings; Render request logs include the full URL.
    supplied_secret = request.headers.get("Authorization", "")
    if supplied_secret.lower().startswith("bearer "):
        supplied_secret = supplied_secret[7:].strip()
    else:
        supplied_secret = (request.get_json(silent=True) or {}).get("secret", "")
    if supplied_secret != RUN_SECRET:
        return jsonify({"error": "unauthorized"}), 401

    try:
        return jsonify(run_check_cycle())
    except AIProviderError as exc:
        app.logger.exception("AI provider request failed")
        return jsonify({"error": "ai_provider_error", "message": str(exc)}), 502
    except Exception:
        app.logger.exception("Google Chat check failed")
        return jsonify({"error": "chat_check_failed"}), 502


if __name__ == "__main__":
    start_background_poller()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
