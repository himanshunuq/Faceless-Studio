from pathlib import Path
import shlex
import shutil
import subprocess
import uuid

from app.config import settings
from app.models import Asset, Scene


def check_ffmpeg() -> tuple[bool, str]:
    """Return (is_installed, binary_path)."""
    path = shutil.which("ffmpeg")
    return (path is not None, path or "")


def _format_srt_time(seconds: float) -> str:
    ms = int(round((seconds - int(seconds)) * 1000))
    total_sec = int(seconds)
    hrs = total_sec // 3600
    mins = (total_sec % 3600) // 60
    secs = total_sec % 60
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def build_srt_content(scenes: list[Scene]) -> str:
    """Generate an SRT subtitle file from ordered scenes and their durations."""
    blocks: list[str] = []
    cursor = 0.0
    idx = 1
    for scene in scenes:
        dur = max(1.0, float(scene.duration_seconds))
        text = scene.narration_text.strip()
        if text:
            start_ts = _format_srt_time(cursor)
            end_ts = _format_srt_time(cursor + dur)
            blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{text}\n")
            idx += 1
        cursor += dur
    return "\n".join(blocks)


def _resolve_media_disk_path(relative_url_path: str) -> Path | None:
    if not relative_url_path.startswith("/media/"):
        return None
    rel = relative_url_path.removeprefix("/media/")
    candidate = (settings.media_root_path / rel).resolve()
    if settings.media_root_path in candidate.parents and candidate.is_file():
        return candidate
    return None


def _parse_resolution(resolution: str) -> tuple[int, int]:
    parts = resolution.lower().split("x")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        return int(parts[0]), int(parts[1])
    return 1080, 1920


def assemble_project_video(
    project_id: int,
    scenes: list[Scene],
    assets: list[Asset],
    resolution: str,
    fps: int,
    include_subtitles: bool,
    bgm_volume: float,
    use_images_as_fallback: bool,
) -> tuple[str, str, str, str, str]:
    """
    Build SRT + FFmpeg command and run FFmpeg if installed.
    Returns (status, output_rel_path, subtitle_rel_path, ffmpeg_cmd_str, error_message).
    """
    export_dir = settings.media_root_path / f"project_{project_id}" / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    job_tag = uuid.uuid4().hex[:8]

    # 1. Always write SRT subtitles
    srt_name = f"subtitles_{job_tag}.srt"
    srt_disk = export_dir / srt_name
    srt_disk.write_text(build_srt_content(scenes), encoding="utf-8")
    srt_rel = f"/media/project_{project_id}/exports/{srt_name}"

    # 2. Gather visual inputs in scene order
    visual_inputs: list[tuple[Path, float, bool]] = []  # (path, duration, is_image)
    missing_scenes: list[int] = []
    for sc in scenes:
        clip = next((a for a in assets if a.scene_id == sc.id and a.asset_type == "video_clip"), None)
        if clip:
            p = _resolve_media_disk_path(clip.file_path)
            if p:
                visual_inputs.append((p, float(sc.duration_seconds), False))
                continue
        if use_images_as_fallback:
            img = next((a for a in assets if a.scene_id == sc.id and a.asset_type == "image"), None)
            if img:
                p = _resolve_media_disk_path(img.file_path)
                if p:
                    visual_inputs.append((p, float(sc.duration_seconds), True))
                    continue
        missing_scenes.append(sc.order_index)

    if missing_scenes:
        return (
            "failed",
            "",
            srt_rel,
            "",
            f"Missing video clips (or fallback images) for scene(s): {missing_scenes}",
        )

    width, height = _parse_resolution(resolution)
    out_name = f"export_{job_tag}_{width}x{height}_{fps}fps.mp4"
    out_disk = export_dir / out_name
    out_rel = f"/media/project_{project_id}/exports/{out_name}"

    # 3. Build FFmpeg command
    cmd: list[str] = ["ffmpeg", "-y"]
    filter_parts: list[str] = []
    concat_inputs: list[str] = []

    for idx, (path, dur, is_image) in enumerate(visual_inputs):
        if is_image:
            cmd.extend(["-loop", "1", "-t", str(dur), "-i", str(path)])
        else:
            cmd.extend(["-t", str(dur), "-i", str(path)])
        filter_parts.append(
            f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}[v{idx}]"
        )
        concat_inputs.append(f"[v{idx}]")

    n_vis = len(visual_inputs)
    concat_chain = "".join(concat_inputs) + f"concat=n={n_vis}:v=1:a=0[vbase]"
    filter_parts.append(concat_chain)

    if include_subtitles and srt_disk.stat().st_size > 0:
        escaped_srt = str(srt_disk).replace(":", "\\:")
        filter_parts.append(
            f"[vbase]subtitles='{escaped_srt}':force_style='FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Alignment=2'[vout]"
        )
        video_map = "[vout]"
    else:
        video_map = "[vbase]"

    # Audio: project voiceover or first scene voiceover + optional BGM
    vo_assets = [a for a in assets if a.asset_type == "voiceover"]
    bgm_asset = next((a for a in assets if a.asset_type == "music"), None)
    audio_idx = n_vis
    audio_labels: list[str] = []

    if vo_assets:
        vo_path = _resolve_media_disk_path(vo_assets[0].file_path)
        if vo_path:
            cmd.extend(["-i", str(vo_path)])
            filter_parts.append(f"[{audio_idx}:a]aresample=44100[vo]")
            audio_labels.append("[vo]")
            audio_idx += 1

    if bgm_asset:
        bgm_path = _resolve_media_disk_path(bgm_asset.file_path)
        if bgm_path:
            cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
            filter_parts.append(f"[{audio_idx}:a]volume={bgm_volume},aresample=44100[bgm]")
            audio_labels.append("[bgm]")
            audio_idx += 1

    if len(audio_labels) == 2:
        filter_parts.append(f"{audio_labels[0]}{audio_labels[1]}amix=inputs=2:duration=first:dropout_transition=2[aout]")
        audio_map = "[aout]"
    elif len(audio_labels) == 1:
        audio_map = audio_labels[0]
    else:
        audio_map = ""

    cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", video_map])
    if audio_map:
        cmd.extend(["-map", audio_map, "-c:a", "aac", "-b:a", "192k"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(out_disk)])

    cmd_str = " ".join(shlex.quote(part) for part in cmd)

    installed, _ = check_ffmpeg()
    if not installed:
        return (
            "failed",
            "",
            srt_rel,
            cmd_str,
            "FFmpeg binary not found on PATH. Install with `brew install ffmpeg` to render MP4.",
        )

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return (
            "failed",
            "",
            srt_rel,
            cmd_str,
            f"FFmpeg failed (exit {proc.returncode}): {proc.stderr[-500:]}",
        )

    return ("completed", out_rel, srt_rel, cmd_str, "")
