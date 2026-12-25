"""Lightweight Visual Production Supervisor API (Option A).

All endpoints are read-only / credit-safe analysis endpoints.
They never call Meta AI or Google Flow or spend generation credits.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BulkImageJob, BulkVideoJob, Project
from app.services.agents.visual_supervisor import (
    create_scene_context_snapshot,
    diagnose_generation_failure,
    supervise_image_prompt,
    supervise_video_prompt,
    sync_bulk_job_completion_status,
)

router = APIRouter(prefix="/api/supervisor", tags=["visual-supervisor"])


class ImagePromptReviewRequest(BaseModel):
    image_prompt: str
    story_title: str = ""
    scene_number: int = 1
    project_id: int | None = None
    characters: list[str] = Field(default_factory=list)
    environment: str = ""


class VideoPromptReviewRequest(BaseModel):
    video_prompt: str
    image_prompt: str = ""
    scene_number: int = 1
    duration_seconds: float = 6.0
    project_id: int | None = None
    characters: list[str] = Field(default_factory=list)
    environment: str = ""


class FailureDiagnosisRequest(BaseModel):
    scene_number: int = 1
    error_message: str
    image_prompt: str = ""
    video_prompt: str = ""
    image_exists: bool = True


@router.post("/review-image-prompt")
def review_image_prompt(payload: ImagePromptReviewRequest) -> dict[str, Any]:
    ctx = None
    if payload.project_id is not None:
        ctx = create_scene_context_snapshot(
            project_id=payload.project_id,
            scene_number=payload.scene_number,
            characters=payload.characters,
            environment=payload.environment,
        )
    return supervise_image_prompt(
        image_prompt=payload.image_prompt,
        story_title=payload.story_title,
        scene_number=payload.scene_number,
        context_snapshot=ctx,
    )


@router.post("/review-video-prompt")
def review_video_prompt(payload: VideoPromptReviewRequest) -> dict[str, Any]:
    ctx = None
    if payload.project_id is not None:
        ctx = create_scene_context_snapshot(
            project_id=payload.project_id,
            scene_number=payload.scene_number,
            characters=payload.characters,
            environment=payload.environment,
        )
    return supervise_video_prompt(
        video_prompt=payload.video_prompt,
        image_prompt=payload.image_prompt,
        scene_number=payload.scene_number,
        duration_seconds=payload.duration_seconds,
        context_snapshot=ctx,
    )


@router.post("/diagnose-failure")
def diagnose_failure(payload: FailureDiagnosisRequest) -> dict[str, Any]:
    return diagnose_generation_failure(
        scene_number=payload.scene_number,
        error_message=payload.error_message,
        image_prompt=payload.image_prompt,
        video_prompt=payload.video_prompt,
        image_exists=payload.image_exists,
    )


@router.get("/projects/{project_id}/summary")
def get_project_supervisor_summary(
    project_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail=f"Project {project_id} not found")

    img_job = (
        db.query(BulkImageJob)
        .filter(BulkImageJob.project_id == project_id)
        .order_by(BulkImageJob.updated_at.desc())
        .first()
    )
    vid_job = (
        db.query(BulkVideoJob)
        .filter(BulkVideoJob.project_id == project_id)
        .order_by(BulkVideoJob.updated_at.desc())
        .first()
    )

    img_scenes: list[dict[str, Any]] = json.loads(img_job.scenes_state_json or "[]") if img_job else []
    vid_scenes: list[dict[str, Any]] = json.loads(vid_job.scenes_state_json or "[]") if vid_job else []

    img_prompt_map = {int(s.get("scene_number", 0)): str(s.get("image_prompt") or s.get("prompt") or "") for s in img_scenes}
    vid_by_num = {int(s.get("scene_number", 0)): s for s in vid_scenes}

    image_stats = {"reviewed": 0, "passed": 0, "needs_revision": 0, "failed_validation": 0}
    video_stats = {"reviewed": 0, "passed": 0, "needs_revision": 0, "failed_validation": 0}
    failure_counts: dict[str, int] = {}
    scenes_report: list[dict[str, Any]] = []

    all_nums = sorted(set(img_prompt_map.keys()) | set(vid_by_num.keys()))
    for num in all_nums:
        img_prompt = img_prompt_map.get(num, "")
        vid_scene = vid_by_num.get(num, {})
        vid_prompt = str(vid_scene.get("animation_prompt") or vid_scene.get("video_prompt") or "")
        vid_status = str(vid_scene.get("status") or "pending")
        vid_error = str(vid_scene.get("error") or vid_scene.get("error_message") or "")

        img_review = supervise_image_prompt(
            image_prompt=img_prompt,
            story_title=project.title or "",
            scene_number=num,
        ) if img_prompt else None
        if img_review:
            image_stats["reviewed"] += 1
            image_stats[img_review["status"]] += 1

        vid_review = supervise_video_prompt(
            video_prompt=vid_prompt,
            image_prompt=img_prompt,
            scene_number=num,
        ) if vid_prompt else None
        if vid_review:
            video_stats["reviewed"] += 1
            video_stats[vid_review["status"]] += 1

        diagnosis = None
        if vid_status in {"failed", "blocked", "paused"} and vid_error:
            diagnosis = diagnose_generation_failure(
                scene_number=num,
                error_message=vid_error,
                image_prompt=img_prompt,
                video_prompt=vid_prompt,
                image_exists=bool(img_prompt),
            )
            cls = diagnosis["failure_class"]
            failure_counts[cls] = failure_counts.get(cls, 0) + 1

        if (
            (img_review and img_review["status"] != "passed")
            or (vid_review and vid_review["status"] != "passed")
            or diagnosis is not None
        ):
            scenes_report.append(
                {
                    "scene_number": num,
                    "video_status": vid_status,
                    "image_status": img_review["status"] if img_review else "not_reviewed",
                    "video_prompt_status": vid_review["status"] if vid_review else "not_reviewed",
                    "image_issues": img_review["issues"] if img_review else [],
                    "video_issues": vid_review["issues"] if vid_review else [],
                    "revised_image_prompt": img_review["revised_prompt"] if img_review and img_review["revision_needed"] else None,
                    "revised_video_prompt": vid_review["revised_prompt"] if vid_review and vid_review["revision_needed"] else None,
                    "diagnosis": diagnosis,
                }
            )

    vid_sync_status, vid_would_flip = (
        sync_bulk_job_completion_status(vid_job.status, vid_scenes) if vid_job else ("none", False)
    )
    img_sync_status, img_would_flip = (
        sync_bulk_job_completion_status(img_job.status, img_scenes) if img_job else ("none", False)
    )

    return {
        "project_id": project_id,
        "project_title": project.title,
        "image_job_status": img_job.status if img_job else None,
        "video_job_status": vid_job.status if vid_job else None,
        "job_sync_needed": vid_would_flip or img_would_flip,
        "suggested_statuses": {
            "image_job": img_sync_status if img_job else None,
            "video_job": vid_sync_status if vid_job else None,
        },
        "image_prompt_review": image_stats,
        "video_prompt_review": video_stats,
        "failure_counts": failure_counts,
        "attention_scenes": scenes_report,
        "credits_consumed": 0,
    }
