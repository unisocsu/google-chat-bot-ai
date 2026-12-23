"""Generate a local .env file for the Google Chat bot.

Run this script on your own computer, not on Render:
    python get_refresh_token.py

It opens Google's OAuth consent page, obtains an offline refresh token, and
writes the required Google Chat settings plus a fresh RUN_SECRET to .env.
The .env file is ignored by Git and is created with owner-only permissions.
"""
import argparse
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse

from google_auth_oauthlib.flow import InstalledAppFlow


# The Google Chat space URL supplied for this bot.
CHAT_SPACE_URL = "https://chat.google.com/app/chat/AAQAbC_I6Fo"
CLIENT_SECRET_FILE = Path(__file__).with_name("client_secret.json")
ENV_FILE = Path(__file__).with_name(".env")
SCOPES = ["https://www.googleapis.com/auth/chat.messages"]


def get_space_name(url):
    space_id = urlparse(url).path.rstrip("/").split("/")[-1]
    if not space_id:
        raise ValueError("CHAT_SPACE_URL does not contain a space ID")
    return "spaces/" + space_id


def env_value(value):
    # JSON double-quoted strings are valid dotenv values and safely preserve
    # special characters such as #, spaces, quotes, and backslashes.
    return json.dumps(str(value), ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description="Create the bot's .env file")
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing .env file (default: refuse to overwrite)",
    )
    args = parser.parse_args()

    if not CLIENT_SECRET_FILE.is_file():
        raise SystemExit(
            "Missing client_secret.json. Download an OAuth Desktop app client "
            "JSON from Google Cloud Console and place it next to this script."
        )
    if ENV_FILE.exists() and not args.force:
        raise SystemExit(
            ".env already exists; leaving it untouched. Use --force to replace it."
        )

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

    values = {
        "GOOGLE_CLIENT_ID": credentials.client_id,
        "GOOGLE_CLIENT_SECRET": credentials.client_secret,
        "GOOGLE_REFRESH_TOKEN": credentials.refresh_token,
        "CHAT_SPACE_NAME": get_space_name(CHAT_SPACE_URL),
        "RUN_SECRET": secrets.token_urlsafe(32),
    }
    content = "\n".join(
        "{}={}".format(key, env_value(value))
        for key, value in values.items()
    ) + "\n"

    # Create atomically and restrict access to the current OS user.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if args.force and ENV_FILE.exists():
        ENV_FILE.unlink()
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

    print("Created .env successfully.")
    print("Space configured:", values["CHAT_SPACE_NAME"])
    print("The file contains OAuth credentials and RUN_SECRET.")
    print("Copy the variable names and values into your Render Environment settings.")
    print("Do not share the file or commit it to Git; .env is listed in .gitignore.")


if __name__ == "__main__":
    main()
