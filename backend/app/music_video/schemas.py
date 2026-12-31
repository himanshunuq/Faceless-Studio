"""Pydantic v2 data models for Gyaankegolu AI Cartoon Music Video Studio."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AspectFormat(str, Enum):
    VERTICAL = "1080x1920"
    HORIZONTAL = "1920x1080"


class SectionType(str, Enum):
    INTRO = "intro"
    VERSE = "verse"
    PRE_CHORUS = "pre_chorus"
    CHORUS = "chorus"
    BRIDGE = "bridge"
    INSTRUMENTAL = "instrumental"
    OUTRO = "outro"


class MusicSection(BaseModel):
    section_id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    section_type: SectionType = SectionType.VERSE
    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., gt=0.0)
    duration_seconds: float = Field(..., gt=0.0)
    avg_energy: float = Field(0.0, ge=0.0, le=1.0)
    has_vocals: bool = True
    manually_edited: bool = False
    notes: str = ""


class EnergyPoint(BaseModel):
    time_seconds: float = Field(..., ge=0.0)
    energy: float = Field(..., ge=0.0, le=1.0)
    vocal_likelihood: float = Field(0.0, ge=0.0, le=1.0)


class MusicAnalysis(BaseModel):
    """Saved as projects/{project_name}/reports/music_analysis.json."""

    project_slug: str
    song_name: str
    source_audio_file: str
    analysis_engine: Literal["librosa", "ffmpeg_dsp"]
    duration_seconds: float = Field(..., gt=0.0)
    sample_rate: int = Field(22050, gt=0)
    channels: int = Field(2, ge=1)
    bpm: float = Field(..., gt=0.0)
    beat_times_seconds: list[float] = Field(default_factory=list)
    energy_curve: list[EnergyPoint] = Field(default_factory=list)
    sections: list[MusicSection] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    analyzed_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class MusicProjectMeta(BaseModel):
    """Saved as projects/{project_name}/project.json."""

    project_slug: str
    song_name: str
    language: str = "Bhojpuri"
    visual_style: str = "Colorful cinematic 3D cartoon animation"
    primary_format: AspectFormat = AspectFormat.VERTICAL
    secondary_format: AspectFormat = AspectFormat.HORIZONTAL
    use_original_characters_only: bool = True
    lyrics_raw: str = ""
    audio_file: str = ""
    duration_seconds: float = 0.0
    milestone_status: dict[str, str] = Field(
        default_factory=lambda: {
            "milestone_1_mp3_analysis": "ready",
            "milestone_2_storyboard_characters": "pending",
            "milestone_3_video_providers": "pending",
            "milestone_4_lyrics_ffmpeg": "pending",
            "milestone_5_qc_full_ui": "pending",
        }
    )
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class MusicProjectCreate(BaseModel):
    song_name: str = Field(..., min_length=1, max_length=120)
    language: str = Field("Bhojpuri", min_length=1, max_length=60)
    visual_style: str = Field(
        "Colorful cinematic 3D cartoon animation",
        min_length=3,
        max_length=240,
    )
    primary_format: AspectFormat = AspectFormat.VERTICAL
    secondary_format: AspectFormat = AspectFormat.HORIZONTAL
    lyrics_raw: str = ""


class LyricsUpdateRequest(BaseModel):
    lyrics_raw: str


class SectionCorrectionItem(BaseModel):
    section_id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    section_type: SectionType = SectionType.VERSE
    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., gt=0.0)
    has_vocals: bool = True
    notes: str = ""


class SectionsUpdateRequest(BaseModel):
    sections: list[SectionCorrectionItem] = Field(..., min_length=1)


# Milestone 2 models (CharacterDesignerAgent, CreativeDirectorAgent, ScenePromptAgent)
class CharacterDesign(BaseModel):
    character_id: str
    name: str
    role: str
    visual_appearance: str
    facial_features: str
    body_proportions: str
    clothing_lock: str
    colors_lock: str
    personality_energy: str = ""
    reference_image_prompt: str = ""
    reference_image_path: str = ""  # Empty until Milestone 3 image adapter renders it


class CharacterManifest(BaseModel):
    """Saved as projects/{project_name}/characters/character_manifest.json."""

    project_slug: str
    song_name: str
    visual_style: str
    original_characters_only: bool = True
    characters: list[CharacterDesign] = Field(default_factory=list)
    provider_used: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)


class StoryboardScene(BaseModel):
    scene_id: str
    scene_number: int
    section_id: str
    section_label: str
    section_type: SectionType
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    energy: float = 0.5
    mood: str = ""
    visual_description: str
    dance_or_action: str = ""
    environment: str = ""
    lyric_lines: list[str] = Field(default_factory=list)
    character_ids: list[str] = Field(default_factory=list)


class Storyboard(BaseModel):
    """Saved as projects/{project_name}/storyboard/storyboard.json."""

    project_slug: str
    song_name: str
    language: str
    total_duration_seconds: float
    bpm: float
    mood_summary: str
    visual_story_arc: str
    scenes: list[StoryboardScene] = Field(default_factory=list)
    provider_used: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)


class ScenePromptItem(BaseModel):
    scene_id: str
    scene_number: int
    section_id: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    character_ids: list[str] = Field(default_factory=list)
    camera_angle: str
    camera_movement: str
    lighting: str
    environment: str
    dance_action: str
    image_prompt: str
    video_prompt: str
    negative_prompt: str
    style_cue_used: str = ""


class ScenePromptsPack(BaseModel):
    """Saved as projects/{project_name}/prompts/scene_prompts.json."""

    project_slug: str
    song_name: str
    visual_style: str
    primary_format: AspectFormat
    secondary_format: AspectFormat
    prompts: list[ScenePromptItem] = Field(default_factory=list)
    provider_used: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)


# Milestone 3 models (Best-60s Highlight Approval + Gemini Video Clip Adapter)
class HighlightCandidate(BaseModel):
    candidate_id: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    score: float
    avg_energy: float
    chorus_ratio: float
    scene_numbers: list[int] = Field(default_factory=list)
    lyric_lines: list[str] = Field(default_factory=list)
    reason: str = ""


class HighlightPlan(BaseModel):
    """Saved as projects/{project_name}/storyboard/highlight_plan.json."""

    project_slug: str
    song_duration_seconds: float
    max_highlight_seconds: float = 60.0
    recommended: HighlightCandidate | None = None
    alternatives: list[HighlightCandidate] = Field(default_factory=list)
    approved: bool = False
    approved_start_seconds: float = 0.0
    approved_end_seconds: float = 0.0
    approved_scene_numbers: list[int] = Field(default_factory=list)
    approved_lyrics: list[str] = Field(default_factory=list)
    trimmed_audio_file: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)


class HighlightApproveRequest(BaseModel):
    start_seconds: float = Field(..., ge=0.0)
    end_seconds: float = Field(..., gt=0.0)
    approved_lyrics: list[str] | None = None


class ClipJobStatus(BaseModel):
    scene_number: int
    scene_id: str
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    provider: str = "gemini_web"
    gemini_url: str = "https://gemini.google.com/app/b809583424f40c34"
    output_file: str = ""
    file_size_bytes: int = 0
    error_message: str = ""
    attempts: int = 0
    updated_at: str = Field(default_factory=utc_now_iso)


class GenerateClipRequest(BaseModel):
    gemini_url: str = "https://gemini.google.com/app/b809583424f40c34"
    aspect_ratio: str = "9:16"
    timeout_seconds: int = 0  # 0 = wait until video is ready (no timeout)
