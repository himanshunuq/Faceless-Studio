"""Mocked Final Production Integration Audit tests (0 live credits consumed)."""

from __future__ import annotations

from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, ensure_schema_migrations, get_db
from app.main import app
from app.models import Project, Scene
from app.services.agents.production_bible import build_production_bible
from app.services.agents.storytelling_skill import (
    EXTENDED_HINDI_CTA,
    SHORT_HINDI_CTA,
    audit_story_and_media_quality,
    build_cta_config,
    evaluate_opening_hook,
    measure_audio_duration_seconds,
    validate_cta,
    validate_transition_contracts,
)
from app.services.agents.visual_evaluator import (
    evaluate_image_visual_quality,
    evaluate_video_visual_quality,
)
from app.services.providers.gemini_service import shared_gemini_service


def _client_and_db(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'audit.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    ensure_schema_migrations(eng)
    SL = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    def _override():
        db = SL()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    return TestClient(app), SL


def test_end_to_end_pipeline_audit_and_cta_profiles(tmp_path: Path, monkeypatch) -> None:
    client, SL = _client_and_db(tmp_path)

    async def _offline(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", _offline)

    try:
        with SL() as db:
            p = Project(title="Audit Story", topic="A clever fox story", language="hindi")
            db.add(p)
            db.commit()
            db.refresh(p)
            pid = p.id

        # 1. Mode A + Mode B drafts -> blocked until approved
        r_topic = client.post(
            f"/api/script-intake/projects/{pid}/analyze",
            json={"original_input": "एक चालाक लोमड़ी की कहानी।", "input_mode": "topic"},
        )
        assert r_topic.status_code == 201 and r_topic.json()["approval_status"] == "awaiting_approval"

        r_own = client.post(
            f"/api/script-intake/projects/{pid}/analyze",
            json={"original_input": "एक लोमड़ी को चमकदार डिब्बा मिला और उसने रहस्य सुलझाया।", "input_mode": "my_own_script"},
        )
        draft_id = r_own.json()["id"]
        assert client.post("/api/images/bulk/start", json={"project_id": pid}).status_code == 403

        # 2. Approve script -> unlocks & sets Production Bible ready
        assert client.post(f"/api/script-intake/drafts/{draft_id}/approve", json={"confirm": True}).status_code == 200

        # 3. Add valid scenes + inspect consolidated 10-category production report
        with SL() as db:
            db.add_all(
                [
                    Scene(
                        project_id=pid, order_index=1, story_phase="DECLARE", title="Hook",
                        duration_seconds=3, visual_description="Hero opens a glowing box in surprise.",
                        character_actions="Hero jumps back.", dialogue_hindi="अरे ये क्या है?",
                        image_prompt="3D shot, no text.", video_prompt="Hero reacts quickly.",
                    ),
                    Scene(
                        project_id=pid, order_index=2, story_phase="REVEAL", title="Reveal",
                        duration_seconds=5, visual_description="Hero smiles holding the clue.",
                        character_actions="Hero nods warmly.", dialogue_hindi="यही असली सच था।",
                        image_prompt="3D shot, no text.", video_prompt="Hero smiles and nods.",
                    ),
                ]
            )
            db.commit()

        rep = client.get(f"/api/review/projects/{pid}/production-report?cta_profile=short").json()
        assert rep["script_approved"] is True
        assert set(rep["category_scores"].keys()) == {
            "story", "hook", "scene_continuity", "character_consistency",
            "image_quality", "animation_quality", "audio_quality",
            "pacing", "cta", "final_export",
        }
        assert rep["visual_intelligence"]["status"] == "not_evaluated"
        assert rep["technical_vs_ai"]["subjective_ai_evaluation_performed"] is False

        # Verify both editable CTA profiles
        assert build_cta_config({"profile": "short"}).script == SHORT_HINDI_CTA
        assert build_cta_config({"profile": "extended"}).script == EXTENDED_HINDI_CTA
        assert validate_cta(build_cta_config({"enabled": False}))["passed"] is True
    finally:
        app.dependency_overrides.clear()


def test_visual_intelligence_honest_not_evaluated_and_failure(tmp_path: Path) -> None:
    img = tmp_path / "scene1.png"
    img.write_bytes(b"fake-png-bytes")

    # No vision provider -> MUST return not_evaluated with score=None
    res_none = evaluate_image_visual_quality(scene_id=1, image_path=img, vision_evaluator=None)
    assert res_none.status == "not_evaluated" and res_none.score is None

    res_vid_none = evaluate_video_visual_quality(scene_id=1, video_path=img, vision_evaluator=None)
    assert res_vid_none.status == "not_evaluated" and res_vid_none.score is None

    # Configured vision evaluator detecting critical distortion -> status='failed'
    def _mock_bad_vision(**kwargs):
        return {
            "score": 30,
            "detected_issues": ["Distorted hand and unwanted watermark"],
            "severity": "critical",
            "evidence_frame_ref": "frame_001.png",
            "recommended_correction": "Regenerate Scene 1 image",
            "provider": "mock_vision",
        }

    res_fail = evaluate_image_visual_quality(scene_id=1, image_path=img, vision_evaluator=_mock_bad_vision)
    assert res_fail.status == "failed" and res_fail.score == 30 and res_fail.severity == "critical"


def test_real_cta_audio_duration_measurement_and_60s_gate(tmp_path: Path) -> None:
    wav_path = tmp_path / "cta_test.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=4", str(wav_path)],
        check=True,
    )
    measured = measure_audio_duration_seconds(wav_path)
    assert measured is not None and 3.8 <= measured <= 4.2

    # Weak hook, invalid transition, missing reveal, missing audio, >60s
    assert evaluate_opening_hook({"visual_description": "Random forest landscape with slow camera movement"})["strong"] is False
    assert validate_transition_contracts([{"scene_id": 1, "transition_type": "bad"}])["passed"] is False
    bible = build_production_bible({"story_title": "Test", "characters": [{"character_id": "fox", "name": "Fox"}]})
    assert bible["character_bible"][0]["character_id"] == "fox"

    over = audit_story_and_media_quality(
        scenes=[{"order_index": i, "story_phase": "PROCESS", "duration_seconds": 6, "narration_text": ""} for i in range(1, 11)],
        cta_config=build_cta_config({"enabled": True, "profile": "extended", "duration_seconds": measured}),
        export_meta={"output_file_path": "", "has_audio_stream": False, "verified_duration_seconds": 64.0},
    )
    assert over["passed"] is False
    assert any("REVEAL" in c for c in over["critical_failures"])
    assert any("exceeds hard maximum" in c for c in over["critical_failures"])
