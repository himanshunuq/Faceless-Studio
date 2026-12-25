"""Agent 1 Two-Mode Script Intake & Mandatory Human Approval Gate API."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import OrchestrationJob, Project, ScriptDraft
from app.services.agents.production_bible import build_production_bible, build_script_quality_report
from app.services.agents.script_intake import (
    agent1_intake_service,
    make_version_id,
    validate_script_input,
)
from app.services.orchestrator import master_orchestrator

router = APIRouter(prefix="/api/script-intake", tags=["agent1-script-intake"])


class ScriptAnalyzeRequest(BaseModel):
    original_input: str = Field(..., min_length=5)
    content_type: Literal[
        "moral_story",
        "comedy_story",
        "educational_explainer",
        "science_fact",
        "process_transformation",
    ] = "moral_story"
    input_mode: Literal["topic", "my_own_script"] = "my_own_script"
    language: str = "hindi"
    orchestration_job_id: int | None = None


class ScriptChangeRequest(BaseModel):
    change_notes: str = Field(..., min_length=3)


class ScriptManualEditRequest(BaseModel):
    revised_script: str = Field(..., min_length=10)


class ScriptApproveRequest(BaseModel):
    confirm: bool = True


def _next_version(db: Session, project_id: int) -> int:
    max_ver = db.scalar(select(func.max(ScriptDraft.version)).where(ScriptDraft.project_id == project_id))
    return int(max_ver or 0) + 1


@router.get("/projects/{project_id}/drafts")
def list_project_script_drafts(project_id: int, db: Session = Depends(get_db)) -> list[dict]:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    drafts = list(
        db.scalars(
            select(ScriptDraft)
            .where(ScriptDraft.project_id == project_id)
            .order_by(ScriptDraft.version.desc(), ScriptDraft.id.desc())
        ).all()
    )
    return [agent1_intake_service.draft_to_dict(d, project_id) for d in drafts]


@router.post("/projects/{project_id}/analyze", status_code=status.HTTP_201_CREATED)
async def analyze_script_for_project(
    project_id: int,
    payload: ScriptAnalyzeRequest,
    db: Session = Depends(get_db),
) -> dict:
    """
    Mode A (topic proposal) or Mode B (My Own Script).
    Preserves exact original_input, generates analysis + improvement report + revised Hindi sample,
    and stops at 'awaiting_approval' (NEVER auto-approves or starts Agent 2).
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    validation_errors = validate_script_input(
        payload.original_input,
        input_mode=payload.input_mode,
        content_type=payload.content_type,
    )
    if validation_errors:
        raise HTTPException(status_code=422, detail=" ".join(validation_errors))

    analysis, report, revised_script, source_used = await agent1_intake_service.analyze_and_improve_script(
        original_input=payload.original_input,
        title=project.title,
        content_type=payload.content_type,
        language=payload.language or project.language,
        input_mode=payload.input_mode,
    )

    version = _next_version(db, project_id)
    draft = ScriptDraft(
        project_id=project_id,
        orchestration_job_id=payload.orchestration_job_id,
        version=version,
        version_id=make_version_id(version),
        input_mode=payload.input_mode,
        content_type=payload.content_type,
        original_input=payload.original_input,  # EXACT immutable copy
        analysis_json=json.dumps(analysis, ensure_ascii=False),
        improvement_report_json=json.dumps(report, ensure_ascii=False),
        revised_script=revised_script,
        approval_status="awaiting_approval",
        approved_script="",
    )
    # Any new draft invalidates prior approval until explicitly re-approved
    project.script_approved = False
    project.input_mode = payload.input_mode
    project.content_type = payload.content_type
    project.status = "awaiting_approval"
    project.script_quality_report_json = json.dumps(
        build_script_quality_report(
            revised_script,
            content_type=payload.content_type,
            target_duration_seconds=project.target_duration_seconds,
        ),
        ensure_ascii=False,
    )

    db.add(draft)
    db.commit()
    db.refresh(draft)
    out = agent1_intake_service.draft_to_dict(draft, project_id)
    out["provider_used"] = source_used
    return out


@router.post("/drafts/{draft_id}/request-changes")
async def request_draft_changes(
    draft_id: int,
    payload: ScriptChangeRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Apply requested changes while preserving original_input; returns to awaiting_approval."""
    draft = db.get(ScriptDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Script draft not found")
    project = db.get(Project, draft.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    analysis, report, revised_script, source_used = await agent1_intake_service.analyze_and_improve_script(
        original_input=draft.original_input,  # NEVER overwritten
        title=project.title,
        content_type=draft.content_type,
        language=project.language,
        change_request_notes=payload.change_notes,
        input_mode=draft.input_mode,
    )

    new_version = _next_version(db, project.id)
    draft.approval_status = "changes_requested"
    updated = ScriptDraft(
        project_id=project.id,
        orchestration_job_id=draft.orchestration_job_id,
        version=new_version,
        version_id=make_version_id(new_version),
        input_mode=draft.input_mode,
        content_type=draft.content_type,
        original_input=draft.original_input,
        analysis_json=json.dumps(analysis, ensure_ascii=False),
        improvement_report_json=json.dumps(report, ensure_ascii=False),
        revised_script=revised_script,
        change_request_notes=payload.change_notes,
        approval_status="awaiting_approval",
        approved_script="",
    )
    project.script_approved = False
    project.status = "awaiting_approval"
    db.add(updated)
    db.commit()
    db.refresh(updated)
    out = agent1_intake_service.draft_to_dict(updated, project.id)
    out["provider_used"] = source_used
    return out


@router.post("/drafts/{draft_id}/regenerate")
async def regenerate_draft_sample(draft_id: int, db: Session = Depends(get_db)) -> dict:
    """Regenerate the revised script sample while preserving original_input."""
    draft = db.get(ScriptDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Script draft not found")
    project = db.get(Project, draft.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    analysis, report, revised_script, source_used = await agent1_intake_service.analyze_and_improve_script(
        original_input=draft.original_input,
        title=project.title,
        content_type=draft.content_type,
        language=project.language,
        change_request_notes=draft.change_request_notes,
        input_mode=draft.input_mode,
    )
    new_version = _next_version(db, project.id)
    updated = ScriptDraft(
        project_id=project.id,
        orchestration_job_id=draft.orchestration_job_id,
        version=new_version,
        version_id=make_version_id(new_version),
        input_mode=draft.input_mode,
        content_type=draft.content_type,
        original_input=draft.original_input,
        analysis_json=json.dumps(analysis, ensure_ascii=False),
        improvement_report_json=json.dumps(report, ensure_ascii=False),
        revised_script=revised_script,
        change_request_notes=draft.change_request_notes,
        approval_status="awaiting_approval",
        approved_script="",
    )
    project.script_approved = False
    project.status = "awaiting_approval"
    db.add(updated)
    db.commit()
    db.refresh(updated)
    out = agent1_intake_service.draft_to_dict(updated, project.id)
    out["provider_used"] = source_used
    return out


@router.patch("/drafts/{draft_id}/edit")
def edit_draft_manually(
    draft_id: int,
    payload: ScriptManualEditRequest,
    db: Session = Depends(get_db),
) -> dict:
    """
    Manual edit to revised_script.
    If the draft was already approved, creates a NEW awaiting_approval version and
    invalidates the previous approval (mandatory re-approval gate).
    """
    draft = db.get(ScriptDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Script draft not found")
    project = db.get(Project, draft.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    if draft.approval_status == "approved":
        new_version = _next_version(db, project.id)
        new_draft = ScriptDraft(
            project_id=project.id,
            orchestration_job_id=draft.orchestration_job_id,
            version=new_version,
            version_id=make_version_id(new_version),
            input_mode=draft.input_mode,
            content_type=draft.content_type,
            original_input=draft.original_input,
            analysis_json=draft.analysis_json,
            improvement_report_json=draft.improvement_report_json,
            revised_script=payload.revised_script.strip(),
            change_request_notes="Manual edit after prior approval",
            approval_status="awaiting_approval",
            approved_script="",
        )
        project.script_approved = False
        project.approved_script_version_id = ""
        project.status = "awaiting_approval"
        db.add(new_draft)
        db.commit()
        db.refresh(new_draft)
        return agent1_intake_service.draft_to_dict(new_draft, project.id)

    draft.revised_script = payload.revised_script.strip()
    draft.approval_status = "awaiting_approval"
    project.script_approved = False
    project.script_quality_report_json = json.dumps(
        build_script_quality_report(
            draft.revised_script,
            content_type=draft.content_type,
            target_duration_seconds=project.target_duration_seconds,
        ),
        ensure_ascii=False,
    )
    db.commit()
    db.refresh(draft)
    return agent1_intake_service.draft_to_dict(draft, project.id)


@router.post("/projects/{project_id}/start-production")
async def start_production_from_approved_script(
    project_id: int,
    db: Session = Depends(get_db),
) -> dict:
    """
    Explicitly start the downstream production pipeline using the approved ScriptDraft.
    - Prevents duplicate runs (HTTP 409 if already running).
    - Requires project.script_approved=True and valid approved version_id (HTTP 403/400).
    - Mode B ('my_own_script'): skips Topic Research & Script Rewrite -> starts directly at Agent 3!
    - Mode A ('topic'): runs full Agents 1 -> 2 -> 3 -> 4 -> 5 -> 6 pipeline.
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.script_approved or not project.approved_script_version_id:
        raise HTTPException(
            status_code=403,
            detail="Script must be explicitly approved before starting production.",
        )

    draft = db.scalar(
        select(ScriptDraft).where(
            ScriptDraft.project_id == project_id,
            ScriptDraft.version_id == project.approved_script_version_id,
            ScriptDraft.approval_status == "approved",
        )
    )
    if draft is None:
        raise HTTPException(
            status_code=400,
            detail=f"Approved script version '{project.approved_script_version_id}' not found.",
        )

    active = db.scalar(
        select(OrchestrationJob).where(
            OrchestrationJob.project_id == project_id,
            OrchestrationJob.status == "running",
        )
    )
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Production pipeline job #{active.id} is already running for Project #{project_id}.",
        )

    if draft.input_mode == "my_own_script":
        job_read = await master_orchestrator.start_from_approved_script(project, draft, db)
    else:
        from app.schemas import OrchestrateRequest

        job_read = await master_orchestrator.start_pipeline(
            OrchestrateRequest(
                project_id=project.id,
                topic=project.topic or draft.original_input[:200],
                title=project.title,
                language=project.language or "hindi",
                platform_target=project.platform_target or "youtube_shorts",
                target_duration_seconds=project.target_duration_seconds or 60,
                audio_mode=project.audio_mode or "narrator",
            ),
            db,
        )
    return job_read.model_dump()


@router.post("/drafts/{draft_id}/approve")
def approve_script_draft(
    draft_id: int,
    payload: ScriptApproveRequest,
    db: Session = Depends(get_db),
) -> dict:
    """
    Explicit Human Approval Gate.
    Freezes approved_script, stamps approved_at & version_id, updates Project, and unlocks Agent 2+.
    """
    if not payload.confirm:
        raise HTTPException(status_code=400, detail="Explicit approval confirmation is required.")

    draft = db.get(ScriptDraft, draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Script draft not found")
    project = db.get(Project, draft.project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    draft.approval_status = "approved"
    draft.approved_script = draft.revised_script
    draft.approved_at = datetime.now(timezone.utc)

    project.script_text = draft.approved_script
    project.script_approved = True
    project.approved_script_version_id = draft.version_id
    project.input_mode = draft.input_mode
    project.content_type = draft.content_type
    project.status = "script_approved"
    project.script_quality_report_json = json.dumps(
        build_script_quality_report(
            draft.approved_script,
            content_type=draft.content_type,
            target_duration_seconds=project.target_duration_seconds,
        ),
        ensure_ascii=False,
    )

    if project.story_handoff_json:
        try:
            handoff = json.loads(project.story_handoff_json)
            bible = build_production_bible(
                handoff,
                content_type=draft.content_type,
                version_id=f"bible_{draft.version_id}",
            )
            project.production_bible_json = json.dumps(bible, ensure_ascii=False)
        except Exception:
            pass

    if draft.orchestration_job_id is not None:
        job = db.get(OrchestrationJob, draft.orchestration_job_id)
        if job and job.project_id == project.id:
            job.approved_script_version_id = draft.version_id
            job.script_draft_id = draft.id

    db.commit()
    db.refresh(draft)
    return agent1_intake_service.draft_to_dict(draft, project.id)


@router.post("/projects/{project_id}/start-production")
async def start_production_from_approved_script(
    project_id: int,
    db: Session = Depends(get_db),
) -> dict:
    """
    Explicitly start the downstream production pipeline using the approved ScriptDraft.
    - Prevents duplicate runs (HTTP 409 if already running).
    - Requires project.script_approved=True and valid approved version_id (HTTP 403/400).
    - Mode B ('my_own_script'): skips Topic Research & Script Rewrite -> starts directly at Agent 3!
    - Mode A ('topic'): runs full Agents 1 -> 2 -> 3 -> 4 -> 5 -> 6 pipeline.
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.script_approved or not project.approved_script_version_id:
        raise HTTPException(
            status_code=403,
            detail="Script must be explicitly approved before starting production.",
        )

    draft = db.scalar(
        select(ScriptDraft).where(
            ScriptDraft.project_id == project_id,
            ScriptDraft.version_id == project.approved_script_version_id,
            ScriptDraft.approval_status == "approved",
        )
    )
    if draft is None:
        raise HTTPException(
            status_code=400,
            detail=f"Approved script version '{project.approved_script_version_id}' not found.",
        )

    active = db.scalar(
        select(OrchestrationJob).where(
            OrchestrationJob.project_id == project_id,
            OrchestrationJob.status == "running",
        )
    )
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Production pipeline job #{active.id} is already running for Project #{project_id}.",
        )

    if draft.input_mode == "my_own_script":
        job_read = await master_orchestrator.start_from_approved_script(project, draft, db)
    else:
        from app.schemas import OrchestrateRequest

        job_read = await master_orchestrator.start_pipeline(
            OrchestrateRequest(
                project_id=project.id,
                topic=project.topic or draft.original_input[:200],
                title=project.title,
                language=project.language or "hindi",
                platform_target=project.platform_target or "youtube_shorts",
                target_duration_seconds=project.target_duration_seconds or 60,
                audio_mode=project.audio_mode or "narrator",
            ),
            db,
        )
    return job_read.model_dump()
