import os
import json
import datetime
from flask import Flask, request, jsonify
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleAuthRequest
from googleapiclient.discovery import build

from ai_providers import AIProviderError, generate_reply as generate_ai_reply

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration (set these as Environment Variables in the Render dashboard)
# ---------------------------------------------------------------------------
CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
CLIENT_SECRET = os.environ["GOOGLE_CLIENT_SECRET"]
REFRESH_TOKEN = os.environ["GOOGLE_REFRESH_TOKEN"]
SPACE_NAME = os.environ["CHAT_SPACE_NAME"]          # e.g. "spaces/AAAAxxxxxx"
RUN_SECRET = os.environ["RUN_SECRET"]               # shared secret for /check
BOT_DISPLAY_NAME = os.environ.get("BOT_SENDER_NAME", "")

STATE_FILE = "/tmp/last_check.json"  # ephemeral on Render; use a database later
SCOPES = ["https://www.googleapis.com/auth/chat.messages"]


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


def load_last_check():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)["last_check"]
    except Exception:
        # On first run (or after a restart), look back only two minutes.
        return (datetime.datetime.utcnow() - datetime.timedelta(minutes=2)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )


def save_last_check(timestamp: str):
    with open(STATE_FILE, "w") as f:
        json.dump({"last_check": timestamp}, f)


def generate_reply(incoming_text: str, sender_id: str = "") -> str:
    """Use the provider/model selected through AI_PROVIDER and AI_MODEL."""
    return generate_ai_reply(incoming_text, sender_id=sender_id)


@app.route("/ping")
def ping():
    return "ok"


@app.route("/check", methods=["POST", "GET"])
def check():
    if request.args.get("secret") != RUN_SECRET:
        return jsonify({"error": "unauthorized"}), 401

    try:
        service = get_chat_service()
        last_check = load_last_check()
        now = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

        result = (
            service.spaces()
            .messages()
            .list(
                parent=SPACE_NAME,
                filter=f'createTime > "{last_check}"',
                orderBy="createTime asc",
            )
            .execute()
        )

        messages = result.get("messages", [])
        replied_to = []

        for msg in messages:
            sender = msg.get("sender", {})
            sender_id = sender.get("name", "")
            text = msg.get("text", "")

            # Avoid replying to messages sent by this bot.
            if BOT_DISPLAY_NAME and BOT_DISPLAY_NAME in sender.get("displayName", ""):
                continue
            if not text.strip():
                continue

            reply_text = generate_reply(text, sender_id=sender_id)
            service.spaces().messages().create(
                parent=SPACE_NAME,
                body={"text": reply_text},
            ).execute()
            replied_to.append(msg.get("name"))

        save_last_check(now)
        return jsonify({
            "checked_since": last_check,
            "replied_to": replied_to,
            "provider": os.environ.get("AI_PROVIDER", "gemini").lower(),
            "model": os.environ.get("AI_MODEL") or (
                "kado" if os.environ.get("AI_PROVIDER", "gemini").lower() == "kado"
                else "gemini-3.8-flash"
            ),
        })
    except AIProviderError as exc:
        app.logger.exception("AI provider request failed")
        return jsonify({"error": "ai_provider_error", "message": str(exc)}), 502
    except Exception:
        app.logger.exception("Google Chat check failed")
        return jsonify({"error": "chat_check_failed"}), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
