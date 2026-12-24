"""Create a Render-ready .env file for the Google Chat AI bot.

Place Google's OAuth Desktop client_secret.json next to this script, then run:
    pip install google-auth-oauthlib
    python get_refresh_token.py

The script completes Google OAuth, optionally collects AI provider keys, and
writes .env locally. Never commit or share that file.
"""
import argparse
import getpass
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse

from google_auth_oauthlib.flow import InstalledAppFlow


CHAT_SPACE_URL = "https://chat.google.com/app/chat/AAQAbC_I6Fo"
CLIENT_SECRET_FILE = Path(__file__).with_name("client_secret.json")
ENV_FILE = Path(__file__).with_name(".env")
SCOPES = ["https://www.googleapis.com/auth/chat.messages"]

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_KADO_MODEL = "kado"


def get_space_name(url):
    space_id = urlparse(url).path.rstrip("/").split("/")[-1]
    if not space_id:
        raise ValueError("CHAT_SPACE_URL does not contain a space ID")
    return "spaces/" + space_id


def env_value(value):
    return json.dumps(str(value), ensure_ascii=False)


def ask_secret(label):
    try:
        return getpass.getpass(label).strip()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("\nCancelled.")


def main():
    parser = argparse.ArgumentParser(description="Create the bot's Render .env file")
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing .env file",
    )
    args = parser.parse_args()

    if not CLIENT_SECRET_FILE.is_file():
        raise SystemExit(
            "Missing client_secret.json. Put your Google OAuth Desktop app "
            "JSON file in the same folder as this script."
        )
    if ENV_FILE.exists() and not args.force:
        raise SystemExit(
            ".env already exists. Use --force if you want to replace it."
        )

    print("Starting Google sign-in. Complete the consent screen in your browser.")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(CLIENT_SECRET_FILE), SCOPES
    )
    credentials = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
    )
    if not credentials.refresh_token:
        raise SystemExit(
            "Google did not return a refresh token. Revoke this app's access "
            "from your Google Account and run the script again."
        )

    print("\nGoogle authentication succeeded.")
    print("Enter AI API keys. Press Enter to leave either key empty.")
    gemini_key = ask_secret("Gemini API key (optional): ")
    kado_key = ask_secret("Kado API key (optional): ")

    if gemini_key:
        provider = "gemini"
        model = input(
            "Gemini model [default: {}]: ".format(DEFAULT_GEMINI_MODEL)
        ).strip() or DEFAULT_GEMINI_MODEL
    elif kado_key:
        provider = "kado"
        model = input(
            "Kado model [default: {}]: ".format(DEFAULT_KADO_MODEL)
        ).strip() or DEFAULT_KADO_MODEL
    else:
        provider = "gemini"
        model = DEFAULT_GEMINI_MODEL
        print("No AI key supplied. Add one later in Render Environment.")

    values = {
        "GOOGLE_CLIENT_ID": credentials.client_id,
        "GOOGLE_CLIENT_SECRET": credentials.client_secret,
        "GOOGLE_REFRESH_TOKEN": credentials.refresh_token,
        "CHAT_SPACE_NAME": get_space_name(CHAT_SPACE_URL),
        "RUN_SECRET": secrets.token_urlsafe(32),
        "AI_PROVIDER": provider,
        "AI_MODEL": model,
        "GEMINI_API_KEY": gemini_key,
        "KADO_API_KEY": kado_key,
    }
    content = "\n".join(
        "{}={}".format(key, env_value(value))
        for key, value in values.items()
    ) + "\n"

    if args.force and ENV_FILE.exists():
        ENV_FILE.unlink()

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(str(ENV_FILE), flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(content)
    except Exception:
        try:
            ENV_FILE.unlink()
        except OSError:
            pass
        raise

    print("\nCreated .env successfully.")
    print("Google Chat space:", values["CHAT_SPACE_NAME"])
    print("AI provider:", provider)
    print("\n" + "=" * 60)
    print("COPY EVERYTHING BELOW INTO Render → Environment")
    print("=" * 60)
    print(content, end="")
    print("=" * 60)
    print("The same content is saved in:", ENV_FILE)
    print("Keep .env and client_secret.json private; never commit them to GitHub.")


if __name__ == "__main__":
    main()
