from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project, Scene
from app.schemas import SceneCreate, SceneRead, SceneUpdate

router = APIRouter(prefix="/api/projects/{project_id}/scenes", tags=["scenes"])


def _ensure_project(db: Session, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.get("", response_model=list[SceneRead])
def list_scenes(project_id: int, db: Session = Depends(get_db)) -> list[Scene]:
    _ensure_project(db, project_id)
    stmt = select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc(), Scene.id.asc())
    return list(db.scalars(stmt).all())


@router.post("/deduplicate-prompts", response_model=list[SceneRead])
def deduplicate_scene_prompts(project_id: int, db: Session = Depends(get_db)) -> list[Scene]:
    """Ensure every scene in the project has a unique video_prompt before pre-submit verification."""
    _ensure_project(db, project_id)
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc(), Scene.id.asc())
        ).all()
    )
    seen: set[str] = set()
    changed = False
    for sc in scenes:
        vp = (sc.video_prompt or sc.visual_description or sc.title).strip()
        if vp in seen:
            note = (sc.camera_angle or sc.title or f"beat {sc.order_index}").strip()
            sc.video_prompt = f"Scene {sc.order_index} ({note}): {vp}"
            seen.add(sc.video_prompt)
            changed = True
        else:
            seen.add(vp)
    if changed:
        db.commit()
        for sc in scenes:
            db.refresh(sc)
    return scenes


@router.post("", response_model=SceneRead, status_code=status.HTTP_201_CREATED)
def create_scene(project_id: int, payload: SceneCreate, db: Session = Depends(get_db)) -> Scene:
    _ensure_project(db, project_id)
    scene = Scene(
        project_id=project_id,
        order_index=payload.order_index,
        story_phase=payload.story_phase.value,
        phase=payload.phase,
        title=payload.title,
        narration_text=payload.narration_text or payload.dialogue_hindi,
        dialogue_hindi=payload.dialogue_hindi or payload.narration_text,
        speaker=payload.speaker,
        emotion=payload.emotion,
        sound_effect=payload.sound_effect,
        audio_path=payload.audio_path,
        audio_status=payload.audio_status,
        visual_description=payload.visual_description,
        character_description=payload.character_description,
        camera_angle=payload.camera_angle,
        lighting_environment=payload.lighting_environment,
        visual_style=payload.visual_style,
        image_prompt=payload.image_prompt,
        negative_prompt=payload.negative_prompt,
        video_prompt=payload.video_prompt,
        duration_seconds=payload.duration_seconds,
        status=payload.status,
    )
    db.add(scene)
    db.commit()
    db.refresh(scene)
    return scene


@router.patch("/{scene_id}", response_model=SceneRead)
def update_scene(project_id: int, scene_id: int, payload: SceneUpdate, db: Session = Depends(get_db)) -> Scene:
    scene = db.get(Scene, scene_id)
    if not scene or scene.project_id != project_id:
        raise HTTPException(status_code=404, detail="Scene not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "story_phase" in update_data and update_data["story_phase"] is not None:
        update_data["story_phase"] = update_data["story_phase"].value

    for field, value in update_data.items():
        setattr(scene, field, value)

    db.commit()
    db.refresh(scene)
    return scene


class SceneOrderItem(BaseModel):
    id: int
    order_index: int


@router.post("/reorder", response_model=list[SceneRead])
def reorder_scenes(
    project_id: int,
    items: list[SceneOrderItem],
    db: Session = Depends(get_db),
) -> list[Scene]:
    _ensure_project(db, project_id)
    order_map = {item.id: item.order_index for item in items}
    scenes = list(db.scalars(select(Scene).where(Scene.project_id == project_id)).all())
    for sc in scenes:
        if sc.id in order_map:
            sc.order_index = order_map[sc.id]
    db.commit()
    stmt = select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc(), Scene.id.asc())
    return list(db.scalars(stmt).all())


@router.delete("/{scene_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_scene(project_id: int, scene_id: int, db: Session = Depends(get_db)) -> None:
    scene = db.get(Scene, scene_id)
    if not scene or scene.project_id != project_id:
        raise HTTPException(status_code=404, detail="Scene not found")
    db.delete(scene)
    db.commit()
