import json
from dotenv import load_dotenv
load_dotenv()
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db import init_db, SessionLocal, Project, get_owned_project
from app.auth import current_user
from app.schemas import GenerateRequest
from app.generator import generate_package

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield

app = FastAPI(title="FRAMEFLOW API", version="1.2.0", lifespan=lifespan)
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
    return {"ok": True, "service": "frameflow", "version": "1.2.0"}

@app.get("/api/me")
async def me(user: dict = Depends(current_user)):
    return {"id": str(user["id"]), "first_name": user.get("first_name", ""), "username": user.get("username")}

@app.post("/api/projects/generate")
async def create_project(req: GenerateRequest, user: dict = Depends(current_user), db: AsyncSession = Depends(db_session)):
    try:
        package = await generate_package(req)
    except RuntimeError as e:
        if str(e) == "AI_NOT_CONFIGURED":
            raise HTTPException(503, "AI is not configured. Add OPENAI_API_KEY to .env")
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
