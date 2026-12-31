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


# Planned Milestone 2–5 contracts (defined cleanly now for forward compatibility)
class PlannedCharacterRef(BaseModel):
    character_id: str
    name: str
    role: str
    description: str
    clothing_lock: str
    colors_lock: str
    reference_image_path: str = ""


class PlannedSceneItem(BaseModel):
    scene_id: str
    section_id: str
    start_seconds: float
    end_seconds: float
    visual_description: str
    lyric_lines: list[str] = Field(default_factory=list)
    character_ids: list[str] = Field(default_factory=list)
