"""FastAPI router for Gyaankegolu AI Cartoon Music Video Studio (Milestone 1).

Prefix: /api/music-video (completely isolated from existing studio routers).
"""

from __future__ import annotations

from pathlib import Path
import shutil

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.music_video.audio_analyzer import (
    AudioAnalysisError,
    MusicAnalyzerAgent,
    apply_manual_section_corrections,
)
from app.music_video.schemas import (
    LyricsUpdateRequest,
    MusicAnalysis,
    MusicProjectCreate,
    MusicProjectMeta,
    SectionsUpdateRequest,
)
from app.music_video.storage import (
    describe_project_outputs,
    ensure_project_structure,
    get_project_dir,
    list_projects,
    load_character_manifest,
    load_music_analysis,
    load_project_meta,
    load_scene_prompts,
    load_storyboard,
    save_character_manifest,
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
async def generate_milestone2_artifacts(project_slug: str, max_clip_seconds: float = 8.0) -> dict:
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
