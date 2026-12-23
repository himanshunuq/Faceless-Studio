import shutil
import subprocess
from pathlib import Path

from app.config import settings
from app.models import Asset, ExportJob, Project, Scene
from app.schemas import QaCheckItem, QaReportResponse


def _check_black_frames(export_job: ExportJob | None) -> QaCheckItem:
    if not export_job or not export_job.output_file_path:
        return QaCheckItem(
            key="black_frames",
            label="Black Frames Check",
            status="warn",
            detail="No rendered MP4 yet. Render in Video Assembly to scan for black frames.",
        )
    if shutil.which("ffmpeg") is None:
        return QaCheckItem(
            key="black_frames",
            label="Black Frames Check",
            status="warn",
            detail="FFmpeg not installed; blackdetect scan skipped until FFmpeg is available.",
        )
    rel = export_job.output_file_path.removeprefix("/media/")
    disk_path = (settings.media_root_path / rel).resolve()
    if not disk_path.is_file():
        return QaCheckItem(
            key="black_frames",
            label="Black Frames Check",
            status="warn",
            detail="Rendered MP4 file not found on disk.",
        )
    proc = subprocess.run(
        ["ffmpeg", "-i", str(disk_path), "-vf", "blackdetect=d=0.5:pix_th=0.10", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    if "black_start:" in proc.stderr:
        return QaCheckItem(
            key="black_frames",
            label="Black Frames Check",
            status="warn",
            detail="Potential black frames detected (>=0.5s). Preview the video carefully before approving.",
        )
    return QaCheckItem(
        key="black_frames",
        label="Black Frames Check",
        status="pass",
        detail="No extended black frames detected in rendered MP4.",
    )


def run_project_qa(
    project: Project,
    scenes: list[Scene],
    assets: list[Asset],
    latest_export: ExportJob | None,
) -> QaReportResponse:
    """Run automated pre-export & pre-publish quality checks for a project."""
    checks: list[QaCheckItem] = []

    # 1. Missing scenes
    if not scenes:
        checks.append(
            QaCheckItem(
                key="missing_scenes",
                label="Missing Scenes",
                status="fail",
                detail="Project has 0 storyboard scenes.",
            )
        )
    else:
        missing_visuals = [
            sc.order_index
            for sc in scenes
            if not any(
                a.scene_id == sc.id and a.asset_type in ("video_clip", "image")
                for a in assets
            )
        ]
        if missing_visuals:
            checks.append(
                QaCheckItem(
                    key="missing_scenes",
                    label="Missing Scenes / Visuals",
                    status="fail",
                    detail=f"Scene(s) {missing_visuals} are missing both video clips and images.",
                )
            )
        else:
            checks.append(
                QaCheckItem(
                    key="missing_scenes",
                    label="Missing Scenes / Visuals",
                    status="pass",
                    detail=f"All {len(scenes)} scenes have visual assets attached.",
                )
            )

    # 2. Scene order
    orders = [sc.order_index for sc in scenes]
    expected = list(range(1, len(scenes) + 1))
    if scenes and orders != expected:
        checks.append(
            QaCheckItem(
                key="scene_order",
                label="Scene Order",
                status="warn",
                detail=f"Scene order indices {orders} do not match sequential 1..{len(scenes)}.",
            )
        )
    else:
        checks.append(
            QaCheckItem(
                key="scene_order",
                label="Scene Order",
                status="pass",
                detail="Scenes are ordered sequentially without gaps." if scenes else "No scenes to order.",
            )
        )

    # 3. Missing audio & sync
    vo_count = sum(1 for a in assets if a.asset_type == "voiceover")
    if vo_count == 0:
        checks.append(
            QaCheckItem(
                key="missing_audio",
                label="Missing Audio (Voiceover)",
                status="fail",
                detail="No Hindi/English voiceover audio file imported yet.",
            )
        )
    else:
        checks.append(
            QaCheckItem(
                key="missing_audio",
                label="Missing Audio (Voiceover)",
                status="pass",
                detail=f"{vo_count} voiceover track(s) imported.",
            )
        )

    total_duration = sum(sc.duration_seconds for sc in scenes)
    checks.append(
        QaCheckItem(
            key="audio_sync",
            label="Audio Synchronization",
            status="pass" if vo_count > 0 and total_duration > 0 else "warn",
            detail=f"Timeline duration is {total_duration}s across {len(scenes)} scenes. Verify voiceover pacing in preview.",
        )
    )

    # 4. Subtitle accuracy
    empty_narrations = [sc.order_index for sc in scenes if not sc.narration_text.strip()]
    if not scenes or empty_narrations:
        checks.append(
            QaCheckItem(
                key="subtitle_accuracy",
                label="Subtitle Accuracy",
                status="warn",
                detail=(
                    f"Scene(s) {empty_narrations} have empty narration text for SRT captions."
                    if empty_narrations
                    else "No scenes available for subtitles."
                ),
            )
        )
    else:
        checks.append(
            QaCheckItem(
                key="subtitle_accuracy",
                label="Subtitle Accuracy",
                status="pass",
                detail="All scenes have narration text ready for SRT captions.",
            )
        )

    # 5. Video resolution (vertical 9:16)
    is_vertical = project.target_resolution in ("1080x1920", "720x1280")
    checks.append(
        QaCheckItem(
            key="video_resolution",
            label="Vertical 9:16 Resolution",
            status="pass" if is_vertical else "warn",
            detail=f"Target output is {project.target_resolution} @ {project.target_fps}fps.",
        )
    )

    # 6. Black frames
    checks.append(_check_black_frames(latest_export))

    overall_ready = all(c.status != "fail" for c in checks)
    return QaReportResponse(project_id=project.id, overall_ready=overall_ready, checks=checks)
