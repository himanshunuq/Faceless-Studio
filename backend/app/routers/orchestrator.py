from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import OrchestrationJob, Project
from app.schemas import OrchestrateRequest, OrchestrationJobRead
from app.services.orchestrator import _to_job_read, master_orchestrator

router = APIRouter(prefix="/api/orchestrate", tags=["master-orchestrator"])


@router.get("", response_model=list[OrchestrationJobRead])
def list_orchestration_jobs(db: Session = Depends(get_db)) -> list[OrchestrationJobRead]:
    jobs = list(db.scalars(select(OrchestrationJob).order_by(OrchestrationJob.created_at.desc()).limit(20)).all())
    return [_to_job_read(j, db.get(Project, j.project_id)) for j in jobs]


@router.get("/{job_id}", response_model=OrchestrationJobRead)
def get_orchestration_job(job_id: int, db: Session = Depends(get_db)) -> OrchestrationJobRead:
    job = db.get(OrchestrationJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Orchestration job not found")
    return _to_job_read(job, db.get(Project, job.project_id))


@router.post("", response_model=OrchestrationJobRead, status_code=status.HTTP_201_CREATED)
async def run_orchestration(payload: OrchestrateRequest, db: Session = Depends(get_db)) -> OrchestrationJobRead:
    return await master_orchestrator.start_pipeline(payload, db)


@router.post("/{job_id}/resume", response_model=OrchestrationJobRead)
async def resume_orchestration(job_id: int, db: Session = Depends(get_db)) -> OrchestrationJobRead:
    return await master_orchestrator.resume_job(job_id, db)


@router.post("/{job_id}/pause", response_model=OrchestrationJobRead)
def pause_orchestration(job_id: int, db: Session = Depends(get_db)) -> OrchestrationJobRead:
    import json

    job = db.get(OrchestrationJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Orchestration job not found")
    statuses = json.loads(job.stage_statuses_json or "{}")
    for info in statuses.values():
        if isinstance(info, dict) and info.get("status") == "running":
            info["status"] = "paused"
    job.stage_statuses_json = json.dumps(statuses)
    if job.status == "running":
        job.status = "paused"
    db.commit()
    db.refresh(job)
    return _to_job_read(job, db.get(Project, job.project_id))
