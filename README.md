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

## Autonomous research agent and multi-engine web search

The bot supports two independent web-search indexes: Tavily and Brave Search API. Configure `TAVILY_API_KEY` and/or `BRAVE_SEARCH_API_KEY` in Render. If both are configured, each research query is sent to both providers concurrently and their results are merged before deduplication and evidence evaluation. If one provider fails, the other can still supply results; if neither is configured, internet research is unavailable.

Brave uses its **LLM Context** endpoint (`/res/v1/llm/context`), which returns pre-extracted, query-relevant page chunks and source metadata for AI agents. Tavily provides ranked search results and page extraction. This combines two independent indexes rather than relying on one search provider.

The bot uses a bounded agent loop: a model plans tool use, independent queries run in parallel, an evaluator critiques the evidence, and the agent can refine its searches before answering.

Research flow:
1. A planner decides whether web research is needed. Explicit search requests always trigger research; changing facts, recent releases, prices, news, obscure facts, and specific discography/version questions are also search candidates.
2. The planner creates up to two focused queries, resolving names and conversational context. For latest/current questions it is instructed to seek a primary source and independent corroboration.
3. Each query is sent concurrently to every configured search provider. Tavily and Brave results are merged, deduplicated by URL, and retain provider provenance and publication dates.
4. Tavily extracts full page content for selected URLs. Brave LLM Context already returns pre-extracted relevant page chunks. If Tavily extraction is unavailable or fails, the available snippets/context remain usable.
5. A separate evaluator checks whether the evidence answers the exact question, prioritizes primary and recent sources, and flags stale pages, ambiguity, contradictions, and unsupported predictions.
6. If evidence is insufficient, the evaluator can request a second focused search round. The run is bounded to two rounds and at most four distinct queries, with result and extraction limits per provider.
7. The final answer receives the evidence and the evaluator's assessment. When evidence is insufficient, the model is explicitly instructed not to guess or present an unverified claim as fact. Source links are deduplicated before being appended to the reply.

Optional environment variables:

| Variable | Default | Meaning |
| --- | --- | --- |
| `TAVILY_API_KEY` | unset | Enables Tavily search and page extraction |
| `TAVILY_SEARCH_DEPTH` | `advanced` | Tavily depth; `advanced` trades more credits/latency for better recall |
| `BRAVE_SEARCH_API_KEY` | unset | Enables Brave LLM Context search |
| `BRAVE_SEARCH_COUNTRY` | auto | Optional two-letter Brave country preference; Hebrew queries default to `IL` |
| `BRAVE_SEARCH_LANG` | auto | Hebrew queries use `he`; other queries use `en`; can be overridden |
| `AGENT_PLANNER_MODEL` | `GEMINI_FALLBACK_MODEL` | Gemini model used for research planning and evidence evaluation |

The planner and evaluator fall back to Kado if Gemini is unavailable. If planning or evaluation fails, the service fails open: it still replies, but marks the evidence as unverified.

Diagnostics include `research_plan`, `research_round_started`, `research_source` (including provider), `research_evaluation`, `web_search_provider_completed`, `web_search_provider_failed`, and `research_completed`. Logs include search queries, source titles, publication dates, URLs, and provider names, but never API keys. Keep all API keys in Render environment secrets; never commit them to Git.
