# Google Chat AI Bot

A small Flask service that checks a Google Chat space and replies using a selectable AI provider.

## Generate Google Chat credentials

Run the OAuth helper on your own computer (not on Render):

1. In Google Cloud Console, enable the Google Chat API and create an OAuth client of type **Desktop app**.
2. Download the client JSON and save it beside `get_refresh_token.py` as `client_secret.json`.
3. Install the helper dependency and run it:

   ```bash
   pip install google-auth-oauthlib
   python get_refresh_token.py
   ```

4. A browser opens for Google sign-in and consent. The script writes a local `.env` file containing `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `CHAT_SPACE_NAME`, and a newly generated `RUN_SECRET`.
5. Copy those values into your Render service's Environment settings. The script does **not** connect to Render or upload secrets automatically.

The target space is configured in the script as:
`https://chat.google.com/app/chat/AAQAbC_I6Fo`
and is converted to the Google Chat API resource name `spaces/AAQAbC_I6Fo`.

The helper refuses to overwrite an existing `.env` unless you run it with `--force`. It creates the file with owner-only permissions where supported. Both `.env` and `client_secret.json` are listed in `.gitignore`; never commit or share them.

## AI provider configuration

Set these variables in your hosting provider (for example, Render):

| Variable | Required | Description |
| --- | --- | --- |
| `AI_MODEL` | No | Primary Gemini model; defaults to `gemini-3.8-flash` |
| `GEMINI_FALLBACK_MODEL` | No | Last-resort Gemini model; defaults to `gemini-3.5-flash-lite` |
| `KADO_MODEL` | No | Kado model; defaults to `kado` |
| `GEMINI_API_KEY` | Required for Gemini attempts | Gemini API key |
| `KADO_API_KEY` | Required for the Kado fallback | Kado server-side API key |
| `AI_SYSTEM_PROMPT` | No | Optional system instruction; a Hebrew-friendly default is provided |

Examples:

**Provider fallback order**
1. Gemini using `AI_MODEL` (default `gemini-3.8-flash`).
2. Wait 5 seconds, then retry the same Gemini model once.
3. Kado using `KADO_MODEL` (default `kado`).
4. Gemini using `GEMINI_FALLBACK_MODEL` (default `gemini-3.5-flash-lite`).

Set both API keys so every fallback is available. Each provider HTTP attempt has a 20-second timeout.

Kado is accessed through its OpenAI-compatible Chat Completions API. The bot sends a stable, SHA-256 hashed Google Chat sender identifier as `safety_identifier`; the raw Google Chat sender resource name is not sent to Kado.

For the full fallback chain, configure both API keys. Keep all API keys in Render Secrets / environment variables. Never commit them to Git.

## Persistent conversation memory

Conversation history is stored per Google Chat space and sender in Render PostgreSQL. The most recent 40 messages (20 user/assistant turns by default) are passed to Gemini and Kado alike, including retries and fallback models. Older messages are trimmed automatically.

Set `DATABASE_URL` on the Render web service to the database's **Internal Database URL** (same Oregon region). Keep this value private; do not commit it. If `DATABASE_URL` is absent, the bot remains operational but memory is disabled and logs a warning. Optional `MAX_HISTORY_MESSAGES` controls the number of messages retained in the prompt (default `40`).

The Render free PostgreSQL instance currently has a 30-day expiry. Upgrade it before expiry if you need uninterrupted long-term memory.

## Adaptive Google Chat polling

The service now checks Google Chat automatically; you no longer need to open `/check` manually.

- Idle chat: check once every 60 seconds.
- Active chat: check every 10 seconds.
- Activity keeps the fast interval active for 5 minutes after the most recently observed message; then it returns to the 60-second interval.

Optional Render environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `IDLE_POLL_SECONDS` | `60` | Poll interval while the chat is idle |
| `ACTIVE_POLL_SECONDS` | `10` | Poll interval while the chat is active |
| `ACTIVE_WINDOW_SECONDS` | `300` | How long to keep fast polling after activity |

The poller runs inside the single Gunicorn worker. Keep the service at one instance and do not increase Gunicorn workers, or multiple pollers could run concurrently. The `/check` endpoint remains available for manual checks. Send the secret in an `Authorization: Bearer ...` header (or JSON body field `secret`); do not put it in the URL because request logs may expose query strings.

## Google Chat / service configuration

The service also accepts:

- `BOT_SENDER_NAME` (optional; display name used to skip the bot's own messages)

The `/ping` endpoint returns `ok`.

## Local checks and running

Run the provider unit tests without making network calls:

```bash
python -m unittest discover -s tests -v
```

Run the service with:

```bash
pip install -r requirements.txt
gunicorn --config gunicorn.conf.py app:app
```

The current message checkpoint is stored in `/tmp/last_check.json`, which is ephemeral on Render. A persistent checkpoint store and stronger message de-duplication should be added before relying on this for high-volume or restart-sensitive workloads.

## Autonomous tool planning and internet search (Tavily)

Set `TAVILY_API_KEY` in the Render service environment. The bot uses Tavily's Search API directly; no extra Python package is required.

The bot no longer relies only on explicit phrases such as "search the web". For substantial messages, a lightweight planner model decides whether external information would materially improve the answer. It is instructed to search for changing/current facts, recent releases, current people and roles, prices, schedules, news, specific discography/product/version details, and obscure facts; it should answer directly for greetings, creative writing, ordinary explanations, math, and stable common knowledge. Recent conversation turns are supplied to the planner so it can resolve follow-up questions.

Routing behavior:
1. Explicit search requests and obvious freshness cues bypass the planner and go directly to Tavily.
2. Other substantial messages are classified by Gemini using `AGENT_PLANNER_MODEL` (defaults to `GEMINI_FALLBACK_MODEL`).
3. If Gemini cannot plan, Kado is tried as the planner fallback.
4. If both planner calls fail or return invalid output, the bot fails open and answers normally; it never blocks a reply because planning failed.
5. At most one basic-depth Tavily search (up to five results) is made per incoming message in this first iteration.

Optional variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENT_PLANNER_MODEL` | `GEMINI_FALLBACK_MODEL` | Low-cost Gemini model used for tool-routing decisions |

Search results are passed as untrusted reference material to whichever answer provider succeeds. The bot appends actual result URLs under a `מקורות:` section so users can open them in Google Chat. Search failures are logged without exposing the API key and do not stop the normal Gemini/Kado fallback chain. Basic search costs one Tavily credit per request. The search timeout is 12 seconds and result snippets are length-limited.

Planner decisions are logged without message contents, for example `agent_decision action=search reason=...`, `agent_decision action=answer reason=...`, and `agent_planner_failed`. Keep `TAVILY_API_KEY`, `GEMINI_API_KEY`, and `KADO_API_KEY` in Render environment secrets; never commit them.
