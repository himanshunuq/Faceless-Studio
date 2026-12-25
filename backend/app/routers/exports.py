from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, BulkVideoJob, ExportJob, Project, Scene
from app.schemas import ExportJobRead, ExportRequest, FfmpegStatusResponse
from app.services.ffmpeg_assembler import _resolve_media_disk_path, assemble_project_video, build_srt_content, check_ffmpeg
from app.services.video_generation.claude_editor_client import (
    DEFAULT_CLAUDE_CHAT_URL,
    ClaudeEditorClient,
    build_claude_editor_prompt,
    collect_project_clip_files,
)
import json
from app.config import settings


class ClaudeAssembleRequest(BaseModel):
    claude_chat_url: str = DEFAULT_CLAUDE_CHAT_URL
    timeout_seconds: int = 360
    download_existing_only: bool = False

router = APIRouter(prefix="/api/exports", tags=["phase4-exports"])


@router.get("/ffmpeg-status", response_model=FfmpegStatusResponse)
def get_ffmpeg_status() -> FfmpegStatusResponse:
    installed, binary_path = check_ffmpeg()
    return FfmpegStatusResponse(
        installed=installed,
        binary_path=binary_path,
        install_hint="Install FFmpeg on macOS with: brew install ffmpeg" if not installed else "FFmpeg is ready.",
    )


@router.get("", response_model=list[ExportJobRead])
def list_exports(project_id: int | None = None, db: Session = Depends(get_db)) -> list[ExportJob]:
    stmt = select(ExportJob).order_by(ExportJob.created_at.desc())
    if project_id is not None:
        stmt = stmt.where(ExportJob.project_id == project_id)
    return list(db.scalars(stmt).all())


@router.get("/projects/{project_id}/subtitles.srt", response_class=PlainTextResponse)
def preview_subtitles_srt(project_id: int, db: Session = Depends(get_db)) -> str:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    return build_srt_content(scenes)


@router.post("/projects/{project_id}/render", response_model=ExportJobRead, status_code=status.HTTP_201_CREATED)
def render_project_video(
    project_id: int,
    payload: ExportRequest,
    db: Session = Depends(get_db),
) -> ExportJob:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    if not scenes:
        raise HTTPException(status_code=400, detail="Project has no scenes to assemble.")

    assets = list(db.scalars(select(Asset).where(Asset.project_id == project_id)).all())
    latest_video_job = db.scalars(
        select(BulkVideoJob)
        .where(BulkVideoJob.project_id == project_id)
        .order_by(BulkVideoJob.created_at.desc())
    ).first()

    # Auto-link BulkVideoJob clips if Scene has no video_clip Asset yet
    effective_assets = list(assets)
    if latest_video_job:
        media_root = settings.media_root_path.resolve()
        try:
            v_states = json.loads(latest_video_job.scenes_state_json or "[]")
        except json.JSONDecodeError:
            v_states = []
        v_map = {}
        for item in v_states:
            s_num = item.get("scene_number")
            ref = (item.get("video_url") or item.get("local_video_path") or "").strip()
            if s_num and ref:
                p = _resolve_media_disk_path(ref) if ref.startswith("/media/") else None
                if p and p.is_file() and p.resolve().is_relative_to(media_root):
                    v_map[int(s_num)] = p
        for sc in scenes:
            has_clip = any(a.scene_id == sc.id and a.asset_type == "video_clip" for a in effective_assets)
            if not has_clip and sc.order_index in v_map:
                p = v_map[sc.order_index]
                rel_url = f"/media/{p.resolve().relative_to(media_root).as_posix()}"
                effective_assets.append(
                    Asset(
                        project_id=project_id,
                        scene_id=sc.id,
                        asset_type="video_clip",
                        source_tool="Google Flow",
                        file_name=p.name,
                        file_path=rel_url,
                        mime_type="video/mp4",
                        file_size_bytes=p.stat().st_size if p.is_file() else 0,
                        notes="Auto-linked from BulkVideoJob for final export",
                    )
                )

    job_status, out_path, srt_path, cmd_str, err_msg, probe_meta = assemble_project_video(
        project_id=project_id,
        scenes=scenes,
        assets=effective_assets,
        resolution=payload.resolution,
        fps=payload.fps,
        include_subtitles=payload.include_subtitles,
        bgm_volume=payload.bgm_volume,
        use_images_as_fallback=payload.use_images_as_fallback,
        audio_mode=payload.audio_mode,
        include_subscribe_overlay=payload.include_subscribe_overlay,
    )

    job = ExportJob(
        project_id=project_id,
        status=job_status,
        resolution=payload.resolution,
        fps=payload.fps,
        include_subtitles=payload.include_subtitles,
        bgm_volume=str(payload.bgm_volume),
        output_file_path=out_path,
        subtitle_file_path=srt_path,
        ffmpeg_command=cmd_str,
        verified_duration_seconds=probe_meta.get("verified_duration_seconds", 0.0),
        verified_resolution=probe_meta.get("verified_resolution", ""),
        has_audio_stream=probe_meta.get("has_audio_stream", False),
        error_message=err_msg,
    )
    db.add(job)
    if job_status == "completed":
        project.status = "exported"
    db.commit()
    db.refresh(job)
    return job


def _get_project_clips_from_db(db: Session, project_id: int) -> list:
    latest_video_job = db.scalars(
        select(BulkVideoJob)
        .where(BulkVideoJob.project_id == project_id)
        .order_by(BulkVideoJob.created_at.desc())
    ).first()
    story_slug = latest_video_job.story_slug if latest_video_job else ""
    scene_paths: list[str] = []
    if latest_video_job:
        try:
            for item in json.loads(latest_video_job.scenes_state_json or "[]"):
                ref = (item.get("local_video_path") or item.get("video_url") or "").strip()
                if ref:
                    scene_paths.append(ref)
        except json.JSONDecodeError:
            pass
    return collect_project_clip_files(project_id, story_slug=story_slug, scene_paths=scene_paths)


@router.get("/projects/{project_id}/claude-prompt")
def preview_claude_editor_prompt(project_id: int, db: Session = Depends(get_db)) -> dict:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    clip_files = _get_project_clips_from_db(db, project_id)
    scene_dicts = [
        {
            "order_index": s.order_index,
            "story_phase": s.story_phase,
            "title": s.title,
            "duration_seconds": s.duration_seconds,
            "speaker": s.speaker,
            "dialogue_hindi": s.dialogue_hindi,
            "narration_text": s.narration_text,
        }
        for s in scenes
    ]
    return {
        "project_id": project_id,
        "claude_chat_url": DEFAULT_CLAUDE_CHAT_URL,
        "clip_files": [p.name for p in clip_files],
        "prompt": build_claude_editor_prompt(
            project_title=project.title,
            script_text=project.script_text or "",
            scenes=scene_dicts,
            clip_files=clip_files,
            language=project.language or "hi",
        ),
    }


@router.post("/projects/{project_id}/claude-assemble", response_model=ExportJobRead, status_code=status.HTTP_201_CREATED)
async def claude_assemble_project_video(
    project_id: int,
    payload: ClaudeAssembleRequest,
    db: Session = Depends(get_db),
) -> ExportJob:
    """Agent 7: Upload Agent 5 clips to Claude.ai chat, submit cinematic editing prompt, and download final MP4."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = list(
        db.scalars(
            select(Scene).where(Scene.project_id == project_id).order_by(Scene.order_index.asc())
        ).all()
    )
    clip_files = _get_project_clips_from_db(db, project_id)
    scene_dicts = [
        {
            "order_index": s.order_index,
            "story_phase": s.story_phase,
            "title": s.title,
            "duration_seconds": s.duration_seconds,
            "speaker": s.speaker,
            "dialogue_hindi": s.dialogue_hindi,
            "narration_text": s.narration_text,
        }
        for s in scenes
    ]

    client = ClaudeEditorClient()
    try:
        res = await client.assemble_and_download(
            project_id=project_id,
            project_title=project.title,
            script_text=project.script_text or "",
            scenes=scene_dicts,
            clip_files=clip_files,
            language=project.language or "hi",
            claude_chat_url=payload.claude_chat_url,
            timeout_seconds=payload.timeout_seconds,
            download_existing_only=payload.download_existing_only,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    job = ExportJob(
        project_id=project_id,
        status="completed",
        resolution=res.verified_resolution or "1080x1920",
        fps=30,
        include_subtitles=False,
        bgm_volume="0.2",
        output_file_path=res.output_file_path,
        subtitle_file_path="",
        ffmpeg_command=f"claude_ai:{res.claude_chat_url} ({res.artifact_name})",
        verified_duration_seconds=res.verified_duration_seconds,
        verified_resolution=res.verified_resolution,
        has_audio_stream=res.has_audio_stream,
        error_message="",
    )
    db.add(job)
    project.status = "exported"
    db.commit()
    db.refresh(job)
    return job


@router.delete("/{export_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_export_job(export_id: int, db: Session = Depends(get_db)) -> None:
    job = db.get(ExportJob, export_id)
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")
    db.delete(job)
    db.commit()
