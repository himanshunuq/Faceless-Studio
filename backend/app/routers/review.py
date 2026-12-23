from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, ExportJob, Project, Scene
from app.schemas import ProjectRead, ProjectStatus, QaReportResponse
from app.services.qa_checker import run_project_qa

router = APIRouter(prefix="/api/review", tags=["phase5-review"])


@router.get("/projects/{project_id}/qa", response_model=QaReportResponse)
def get_project_qa_report(project_id: int, db: Session = Depends(get_db)) -> QaReportResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    assets = list(db.scalars(select(Asset).where(Asset.project_id == project_id)).all())
    latest_export = db.scalar(
        select(ExportJob)
        .where(ExportJob.project_id == project_id)
        .order_by(ExportJob.created_at.desc())
        .limit(1)
    )
    return run_project_qa(project, scenes, assets, latest_export)


@router.post("/projects/{project_id}/approve", response_model=ProjectRead)
def approve_project_for_publish(project_id: int, db: Session = Depends(get_db)) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    project.status = ProjectStatus.APPROVED.value
    db.commit()
    db.refresh(project)
    return project
