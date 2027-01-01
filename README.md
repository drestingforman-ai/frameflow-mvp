# FRAMEFLOW MVP 1.3 — Cloud Edition

Telegram-first AI story production pipeline: idea → exactly 10 scenes → prompts → saved production package.

## Features
- Minimal responsive Telegram Mini App.
- Telegram `initData` HMAC validation for Mini App API requests.
- User-scoped project storage and project ownership checks.
- AI generation: story, exactly 10 scenes, character continuity, image prompts and animation prompts.
- Project list, reopening saved stories and authenticated JSON export.
- SQLAlchemy async with SQLite for local development and PostgreSQL for hosted deployment.
- aiogram 3 bot integrated into FastAPI through a Telegram webhook.
- Webhook secret verification via Telegram's `X-Telegram-Bot-Api-Secret-Token`.
- Render Blueprint configuration in `render.yaml`.

## Local setup
1. Python 3.12+
2. `python -m venv .venv`
3. Activate the environment.
4. `pip install -r requirements.txt`
5. `cp .env.example .env`
6. Set `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`, `TELEGRAM_BOT_TOKEN`, `APP_BASE_URL` and `TELEGRAM_WEBHOOK_SECRET`. Groq is the suggested low-cost provider; see the Groq setup below.
7. Set `DATABASE_URL=sqlite+aiosqlite:///./data/frameflow.db` for local tests, or use a PostgreSQL connection URI.
8. For browser-only local tests, set `ALLOW_DEV_AUTH=true`. Never enable it publicly.
9. Run `uvicorn app.main:app --reload`.

For local Telegram webhook testing, a public HTTPS tunnel is needed. Alternatively, run `python -m app.bot` for polling, but do not run polling and webhook at the same time for one bot.

## Deploy on Render
1. Import this private GitHub repository into Render.
2. Select the Blueprint from `render.yaml`, or create a Python Web Service with:
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
3. Add the environment variables listed in `render.yaml` (OpenAI key, Telegram bot token, webhook secret and database URL).
4. Create a Supabase project. In Connect, copy the **Session pooler** connection URI (port 5432) and put it into `DATABASE_URL`. Render Free may use IPv4-only egress, so prefer the shared session pooler over a direct IPv6 database endpoint.
5. Deploy once to let Render assign the service's HTTPS URL.
6. In the Render service Environment settings, add `APP_BASE_URL` with that exact HTTPS URL (for example `https://frameflow-mvp.onrender.com`).
7. Save the environment changes and redeploy. On startup, FRAMEFLOW registers the Telegram webhook and the bot's menu button.
8. Keep `ALLOW_DEV_AUTH=false`.

## Free-tier caveats
Render Free web services sleep after 15 minutes without inbound traffic and can take about a minute to wake. Their local filesystem is ephemeral; use PostgreSQL, not SQLite, for hosted data. Supabase Free has database storage and inactivity-pausing limits. These free tiers are suitable for an MVP test, not a reliability guarantee for paying users.

## API
- `GET /health`
- `GET /api/me`
- `POST /api/projects/generate`
- `GET /api/projects`
- `GET /api/projects/{id}`
- `GET /api/projects/{id}/export.json`
- `GET /api/projects/{id}/export.zip` (story.txt, scenes.json, image-prompts.txt, animation-prompts.txt, production-plan.txt)
- `POST /telegram/webhook`

Authenticated Mini App endpoints require the `X-Telegram-Init-Data` header. The Telegram webhook endpoint requires the configured webhook secret header.

## Production checklist
- Add rate limiting, per-user generation quotas and abuse prevention.
- Add database migrations and backups.
- Add account/project deletion and privacy policy.
- Add billing and verified payment webhooks.
- Add error monitoring and operational alerts.
- Review provider API costs and set usage limits.


## AI provider setup (Groq suggested for MVP)
The generator uses the OpenAI-compatible Chat Completions interface, so you can switch providers without changing application code.

For Groq:
- Create an API key at https://console.groq.com/keys.
- Set `AI_API_KEY` to that Groq key.
- Set `AI_BASE_URL=https://api.groq.com/openai/v1`.
- Set `AI_MODEL=openai/gpt-oss-120b`.
- The current Groq Free plan has model-specific request/token limits. Check the Limits page in your Groq console before relying on it for customers.
- Keep `OPENAI_API_KEY` unset if you do not want to use OpenAI. The legacy variable remains supported as a fallback.
## Why it matters

FrameFlow helps content creators prepare prompts for specific scenarios through a Telegram bot. It makes prompt preparation easier and more structured. The project is designed to support content creation workflows. A small team currently uses the bot to work with prompts and scenarios. FrameFlow continues to evolve through the addition of new features. The goal is to make the process of preparing prompts more convenient and useful for content creators.

Groq's OpenAI compatibility and JSON mode are documented at:
- https://console.groq.com/docs/openai
- https://console.groq.com/docs/structured-outputs
