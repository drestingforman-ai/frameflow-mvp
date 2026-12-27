import hmac
import json
import os
from contextlib import asynccontextmanager
import logging

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from aiogram.types import Update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db import init_db, SessionLocal, Project, get_owned_project
from app.auth import current_user
from app.schemas import GenerateRequest
from app.generator import generate_package
from app.bot import bot, dp, configure_webhook, WEBHOOK_SECRET, APP_BASE_URL

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if bot is not None:
        if APP_BASE_URL.startswith("https://") and WEBHOOK_SECRET:
            await configure_webhook()
        else:
            logging.warning("Telegram webhook not configured yet; set APP_BASE_URL and TELEGRAM_WEBHOOK_SECRET after first Render deploy.")
    yield
    if bot is not None:
        await bot.session.close()

app = FastAPI(title="FRAMEFLOW API", version="1.3.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")

async def db_session():
    async with SessionLocal() as db:
        yield db

@app.get("/", response_class=HTMLResponse)
async def home():
    with open("app/static/index.html", encoding="utf-8") as f:
        return f.read()

@app.get("/health")
async def health():
    return {"ok": True, "service": "frameflow", "version": "1.3.0"}

@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if bot is None:
        raise HTTPException(503, "Telegram bot is not configured")
    supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not WEBHOOK_SECRET or not hmac.compare_digest(supplied, WEBHOOK_SECRET):
        raise HTTPException(403, "Invalid Telegram webhook secret")
    try:
        update = Update.model_validate(await request.json(), context={"bot": bot})
    except Exception:
        raise HTTPException(400, "Invalid Telegram update payload")
    await dp.feed_update(bot, update)
    return {"ok": True}

@app.get("/api/me")
async def me(user: dict = Depends(current_user)):
    return {"id": str(user["id"]), "first_name": user.get("first_name", ""), "username": user.get("username")}

@app.post("/api/projects/generate")
async def create_project(req: GenerateRequest, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    try:
        package = await generate_package(req)
    except RuntimeError as e:
        if str(e) == "AI_NOT_CONFIGURED":
            raise HTTPException(503, "AI is not configured. Add OPENAI_API_KEY to environment variables")
        raise
    except Exception as e:
        raise HTTPException(502, f"Generation failed: {str(e)[:250]}")
    project = Project(owner_id=str(user["id"]), title=package.title, idea=req.idea, style=req.style,
                      aspect_ratio=req.aspect_ratio, payload=package.model_dump_json())
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return {"id": project.id, "package": package.model_dump()}

@app.get("/api/projects")
async def list_projects(user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    result = await db.execute(select(Project).where(Project.owner_id == str(user["id"])).order_by(Project.id.desc()).limit(100))
    return [{"id": p.id, "title": p.title, "idea": p.idea, "created_at": p.created_at} for p in result.scalars().all()]

@app.get("/api/projects/{project_id}")
async def get_project(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    return {"id": project.id, "package": json.loads(project.payload)}

@app.get("/api/projects/{project_id}/export.json")
async def export_project(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    content = json.dumps(json.loads(project.payload), ensure_ascii=False, indent=2)
    return Response(content=content, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="frameflow-{project_id}.json"'})
