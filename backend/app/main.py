from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import Base, SessionLocal, engine, ensure_schema_migrations
from app.models import BulkImageJob, BulkVideoJob
from app.routers import assets, browser_test, bulk_images, bulk_videos, characters, exports, integrations, orchestrator, projects, review, scenes, studio_ai
from app.seed import seed_initial_data


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.media_root_path.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)
    with SessionLocal() as db:
        seed_initial_data(db)
        # Mark any interrupted running bulk jobs as paused so they can be resumed safely
        interrupted = db.query(BulkImageJob).filter(BulkImageJob.status == "running").all()
        for j in interrupted:
            j.status = "paused"
            j.error_message = "Interrupted by backend restart; ready to resume."
        if interrupted:
            db.commit()
        interrupted_videos = db.query(BulkVideoJob).filter(BulkVideoJob.status == "running").all()
        for vj in interrupted_videos:
            vj.status = "paused"
            vj.error_message = "Interrupted by backend restart; use download-only recovery or approve-retry."
        if interrupted_videos:
            db.commit()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Phase 1 Foundation for AI-Powered Faceless Video Creation Studio",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

settings.media_root_path.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=str(settings.media_root_path)), name="media")

app.include_router(projects.router)
app.include_router(scenes.router)
app.include_router(characters.router)
app.include_router(assets.router)
app.include_router(studio_ai.router)
app.include_router(exports.router)
app.include_router(review.router)
app.include_router(integrations.router)
app.include_router(orchestrator.router)
app.include_router(browser_test.router)
app.include_router(bulk_images.router)
app.include_router(bulk_videos.router)


@app.get("/")
def root() -> dict[str, str]:
    return {
        "app": settings.app_name,
        "status": "running",
        "frontend_url": "http://127.0.0.1:5173",
        "docs_url": "/docs",
        "health_url": "/api/health",
    }


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "phase": "1-foundation"}
