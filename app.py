import os
import json
import datetime
from flask import Flask, request, jsonify
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request as GoogleAuthRequest
from googleapiclient.discovery import build

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration (set these as Environment Variables in the Render dashboard)
# ---------------------------------------------------------------------------
CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
CLIENT_SECRET = os.environ["GOOGLE_CLIENT_SECRET"]
REFRESH_TOKEN = os.environ["GOOGLE_REFRESH_TOKEN"]
SPACE_NAME = os.environ["CHAT_SPACE_NAME"]          # e.g. "spaces/AAAAxxxxxx"
RUN_SECRET = os.environ["RUN_SECRET"]               # shared secret so only your
                                                     # own cron can trigger /check
BOT_DISPLAY_NAME = os.environ.get("BOT_SENDER_NAME", "")  # optional, used to avoid replying to yourself

STATE_FILE = "/tmp/last_check.json"  # NOTE: ephemeral on Render free tier —
                                      # resets on redeploy/restart. Good enough
                                      # for a "don't double-reply" guard, not
                                      # for permanent history.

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
    creds.refresh(GoogleAuthRequest())  # exchange refresh_token for a fresh access token
    return build("chat", "v1", credentials=creds)


def load_last_check():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)["last_check"]
    except Exception:
        # first run ever (or state lost after a restart): look back 2 minutes only,
        # so we don't flood-reply to the entire history of the space.
        return (datetime.datetime.utcnow() - datetime.timedelta(minutes=2)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )


def save_last_check(timestamp: str):
    with open(STATE_FILE, "w") as f:
        json.dump({"last_check": timestamp}, f)


def generate_reply(incoming_text: str) -> str:
    """
    Placeholder reply logic.
    Replace this with a call to Gemini / Cloudflare Workers AI, same as in
    your other projects (hebrew-singing-music, cloudflare-ai-chat-line),
    if you want an actual AI-generated answer instead of an echo.
    """
    return f"קיבלתי: {incoming_text}"


@app.route("/ping")
def ping():
    # Hit this every minute by your external scheduler (cron-job.org) too,
    # it's a cheap no-op that also keeps the free Render instance awake.
    return "ok"


@app.route("/check", methods=["POST", "GET"])
def check():
    # Protect the endpoint: only your own scheduler should be able to trigger it
    if request.args.get("secret") != RUN_SECRET:
        return jsonify({"error": "unauthorized"}), 401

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
        sender = msg.get("sender", {}).get("name", "")
        text = msg.get("text", "")

        # Don't reply to our own previous replies (would create an infinite loop)
        if BOT_DISPLAY_NAME and BOT_DISPLAY_NAME in msg.get("sender", {}).get(
            "displayName", ""
        ):
            continue

        reply_text = generate_reply(text)
        service.spaces().messages().create(
            parent=SPACE_NAME,
            body={"text": reply_text},
        ).execute()
        replied_to.append(msg.get("name"))

    save_last_check(now)
    return jsonify({"checked_since": last_check, "replied_to": replied_to})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
