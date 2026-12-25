"""Regression tests for TunTunToli Production Upgrade v2 (strictly mocked, 0 live credits)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, ensure_schema_migrations, get_db
from app.main import app
from app.models import Project
from app.services.agents.production_bible import (
    build_production_bible,
    build_script_quality_report,
    classify_motion_strategy,
    validate_image_prompt_quality,
)
from app.services.agents.script_intake import Agent1ScriptIntakeService
from app.services.audio_generation.audio_qc import (
    build_audio_production_plan,
    get_audio_provider_capabilities,
    run_audio_qc,
)
from app.services.providers.gemini_service import shared_gemini_service


def _make_test_client(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'v2_test.db'}"
    eng = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    ensure_schema_migrations(eng)
    SL = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    def override_get_db():
        db = SL()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), SL


def test_agent1_two_modes_immutable_original_and_approval_gate(tmp_path: Path, monkeypatch) -> None:
    client, SL = _make_test_client(tmp_path)

    async def mock_offline(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_offline)

    try:
        # Create two isolated projects A and B
        with SL() as db:
            pa = Project(title="Chocolate Making", topic="How chocolate is made", language="hindi")
            pb = Project(title="Solar Eclipse", topic="Solar eclipse science", language="hindi")
            db.add_all([pa, pb])
            db.commit()
            db.refresh(pa)
            db.refresh(pb)
            pa_id, pb_id = pa.id, pb.id

        # 1. Mode A: Topic proposal stops at awaiting_approval
        r_topic = client.post(
            f"/api/script-intake/projects/{pb_id}/analyze",
            json={
                "original_input": "सूर्य ग्रहण कैसे होता है? वैज्ञानिक कारण जानें।",
                "input_mode": "topic",
                "content_type": "science_fact",
            },
        )
        assert r_topic.status_code == 201
        assert r_topic.json()["approval_status"] == "awaiting_approval"

        # 2. Mode B: My Own Script preserves exact original_input
        rough_script = "एक किसान को खेत में सोने जैसा बीज मिला। 100% वैज्ञानिक शोध कहता है यह जादुई था।"
        r_own = client.post(
            f"/api/script-intake/projects/{pa_id}/analyze",
            json={
                "original_input": rough_script,
                "input_mode": "my_own_script",
                "content_type": "moral_story",
            },
        )
        assert r_own.status_code == 201
        d1 = r_own.json()
        assert d1["original_input"] == rough_script
        assert d1["approval_status"] == "awaiting_approval"
        assert d1["analysis"]["factual_claims_to_verify"], "Should flag factual claim for verification"
        assert all(f"[{p}]" in d1["revised_script"] for p in ("DECLARE", "ASSESSMENT", "ISOLATE", "PROCESS", "BUILD", "REVEAL"))

        # 3. Unapproved script blocks bulk image generation (HTTP 403)
        r_block = client.post("/api/images/bulk/start", json={"project_id": pa_id})
        assert r_block.status_code == 403
        assert "not approved" in r_block.json()["detail"].lower()

        # 4. Request changes keeps original_input unchanged and returns awaiting_approval
        r_chg = client.post(
            f"/api/script-intake/drafts/{d1['id']}/request-changes",
            json={"change_notes": "Make the hook punchier"},
        )
        assert r_chg.status_code == 200
        d2 = r_chg.json()
        assert d2["version"] > d1["version"]
        assert d2["original_input"] == rough_script
        assert d2["approval_status"] == "awaiting_approval"

        # 5. Regenerate keeps original_input unchanged
        r_reg = client.post(f"/api/script-intake/drafts/{d2['id']}/regenerate")
        assert r_reg.status_code == 200
        d3 = r_reg.json()
        assert d3["original_input"] == rough_script

        # 6. Explicit approval freezes version & sets project.script_approved=True
        r_app = client.post(f"/api/script-intake/drafts/{d3['id']}/approve", json={"confirm": True})
        assert r_app.status_code == 200
        d_app = r_app.json()
        assert d_app["approval_status"] == "approved"
        assert d_app["approved_script"] == d3["revised_script"]
        assert d_app["approved_at"] is not None

        with SL() as db:
            pa_after = db.get(Project, pa_id)
            assert pa_after is not None and pa_after.script_approved is True
            assert pa_after.approved_script_version_id == d_app["version_id"]

        # 7. Editing an APPROVED script creates a new version & INVALIDATES approval
        r_edit = client.patch(
            f"/api/script-intake/drafts/{d_app['id']}/edit",
            json={"revised_script": d_app["revised_script"] + "\n[REVEAL] नया अंत।"},
        )
        assert r_edit.status_code == 200
        d_edited = r_edit.json()
        assert d_edited["version"] > d_app["version"]
        assert d_edited["approval_status"] == "awaiting_approval"
        with SL() as db:
            assert db.get(Project, pa_id).script_approved is False

        # 8. Project isolation: Project A drafts do not leak into Project B
        pa_drafts = client.get(f"/api/script-intake/projects/{pa_id}/drafts").json()
        pb_drafts = client.get(f"/api/script-intake/projects/{pb_id}/drafts").json()
        assert all(d["project_id"] == pa_id for d in pa_drafts)
        assert all(d["project_id"] == pb_id for d in pb_drafts)
        assert all("किसान" not in d["original_input"] for d in pb_drafts)
    finally:
        app.dependency_overrides.clear()


def test_production_bible_no_mascot_leak_and_validators() -> None:
    handoff = {
        "story_title": "How Chocolate Is Made",
        "hook_line": "क्या आप जानते हैं चॉकलेट कैसे बनती है?",
        "seekh": "हर स्वाद के पीछे मेहनत होती है।",
        "aspect_ratio": "9:16",
        "characters": [
            {
                "character_id": "chef",
                "name": "Chef",
                "visual_appearance": "Friendly chocolatier wearing clean apron",
                "distinguishing_features": "Warm smile",
            }
        ],
        "objects": [
            {"object_id": "cocoa", "name": "Cocoa Bean", "color": "brown", "size": "small", "texture": "rough"}
        ],
    }
    bible = build_production_bible(handoff, content_type="process_transformation")
    bible_str = str(bible).lower()
    assert "tuntun" not in bible_str
    assert "kallu" not in bible_str
    assert "crow" not in bible_str
    assert bible["character_bible"][0]["character_id"] == "chef"

    # Motion strategies
    k_proc, _ = classify_motion_strategy(content_type="process_transformation")
    k_edu, _ = classify_motion_strategy(content_type="science_fact")
    k_com, _ = classify_motion_strategy(content_type="comedy_story", emotion="playful")
    assert (k_proc, k_edu, k_com) == ("process", "educational", "comedy")

    # Image prompt validator distinguishes deterministic check from visual eval
    good_ip = (
        "Close-up of glossy dark cocoa beans on a rustic table in warm light. "
        "No text, no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks."
    )
    res_good = validate_image_prompt_quality(good_ip, "How Chocolate Is Made")
    assert res_good["passed"] is True
    assert res_good["visual_evaluation_status"] == "not_evaluated"

    bad_ip = "How Chocolate Is Made (part 2/2) Visual Guide"
    res_bad = validate_image_prompt_quality(bad_ip, "How Chocolate Is Made")
    assert res_bad["passed"] is False
    assert len(res_bad["issues"]) >= 3

    # Script quality report
    valid_script = "\n".join([
        "[DECLARE] क्या आप जानते हैं आपकी पसंदीदा चॉकलेट असल में पेड़ के बीज से कैसे बनती है?",
        "[ASSESSMENT] सबसे पहले पके कोको फलों से ताज़े बीज निकालकर उन्हें धूप में अच्छे से सुखाया जाता है।",
        "[ISOLATE] यहीं से सबसे जरूरी प्रक्रिया शुरू होती है क्योंकि सही तापमान ही असली स्वाद तय करता है।",
        "[PROCESS] इसके बाद सूखे बीजों को धीरे-धीरे भूनकर बारीक पीसते हैं और मक्खन मिलाते हैं।",
        "[BUILD] वैज्ञानिक तापमान नियंत्रित करते हैं ताकि मिश्रण बिल्कुल चिकना और चमकदार बन सके।",
        "[REVEAL] और ऐसे तैयार होती है स्वादिष्ट चॉकलेट — हर छोटे स्वाद के पीछे बड़ी मेहनत होती है!",
    ])
    sq = build_script_quality_report(valid_script, handoff=handoff, content_type="process_transformation")
    assert sq["passed"] is True
    assert sq["factual_claims_requiring_verification"]


def test_audio_plan_capabilities_and_qc(tmp_path: Path) -> None:
    caps_piper = get_audio_provider_capabilities("piper")
    assert caps_piper["supports_hindi"] is True
    assert caps_piper["supports_emotion_control"] is False

    caps_none = get_audio_provider_capabilities("none")
    assert caps_none["supports_hindi"] is False

    plan = build_audio_production_plan(
        [
            {"id": 1, "order_index": 1, "speaker": "chef", "dialogue_hindi": "नमस्ते दोस्तों!", "duration_seconds": 6},
            {"id": 2, "order_index": 2, "speaker": "chef", "dialogue_hindi": "अब कोको भूनते हैं।", "duration_seconds": 6},
        ],
        production_bible={"character_bible": [{"character_id": "chef", "voice_identity": "voice_chef_01"}]},
    )
    assert plan["segments"][0]["voice_profile"] == "voice_chef_01"
    assert plan["segments"][1]["voice_profile"] == "voice_chef_01"
    assert plan["target_loudness_lufs"] == -16.0

    # Missing audio triggers critical failure
    qc_missing = run_audio_qc(tmp_path / "does_not_exist.wav")
    assert qc_missing["passed"] is False
    assert qc_missing["critical_failure"] is True


def test_gemini_provider_failure_modes_fallback_cleanly() -> None:
    svc = Agent1ScriptIntakeService()
    failure_statuses = [
        "error_429_rate_limit",
        "error_500_server",
        "invalid_model",
        "timeout",
        "invalid_json",
        "empty_response",
    ]
    for status in failure_statuses:
        async def _mock_fail(agent_name: str, prompt: str, _s=status):
            return None, _s

        with patch.object(shared_gemini_service, "generate_json", side_effect=_mock_fail):
            analysis, report, revised, src = asyncio.run(
                svc.analyze_and_improve_script(
                    original_input="एक छोटा पिल्ला बगीचे में खेल रहा था और उसे एक गेंद मिली।",
                    title="पिल्ला और गेंद",
                    content_type="moral_story",
                )
            )
            assert src.startswith("fallback"), f"Expected honest fallback for {status}, got {src}"
            assert isinstance(analysis, dict) and isinstance(report, dict)
            assert "[DECLARE]" in revised and "[REVEAL]" in revised
