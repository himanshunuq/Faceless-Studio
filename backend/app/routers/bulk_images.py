from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.database import get_db
from app.models import Project, ScriptDraft
from app.schemas import BulkImageJobRead, BulkImageStartRequest, BulkSceneStatusRead
from app.services.image_generation.image_generation_manager import bulk_image_manager

router = APIRouter(prefix="/api/images/bulk", tags=["bulk-image-generation"])


def _session_factory_from_db(db: Session) -> sessionmaker:
    return sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)


@router.get("", response_model=list[BulkImageJobRead])
def list_bulk_image_jobs(
    project_id: int | None = None,
    db: Session = Depends(get_db),
) -> list[BulkImageJobRead]:
    return bulk_image_manager.list_jobs(project_id, db)


@router.post("/start", response_model=BulkImageJobRead, status_code=status.HTTP_201_CREATED)
async def start_bulk_image_generation(
    payload: BulkImageStartRequest,
    db: Session = Depends(get_db),
) -> BulkImageJobRead:
    if payload.project_id is not None:
        has_draft = db.scalar(select(ScriptDraft.id).where(ScriptDraft.project_id == payload.project_id).limit(1))
        if has_draft is not None:
            proj = db.get(Project, payload.project_id)
            if proj and not proj.script_approved:
                raise HTTPException(
                    status_code=403,
                    detail="Script is not approved yet. Please approve the Agent 1 script draft before starting image generation.",
                )
    return bulk_image_manager.start_job(payload, db, _session_factory_from_db(db))


@router.get("/{job_id}", response_model=BulkImageJobRead)
def get_bulk_image_job(job_id: str, db: Session = Depends(get_db)) -> BulkImageJobRead:
    return bulk_image_manager.get_job(job_id, db)


@router.get("/{job_id}/scenes", response_model=list[BulkSceneStatusRead])
def get_bulk_image_scenes(job_id: str, db: Session = Depends(get_db)) -> list[BulkSceneStatusRead]:
    return bulk_image_manager.get_job(job_id, db).scenes


@router.post("/{job_id}/pause", response_model=BulkImageJobRead)
def pause_bulk_image_job(job_id: str, db: Session = Depends(get_db)) -> BulkImageJobRead:
    return bulk_image_manager.pause_job(job_id, db)


@router.post("/{job_id}/resume", response_model=BulkImageJobRead)
async def resume_bulk_image_job(job_id: str, db: Session = Depends(get_db)) -> BulkImageJobRead:
    return bulk_image_manager.resume_job(job_id, db, _session_factory_from_db(db))


@router.post("/{job_id}/retry-failed", response_model=BulkImageJobRead)
async def retry_failed_bulk_images(job_id: str, db: Session = Depends(get_db)) -> BulkImageJobRead:
    return bulk_image_manager.retry_failed(job_id, db, _session_factory_from_db(db))


@router.post("/{job_id}/cancel", response_model=BulkImageJobRead)
def cancel_bulk_image_job(job_id: str, db: Session = Depends(get_db)) -> BulkImageJobRead:
    return bulk_image_manager.cancel_job(job_id, db)
