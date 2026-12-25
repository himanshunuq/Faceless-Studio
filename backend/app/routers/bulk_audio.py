import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import get_db
from app.models import Project, Scene
from app.schemas import BulkAudioJobRead, BulkAudioStartRequest
from app.services.audio_generation.audio_generation_manager import bulk_audio_manager
from app.services.audio_generation.audio_qc import build_audio_production_plan, get_audio_provider_capabilities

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


@router.get("/capabilities")
def get_audio_capabilities() -> dict:
    return get_audio_provider_capabilities(settings.tts_provider)


@router.get("/{job_id}", response_model=BulkAudioJobRead)
def get_bulk_audio_status(job_id: str, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    return bulk_audio_manager.get_job(job_id, db)


@router.get("/projects/{project_id}/plan")
def get_project_audio_plan(project_id: int, db: Session = Depends(get_db)) -> dict:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    bible = None
    if project.production_bible_json:
        try:
            bible = json.loads(project.production_bible_json)
        except json.JSONDecodeError:
            bible = None
    scene_dicts = [
        {
            "id": s.id,
            "order_index": s.order_index,
            "speaker": s.speaker,
            "dialogue_hindi": s.dialogue_hindi,
            "narration_text": s.narration_text,
            "emotion": s.emotion,
            "duration_seconds": s.duration_seconds,
            "sound_effect": s.sound_effect,
            "lighting_environment": s.lighting_environment,
            "audio_path": s.audio_path,
        }
        for s in scenes
    ]
    plan = build_audio_production_plan(scene_dicts, production_bible=bible)
    project.audio_plan_json = json.dumps(plan, ensure_ascii=False)
    db.commit()
    return {
        "project_id": project_id,
        "provider_capabilities": get_audio_provider_capabilities(settings.tts_provider),
        "plan": plan,
    }


@router.get("/project/{project_id}/latest", response_model=BulkAudioJobRead)
def get_latest_project_audio(project_id: int, db: Session = Depends(get_db)) -> BulkAudioJobRead:
    job = bulk_audio_manager.get_latest_project_job(project_id, db)
    if not job:
        raise HTTPException(status_code=404, detail="No bulk audio job found for this project")
    return job
