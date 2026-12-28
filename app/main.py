import hmac
import json
import os
from contextlib import asynccontextmanager
import logging
import io
import re
import zipfile
import base64
import time
import secrets
from datetime import timedelta

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Depends, HTTPException, Request, Body
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from aiogram.types import Update, LabeledPrice
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from datetime import datetime, timezone

from app.db import init_db, SessionLocal, Project, UsageEvent, Subscription, Payment, Favorite, SceneEditEvent, SceneVersion, get_owned_project
from app.auth import current_user
from app.schemas import GenerateRequest
from app.generator import generate_package, regenerate_single_scene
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

FREE_MONTHLY_LIMIT = int(os.getenv("FREE_MONTHLY_LIMIT", "2"))
PRO_MONTHLY_LIMIT = int(os.getenv("PRO_MONTHLY_LIMIT", "50"))
PRO_PRICE_STARS = int(os.getenv("PRO_PRICE_STARS", "200"))
PRO_DURATION_DAYS = int(os.getenv("PRO_DURATION_DAYS", "7"))

def current_usage_period():
    return datetime.now(timezone.utc).strftime("%Y-%m")

async def usage_snapshot(db, owner_id: str):
    period = current_usage_period()
    subscription = await db.get(Subscription, owner_id)
    now = datetime.now(timezone.utc)
    expires_at = subscription.expires_at if subscription else None
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    is_pro = bool(subscription and subscription.plan == "pro" and expires_at and expires_at > now)
    plan = "pro" if is_pro else "free"
    limit = PRO_MONTHLY_LIMIT if is_pro else FREE_MONTHLY_LIMIT
    count = await db.scalar(select(func.count(UsageEvent.id)).where(
        UsageEvent.owner_id == owner_id,
        UsageEvent.period == period,
        UsageEvent.tier == plan,
    )) or 0
    return {
        "plan": plan,
        "used": int(count),
        "limit": limit,
        "remaining": max(0, limit - int(count)),
        "period": period,
        "pro_expires_at": expires_at.isoformat() if is_pro else None,
        "pro_price_stars": PRO_PRICE_STARS,
        "pro_duration_days": PRO_DURATION_DAYS,
    }

app = FastAPI(title="FRAMEFLOW API", version="1.4.0", lifespan=lifespan)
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

@app.post("/api/billing/create-pro-invoice")
async def create_pro_invoice(user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    if bot is None:
        raise HTTPException(503, "Telegram bot is not configured")
    owner_id = str(user["id"])
    payload = "ffpro_" + secrets.token_urlsafe(24)
    order = Payment(payload=payload, owner_id=owner_id, amount=PRO_PRICE_STARS, currency="XTR", status="pending")
    db.add(order)
    await db.commit()
    await db.refresh(order)
    try:
        invoice_link = await bot.create_invoice_link(
            title="FRAMEFLOW PRO · 7 дней",
            description="50 генераций в месяц и доступ к тарифу PRO на 7 дней.",
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="FRAMEFLOW PRO · 7 дней", amount=PRO_PRICE_STARS)],
        )
    except Exception as e:
        await db.delete(order)
        await db.commit()
        logging.exception("Could not create Telegram Stars invoice")
        raise HTTPException(502, "Не удалось создать счёт Telegram Stars. Попробуй ещё раз.")
    return {"invoice_link": invoice_link, "amount": PRO_PRICE_STARS, "duration_days": PRO_DURATION_DAYS}


@app.get("/api/me")
async def me(user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    owner_id = str(user["id"])
    usage = await usage_snapshot(db, owner_id)
    edit_limit = 25 if usage["plan"] == "pro" else 5
    edit_used = int(await db.scalar(select(func.count(SceneEditEvent.id)).where(
        SceneEditEvent.owner_id == owner_id,
        SceneEditEvent.period == current_usage_period(),
        SceneEditEvent.tier == usage["plan"],
    )) or 0)
    return {
        "id": owner_id, "first_name": user.get("first_name", ""),
        "username": user.get("username"), **usage,
        "scene_edits_used": edit_used,
        "scene_edits_limit": edit_limit,
        "scene_edits_remaining": max(0, edit_limit - edit_used),
        "scene_edits_per_scene_limit": 2,
    }

@app.post("/api/projects/generate")
async def create_project(req: GenerateRequest, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    owner_id = str(user["id"])
    usage = await usage_snapshot(db, owner_id)
    if usage["used"] >= usage["limit"]:
        raise HTTPException(429, f"Лимит тарифа {usage['plan'].upper()} исчерпан: {usage['limit']} генераций в месяц.")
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
    db.add(UsageEvent(owner_id=owner_id, period=current_usage_period(), tier=usage["plan"]))
    await db.commit()
    await db.refresh(project)
    return {"id": project.id, "package": package.model_dump(), "usage": await usage_snapshot(db, owner_id)}

@app.put("/api/projects/{project_id}/regenerate")
async def regenerate_project(project_id: int, req: GenerateRequest, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    owner_id = str(user["id"])
    project = await get_owned_project(db, project_id, owner_id)
    if not project:
        raise HTTPException(404, "Project not found")
    usage = await usage_snapshot(db, owner_id)
    if usage["used"] >= usage["limit"]:
        raise HTTPException(429, f"Лимит тарифа {usage['plan'].upper()} исчерпан: {usage['limit']} генераций в месяц.")
    try:
        package = await generate_package(req)
    except RuntimeError as e:
        if str(e) == "AI_NOT_CONFIGURED":
            raise HTTPException(503, "AI is not configured")
        raise
    except Exception as e:
        raise HTTPException(502, f"Generation failed: {str(e)[:250]}")
    project.title = package.title
    project.idea = req.idea
    project.style = req.style
    project.aspect_ratio = req.aspect_ratio
    project.payload = package.model_dump_json()
    db.add(UsageEvent(owner_id=owner_id, period=current_usage_period(), tier=usage["plan"]))
    await db.commit()
    return {"id": project.id, "package": package.model_dump(), "usage": await usage_snapshot(db, owner_id)}


@app.post("/api/projects/{project_id}/scenes/{scene_number}/regenerate")
async def regenerate_scene(project_id: int, scene_number: int, data: dict = Body(...), user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    owner_id = str(user["id"])
    project = await get_owned_project(db, project_id, owner_id)
    if not project:
        raise HTTPException(404, "Project not found")
    instructions = str(data.get("instructions", "")).strip()
    if len(instructions) < 5 or len(instructions) > 500:
        raise HTTPException(422, "Опиши, что изменить (от 5 до 500 символов).")
    usage = await usage_snapshot(db, owner_id)
    period = current_usage_period()
    edit_limit = 25 if usage["plan"] == "pro" else 5
    used = int(await db.scalar(select(func.count(SceneEditEvent.id)).where(
        SceneEditEvent.owner_id == owner_id, SceneEditEvent.period == period, SceneEditEvent.tier == usage["plan"]
    )) or 0)
    scene_used = int(await db.scalar(select(func.count(SceneEditEvent.id)).where(
        SceneEditEvent.owner_id == owner_id, SceneEditEvent.project_id == project_id,
        SceneEditEvent.scene_number == scene_number, SceneEditEvent.period == period, SceneEditEvent.tier == usage["plan"]
    )) or 0)
    if used >= edit_limit:
        raise HTTPException(429, f"Лимит точечных правок {usage['plan'].upper()} исчерпан: {edit_limit} в месяц. Полная генерация учитывается отдельно.")
    if scene_used >= 2:
        raise HTTPException(429, "Эту сцену уже меняли 2 раза в этом месяце. Попробуй в следующем месяце.")
    package = json.loads(project.payload)
    scenes = package.get("scenes", [])
    index = next((i for i, s in enumerate(scenes) if int(s.get("number", 0)) == scene_number), None)
    if index is None:
        raise HTTPException(404, "Scene not found")
    try:
        revised = await regenerate_single_scene(scenes[index], instructions, package)
    except RuntimeError as e:
        if str(e) == "AI_NOT_CONFIGURED":
            raise HTTPException(503, "AI is not configured")
        raise
    except Exception as e:
        logging.exception("Single scene revision failed")
        raise HTTPException(502, f"Scene revision failed: {str(e)[:200]}")
    db.add(SceneVersion(owner_id=owner_id, project_id=project_id, scene_number=scene_number, scene_json=json.dumps(scenes[index], ensure_ascii=False)))
    scenes[index] = revised
    project.payload = json.dumps(package, ensure_ascii=False)
    db.add(SceneEditEvent(owner_id=owner_id, project_id=project_id, scene_number=scene_number, period=period, tier=usage["plan"]))
    await db.commit()
    return {"id": project.id, "package": package, "edits_used": used + 1, "edits_limit": edit_limit, "scene_edits_used": scene_used + 1, "scene_edits_limit": 2}

@app.get("/api/projects/{project_id}/scenes/{scene_number}/versions")
async def list_scene_versions(project_id: int, scene_number: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    owner_id = str(user["id"])
    project = await get_owned_project(db, project_id, owner_id)
    if not project:
        raise HTTPException(404, "Project not found")
    package = json.loads(project.payload)
    if not any(int(s.get("number", 0)) == scene_number for s in package.get("scenes", [])):
        raise HTTPException(404, "Scene not found")
    result = await db.execute(select(SceneVersion).where(
        SceneVersion.owner_id == owner_id, SceneVersion.project_id == project_id,
        SceneVersion.scene_number == scene_number,
    ).order_by(SceneVersion.id.desc()).limit(10))
    return [{"id": v.id, "created_at": v.created_at.isoformat() if v.created_at else None,
             "title": json.loads(v.scene_json).get("title", f"Сцена {scene_number}"),
             "story_preview": json.loads(v.scene_json).get("story", "")[:180]} for v in result.scalars().all()]

@app.post("/api/projects/{project_id}/scenes/{scene_number}/versions/{version_id}/restore")
async def restore_scene_version(project_id: int, scene_number: int, version_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    owner_id = str(user["id"])
    project = await get_owned_project(db, project_id, owner_id)
    if not project:
        raise HTTPException(404, "Project not found")
    version = await db.scalar(select(SceneVersion).where(
        SceneVersion.id == version_id, SceneVersion.owner_id == owner_id,
        SceneVersion.project_id == project_id, SceneVersion.scene_number == scene_number,
    ))
    if not version:
        raise HTTPException(404, "Версия не найдена")
    package = json.loads(project.payload)
    scenes = package.get("scenes", [])
    index = next((i for i, s in enumerate(scenes) if int(s.get("number", 0)) == scene_number), None)
    if index is None:
        raise HTTPException(404, "Scene not found")
    restored = json.loads(version.scene_json)
    restored["number"] = scene_number
    db.add(SceneVersion(owner_id=owner_id, project_id=project_id, scene_number=scene_number, scene_json=json.dumps(scenes[index], ensure_ascii=False)))
    scenes[index] = restored
    project.payload = json.dumps(package, ensure_ascii=False)
    await db.commit()
    return {"id": project.id, "package": package, "restored_version_id": version_id}

@app.patch("/api/projects/{project_id}/scenes/{scene_number}/status")
async def update_scene_status(project_id: int, scene_number: int, data: dict = Body(...), user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    status = str(data.get("status", ""))
    allowed = {"not_started", "image_ready", "animation_ready", "completed"}
    if status not in allowed:
        raise HTTPException(422, "Invalid production status")
    package = json.loads(project.payload)
    scene = next((s for s in package.get("scenes", []) if int(s.get("number", 0)) == scene_number), None)
    if scene is None:
        raise HTTPException(404, "Scene not found")
    scene["production_status"] = status
    project.payload = json.dumps(package, ensure_ascii=False)
    await db.commit()
    return {"ok": True, "scene_number": scene_number, "status": status}


@app.get("/api/projects")
async def list_projects(user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    result = await db.execute(select(Project).where(Project.owner_id == str(user["id"])).order_by(Project.id.desc()).limit(100))
    return [{"id": p.id, "title": p.title, "idea": p.idea, "created_at": p.created_at} for p in result.scalars().all()]

@app.get("/api/projects/{project_id}")
async def get_project(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    return {"id": project.id, "package": json.loads(project.payload), "idea": project.idea, "style": project.style, "aspect_ratio": project.aspect_ratio}

@app.delete("/api/projects/{project_id}")
async def delete_project(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    await db.delete(project)
    await db.commit()
    return {"ok": True, "deleted_id": project_id}


@app.get("/api/favorites")
async def list_favorites(user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    result = await db.execute(
        select(Favorite).where(Favorite.owner_id == str(user["id"])).order_by(Favorite.id.desc()).limit(200)
    )
    return [{"id": f.id, "project_id": f.project_id, "scene_number": f.scene_number,
             "kind": f.kind, "title": f.title, "content": f.content} for f in result.scalars().all()]


@app.post("/api/favorites")
async def add_favorite(data: dict = Body(...), user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    try:
        project_id = int(data.get("project_id"))
        scene_number = int(data.get("scene_number"))
        kind = str(data.get("kind", ""))
    except (TypeError, ValueError):
        raise HTTPException(422, "Invalid favorite data")
    if kind not in {"scene", "image_prompt", "animation_prompt"}:
        raise HTTPException(422, "Invalid favorite type")
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    package = json.loads(project.payload)
    scene = next((s for s in package.get("scenes", []) if int(s.get("number", 0)) == scene_number), None)
    if not scene:
        raise HTTPException(404, "Scene not found")
    field = {"scene": "story", "image_prompt": "visual_prompt", "animation_prompt": "animation_prompt"}[kind]
    content = str(scene.get(field, ""))
    title = str(scene.get("title", f"Scene {scene_number}"))
    existing = await db.scalar(select(Favorite).where(
        Favorite.owner_id == str(user["id"]), Favorite.project_id == project_id,
        Favorite.scene_number == scene_number, Favorite.kind == kind
    ))
    if existing:
        await db.delete(existing)
        await db.commit()
        return {"saved": False}
    db.add(Favorite(owner_id=str(user["id"]), project_id=project_id, scene_number=scene_number,
                    kind=kind, title=title, content=content))
    await db.commit()
    return {"saved": True}


@app.delete("/api/favorites/{favorite_id}")
async def remove_favorite(favorite_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    favorite = await db.scalar(select(Favorite).where(
        Favorite.id == favorite_id, Favorite.owner_id == str(user["id"])
    ))
    if not favorite:
        raise HTTPException(404, "Favorite not found")
    await db.delete(favorite)
    await db.commit()
    return {"ok": True}


@app.get("/api/projects/{project_id}/export.json")
async def export_project(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    content = json.dumps(json.loads(project.payload), ensure_ascii=False, indent=2)
    return Response(content=content, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="frameflow-{project_id}.json"'})


def _build_project_zip(package: dict, project_id: int) -> tuple[bytes, str]:
    scenes = sorted(package.get("scenes", []), key=lambda scene: scene.get("number", 0))
    characters = package.get("characters", [])

    def clean(value):
        return str(value or "").strip()

    title = clean(package.get("title"))
    story_lines = [
        title, "=" * max(8, len(title)), "", clean(package.get("logline")), "",
        f"Формат: {clean(package.get('aspect_ratio'))}",
        f"Стиль: {clean(package.get('style_guide'))}", "",
        "ПЕРСОНАЖИ", "----------",
    ]
    for character in characters:
        story_lines.extend([
            f"\n{clean(character.get('name'))}",
            f"Внешность: {clean(character.get('fixed_appearance'))}",
            f"Одежда: {clean(character.get('wardrobe'))}",
        ])
    story_lines.extend(["", "СЦЕНЫ", "-----"])
    image_lines = [f"# IMAGE PROMPTS — {title}", ""]
    animation_lines = [f"# ANIMATION PROMPTS — {title}", ""]
    production_lines = [
        f"# PRODUCTION PLAN — {title}", "",
        f"Aspect ratio: {clean(package.get('aspect_ratio'))}",
        f"Visual style: {clean(package.get('style_guide'))}", "",
        "CHARACTER CONTINUITY",
    ]
    for character in characters:
        production_lines.extend([
            f"\n{clean(character.get('name'))}",
            f"Fixed appearance: {clean(character.get('fixed_appearance'))}",
            f"Wardrobe: {clean(character.get('wardrobe'))}",
        ])
    production_lines.extend(["", "SCENE ORDER"])
    for scene in scenes:
        number = int(scene.get("number", 0))
        scene_title = clean(scene.get("title"))
        story_lines.extend([
            f"\n{number:02d}. {scene_title}", clean(scene.get("story")),
            f"Длительность: {clean(scene.get('duration_seconds'))} сек.",
        ])
        image_lines.extend([f"## {number:02d}. {scene_title}", clean(scene.get("visual_prompt")), ""])
        animation_lines.extend([f"## {number:02d}. {scene_title}", clean(scene.get("animation_prompt")), ""])
        production_lines.extend([
            f"\n{number:02d}. {scene_title}",
            f"Duration: {clean(scene.get('duration_seconds'))} sec",
            f"Camera: {clean(scene.get('camera'))}",
            f"Sound: {clean(scene.get('sound'))}",
        ])

    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "-", title.lower()).strip("-") or f"project-{project_id}"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("story.txt", "\n".join(story_lines))
        zf.writestr("scenes.json", json.dumps(package, ensure_ascii=False, indent=2))
        zf.writestr("image-prompts.txt", "\n".join(image_lines))
        zf.writestr("animation-prompts.txt", "\n".join(animation_lines))
        zf.writestr("production-plan.txt", "\n".join(production_lines))
        zf.writestr("README.txt", "FRAMEFLOW production package\n\nContains story, scene data, image prompts, animation prompts and production plan.\n")
    return archive.getvalue(), f"frameflow-{safe_title}.zip"


def _download_secret() -> bytes:
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET") or os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not secret:
        raise HTTPException(503, "Download signing is not configured")
    return secret.encode("utf-8")


def _make_download_token(project_id: int, owner_id: str) -> str:
    payload = json.dumps({
        "project_id": project_id,
        "owner_id": owner_id,
        "expires": int(time.time()) + 300,
    }, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    signature = hmac.new(_download_secret(), encoded.encode("ascii"), "sha256").hexdigest()
    return f"{encoded}.{signature}"


def _read_download_token(token: str) -> dict:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(_download_secret(), encoded.encode("ascii"), "sha256").hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if int(payload["expires"]) < int(time.time()):
            raise ValueError("expired")
        return payload
    except Exception:
        raise HTTPException(403, "Download link is invalid or expired")


@app.post("/api/projects/{project_id}/export-ticket")
async def create_export_ticket(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    token = _make_download_token(project_id, str(user["id"]))
    return {"url": f"/download/{token}", "filename": f"frameflow-{project_id}.zip", "expires_in": 300}



@app.post("/api/projects/{project_id}/export-json-ticket")
async def create_export_json_ticket(project_id: int, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    project = await get_owned_project(db, project_id, str(user["id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    token = _make_download_token(project_id, str(user["id"]))
    return {"url": f"/download-json/{token}", "filename": f"frameflow-{project_id}.json", "expires_in": 300}


@app.get("/download-json/{token}")
async def download_project_json(token: str, db: AsyncSession = Depends(db_session)):
    payload = _read_download_token(token)
    project = await get_owned_project(db, int(payload["project_id"]), str(payload["owner_id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    content = json.dumps(json.loads(project.payload), ensure_ascii=False, indent=2)
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="frameflow-{project.id}.json"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/download/{token}")
async def download_project_zip(token: str, db: AsyncSession = Depends(db_session)):
    payload = _read_download_token(token)
    project = await get_owned_project(db, int(payload["project_id"]), str(payload["owner_id"]))
    if not project:
        raise HTTPException(404, "Project not found")
    archive, filename = _build_project_zip(json.loads(project.payload), project.id)
    return Response(
        content=archive,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
