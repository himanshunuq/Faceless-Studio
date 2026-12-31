"""Milestone 1 tests for Gyaankegolu AI Cartoon Music Video Studio."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.music_video import router as mv_router
from app.music_video import storage as mv_storage
from app.music_video.audio_analyzer import (
    MusicAnalyzerAgent,
    apply_manual_section_corrections,
)
from app.music_video.schemas import (
    MusicProjectCreate,
    MusicProjectMeta,
    SectionCorrectionItem,
    SectionType,
)


def _generate_test_audio(path: Path, duration_s: float = 18.0) -> Path:
    """Create a real pulsed audio file using ffmpeg (120 BPM-ish beat pulse) at non-60s length."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")
    expr = r"0.6*sin(2*PI*440*t)*gt(mod(t\,0.5)\,0.35)+0.15*sin(2*PI*220*t)"
    cmd = [
        ffmpeg, "-y", "-v", "error", "-f", "lavfi",
        "-i", f"aevalsrc={expr}:s=22050:d={duration_s}",
    ]
    if path.suffix.lower() == ".mp3":
        proc = subprocess.run(cmd + ["-c:a", "libmp3lame", "-q:a", "4", str(path)], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return path
        path = path.with_suffix(".wav")
    proc = subprocess.run(cmd + ["-c:a", "pcm_s16le", str(path)], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        pytest.skip(f"ffmpeg could not encode test audio: {proc.stderr}")
    return path


def test_project_directory_structure_and_verbatim_lyrics(tmp_path: Path) -> None:
    slug = "sorry_sorry_test"
    pdir = mv_storage.ensure_project_structure(slug, root=tmp_path)
    for sub in mv_storage.REQUIRED_SUBDIRS:
        assert (pdir / sub).is_dir()

    raw_lyrics = "सॉरी सॉरी बोला रे\nदिल मत तोड़ो ना\nSorry Sorry!"
    meta = MusicProjectMeta(
        project_slug=slug,
        song_name="Sorry Sorry",
        language="Bhojpuri",
        lyrics_raw=raw_lyrics,
    )
    mv_storage.save_project_meta(meta, root=tmp_path)
    loaded = mv_storage.load_project_meta(slug, root=tmp_path)
    assert loaded is not None
    assert loaded.lyrics_raw == raw_lyrics
    assert (pdir / "input" / "lyrics.txt").read_text(encoding="utf-8") == raw_lyrics


def test_music_analyzer_uses_real_mp3_duration_and_manual_corrections(tmp_path: Path) -> None:
    audio_file = _generate_test_audio(tmp_path / "sorry_18s.mp3", duration_s=18.0)

    analysis = MusicAnalyzerAgent().analyze(
        audio_path=audio_file,
        project_slug="sorry_sorry",
        song_name="Sorry Sorry",
    )
    # Must reflect actual ~18s MP3 length, NOT assume 60s
    assert 17.0 <= analysis.duration_seconds <= 19.0
    assert 60.0 <= analysis.bpm <= 180.0
    assert len(analysis.beat_times_seconds) > 10
    assert len(analysis.energy_curve) >= 15
    assert len(analysis.sections) >= 1
    assert analysis.sections[-1].end_seconds == pytest.approx(analysis.duration_seconds, abs=0.2)

    # Apply manual timing correction
    corrected = apply_manual_section_corrections(
        analysis,
        [
            SectionCorrectionItem(
                section_id="sec_01",
                label="Opening Hook",
                section_type=SectionType.INTRO,
                start_seconds=0.0,
                end_seconds=6.0,
                has_vocals=False,
            ),
            SectionCorrectionItem(
                section_id="sec_02",
                label="Sorry Sorry Chorus",
                section_type=SectionType.CHORUS,
                start_seconds=6.0,
                end_seconds=18.0,
                has_vocals=True,
            ),
        ],
    )
    assert len(corrected.sections) == 2
    assert corrected.sections[0].manually_edited is True
    assert corrected.sections[1].label == "Sorry Sorry Chorus"

    # Reject invalid reversed range
    with pytest.raises(ValueError):
        apply_manual_section_corrections(
            analysis,
            [
                SectionCorrectionItem(
                    section_id="bad",
                    label="Bad",
                    start_seconds=10.0,
                    end_seconds=5.0,
                )
            ],
        )


def test_music_video_api_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mv_storage, "DEFAULT_PROJECTS_ROOT", tmp_path)
    monkeypatch.setattr(mv_router, "ensure_project_structure", lambda slug: mv_storage.ensure_project_structure(slug, root=tmp_path))
    monkeypatch.setattr(mv_router, "get_project_dir", lambda slug: mv_storage.get_project_dir(slug, root=tmp_path))
    monkeypatch.setattr(mv_router, "save_project_meta", lambda meta: mv_storage.save_project_meta(meta, root=tmp_path))
    monkeypatch.setattr(mv_router, "load_project_meta", lambda slug: mv_storage.load_project_meta(slug, root=tmp_path))
    monkeypatch.setattr(mv_router, "list_projects", lambda: mv_storage.list_projects(root=tmp_path))
    monkeypatch.setattr(mv_router, "save_music_analysis", lambda a: mv_storage.save_music_analysis(a, root=tmp_path))
    monkeypatch.setattr(mv_router, "load_music_analysis", lambda slug: mv_storage.load_music_analysis(slug, root=tmp_path))
    monkeypatch.setattr(mv_router, "describe_project_outputs", lambda slug: mv_storage.describe_project_outputs(slug, root=tmp_path))

    client = TestClient(app)

    r_health = client.get("/api/music-video/health")
    assert r_health.status_code == 200
    assert r_health.json()["milestone"] == 1

    r_create = client.post(
        "/api/music-video/projects",
        json=MusicProjectCreate(
            song_name="Sorry Sorry",
            language="Bhojpuri",
            visual_style="Colorful cinematic 3D cartoon animation",
            lyrics_raw="सॉरी सॉरी सुन ले जानू",
        ).model_dump(),
    )
    assert r_create.status_code == 201
    slug = r_create.json()["project_slug"]
    assert slug == "sorry_sorry"

    audio_file = _generate_test_audio(tmp_path / "upload.mp3", duration_s=14.0)
    mime = "audio/mpeg" if audio_file.suffix == ".mp3" else "audio/wav"
    with audio_file.open("rb") as fh:
        r_up = client.post(
            f"/api/music-video/projects/{slug}/audio",
            files={"file": (f"sorry_sorry{audio_file.suffix}", fh, mime)},
        )
    assert r_up.status_code == 200
    body = r_up.json()
    assert 13.0 <= body["analysis"]["duration_seconds"] <= 15.0
    assert body["outputs"]["music_analysis.json"] is True
    assert body["project"]["milestone_status"]["milestone_1_mp3_analysis"] == "completed"

    # Manual section edit via API
    r_sec = client.put(
        f"/api/music-video/projects/{slug}/sections",
        json={
            "sections": [
                {
                    "section_id": "sec_01",
                    "label": "Main Chorus",
                    "section_type": "chorus",
                    "start_seconds": 0.0,
                    "end_seconds": 14.0,
                    "has_vocals": True,
                }
            ]
        },
    )
    assert r_sec.status_code == 200
    assert r_sec.json()["sections"][0]["manually_edited"] is True
