import os
from pathlib import Path
from datetime import datetime
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import String, Text, Integer, DateTime, func, select, inspect, UniqueConstraint

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data/frameflow.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+asyncpg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

if DATABASE_URL.startswith("sqlite"):
    Path("./data").mkdir(exist_ok=True)

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    connect_args={"ssl": "require"} if DATABASE_URL.startswith("postgresql+asyncpg://") else {},
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(100), index=True)
    title: Mapped[str] = mapped_column(String(160))
    idea: Mapped[str] = mapped_column(Text)
    style: Mapped[str] = mapped_column(String(100), default="cinematic 3D animation")
    aspect_ratio: Mapped[str] = mapped_column(String(10), default="9:16")
    payload: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        def add_usage_tier(sync_conn):
            columns = {column["name"] for column in inspect(sync_conn).get_columns("usage_events")}
            if "tier" not in columns:
                sync_conn.exec_driver_sql("ALTER TABLE usage_events ADD COLUMN tier VARCHAR(10) NOT NULL DEFAULT 'free'")
        await conn.run_sync(add_usage_tier)

async def get_owned_project(db, project_id: int, owner_id: str):
    result = await db.execute(select(Project).where(Project.id == project_id, Project.owner_id == owner_id))
    return result.scalar_one_or_none()


class UsageEvent(Base):
    __tablename__ = "usage_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(100), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)
    tier: Mapped[str] = mapped_column(String(10), default="free", server_default="free", index=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Subscription(Base):
    __tablename__ = "subscriptions"
    owner_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    plan: Mapped[str] = mapped_column(String(20), default="free")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    owner_id: Mapped[str] = mapped_column(String(100), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="XTR")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    telegram_payment_charge_id: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    paid_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Favorite(Base):
    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("owner_id", "project_id", "scene_number", "kind", name="uq_favorite_owner_scene_kind"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(100), index=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    scene_number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SceneEditEvent(Base):
    __tablename__ = "scene_edit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(100), index=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    scene_number: Mapped[int] = mapped_column(Integer)
    period: Mapped[str] = mapped_column(String(7), index=True)
    tier: Mapped[str] = mapped_column(String(10), default="free", server_default="free")
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SceneVersion(Base):
    __tablename__ = "scene_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(100), index=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    scene_number: Mapped[int] = mapped_column(Integer, index=True)
    scene_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())
