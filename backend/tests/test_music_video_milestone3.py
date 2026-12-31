"""Milestone 3 tests: Best-60s Highlight Selector & Gemini approval gate."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.music_video.gemini_video_client import DEFAULT_GEMINI_VIDEO_URL
from app.music_video.highlight_selector import suggest_highlight_windows
from app.music_video.schemas import (
    EnergyPoint,
    MusicAnalysis,
    MusicSection,
    SectionType,
    Storyboard,
    StoryboardScene,
)


def test_highlight_selector_picks_highest_energy_chorus_under_60s() -> None:
    scenes = [
        StoryboardScene(
            scene_id="s1", scene_number=1, section_id="sec1", section_label="Intro",
            section_type=SectionType.INTRO, start_seconds=0, end_seconds=20, duration_seconds=20,
            energy=0.35, visual_description="intro", lyric_lines=["slow intro"],
        ),
        StoryboardScene(
            scene_id="s2", scene_number=2, section_id="sec2", section_label="Chorus",
            section_type=SectionType.CHORUS, start_seconds=20, end_seconds=50, duration_seconds=30,
            energy=0.9, visual_description="chorus 1", lyric_lines=["Sorry Sorry कहताड़ू", "Sorry Sorry"],
        ),
        StoryboardScene(
            scene_id="s3", scene_number=3, section_id="sec3", section_label="Chorus 2",
            section_type=SectionType.CHORUS, start_seconds=50, end_seconds=78, duration_seconds=28,
            energy=0.88, visual_description="chorus 2", lyric_lines=["Sorry Sorry जान लेबू का"],
        ),
        StoryboardScene(
            scene_id="s4", scene_number=4, section_id="sec4", section_label="Outro",
            section_type=SectionType.OUTRO, start_seconds=78, end_seconds=120, duration_seconds=42,
            energy=0.25, visual_description="outro", lyric_lines=[],
        ),
    ]
    analysis = MusicAnalysis(
        project_slug="sorry_hl", song_name="Sorry Sorry", source_audio_file="song.mp3",
        analysis_engine="ffmpeg_dsp", duration_seconds=120.0, bpm=120.0,
        energy_curve=[EnergyPoint(time_seconds=float(i), energy=0.5) for i in range(120)],
        sections=[
            MusicSection(section_id="sec1", label="Intro", section_type=SectionType.INTRO, start_seconds=0, end_seconds=20, duration_seconds=20),
            MusicSection(section_id="sec2", label="Chorus", section_type=SectionType.CHORUS, start_seconds=20, end_seconds=50, duration_seconds=30),
            MusicSection(section_id="sec3", label="Chorus 2", section_type=SectionType.CHORUS, start_seconds=50, end_seconds=78, duration_seconds=28),
            MusicSection(section_id="sec4", label="Outro", section_type=SectionType.OUTRO, start_seconds=78, end_seconds=120, duration_seconds=42),
        ],
    )
    sb = Storyboard(
        project_slug="sorry_hl", song_name="Sorry Sorry", language="Bhojpuri",
        total_duration_seconds=120.0, bpm=120.0, mood_summary="upbeat", visual_story_arc="dance",
        scenes=scenes,
    )
    plan = suggest_highlight_windows(project_slug="sorry_hl", analysis=analysis, storyboard=sb, max_seconds=60.0)
    assert plan.approved is False  # Never auto-approved!
    assert plan.recommended is not None
    assert plan.recommended.duration_seconds <= 60.0
    assert plan.recommended.start_seconds == 20.0
    assert plan.recommended.end_seconds == 78.0
    assert 2 in plan.recommended.scene_numbers and 3 in plan.recommended.scene_numbers


def test_generate_clip_blocked_until_highlight_approved() -> None:
    client = TestClient(app)
    r = client.post(
        "/api/music-video/projects/nonexistent_proj_xyz/generate-clip/1",
        json={"gemini_url": DEFAULT_GEMINI_VIDEO_URL, "aspect_ratio": "9:16"},
    )
    assert r.status_code == 403
