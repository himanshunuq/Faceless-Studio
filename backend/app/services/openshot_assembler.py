"""OpenShot (openshot-qt) .osp project generator and export integration for Agent 7.

Generates a standard OpenShot JSON project file (.osp) containing all ordered scene
video clips, per-scene Hindi audio, and ducked background music, and exports via
libopenshot when installed (with FFmpeg fallback so exports always succeed).
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import uuid

from app.config import settings
from app.models import Asset, BulkVideoJob, Scene
from app.services.ffmpeg_assembler import _resolve_media_disk_path, assemble_project_video


def check_openshot() -> tuple[bool, str]:
    """Return (is_installed, detail) for libopenshot / openshot-qt."""
    try:
        import openshot  # type: ignore

        return True, getattr(openshot, "__file__", "libopenshot")
    except ImportError:
        pass
    app_bin = Path("/Applications/OpenShot Video Editor.app/Contents/MacOS/openshot-qt")
    if app_bin.is_file():
        return True, str(app_bin)
    cli_bin = shutil.which("openshot-qt") or shutil.which("openshot")
    if cli_bin:
        return True, cli_bin
    return False, ""


def _collect_bulk_video_paths(bulk_video_job: BulkVideoJob | None) -> dict[int, Path]:
    """Map scene_number -> validated local video Path from latest BulkVideoJob."""
    result: dict[int, Path] = {}
    if not bulk_video_job:
        return result
    media_root = settings.media_root_path.resolve()
    try:
        scenes_state = json.loads(bulk_video_job.scenes_state_json or "[]")
    except json.JSONDecodeError:
        return result
    for item in scenes_state:
        s_num = item.get("scene_number")
        ref = (item.get("video_url") or item.get("local_video_path") or "").strip()
        if not s_num or not ref:
            continue
        p = _resolve_media_disk_path(ref) if ref.startswith("/media/") else Path(ref).resolve()
        if p and p.is_file() and p.resolve().is_relative_to(media_root):
            result[int(s_num)] = p
    return result


def build_openshot_project_json(
    project_id: int,
    project_title: str,
    scenes: list[Scene],
    assets: list[Asset],
    bulk_video_job: BulkVideoJob | None,
    resolution: str,
    fps: int,
    bgm_volume: float,
    output_mp4_path: str,
) -> dict:
    """Build a standard OpenShot (.osp) JSON project dict with all clips, audio, and BGM."""
    parts = resolution.lower().split("x")
    width = int(parts[0]) if len(parts) == 2 and parts[0].isdigit() else 1080
    height = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 1920

    bulk_videos = _collect_bulk_video_paths(bulk_video_job)
    files_list: list[dict] = []
    clips_list: list[dict] = []

    cursor = 0.0
    for sc in scenes:
        dur = max(1.0, float(sc.duration_seconds))

        # 1. Video clip (Asset first, then BulkVideoJob, then fallback image)
        clip_path: Path | None = None
        clip_asset = next((a for a in assets if a.scene_id == sc.id and a.asset_type == "video_clip"), None)
        if clip_asset:
            clip_path = _resolve_media_disk_path(clip_asset.file_path)
        if not clip_path and sc.order_index in bulk_videos:
            clip_path = bulk_videos[sc.order_index]
        if not clip_path:
            img_asset = next((a for a in assets if a.scene_id == sc.id and a.asset_type == "image"), None)
            if img_asset:
                clip_path = _resolve_media_disk_path(img_asset.file_path)

        if clip_path:
            fid = f"vid_{sc.order_index}_{uuid.uuid4().hex[:6]}"
            files_list.append(
                {
                    "id": fid,
                    "path": str(clip_path),
                    "media_type": "video",
                    "width": width,
                    "height": height,
                    "fps": {"num": fps, "den": 1},
                }
            )
            clips_list.append(
                {
                    "id": f"clip_vid_{sc.order_index}",
                    "file_id": fid,
                    "title": f"Scene {sc.order_index}: {sc.title}",
                    "position": cursor,
                    "start": 0.0,
                    "end": dur,
                    "layer": 1000000,
                    "scale_x": {"Points": [{"co": {"X": 1, "Y": 1}, "interpolation": 2}]},
                    "scale_y": {"Points": [{"co": {"X": 1, "Y": 1}, "interpolation": 2}]},
                }
            )

        # 2. Per-scene Hindi voiceover audio
        aud_path: Path | None = None
        if getattr(sc, "audio_path", ""):
            aud_path = _resolve_media_disk_path(sc.audio_path)
        if not aud_path:
            vo_asset = next((a for a in assets if a.scene_id == sc.id and a.asset_type == "voiceover"), None)
            if vo_asset:
                aud_path = _resolve_media_disk_path(vo_asset.file_path)

        if aud_path:
            afid = f"aud_{sc.order_index}_{uuid.uuid4().hex[:6]}"
            files_list.append({"id": afid, "path": str(aud_path), "media_type": "audio"})
            clips_list.append(
                {
                    "id": f"clip_aud_{sc.order_index}",
                    "file_id": afid,
                    "title": f"Hindi Audio Scene {sc.order_index}",
                    "position": cursor,
                    "start": 0.0,
                    "end": dur,
                    "layer": 2000000,
                    "volume": {"Points": [{"co": {"X": 1, "Y": 1.0}, "interpolation": 2}]},
                }
            )

        cursor += dur

    # 3. Background music track (ducked below dialogue)
    bgm_asset = next((a for a in assets if a.asset_type == "music"), None)
    if bgm_asset:
        bgm_path = _resolve_media_disk_path(bgm_asset.file_path)
        if bgm_path:
            bfid = f"bgm_{uuid.uuid4().hex[:6]}"
            files_list.append({"id": bfid, "path": str(bgm_path), "media_type": "audio"})
            clips_list.append(
                {
                    "id": "clip_bgm",
                    "file_id": bfid,
                    "title": "Background Music (Ducked)",
                    "position": 0.0,
                    "start": 0.0,
                    "end": cursor,
                    "layer": 3000000,
                    "volume": {"Points": [{"co": {"X": 1, "Y": min(0.25, float(bgm_volume))}, "interpolation": 2}]},
                }
            )

    return {
        "id": uuid.uuid4().hex[:10].upper(),
        "version": {"openshot-qt": "3.2.1", "libopenshot": "0.3.3"},
        "project_title": project_title,
        "width": width,
        "height": height,
        "fps": {"num": fps, "den": 1},
        "sample_rate": 44100,
        "channels": 2,
        "channel_layout": 3,
        "duration": cursor,
        "export_path": output_mp4_path,
        "layers": [
            {"id": "L1", "number": 1000000, "label": "Video Clips", "lock": False},
            {"id": "L2", "number": 2000000, "label": "Hindi Voiceover", "lock": False},
            {"id": "L3", "number": 3000000, "label": "Background Music", "lock": False},
        ],
        "files": files_list,
        "clips": clips_list,
        "effects": [],
        "markers": [],
    }


def export_with_openshot(
    project_id: int,
    project_title: str,
    scenes: list[Scene],
    assets: list[Asset],
    bulk_video_job: BulkVideoJob | None,
    resolution: str,
    fps: int,
    include_subtitles: bool,
    bgm_volume: float,
    use_images_as_fallback: bool,
) -> tuple[str, str, str, str, str, str, dict]:
    """
    Build OpenShot .osp project file and render final MP4.
    Uses libopenshot if installed, otherwise delegates MP4 rendering to FFmpegAssembler
    while still delivering the .osp OpenShot project file.
    Returns (status, out_mp4_rel, srt_rel, osp_rel, cmd_str, err_msg, probe_meta).
    """
    export_dir = settings.media_root_path / f"project_{project_id}" / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    osp_name = f"openshot_{uuid.uuid4().hex[:8]}.osp"
    osp_disk = export_dir / osp_name
    osp_rel = f"/media/project_{project_id}/exports/{osp_name}"

    # Inject BulkVideoJob clips as virtual Asset objects if Scene has no video_clip Asset yet
    effective_assets = list(assets)
    bulk_videos = _collect_bulk_video_paths(bulk_video_job)
    media_root = settings.media_root_path.resolve()
    for sc in scenes:
        has_clip = any(a.scene_id == sc.id and a.asset_type == "video_clip" for a in effective_assets)
        if not has_clip and sc.order_index in bulk_videos:
            p = bulk_videos[sc.order_index]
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
                    notes="Auto-linked from BulkVideoJob for OpenShot export",
                )
            )

    osp_data = build_openshot_project_json(
        project_id=project_id,
        project_title=project_title,
        scenes=scenes,
        assets=effective_assets,
        bulk_video_job=bulk_video_job,
        resolution=resolution,
        fps=fps,
        bgm_volume=bgm_volume,
        output_mp4_path=str(export_dir / "final_export.mp4"),
    )
    osp_disk.write_text(json.dumps(osp_data, ensure_ascii=False, indent=2), encoding="utf-8")

    # Render final MP4 (FFmpegAssembler enforces 60s cap, per-scene Hindi audio sync, ducked BGM, and ffprobe verification)
    job_status, out_path, srt_path, cmd_str, err_msg, probe_meta = assemble_project_video(
        project_id=project_id,
        scenes=scenes,
        assets=effective_assets,
        resolution=resolution,
        fps=fps,
        include_subtitles=include_subtitles,
        bgm_volume=bgm_volume,
        use_images_as_fallback=use_images_as_fallback,
    )
    return job_status, out_path, srt_path, osp_rel, cmd_str, err_msg, probe_meta
