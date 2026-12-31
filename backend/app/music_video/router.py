"""FastAPI router for Gyaankegolu AI Cartoon Music Video Studio (Milestone 1).

Prefix: /api/music-video (completely isolated from existing studio routers).
"""

from __future__ import annotations

from pathlib import Path
import shutil

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.music_video.audio_analyzer import (
    AudioAnalysisError,
    MusicAnalyzerAgent,
    apply_manual_section_corrections,
)
from app.music_video.gemini_video_client import DEFAULT_GEMINI_VIDEO_URL, GeminiVideoClient
from app.music_video.highlight_selector import suggest_highlight_windows, trim_highlight_audio
from app.music_video.schemas import (
    ClipJobStatus,
    GenerateClipRequest,
    HighlightApproveRequest,
    LyricsUpdateRequest,
    MusicAnalysis,
    MusicProjectCreate,
    MusicProjectMeta,
    SectionsUpdateRequest,
    utc_now_iso,
)
from app.music_video.storage import (
    describe_project_outputs,
    ensure_project_structure,
    get_project_dir,
    list_projects,
    load_character_manifest,
    load_clip_jobs,
    load_highlight_plan,
    load_music_analysis,
    load_project_meta,
    load_scene_prompts,
    load_storyboard,
    save_character_manifest,
    save_clip_jobs,
    save_highlight_plan,
    save_music_analysis,
    save_project_meta,
    save_scene_prompts,
    save_storyboard,
    slugify_project_name,
)
from app.music_video.storyboard_agents import (
    CharacterDesignerAgent,
    CreativeDirectorAgent,
    ScenePromptAgent,
)

router = APIRouter(prefix="/api/music-video", tags=["music-video-studio"])

ALLOWED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


@router.get("/health")
def music_video_health() -> dict:
    has_librosa = False
    try:
        import librosa  # noqa: F401
        has_librosa = True
    except ImportError:
        pass
    return {
        "status": "ok",
        "module": "Gyaankegolu AI Cartoon Music Video Studio",
        "milestone": 1,
        "ffmpeg_installed": shutil.which("ffmpeg") is not None,
        "ffprobe_installed": shutil.which("ffprobe") is not None,
        "analysis_engine": "librosa" if has_librosa else "ffmpeg_dsp",
    }


@router.get("/projects", response_model=list[MusicProjectMeta])
def get_music_projects() -> list[MusicProjectMeta]:
    return list_projects()


@router.post("/projects", response_model=MusicProjectMeta, status_code=status.HTTP_201_CREATED)
def create_music_project(payload: MusicProjectCreate) -> MusicProjectMeta:
    slug = slugify_project_name(payload.song_name)
    if load_project_meta(slug) is not None:
        # Avoid silently overwriting an existing song project
        idx = 2
        while load_project_meta(f"{slug}_{idx}") is not None:
            idx += 1
        slug = f"{slug}_{idx}"

    ensure_project_structure(slug)
    meta = MusicProjectMeta(
        project_slug=slug,
        song_name=payload.song_name.strip(),
        language=payload.language.strip(),
        visual_style=payload.visual_style.strip(),
        primary_format=payload.primary_format,
        secondary_format=payload.secondary_format,
        lyrics_raw=payload.lyrics_raw,
    )
    save_project_meta(meta)
    return meta


@router.get("/projects/{project_slug}/audio-stream")
def stream_project_audio(project_slug: str):
    """Stream the project's real uploaded song so the user can preview highlights before approval."""
    meta = load_project_meta(project_slug)
    if meta is None or not meta.audio_file:
        raise HTTPException(status_code=404, detail="Audio file not found for this project.")
    audio_path = get_project_dir(project_slug) / meta.audio_file
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Audio file missing on disk.")
    ext = audio_path.suffix.lower()
    mime_map = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }
    return FileResponse(
        path=str(audio_path),
        media_type=mime_map.get(ext, "audio/mpeg"),
        filename=audio_path.name,
    )


@router.get("/projects/{project_slug}")
def get_music_project(project_slug: str) -> dict:
    meta = load_project_meta(project_slug)
    if meta is None:
        raise HTTPException(status_code=404, detail="Music video project not found")
    analysis = load_music_analysis(project_slug)
    return {
        "project": meta.model_dump(),
        "analysis": analysis.model_dump() if analysis else None,
        "outputs": describe_project_outputs(project_slug),
    }


@router.put("/projects/{project_slug}/lyrics", response_model=MusicProjectMeta)
def update_project_lyrics(project_slug: str, payload: LyricsUpdateRequest) -> MusicProjectMeta:
    """Save user-provided lyrics verbatim without altering spelling or words."""
    meta = load_project_meta(project_slug)
    if meta is None:
        raise HTTPException(status_code=404, detail="Music video project not found")
    meta.lyrics_raw = payload.lyrics_raw
    save_project_meta(meta)
    return meta


@router.post("/projects/{project_slug}/audio")
async def upload_project_audio(project_slug: str, file: UploadFile = File(...)) -> dict:
    """Upload a song MP3/WAV/M4A into projects/{slug}/input/ and run real audio analysis."""
    meta = load_project_meta(project_slug)
    if meta is None:
        raise HTTPException(status_code=404, detail="Music video project not found")

    orig_name = Path(file.filename or "song.mp3").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported audio format '{ext}'. Allowed: {sorted(ALLOWED_AUDIO_EXTENSIONS)}",
        )

    pdir = get_project_dir(project_slug)
    dest = pdir / "input" / f"song{ext}"
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")
    dest.write_bytes(data)

    # Keep a copy in audio/ as the working master track
    working_audio = pdir / "audio" / f"master{ext}"
    working_audio.write_bytes(data)

    try:
        analysis = MusicAnalyzerAgent().analyze(
            audio_path=dest,
            project_slug=project_slug,
            song_name=meta.song_name,
        )
    except AudioAnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    save_music_analysis(analysis)
    meta.audio_file = f"input/{dest.name}"
    meta.duration_seconds = analysis.duration_seconds
    meta.milestone_status["milestone_1_mp3_analysis"] = "completed"
    save_project_meta(meta)

    return {
        "project": meta.model_dump(),
        "analysis": analysis.model_dump(),
        "outputs": describe_project_outputs(project_slug),
    }


@router.post("/projects/{project_slug}/analyze", response_model=MusicAnalysis)
def reanalyze_project_audio(project_slug: str) -> MusicAnalysis:
    meta = load_project_meta(project_slug)
    if meta is None:
        raise HTTPException(status_code=404, detail="Music video project not found")
    if not meta.audio_file:
        raise HTTPException(status_code=400, detail="No audio file uploaded for this project yet.")

    audio_path = get_project_dir(project_slug) / meta.audio_file
    try:
        analysis = MusicAnalyzerAgent().analyze(
            audio_path=audio_path,
            project_slug=project_slug,
            song_name=meta.song_name,
        )
    except AudioAnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    save_music_analysis(analysis)
    meta.duration_seconds = analysis.duration_seconds
    meta.milestone_status["milestone_1_mp3_analysis"] = "completed"
    save_project_meta(meta)
    return analysis


@router.put("/projects/{project_slug}/sections", response_model=MusicAnalysis)
def update_project_sections(project_slug: str, payload: SectionsUpdateRequest) -> MusicAnalysis:
    """Apply manual user corrections to detected section timings."""
    analysis = load_music_analysis(project_slug)
    if analysis is None:
        raise HTTPException(status_code=404, detail="No music analysis found. Upload and analyze audio first.")
    try:
        updated = apply_manual_section_corrections(analysis, payload.sections)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    save_music_analysis(updated)
    return updated


@router.get("/projects/{project_slug}/milestone2")
def get_milestone2_artifacts(project_slug: str) -> dict:
    meta = load_project_meta(project_slug)
    if meta is None:
        raise HTTPException(status_code=404, detail="Music video project not found")
    chars = load_character_manifest(project_slug)
    sb = load_storyboard(project_slug)
    prompts = load_scene_prompts(project_slug)
    return {
        "characters": chars.model_dump() if chars else None,
        "storyboard": sb.model_dump() if sb else None,
        "prompts": prompts.model_dump() if prompts else None,
        "outputs": describe_project_outputs(project_slug),
    }


@router.post("/projects/{project_slug}/generate-milestone2")
async def generate_milestone2_artifacts(project_slug: str, max_clip_seconds: float = 10.0) -> dict:
    """Run CharacterDesignerAgent -> CreativeDirectorAgent -> ScenePromptAgent."""
    meta = load_project_meta(project_slug)
    if meta is None:
        raise HTTPException(status_code=404, detail="Music video project not found")
    analysis = load_music_analysis(project_slug)
    if analysis is None:
        raise HTTPException(
            status_code=400,
            detail="Upload and analyze the song audio (Milestone 1) before generating Milestone 2.",
        )

    char_manifest = await CharacterDesignerAgent().design(project=meta, analysis=analysis)
    save_character_manifest(char_manifest)

    storyboard = await CreativeDirectorAgent().plan_storyboard(
        project=meta,
        analysis=analysis,
        characters=char_manifest,
        max_clip_seconds=max(4.0, min(12.0, float(max_clip_seconds))),
    )
    save_storyboard(storyboard)

    prompts_pack = ScenePromptAgent().build_prompts(
        project=meta,
        storyboard=storyboard,
        characters=char_manifest,
    )
    save_scene_prompts(prompts_pack)

    meta.milestone_status["milestone_2_storyboard_characters"] = "completed"
    save_project_meta(meta)

    return {
        "project": meta.model_dump(),
        "characters": char_manifest.model_dump(),
        "storyboard": storyboard.model_dump(),
        "prompts": prompts_pack.model_dump(),
        "outputs": describe_project_outputs(project_slug),
    }


@router.get("/projects/{project_slug}/highlight")
def get_highlight_plan(project_slug: str) -> dict:
    plan = load_highlight_plan(project_slug)
    return {"highlight": plan.model_dump() if plan else None}


@router.post("/projects/{project_slug}/highlight/suggest")
def suggest_project_highlight(project_slug: str, max_seconds: float = 60.0) -> dict:
    """Automatically pick the best <=60s popular chorus/hook window for user approval."""
    analysis = load_music_analysis(project_slug)
    storyboard = load_storyboard(project_slug)
    if analysis is None or storyboard is None:
        raise HTTPException(
            status_code=400,
            detail="Run Milestone 1 (MP3 analysis) and Milestone 2 (Storyboard) first.",
        )
    plan = suggest_highlight_windows(
        project_slug=project_slug,
        analysis=analysis,
        storyboard=storyboard,
        max_seconds=min(60.0, max(15.0, float(max_seconds))),
    )
    save_highlight_plan(plan)
    return {"highlight": plan.model_dump()}


@router.put("/projects/{project_slug}/highlight/approve")
def approve_project_highlight(project_slug: str, payload: HighlightApproveRequest) -> dict:
    """User approves the <=60s window & lyrics; trims real audio segment via FFmpeg."""
    meta = load_project_meta(project_slug)
    analysis = load_music_analysis(project_slug)
    storyboard = load_storyboard(project_slug)
    plan = load_highlight_plan(project_slug)
    if meta is None or analysis is None or storyboard is None:
        raise HTTPException(status_code=404, detail="Project/analysis/storyboard not found.")
    if payload.end_seconds <= payload.start_seconds:
        raise HTTPException(status_code=400, detail="end_seconds must be greater than start_seconds.")
    if (payload.end_seconds - payload.start_seconds) > 60.5:
        raise HTTPException(status_code=400, detail="Highlight window cannot exceed 60 seconds.")

    if plan is None:
        plan = suggest_highlight_windows(
            project_slug=project_slug, analysis=analysis, storyboard=storyboard
        )

    matched_scenes = [
        sc for sc in storyboard.scenes
        if sc.end_seconds > payload.start_seconds and sc.start_seconds < payload.end_seconds
    ]
    plan.approved = True
    plan.approved_start_seconds = round(payload.start_seconds, 2)
    plan.approved_end_seconds = round(min(analysis.duration_seconds, payload.end_seconds), 2)
    plan.approved_scene_numbers = [sc.scene_number for sc in matched_scenes]
    plan.approved_lyrics = (
        payload.approved_lyrics
        if payload.approved_lyrics is not None
        else [ln for sc in matched_scenes for ln in sc.lyric_lines]
    )

    # Cut the real highlight audio segment using ffmpeg
    if meta.audio_file:
        pdir = get_project_dir(project_slug)
        src_audio = pdir / meta.audio_file
        dest_audio = pdir / "audio" / f"highlight_60s{src_audio.suffix or '.mp3'}"
        if src_audio.is_file():
            try:
                trim_highlight_audio(
                    source_audio=src_audio,
                    dest_audio=dest_audio,
                    start_seconds=plan.approved_start_seconds,
                    end_seconds=plan.approved_end_seconds,
                )
                plan.trimmed_audio_file = f"audio/{dest_audio.name}"
            except RuntimeError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc

    save_highlight_plan(plan)
    # Initialize clip job records for approved scenes only
    existing_jobs = {j.scene_number: j for j in load_clip_jobs(project_slug)}
    jobs: list[ClipJobStatus] = []
    for sc in matched_scenes:
        prev = existing_jobs.get(sc.scene_number)
        jobs.append(
            prev
            if prev
            else ClipJobStatus(
                scene_number=sc.scene_number,
                scene_id=sc.scene_id,
                status="pending",
                gemini_url=DEFAULT_GEMINI_VIDEO_URL,
            )
        )
    save_clip_jobs(project_slug, jobs)
    return {"highlight": plan.model_dump(), "clips": [j.model_dump() for j in jobs]}


@router.get("/projects/{project_slug}/clips")
def list_project_clip_jobs(project_slug: str) -> dict:
    return {"clips": [j.model_dump() for j in load_clip_jobs(project_slug)]}


@router.get("/projects/{project_slug}/clips/{scene_number}/stream")
def stream_project_clip(project_slug: str, scene_number: int):
    """Stream or download a generated scene MP4 clip for inline UI preview."""
    clip_path = get_project_dir(project_slug) / "clips" / f"scene_{scene_number:02d}.mp4"
    if not clip_path.is_file():
        raise HTTPException(status_code=404, detail=f"Clip for scene #{scene_number} not found.")
    return FileResponse(
        path=str(clip_path),
        media_type="video/mp4",
        filename=clip_path.name,
    )


@router.post("/projects/{project_slug}/generate-clip/{scene_number}")
async def generate_scene_clip_gemini(
    project_slug: str,
    scene_number: int,
    payload: GenerateClipRequest,
) -> dict:
    """Generate a single approved scene clip via Gemini Web video UI."""
    plan = load_highlight_plan(project_slug)
    if plan is None or not plan.approved:
        raise HTTPException(
            status_code=403,
            detail="Approve the <=60s highlight window in the UI before generating video clips.",
        )
    prompts_pack = load_scene_prompts(project_slug)
    if prompts_pack is None:
        raise HTTPException(status_code=400, detail="Scene prompts not found. Run Milestone 2 first.")
    target_prompt = next((p for p in prompts_pack.prompts if p.scene_number == scene_number), None)
    if target_prompt is None:
        raise HTTPException(status_code=404, detail=f"Scene #{scene_number} not found.")

    pdir = get_project_dir(project_slug)
    out_file = pdir / "clips" / f"scene_{scene_number:02d}.mp4"
    jobs = load_clip_jobs(project_slug)
    job = next((j for j in jobs if j.scene_number == scene_number), None)
    if job is None:
        job = ClipJobStatus(scene_number=scene_number, scene_id=target_prompt.scene_id)
        jobs.append(job)

    job.status = "running"
    job.gemini_url = payload.gemini_url.strip() or DEFAULT_GEMINI_VIDEO_URL
    job.attempts += 1
    job.error_message = ""
    job.updated_at = utc_now_iso()
    save_clip_jobs(project_slug, jobs)

    res = await GeminiVideoClient().generate_clip(
        prompt=target_prompt.video_prompt,
        output_file=out_file,
        aspect_ratio=payload.aspect_ratio,
        gemini_url=job.gemini_url,
        timeout_seconds=payload.timeout_seconds,
    )
    job.status = res.status
    job.output_file = f"clips/{out_file.name}" if res.status == "completed" else ""
    job.file_size_bytes = res.file_size_bytes
    job.error_message = res.error_message
    job.updated_at = utc_now_iso()
    save_clip_jobs(project_slug, jobs)

    meta = load_project_meta(project_slug)
    if meta and any(j.status == "completed" for j in jobs):
        meta.milestone_status["milestone_3_video_providers"] = "completed"
        save_project_meta(meta)

    return {"clip": job.model_dump(), "clips": [j.model_dump() for j in jobs]}


@router.post("/projects/{project_slug}/download-clip/{scene_number}")
async def download_existing_gemini_clip(
    project_slug: str,
    scene_number: int,
    payload: GenerateClipRequest,
) -> dict:
    """Download the latest already-ready video from Gemini Web straight into this scene."""
    pdir = get_project_dir(project_slug)
    out_file = pdir / "clips" / f"scene_{scene_number:02d}.mp4"
    jobs = load_clip_jobs(project_slug)
    job = next((j for j in jobs if j.scene_number == scene_number), None)
    if job is None:
        job = ClipJobStatus(scene_number=scene_number, scene_id=f"scene_{scene_number:02d}")
        jobs.append(job)

    job.gemini_url = payload.gemini_url.strip() or DEFAULT_GEMINI_VIDEO_URL
    res = await GeminiVideoClient().download_latest_clip(
        output_file=out_file,
        gemini_url=job.gemini_url,
    )
    job.status = res.status
    job.output_file = f"clips/{out_file.name}" if res.status == "completed" else ""
    job.file_size_bytes = res.file_size_bytes
    job.error_message = res.error_message
    job.updated_at = utc_now_iso()
    save_clip_jobs(project_slug, jobs)

    meta = load_project_meta(project_slug)
    if meta and any(j.status == "completed" for j in jobs):
        meta.milestone_status["milestone_3_video_providers"] = "completed"
        save_project_meta(meta)

    return {"clip": job.model_dump(), "clips": [j.model_dump() for j in jobs]}
