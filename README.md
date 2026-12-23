# Google Chat AI Bot

A small Flask service that checks a Google Chat space and replies using a selectable AI provider.

## AI provider configuration

Set these variables in your hosting provider (for example, Render):

| Variable | Required | Description |
| --- | --- | --- |
| `AI_PROVIDER` | No | `gemini` (default) or `kado` |
| `AI_MODEL` | No | Model ID for the selected provider; defaults to `gemini-3.8-flash` or `kado` |
| `GEMINI_API_KEY` | When using Gemini | Gemini API key |
| `KADO_API_KEY` | When using Kado | Kado server-side API key |
| `AI_SYSTEM_PROMPT` | No | Optional system instruction; a Hebrew-friendly default is provided |

Examples:

**Gemini**
```env
AI_PROVIDER=gemini
AI_MODEL=gemini-3.8-flash
GEMINI_API_KEY=your-gemini-key
```

**Kado**
```env
AI_PROVIDER=kado
AI_MODEL=kado
KADO_API_KEY=your-kado-key
```

Kado is accessed through its OpenAI-compatible Chat Completions API. The bot sends a stable, SHA-256 hashed Google Chat sender identifier as `safety_identifier`; the raw Google Chat sender resource name is not sent to Kado.

Only the key for the selected provider is needed. Keep all API keys in Render Secrets / environment variables. Never commit them to Git.

## Google Chat / service configuration

The existing Google Chat integration also requires:

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REFRESH_TOKEN`
- `CHAT_SPACE_NAME` (for example, `spaces/AAAA...`)
- `RUN_SECRET` (a strong random secret used to protect `/check`)
- `BOT_SENDER_NAME` (optional; display name used to skip the bot's own messages)

The `/ping` endpoint returns `ok`. Call `/check?secret=YOUR_RUN_SECRET` from your scheduler.

## Local checks

Run the provider unit tests without making network calls:

```bash
python -m unittest discover -s tests -v
```

Run the service with:

```bash
pip install -r requirements.txt
python app.py
```

The current message checkpoint is stored in `/tmp/last_check.json`, which is ephemeral on Render. A persistent checkpoint store and stronger message de-duplication should be added before relying on this for high-volume or restart-sensitive workloads.
