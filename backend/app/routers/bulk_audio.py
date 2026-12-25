from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, sessionmaker

from app.database import get_db
from app.schemas import BulkAudioJobRead, BulkAudioStartRequest
from app.services.audio_generation.audio_generation_manager import bulk_audio_manager

router = APIRouter(prefix="/api/audio/bulk", tags=["bulk-audio"])


def _session_factory(db: Session) -> sessionmaker:
    return sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)


@router.post("/start", response_model=BulkAudioJobRead)
def start_bulk_audio(payload: BulkAudioStartRequest, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.start_job(payload, db, _session_factory(db))


@router.post("/{job_id}/pause", response_model=BulkAudioJobRead)
def pause_bulk_audio(job_id: str, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.pause_job(job_id, db)


@router.post("/{job_id}/resume", response_model=BulkAudioJobRead)
def resume_bulk_audio(job_id: str, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.resume_job(job_id, db, _session_factory(db))


@router.post("/{job_id}/retry-failed", response_model=BulkAudioJobRead)
def retry_failed_bulk_audio(job_id: str, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.retry_failed(job_id, db, _session_factory(db))


@router.post("/{job_id}/cancel", response_model=BulkAudioJobRead)
def cancel_bulk_audio(job_id: str, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.cancel_job(job_id, db)


@router.get("/{job_id}", response_model=BulkAudioJobRead)
def get_bulk_audio_status(job_id: str, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.get_job(job_id, db)


@router.get("/project/{project_id}/latest", response_model=BulkAudioJobRead)
def get_latest_project_audio(project_id: int, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    job = bulk_audio_manager.get_latest_project_job(project_id, db)
    if not job:
        raise HTTPException(status_code=404, detail="No bulk audio job found for this project")
    return job
