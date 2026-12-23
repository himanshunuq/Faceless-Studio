from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, CharacterProfile, Project, Scene
from app.schemas import DashboardStats, ProjectCreate, ProjectRead, ProjectStatus, ProjectUpdate

router = APIRouter(prefix="/api/projects", tags=["projects"])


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
    db.delete(project)
    db.commit()
