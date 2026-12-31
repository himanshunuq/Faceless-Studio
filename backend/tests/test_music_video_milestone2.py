"""Milestone 2 tests: CharacterDesignerAgent, CreativeDirectorAgent, ScenePromptAgent."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.music_video.schemas import (
    EnergyPoint,
    MusicAnalysis,
    MusicProjectMeta,
    MusicSection,
    SectionType,
)
from app.music_video.storage import (
    load_character_manifest,
    load_scene_prompts,
    load_storyboard,
    save_character_manifest,
    save_scene_prompts,
    save_storyboard,
)
from app.music_video.storyboard_agents import (
    CharacterDesignerAgent,
    CreativeDirectorAgent,
    ScenePromptAgent,
)


def _sample_project_and_analysis() -> tuple[MusicProjectMeta, MusicAnalysis]:
    project = MusicProjectMeta(
        project_slug="sorry_sorry_m2",
        song_name="Sorry Sorry",
        language="Bhojpuri",
        visual_style="Colorful cinematic 3D cartoon animation",
        lyrics_raw="नैन तोहार कजरारी\nदिलवा पे करे बंबारी\nसॉरी सॉरी कहताड़ू\nजान लेबू का ऐ जान",
    )
    analysis = MusicAnalysis(
        project_slug="sorry_sorry_m2",
        song_name="Sorry Sorry",
        source_audio_file="song.mp3",
        analysis_engine="ffmpeg_dsp",
        duration_seconds=36.0,
        bpm=120.0,
        beat_times_seconds=[i * 0.5 for i in range(72)],
        energy_curve=[EnergyPoint(time_seconds=float(i), energy=0.7) for i in range(36)],
        sections=[
            MusicSection(section_id="sec_01", label="Intro", section_type=SectionType.INTRO, start_seconds=0.0, end_seconds=10.0, duration_seconds=10.0, avg_energy=0.6, has_vocals=True),
            MusicSection(section_id="sec_02", label="Chorus", section_type=SectionType.CHORUS, start_seconds=10.0, end_seconds=26.0, duration_seconds=16.0, avg_energy=0.85, has_vocals=True),
            MusicSection(section_id="sec_03", label="Outro", section_type=SectionType.OUTRO, start_seconds=26.0, end_seconds=36.0, duration_seconds=10.0, avg_energy=0.4, has_vocals=False),
        ],
    )
    return project, analysis


def test_milestone2_pipeline_end_to_end_fallback_and_persistence(monkeypatch, tmp_path: Path) -> None:
    from app.music_video import storyboard_agents as mod

    async def fake_none(agent_name: str, prompt: str):
        return None, "disabled"

    monkeypatch.setattr(mod.shared_gemini_service, "generate_json", fake_none)

    project, analysis = _sample_project_and_analysis()
    char_manifest = asyncio.run(CharacterDesignerAgent().design(project=project, analysis=analysis))
    assert char_manifest.original_characters_only is True
    assert len(char_manifest.characters) >= 2
    assert all(c.reference_image_path == "" for c in char_manifest.characters)  # Never fake generated images
    assert all(c.clothing_lock and c.colors_lock for c in char_manifest.characters)

    storyboard = asyncio.run(
        CreativeDirectorAgent().plan_storyboard(
            project=project, analysis=analysis, characters=char_manifest, max_clip_seconds=8.0
        )
    )
    assert storyboard.total_duration_seconds == 36.0
    assert storyboard.scenes[0].start_seconds == 0.0
    assert storyboard.scenes[-1].end_seconds == 36.0
    # Verbatim lyrics preserved inside scenes
    all_assigned = "\n".join(ln for sc in storyboard.scenes for ln in sc.lyric_lines)
    assert "नैन तोहार कजरारी" in all_assigned
    assert "सॉरी सॉरी कहताड़ू" in all_assigned

    prompts_pack = ScenePromptAgent().build_prompts(
        project=project, storyboard=storyboard, characters=char_manifest
    )
    assert len(prompts_pack.prompts) == len(storyboard.scenes)
    first = prompts_pack.prompts[0]
    assert char_manifest.characters[0].name in first.image_prompt
    assert char_manifest.characters[0].clothing_lock in first.image_prompt
    assert "no text" in first.negative_prompt.lower()
    assert "Duration: 10 seconds" in first.video_prompt

    # Persistence round-trip
    save_character_manifest(char_manifest, root=tmp_path)
    save_storyboard(storyboard, root=tmp_path)
    save_scene_prompts(prompts_pack, root=tmp_path)
    assert load_character_manifest(project.project_slug, root=tmp_path) is not None
    assert load_storyboard(project.project_slug, root=tmp_path) is not None
    assert load_scene_prompts(project.project_slug, root=tmp_path) is not None
