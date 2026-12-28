from pathlib import Path
import json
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
        text = (scene.dialogue_hindi or scene.narration_text or "").strip()
        if text:
            start_ts = _format_srt_time(cursor)
            end_ts = _format_srt_time(cursor + dur)
            blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{text}\n")
            idx += 1
        cursor += dur
    return "\n".join(blocks)


def probe_exported_video(video_path: Path) -> tuple[float, str, bool]:
    """Use ffprobe to verify real duration, resolution, and audio stream presence."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin or not video_path.is_file():
        return 0.0, "", False
    proc = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return 0.0, "", False
    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return 0.0, "", False
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    streams = info.get("streams") or []
    res = ""
    has_audio = False
    for st in streams:
        if st.get("codec_type") == "video" and st.get("width") and st.get("height"):
            res = f"{st['width']}x{st['height']}"
        elif st.get("codec_type") == "audio":
            has_audio = True
    return round(dur, 2), res, has_audio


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


def _detect_frozen_lead_in(video_path: Path, max_trim: float = 0.6) -> float:
    """Detect frozen lead-in frames at the start of a clip so they can be trimmed without cutting speech."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not video_path.is_file():
        return 0.0
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-v",
            "info",
            "-t",
            "1.0",
            "-i",
            str(video_path),
            "-vf",
            "freezedetect=n=-60dB:d=0.12",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    import re as _re

    m_start = _re.search(r"freeze_start:\s*([0-9.]+)", proc.stderr or "")
    m_dur = _re.search(r"freeze_duration:\s*([0-9.]+)", proc.stderr or "")
    if m_start and m_dur:
        f_start = float(m_start.group(1))
        f_dur = float(m_dur.group(1))
        if f_start <= 0.15 and f_dur > 0.12:
            return min(max_trim, round(f_dur, 2))
    return 0.0


def _has_drawtext_filter() -> bool:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False
    proc = subprocess.run([ffmpeg_bin, "-filters"], capture_output=True, text=True, check=False)
    return "drawtext" in (proc.stdout or "")


def _has_subtitles_filter() -> bool:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False
    proc = subprocess.run([ffmpeg_bin, "-filters"], capture_output=True, text=True, check=False)
    return any(
        line.split()[1] == "subtitles"
        for line in (proc.stdout or "").splitlines()
        if len(line.split()) >= 2
    )


def assemble_project_video(
    project_id: int,
    scenes: list[Scene],
    assets: list[Asset],
    resolution: str,
    fps: int,
    include_subtitles: bool,
    bgm_volume: float,
    use_images_as_fallback: bool,
    audio_mode: str = "narrator",
    include_subscribe_overlay: bool = True,
) -> tuple[str, str, str, str, str, dict]:
    """
    Build SRT + FFmpeg command, enforce 60s hard cap, sync per-scene Hindi audio + ducked BGM,
    run FFmpeg, and verify output via ffprobe.
    Returns (status, output_rel_path, subtitle_rel_path, ffmpeg_cmd_str, error_message, probe_meta).
    """
    export_dir = settings.media_root_path / f"project_{project_id}" / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    job_tag = uuid.uuid4().hex[:8]
    probe_meta: dict = {"verified_duration_seconds": 0.0, "verified_resolution": "", "has_audio_stream": False}

    # 1. Always write SRT subtitles
    srt_name = f"subtitles_{job_tag}.srt"
    srt_disk = export_dir / srt_name
    srt_disk.write_text(build_srt_content(scenes), encoding="utf-8")
    srt_rel = f"/media/project_{project_id}/exports/{srt_name}"

    total_duration = sum(max(1, int(sc.duration_seconds)) for sc in scenes)
    if total_duration > 60:
        return (
            "failed",
            "",
            srt_rel,
            "",
            f"Total duration {total_duration}s exceeds 60s YouTube Shorts hard maximum. Export blocked.",
            probe_meta,
        )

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
            probe_meta,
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
            trim_start = _detect_frozen_lead_in(path)
            if trim_start > 0:
                cmd.extend(["-ss", str(trim_start)])
            cmd.extend(["-t", str(dur), "-i", str(path)])
        filter_parts.append(
            f"[{idx}:v]scale={width}:{height}:flags=lanczos:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}[v{idx}]"
        )
        concat_inputs.append(f"[v{idx}]")

    n_vis = len(visual_inputs)
    concat_chain = "".join(concat_inputs) + f"concat=n={n_vis}:v=1:a=0[vbase]"
    filter_parts.append(concat_chain)

    cur_v = "[vbase]"
    if include_subtitles and srt_disk.stat().st_size > 0 and _has_subtitles_filter():
        escaped_srt = str(srt_disk).replace(":", "\\:")
        filter_parts.append(
            f"{cur_v}subtitles='{escaped_srt}':force_style='FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Alignment=2'[vsub]"
        )
        cur_v = "[vsub]"

    if include_subscribe_overlay and _has_drawtext_filter():
        sub_start = max(0.0, float(total_duration) - 4.0)
        filter_parts.append(
            f"{cur_v}drawtext=text='ऐसी ही कहानियों के लिए सब्सक्राइब करें!':"
            f"fontsize=38:fontcolor=white:box=1:boxcolor=0xDC2626@0.88:boxborderw=14:"
            f"x=(w-text_w)/2:y=h-220:enable='between(t,{sub_start},{total_duration})'[vout]"
        )
        cur_v = "[vout]"

    video_map = cur_v

    # Audio: prefer per-scene Hindi audio synced to each scene duration; fallback to project voiceover
    per_scene_audio: list[tuple[Path, float]] = []
    for sc in scenes:
        sc_audio = _resolve_media_disk_path(sc.audio_path) if getattr(sc, "audio_path", "") else None
        if not sc_audio:
            vo_sc = next((a for a in assets if a.scene_id == sc.id and a.asset_type == "voiceover"), None)
            if vo_sc:
                sc_audio = _resolve_media_disk_path(vo_sc.file_path)
        if sc_audio:
            per_scene_audio.append((sc_audio, float(sc.duration_seconds)))

    vo_assets = [a for a in assets if a.asset_type == "voiceover"]
    bgm_asset = next((a for a in assets if a.asset_type == "music"), None)
    audio_idx = n_vis
    has_vo = False
    has_bgm = False

    if len(per_scene_audio) == len(scenes) and per_scene_audio:
        a_concat_labels: list[str] = []
        for idx, (apath, dur) in enumerate(per_scene_audio):
            cmd.extend(["-i", str(apath)])
            fade_out_st = max(0.0, dur - 0.05)
            # 0.3s quiet margin at start + 50ms fade in/out + loudness normalization
            filter_parts.append(
                f"[{audio_idx}:a]aresample=48000,adelay=300|300,apad=whole_dur={dur},atrim=0:{dur},"
                f"afade=t=in:st=0:d=0.05,afade=t=out:st={fade_out_st}:d=0.05[sa{idx}]"
            )
            a_concat_labels.append(f"[sa{idx}]")
            audio_idx += 1
        filter_parts.append("".join(a_concat_labels) + f"concat=n={len(per_scene_audio)}:v=0:a=1,loudnorm=I=-16:TP=-1.5:LRA=11[vo]")
        has_vo = True
    elif vo_assets:
        vo_path = _resolve_media_disk_path(vo_assets[0].file_path)
        if vo_path:
            cmd.extend(["-i", str(vo_path)])
            filter_parts.append(f"[{audio_idx}:a]aresample=48000,loudnorm=I=-16:TP=-1.5:LRA=11[vo]")
            audio_idx += 1
            has_vo = True
    elif audio_mode == "character_voice" and visual_inputs and all(not is_img for _, _, is_img in visual_inputs):
        # Preserve built-in audio from generated video clips in character_voice mode
        clips_with_audio = [probe_exported_video(p)[2] for p, _, _ in visual_inputs]
        if any(clips_with_audio):
            clip_a_labels: list[str] = []
            for idx, (path, dur, _) in enumerate(visual_inputs):
                fade_out_st = max(0.0, dur - 0.05)
                if clips_with_audio[idx]:
                    filter_parts.append(
                        f"[{idx}:a]aresample=48000,apad=whole_dur={dur},atrim=0:{dur},"
                        f"afade=t=in:st=0:d=0.05,afade=t=out:st={fade_out_st}:d=0.05[ca{idx}]"
                    )
                else:
                    filter_parts.append(
                        f"anullsrc=r=48000:cl=stereo:d={dur}[ca{idx}]"
                    )
                clip_a_labels.append(f"[ca{idx}]")
            filter_parts.append("".join(clip_a_labels) + f"concat=n={len(visual_inputs)}:v=0:a=1,loudnorm=I=-16:TP=-1.5:LRA=11[vo]")
            has_vo = True

    if bgm_asset:
        bgm_path = _resolve_media_disk_path(bgm_asset.file_path)
        if bgm_path:
            cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
            safe_bgm = min(0.25, max(0.0, float(bgm_volume)))
            filter_parts.append(f"[{audio_idx}:a]volume={safe_bgm},aresample=44100[bgm]")
            audio_idx += 1
            has_bgm = True

    if has_vo and has_bgm:
        # Duck BGM underneath Hindi dialogue using sidechaincompress + amix
        filter_parts.append("[vo]asplit=2[vo_main][vo_sc]")
        filter_parts.append("[bgm][vo_sc]sidechaincompress=threshold=0.02:ratio=6:attack=50:release=300[bgm_ducked]")
        filter_parts.append("[vo_main][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=2[aout]")
        audio_map = "[aout]"
    elif has_vo:
        audio_map = "[vo]"
    elif has_bgm:
        audio_map = "[bgm]"
    else:
        audio_map = ""

    cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", video_map])
    if audio_map:
        cmd.extend(["-map", audio_map, "-c:a", "aac", "-b:a", "192k"])
    cmd.extend(["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", str(out_disk)])

    cmd_str = " ".join(shlex.quote(part) for part in cmd)

    installed, _ = check_ffmpeg()
    if not installed:
        return (
            "failed",
            "",
            srt_rel,
            cmd_str,
            "FFmpeg binary not found on PATH. Install with `brew install ffmpeg` to render MP4.",
            probe_meta,
        )

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return (
            "failed",
            "",
            srt_rel,
            cmd_str,
            f"FFmpeg failed (exit {proc.returncode}): {proc.stderr[-500:]}",
            probe_meta,
        )

    v_dur, v_res, has_aud = probe_exported_video(out_disk)
    probe_meta = {
        "verified_duration_seconds": v_dur,
        "verified_resolution": v_res,
        "has_audio_stream": has_aud,
    }
    return ("completed", out_rel, srt_rel, cmd_str, "", probe_meta)
