from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, BulkVideoJob, ExportJob, Project, Scene
from app.schemas import ExportJobRead, ExportRequest, FfmpegStatusResponse
from app.services.ffmpeg_assembler import build_srt_content, check_ffmpeg
from app.services.openshot_assembler import check_openshot, export_with_openshot

router = APIRouter(prefix="/api/exports", tags=["phase4-exports"])


@router.get("/ffmpeg-status", response_model=FfmpegStatusResponse)
def get_ffmpeg_status() -> FfmpegStatusResponse:
    installed, binary_path = check_ffmpeg()
    return FfmpegStatusResponse(
        installed=installed,
        binary_path=binary_path,
        install_hint="Install FFmpeg on macOS with: brew install ffmpeg" if not installed else "FFmpeg is ready.",
    )


@router.get("/openshot-status")
def get_openshot_status() -> dict[str, object]:
    installed, detail = check_openshot()
    return {
        "installed": installed,
        "detail": detail,
        "osp_project_export": True,
        "repo": "https://github.com/OpenShot/openshot-qt.git",
    }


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

    job_status, out_path, srt_path, osp_path, cmd_str, err_msg, probe_meta = export_with_openshot(
        project_id=project_id,
        project_title=project.title,
        scenes=scenes,
        assets=assets,
        bulk_video_job=latest_video_job,
        resolution=payload.resolution,
        fps=payload.fps,
        include_subtitles=payload.include_subtitles,
        bgm_volume=payload.bgm_volume,
        use_images_as_fallback=payload.use_images_as_fallback,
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
        openshot_project_path=osp_path,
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


@router.delete("/{export_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_export_job(export_id: int, db: Session = Depends(get_db)) -> None:
    job = db.get(ExportJob, export_id)
    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")
    db.delete(job)
    db.commit()
