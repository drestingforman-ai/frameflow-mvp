# FRAMEFLOW MVP 1.2

Telegram-first AI story production pipeline: idea → exactly 10 scenes → prompts → saved production package.

## Features
- Minimal responsive Mini App UI with Telegram WebApp SDK.
- Telegram `initData` HMAC validation on backend.
- User-scoped project storage and authorization.
- Project list and reopening saved projects.
- AI generation through OpenAI API.
- Character consistency guide and image/animation prompts.
- JSON export.
- FastAPI + SQLAlchemy async + SQLite.
- Aiogram 3 bot with /start, /help, inline Mini App launch button and persistent menu button.
- Docker Compose services for web and bot.

## Configure
Copy `.env.example` to `.env` and set:
- `TELEGRAM_BOT_TOKEN` — token from BotFather (keep private).
- `APP_BASE_URL` — public HTTPS URL where the Mini App is deployed.
- `OPENAI_API_KEY` — AI provider key.

Never paste secrets into chat or commit `.env`.

## Local setup
1. Python 3.12+
2. `python -m venv .venv`
3. Activate the environment.
4. `pip install -r requirements.txt`
5. `cp .env.example .env`
6. Set `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN` and `APP_BASE_URL`.
7. For browser-only local tests, set `ALLOW_DEV_AUTH=true`. Never enable it publicly.
8. Run web: `uvicorn app.main:app --reload`
9. Run bot separately: `python -m app.bot`

## Docker
`docker compose up --build -d`

## Deployment notes
- Mini App requires a public HTTPS URL.
- Backend validates Telegram `initData` using the bot token.
- Set `ALLOW_DEV_AUTH=false` on public deployments.
- SQLite is suitable only for a simple single-instance prototype. Move to managed PostgreSQL before a durable public launch.
- Bot currently uses long polling. For a single free web service with sleeping limitations, webhook integration is a separate deployment task.
- Add rate limiting, quotas, privacy controls, billing, backups and monitoring before public launch.
