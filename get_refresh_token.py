"""
Run this ONCE on your own computer (not on Render) to get your refresh token.

Before running:
1. pip install google-auth-oauthlib
2. Download your OAuth client file from Google Cloud Console and save it
   next to this script as: client_secret.json

Then run:
    python get_refresh_token.py

A browser window will open asking you to log in with your Google account
and approve access. After you approve, come back to the terminal: it will
print your client_id, client_secret and refresh_token. Copy these three
values into Render's Environment Variables.
"""

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/chat.messages"]

flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
creds = flow.run_local_server(port=0)

print("\n\n===== COPY THESE INTO RENDER ENVIRONMENT VARIABLES =====")
print("GOOGLE_CLIENT_ID     =", creds.client_id)
print("GOOGLE_CLIENT_SECRET =", creds.client_secret)
print("GOOGLE_REFRESH_TOKEN =", creds.refresh_token)
print("=========================================================")
