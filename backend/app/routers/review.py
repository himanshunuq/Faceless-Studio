import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, ExportJob, Project, Scene
from app.schemas import ProjectRead, ProjectStatus, QaReportResponse
from app.services.agents.storytelling_skill import (
    CTA_PROFILES,
    audit_story_and_media_quality,
    build_cta_config,
)
from app.services.agents.visual_evaluator import evaluate_image_visual_quality, evaluate_video_visual_quality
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


@router.get("/projects/{project_id}/storytelling-audit")
def get_project_storytelling_audit(
    project_id: int,
    cta_enabled: bool = True,
    cta_duration_seconds: float = 4.0,
    db: Session = Depends(get_db),
) -> dict:
    """Read-only TunTunToli storytelling, hook, transition, pacing, CTA & export quality audit."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    latest_export = db.scalar(
        select(ExportJob)
        .where(ExportJob.project_id == project_id)
        .order_by(ExportJob.created_at.desc())
        .limit(1)
    )
    visual_bible = None
    if project.production_bible_json:
        try:
            visual_bible = json.loads(project.production_bible_json)
        except json.JSONDecodeError:
            visual_bible = None
    scene_dicts = [
        {
            "scene_id": s.id,
            "order_index": s.order_index,
            "story_phase": s.story_phase,
            "duration_seconds": s.duration_seconds,
            "visual_description": s.visual_description,
            "character_actions": s.character_actions,
            "dialogue_hindi": s.dialogue_hindi,
            "narration_text": s.narration_text,
            "image_prompt": s.image_prompt,
            "video_prompt": s.video_prompt,
        }
        for s in scenes
    ]
    export_meta = None
    if latest_export is not None:
        export_meta = {
            "output_file_path": latest_export.output_file_path,
            "has_audio_stream": latest_export.has_audio_stream,
            "verified_duration_seconds": latest_export.verified_duration_seconds,
        }
    cta = build_cta_config({"enabled": cta_enabled, "duration_seconds": cta_duration_seconds})
    return audit_story_and_media_quality(
        scenes=scene_dicts,
        visual_bible=visual_bible,
        cta_config=cta,
        export_meta=export_meta,
    )


@router.get("/projects/{project_id}/production-report")
def get_project_production_report(
    project_id: int,
    cta_enabled: bool = True,
    cta_profile: str = "extended",
    db: Session = Depends(get_db),
) -> dict:
    """
    Consolidated 10-category production quality report separating deterministic checks
    from subjective AI vision evaluations (never fabricates scores).
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    latest_export = db.scalar(
        select(ExportJob)
        .where(ExportJob.project_id == project_id)
        .order_by(ExportJob.created_at.desc())
        .limit(1)
    )
    visual_bible = None
    if project.production_bible_json:
        try:
            visual_bible = json.loads(project.production_bible_json)
        except json.JSONDecodeError:
            visual_bible = None

    scene_dicts = [
        {
            "scene_id": s.id,
            "order_index": s.order_index,
            "story_phase": s.story_phase,
            "duration_seconds": s.duration_seconds,
            "visual_description": s.visual_description,
            "character_actions": s.character_actions,
            "dialogue_hindi": s.dialogue_hindi,
            "narration_text": s.narration_text,
            "image_prompt": s.image_prompt,
            "video_prompt": s.video_prompt,
        }
        for s in scenes
    ]
    export_meta = (
        {
            "output_file_path": latest_export.output_file_path,
            "has_audio_stream": latest_export.has_audio_stream,
            "verified_duration_seconds": latest_export.verified_duration_seconds,
        }
        if latest_export is not None
        else None
    )
    cta = build_cta_config({"enabled": cta_enabled, "profile": cta_profile})
    audit = audit_story_and_media_quality(
        scenes=scene_dicts,
        visual_bible=visual_bible,
        cta_config=cta,
        export_meta=export_meta,
    )
    img_eval = [
        evaluate_image_visual_quality(scene_id=s.id, image_path="").to_dict()
        for s in scenes
    ]
    vid_eval = [
        evaluate_video_visual_quality(scene_id=s.id, video_path="").to_dict()
        for s in scenes
    ]
    return {
        "project_id": project_id,
        "script_approved": project.script_approved,
        "approved_script_version_id": project.approved_script_version_id,
        "cta_profiles_available": list(CTA_PROFILES.keys()),
        "export_blocked": (not audit["passed"]) or (not project.script_approved),
        "critical_failures": audit["critical_failures"],
        "warnings": audit["warnings"],
        "category_scores": {
            "story": audit["scores"]["story_quality"],
            "hook": audit["hook"]["score"],
            "scene_continuity": audit["scores"]["continuity"],
            "character_consistency": 100 if not any("character_id" in c for c in audit["critical_failures"]) else 40,
            "image_quality": audit["scores"]["visual_quality"],
            "animation_quality": audit["scores"]["animation_quality"],
            "audio_quality": audit["scores"]["audio_quality"],
            "pacing": 100 if audit["pacing"]["within_60s_cap"] else 40,
            "cta": 100 if audit["cta"]["passed"] else 0,
            "final_export": 0 if audit["export_issues"] else (100 if export_meta else None),
        },
        "visual_intelligence": {
            "status": "not_evaluated",
            "provider_configured": False,
            "image_evaluations": img_eval,
            "video_evaluations": vid_eval,
        },
        "technical_vs_ai": {
            "deterministic_checks_executed": True,
            "subjective_ai_evaluation_performed": False,
        },
        "audit": audit,
    }


@router.post("/projects/{project_id}/approve", response_model=ProjectRead)
def approve_project_for_publish(project_id: int, db: Session = Depends(get_db)) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    project.status = ProjectStatus.APPROVED.value
    db.commit()
    db.refresh(project)
    return project
