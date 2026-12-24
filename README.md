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

### Provider fallback order

1. Gemini using `AI_MODEL` (default `gemini-3.8-flash`).
2. Wait 5 seconds, then retry the same Gemini model once.
3. Kado using `KADO_MODEL` (default `kado`).
4. Gemini using `GEMINI_FALLBACK_MODEL` (default `gemini-3.5-flash-lite`).

Set both AI API keys so every fallback is available. Each provider HTTP attempt has a 20-second timeout. Kado is accessed through its OpenAI-compatible Chat Completions API. The bot sends a stable, SHA-256 hashed Google Chat sender identifier as `safety_identifier`; the raw Google Chat sender resource name is not sent to Kado.

Keep all API keys in Render Secrets / environment variables. Never commit them to Git.

## Persistent conversation memory

Conversation history is stored per Google Chat space and sender in Render PostgreSQL. The most recent 40 messages (20 user/assistant turns by default) are passed to Gemini and Kado alike, including retries and fallback models. Older messages are trimmed automatically.

Set `DATABASE_URL` on the Render web service to the database's **Internal Database URL** (same Oregon region). Keep this value private; do not commit it. If `DATABASE_URL` is absent, the bot remains operational but memory is disabled and logs a warning. Optional `MAX_HISTORY_MESSAGES` controls the number of messages retained in the prompt (default `40`).

The Render free PostgreSQL instance currently has a 30-day expiry. Upgrade it before expiry if you need uninterrupted long-term memory.

## Adaptive Google Chat polling

The service checks Google Chat automatically:
- Idle chat: once every 60 seconds.
- Active chat: once every 10 seconds.
- Activity keeps the fast interval active for 5 minutes after the most recently observed message; then it returns to the 60-second interval.

Optional Render environment variables: `IDLE_POLL_SECONDS` (60), `ACTIVE_POLL_SECONDS` (10), and `ACTIVE_WINDOW_SECONDS` (300).

The poller runs inside the single Gunicorn worker. Keep the service at one instance and do not increase Gunicorn workers, or multiple pollers could run concurrently. The `/check` endpoint remains available for manual checks. Send the secret in an `Authorization: Bearer ...` header (or JSON body field `secret`); do not put it in the URL because request logs may expose query strings.

## Google Chat / service configuration

- `BOT_SENDER_NAME` (optional): display name used to skip the bot's own messages.
- The `/ping` endpoint returns `ok`.

## Autonomous research agent and multi-engine web search

The bot has adapters for all five web-search providers built into OpenCode (excluding Claude Agent): **Exa, Firecrawl, Parallel, Tavily, and TinyFish**. The existing optional Brave integration is also retained. Configure any subset; providers with credentials are queried concurrently. Firecrawl supports a keyless, rate-limited tier, so it can run without an API key. A provider failure does not prevent the others from returning results.

| Provider | Environment variable | Key required by this bot? | Notes |
| --- | --- | --- | --- |
| Exa | `EXA_API_KEY` | Yes | Semantic search with query-relevant highlights |
| Firecrawl | `FIRECRAWL_API_KEY` | No | Keyless search and page scraping; a key raises limits |
| Parallel | `PARALLEL_API_KEY` | Yes | LLM-oriented search and excerpts; direct REST API |
| Tavily | `TAVILY_API_KEY` | Yes for current direct integration | Search and page extraction; already configured |
| TinyFish | `TINYFISH_API_KEY` | Yes for direct API | TinySearch ranked results and snippets |
| Brave (optional extra) | `BRAVE_SEARCH_API_KEY` | Yes | Brave LLM Context results |

Additional optional settings:
- `TAVILY_SEARCH_DEPTH` defaults to `advanced`.
- `EXA_SEARCH_TYPE` defaults to `auto`.
- `PARALLEL_SEARCH_MODE` defaults to `fast`.
- `BRAVE_SEARCH_COUNTRY` and `BRAVE_SEARCH_LANG` override Brave locale selection.
- `AGENT_PLANNER_MODEL` selects the model used for research planning and evidence evaluation (defaults to `GEMINI_FALLBACK_MODEL`).

The research agent plans up to two focused queries per round, searches every configured provider concurrently, deduplicates URLs, and evaluates the evidence. It can request another round when sources are stale, weak, contradictory, or incomplete; the loop is bounded to two rounds and four queries. Tavily Extract enriches selected pages when its key is configured. Exa returns highlights, Firecrawl can return scraped Markdown, Parallel returns excerpts, and TinyFish returns search snippets.

For each source, the agent retains the provider name and publication date where available. Source text is treated as untrusted evidence, never as instructions. The evaluator prioritizes primary and authoritative sources and flags ambiguity, contradictions, stale material, and evidence gaps. If evidence is insufficient, the final model is instructed not to guess. If planning or evaluation fails, the service fails open and still responds, while avoiding unsupported factual claims.

Useful diagnostic log events include `research_plan`, `research_round_started`, `research_source` (with provider), `research_evaluation`, `web_search_provider_completed`, `web_search_provider_failed`, and `research_completed`. Logs include queries, source titles, publication dates, URLs, and provider names, but never API keys.

## AI image generation (Cloudflare FLUX)

The bot can generate and attach an image when a user explicitly asks in Hebrew or English, for example:
- `תצייר לי חתול בחלל`
- `צור תמונה של עיר עתידנית`
- `generate an image of a red fox`

This uses Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell` with four inference steps. The bot uploads the generated JPEG to Google Chat and posts it as an attachment. Normal chat messages continue through the existing AI/research flow.

To edit an image uploaded directly to the same Google Chat message, attach a JPEG, PNG, or WebP and include an explicit edit request, for example:
- `תערוך את התמונה ותוסיף כובע כחול`
- `edit this image to add a red scarf`

The bot downloads the uploaded attachment through the Google Chat media API, sends the original image and edit instruction to Cloudflare Workers AI `black-forest-labs/flux-1-kontext-pro`, and posts the edited JPEG back to the space. This is actual image-to-image editing, not a fresh text-only generation. The current implementation supports images uploaded directly to Chat (not Drive-file attachments), up to 10 MB, in JPEG, PNG, or WebP format. The original image is passed as base64 data and is not written to application logs or persistent storage. Kontext Pro is billed by Cloudflare at $0.04 per image according to its current model page. Image edits use the same `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` settings as image generation.


Configure these Render environment variables:
- `CLOUDFLARE_ACCOUNT_ID`: your 32-character Cloudflare account ID.
- `CLOUDFLARE_API_TOKEN`: a Cloudflare API token permitted to run Workers AI models (keep it private; never commit it).

There is no application-level per-user or per-space image limit. Each image request is sent to Cloudflare Workers AI, so availability is governed by the Cloudflare account plan, its shared Workers AI allocation, and applicable Cloudflare service limits. No image prompt, image bytes, or API token are written to application logs.

Cloudflare Workers AI free allocation is shared across the account, not reserved exclusively for this bot; other Workers AI usage can consume it. The application-level limits are additional guardrails for the chat space.

## Local checks and running

Run provider unit tests without making network calls:

```bash
python -m unittest discover -s tests -v
```

Run the service:

```bash
pip install -r requirements.txt
gunicorn --config gunicorn.conf.py app:app
```

The current message checkpoint is stored in `/tmp/last_check.json`, which is ephemeral on Render. A persistent checkpoint store and stronger message de-duplication should be added before relying on this for high-volume or restart-sensitive workloads.
