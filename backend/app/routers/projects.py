import shutil
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    Asset,
    BulkAudioJob,
    BulkImageJob,
    BulkVideoJob,
    CharacterProfile,
    ExportJob,
    OrchestrationJob,
    Project,
    Scene,
    ScriptDraft,
    VideoRetryApprovalToken,
)
from app.schemas import DashboardStats, ProjectCreate, ProjectRead, ProjectStatus, ProjectUpdate
from app.services.image_generation.image_generation_manager import bulk_image_manager, sanitize_story_slug
from app.services.video_generation.video_generation_manager import bulk_video_manager

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ClearAllRequest(BaseModel):
    confirm: bool = False


def _safe_rmtree_under_media(subpath: str) -> None:
    root = settings.media_root_path
    target = (root / subpath).resolve()
    if target.is_relative_to(root) and target != root and target.exists():
        shutil.rmtree(target, ignore_errors=True)


@router.get("/stats", response_model=DashboardStats)
def get_dashboard_stats(db: Session = Depends(get_db)) -> DashboardStats:
    total_projects = db.scalar(select(func.count(Project.id))) or 0
    total_scenes = db.scalar(select(func.count(Scene.id))) or 0
    total_assets = db.scalar(select(func.count(Asset.id))) or 0
    total_characters = db.scalar(select(func.count(CharacterProfile.id))) or 0

    rows = db.execute(select(Project.status, func.count(Project.id)).group_by(Project.status)).all()
    by_status = {s.value: 0 for s in ProjectStatus}
    for status_key, count in rows:
        by_status[status_key] = count

    return DashboardStats(
        total_projects=total_projects,
        by_status=by_status,
        total_scenes=total_scenes,
        total_assets=total_assets,
        total_characters=total_characters,
    )


@router.get("", response_model=list[ProjectRead])
def list_projects(status_filter: ProjectStatus | None = None, db: Session = Depends(get_db)) -> list[Project]:
    stmt = select(Project).order_by(Project.updated_at.desc())
    if status_filter is not None:
        stmt = stmt.where(Project.status == status_filter.value)
    return list(db.scalars(stmt).all())


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> Project:
    project = Project(
        title=payload.title,
        topic=payload.topic,
        language=payload.language,
        platform_target=payload.platform_target,
        target_resolution=payload.target_resolution,
        target_fps=payload.target_fps,
        notes=payload.notes,
        status=ProjectStatus.NOT_STARTED.value,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: int, db: Session = Depends(get_db)) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: int, payload: ProjectUpdate, db: Session = Depends(get_db)) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "status" in update_data and update_data["status"] is not None:
        update_data["status"] = update_data["status"].value

    for field, value in update_data.items():
        setattr(project, field, value)

    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, db: Session = Depends(get_db)) -> None:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    slug = sanitize_story_slug(project.title, project.id)
    # Delete related bulk jobs & media folders safely
    for bj in db.scalars(select(BulkImageJob).where(BulkImageJob.project_id == project_id)).all():
        _safe_rmtree_under_media(f"output/{bj.story_slug}")
        db.delete(bj)
    for vj in db.scalars(select(BulkVideoJob).where(BulkVideoJob.project_id == project_id)).all():
        _safe_rmtree_under_media(f"videos/{vj.story_slug}")
        db.delete(vj)
    _safe_rmtree_under_media(f"output/{slug}")
    _safe_rmtree_under_media(f"videos/{slug}")
    db.execute(delete(OrchestrationJob).where(OrchestrationJob.project_id == project_id))
    db.execute(delete(ExportJob).where(ExportJob.project_id == project_id))
    db.delete(project)
    db.commit()


@router.delete("/{project_id}/media/{media_kind}", status_code=status.HTTP_200_OK)
def delete_project_media_folder(project_id: int, media_kind: str, db: Session = Depends(get_db)) -> dict[str, str]:
    if media_kind not in ("images", "videos"):
        raise HTTPException(status_code=400, detail="media_kind must be 'images' or 'videos'")
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    slug = sanitize_story_slug(project.title, project.id)
    if media_kind == "images":
        for bj in db.scalars(select(BulkImageJob).where(BulkImageJob.project_id == project_id)).all():
            _safe_rmtree_under_media(f"output/{bj.story_slug}")
            db.delete(bj)
        _safe_rmtree_under_media(f"output/{slug}")
    else:
        for vj in db.scalars(select(BulkVideoJob).where(BulkVideoJob.project_id == project_id)).all():
            _safe_rmtree_under_media(f"videos/{vj.story_slug}")
            db.delete(vj)
        _safe_rmtree_under_media(f"videos/{slug}")
    db.commit()
    return {"status": "deleted", "media_kind": media_kind}


@router.post("/clear-all", status_code=status.HTTP_200_OK)
def clear_all_studio_data(payload: ClearAllRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Explicit confirm=true required to clear all studio data.")
    db.execute(delete(VideoRetryApprovalToken))
    db.execute(delete(BulkAudioJob))
    db.execute(delete(BulkVideoJob))
    db.execute(delete(BulkImageJob))
    db.execute(delete(OrchestrationJob))
    db.execute(delete(ExportJob))
    db.execute(delete(ScriptDraft))
    db.execute(delete(Asset))
    db.execute(delete(Scene))
    db.execute(delete(Project))
    db.commit()
    for folder in ("output", "videos", "generated", "audio", "exports"):
        _safe_rmtree_under_media(folder)
    return {"status": "cleared"}


@router.post("/stop-all-agents", status_code=status.HTTP_200_OK)
def stop_all_agents(db: Session = Depends(get_db)) -> dict[str, int | str]:
    stopped_img = 0
    for bj in db.scalars(select(BulkImageJob).where(BulkImageJob.status == "running")).all():
        bulk_image_manager.cancel_job(bj.id, db)
        stopped_img += 1

    stopped_vid = 0
    for vj in db.scalars(select(BulkVideoJob).where(BulkVideoJob.status == "running")).all():
        bulk_video_manager.cancel_job(vj.id, db)
        stopped_vid += 1

    stopped_orch = 0
    for oj in db.scalars(select(OrchestrationJob).where(OrchestrationJob.status == "running")).all():
        oj.status = "cancelled"
        oj.error_message = "Stopped by user from Dashboard."
        stopped_orch += 1
    if stopped_orch:
        db.commit()

    return {
        "status": "stopped",
        "stopped_image_jobs": stopped_img,
        "stopped_video_jobs": stopped_vid,
        "stopped_orchestration_jobs": stopped_orch,
    }
