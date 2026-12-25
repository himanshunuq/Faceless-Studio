import asyncio
from pathlib import Path
import time
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, ensure_schema_migrations, get_db
from app.main import app
from app.models import BulkAudioJob
from app.schemas import BulkAudioStartRequest
from app.services.agents import AnimationPromptAgent, ImagePromptAgent
from app.services.agents.qc_agent import FinalQualityControlAgent
from app.services.audio_generation.audio_generation_manager import (
    BulkAudioGenerationManager,
    recover_interrupted_audio_jobs,
)
from app.services.audio_generation.hindi_tts_service import HindiTTSService
from app.services.providers.text_providers import (
    fallback_story_script_payload,
    fallback_structured_storyboard,
)


def _make_client_and_session(tmp_path: Path):
    settings.media_root = str(tmp_path / "media")
    settings.media_root_path.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_phase1_8scene_moral_and_10scene_comedy_formats() -> None:
    moral = fallback_story_script_payload(
        title="लालची बंदर की सीख",
        hook_question="क्या एक मुट्ठी मूंगफली की वजह से बंदर मुसीबत में फँस जाएगा?",
        angle="Moral story",
        language="hindi",
        target_duration_seconds=56,
    )
    moral_scenes = fallback_structured_storyboard(moral["handoff"], "3D cartoon, 9:16")
    assert len(moral_scenes) == 8
    assert sum(s["duration_seconds"] for s in moral_scenes) == 56
    assert all(s["dialogue_hindi"].strip() for s in moral_scenes)
    assert moral_scenes[0]["phase"] == "hook"
    assert moral_scenes[-1]["phase"] == "seekh"

    comedy = fallback_story_script_payload(
        title="नटखट चिड़िया का मज़ेदार दिन",
        hook_question="टुनटुन ने आज कालू कौवे को कैसे छकाया?",
        angle="Comedy episode",
        language="hindi",
        target_duration_seconds=60,
    )
    comedy_scenes = fallback_structured_storyboard(comedy["handoff"], "3D cartoon, 9:16")
    assert len(comedy_scenes) == 10
    assert sum(s["duration_seconds"] for s in comedy_scenes) == 60
    assert all(s["dialogue_hindi"].strip() for s in comedy_scenes)


def test_phase2_prompt_agents_ref_sheet_and_mouth_sync() -> None:
    script = fallback_story_script_payload(
        title="टुनटुन और सुनहरा फल",
        hook_question="क्या जंगल में मिला ये फल असली सोना है?",
        angle="Moral story",
        language="hindi",
        target_duration_seconds=56,
    )
    handoff = script["handoff"]
    scenes = fallback_structured_storyboard(handoff, "3D cartoon, 9:16")

    img_scenes, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    assert "character reference sheet" in img_scenes[0]["character_reference_sheet_prompt"].lower()
    assert "no text, no watermark, no logo, no extra main character" in img_scenes[0]["negative_prompt"]

    anim_scenes, _ = asyncio.run(AnimationPromptAgent().enrich_storyboard(img_scenes, handoff))
    for sc in anim_scenes:
        vp = sc["video_prompt"].lower()
        assert "no text, no watermark, no extra characters, no changed face, no frozen character" in vp
        if sc["speaker"] == "narrator" and not sc.get("dialogues"):
            assert "mouth closed, reacting expression only" in vp
        else:
            assert "mouth moves in sync with the hindi dialogue, one speaker at a time" in vp


def test_phase3_hindi_tts_service_and_bulk_audio_duration_qc(tmp_path: Path) -> None:
    import pytest

    with pytest.raises(ValueError, match="non-commercial"):
        HindiTTSService(provider="coqui_xtts")

    client, sf = _make_client_and_session(tmp_path)
    proj = client.post(
        "/api/projects",
        json={"title": "Audio Test", "topic": "Moral story", "language": "hindi"},
    ).json()
    s1 = client.post(
        f"/api/projects/{proj['id']}/scenes",
        json={
            "order_index": 1,
            "story_phase": "DECLARE",
            "title": "Hook",
            "dialogue_hindi": "एक समय की बात है।",
            "speaker": "narrator",
            "duration_seconds": 7,
        },
    ).json()
    s2 = client.post(
        f"/api/projects/{proj['id']}/scenes",
        json={
            "order_index": 2,
            "story_phase": "REVEAL",
            "title": "Seekh",
            "dialogue_hindi": "लालच बुरी बला है।",
            "speaker": "टुनटुन",
            "duration_seconds": 7,
        },
    ).json()

    class MockTTS(HindiTTSService):
        def synthesize_to_mp3(self, text: str, output_mp3_path: Path, speaker: str = "narrator") -> float:
            output_mp3_path.parent.mkdir(parents=True, exist_ok=True)
            output_mp3_path.write_bytes(b"ID3-FAKE-MP3")
            # Scene 2 intentionally exceeds 7s to test QC fail without trimming
            return 5.2 if "एक समय" in text else 9.5

    mgr = BulkAudioGenerationManager()
    with sf() as db:
        job = mgr.start_job(
            BulkAudioStartRequest(project_id=proj["id"]),
            db,
            sf,
            tts_service=MockTTS(provider="piper"),
        )

    for _ in range(30):
        time.sleep(0.05)
        with sf() as db:
            cur = mgr.get_job(job.job_id, db)
            if cur.status in ("completed", "failed"):
                break

    assert cur.status == "failed"
    assert cur.scenes[0].status == "completed"
    assert cur.scenes[0].audio_path.startswith("/media/audio/")
    assert cur.scenes[1].status == "qc_failed"
    assert "exceeds scene duration" in cur.scenes[1].error_message

    # Startup recovery test
    with sf() as db:
        row = db.get(BulkAudioJob, job.job_id)
        row.status = "running"
        db.commit()
        recovered = recover_interrupted_audio_jobs(db)
        assert recovered == 1
        assert db.get(BulkAudioJob, job.job_id).status == "paused"

    app.dependency_overrides.clear()


def test_phase4_and_phase5_qc_checklist_and_export_60s_cap(tmp_path: Path) -> None:
    script = fallback_story_script_payload(
        title="टुनटुन और सुनहरा फल",
        hook_question="क्या जंगल में मिला ये फल असली सोना है?",
        angle="Moral story",
        language="hindi",
        target_duration_seconds=56,
    )
    handoff = script["handoff"]
    scenes = fallback_structured_storyboard(handoff, "3D cartoon, 9:16")
    img_scenes, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    anim_scenes, _ = asyncio.run(AnimationPromptAgent().enrich_storyboard(img_scenes, handoff))

    report = FinalQualityControlAgent().evaluate(anim_scenes, handoff)
    assert report.qc_status == "PASS"
    assert len(report.checklist) == 10
    assert all(item.passed for item in report.checklist)

    # Export > 60s hard cap check
    client, _ = _make_client_and_session(tmp_path)
    proj = client.post("/api/projects", json={"title": "TooLong", "topic": "Test", "language": "hindi"}).json()
    for i in range(1, 3):
        client.post(
            f"/api/projects/{proj['id']}/scenes",
            json={"order_index": i, "story_phase": "DECLARE", "title": f"S{i}", "duration_seconds": 35},
        )
    res = client.post(
        f"/api/exports/projects/{proj['id']}/render",
        json={"resolution": "1080x1920", "fps": 30, "include_subtitles": False, "bgm_volume": 0.18, "use_images_as_fallback": True},
    )
    assert res.status_code == 201
    assert res.json()["status"] == "failed"
    assert "exceeds 60s" in res.json()["error_message"]
    assert res.json()["openshot_project_path"].endswith(".osp")

    # OpenShot status endpoint & .osp file content check
    os_status = client.get("/api/exports/openshot-status")
    assert os_status.status_code == 200
    assert os_status.json()["osp_project_export"] is True
    osp_rel = res.json()["openshot_project_path"].removeprefix("/media/")
    osp_file = settings.media_root_path / osp_rel
    assert osp_file.is_file()
    import json as _json
    osp_json = _json.loads(osp_file.read_text(encoding="utf-8"))
    assert osp_json["width"] == 1080 and osp_json["height"] == 1920
    assert len(osp_json["layers"]) == 3
    app.dependency_overrides.clear()
