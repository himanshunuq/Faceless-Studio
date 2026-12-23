from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.main import app


def _make_test_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_studio.db"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine, future=True)
    Base.metadata.create_all(bind=test_engine)

    settings.media_root = str(tmp_path / "media")
    settings.media_root_path.mkdir(parents=True, exist_ok=True)
    settings.ai_text_provider = "none"
    settings.gemini_api_key = ""

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def test_health_check(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_project_scene_and_asset_lifecycle(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)

    # 1. Create project
    proj_res = client.post(
        "/api/projects",
        json={
            "title": "Test Hindi Short",
            "topic": "मोबाइल चार्जर कैसे काम करता है?",
            "language": "hi",
            "platform_target": "youtube_shorts",
        },
    )
    assert proj_res.status_code == 201
    project = proj_res.json()
    assert project["status"] == "not_started"

    # 2. Update project status
    patch_res = client.patch(f"/api/projects/{project['id']}", json={"status": "in_progress"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "in_progress"

    # 3. Create scene
    scene_res = client.post(
        f"/api/projects/{project['id']}/scenes",
        json={
            "order_index": 1,
            "story_phase": "DECLARE",
            "title": "Opening Hook",
            "narration_text": "क्या आपने कभी सोचा है?",
            "image_prompt": "Vertical 9:16 3D render of phone charger",
            "video_prompt": "Slow push in, 5s",
            "duration_seconds": 5,
        },
    )
    assert scene_res.status_code == 201
    scene = scene_res.json()
    assert scene["story_phase"] == "DECLARE"

    # 4. Upload manual asset
    upload_res = client.post(
        "/api/assets/upload",
        data={
            "project_id": str(project["id"]),
            "scene_id": str(scene["id"]),
            "asset_type": "image",
            "source_tool": "Meta AI",
            "notes": "Generated manually in Meta AI",
        },
        files={"file": ("scene1.png", b"fake-png-bytes", "image/png")},
    )
    assert upload_res.status_code == 201
    asset = upload_res.json()
    assert asset["source_tool"] == "Meta AI"
    assert asset["file_size_bytes"] == len(b"fake-png-bytes")

    # 5. Stats check
    stats_res = client.get("/api/projects/stats")
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total_projects"] == 1
    assert stats["total_scenes"] == 1
    assert stats["total_assets"] == 1

    # 6. Delete asset & project
    del_asset = client.delete(f"/api/assets/{asset['id']}")
    assert del_asset.status_code == 204
    del_proj = client.delete(f"/api/projects/{project['id']}")
    assert del_proj.status_code == 204


def test_character_profile_crud(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)
    res = client.post(
        "/api/characters",
        json={
            "name": "Electron Mascot",
            "description": "Glowing blue orb",
            "visual_style": "3D Pixar style",
        },
    )
    assert res.status_code == 201
    char_id = res.json()["id"]

    dup = client.post(
        "/api/characters",
        json={"name": "Electron Mascot", "description": "Duplicate"},
    )
    assert dup.status_code == 409

    list_res = client.get("/api/characters")
    assert len(list_res.json()) == 1

    del_res = client.delete(f"/api/characters/{char_id}")
    assert del_res.status_code == 204


def test_phase2_topic_script_and_storyboard_generation(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)

    # Provider status
    status_res = client.get("/api/ai/provider-status")
    assert status_res.status_code == 200
    assert status_res.json()["active_text_provider"] == "manual_template"

    # Topic research
    topics_res = client.post(
        "/api/ai/topics",
        json={"niche": "Mobile Tech", "language": "hi", "platform_target": "youtube_shorts", "count": 3},
    )
    assert topics_res.status_code == 200
    ideas = topics_res.json()["ideas"]
    assert len(ideas) == 3

    # Create project + character
    proj = client.post(
        "/api/projects",
        json={"title": "Charger Video", "topic": ideas[0]["hook_question"], "language": "hi"},
    ).json()
    char = client.post(
        "/api/characters",
        json={"name": "Blue Orb", "description": "Cute glowing cyan orb"},
    ).json()

    # Generate 6-phase script
    script_res = client.post(
        f"/api/ai/projects/{proj['id']}/generate-script",
        json={"language": "hi", "target_duration_seconds": 35},
    )
    assert script_res.status_code == 200
    assert "[DECLARE]" in script_res.json()["project"]["script_text"]

    # Generate storyboard with character consistency
    sb_res = client.post(
        f"/api/ai/projects/{proj['id']}/generate-storyboard",
        json={"character_id": char["id"], "scene_count": 6, "replace_existing": True},
    )
    assert sb_res.status_code == 200
    scenes = sb_res.json()["scenes"]
    assert len(scenes) == 6
    assert "Blue Orb" in scenes[0]["image_prompt"]
    assert scenes[0]["camera_angle"] != ""
    assert scenes[0]["lighting_environment"] != ""


def test_phase3_character_reference_asset_replace_and_reorder(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)

    char = client.post(
        "/api/characters",
        json={"name": "Ref Char", "description": "Robot mascot"},
    ).json()
    ref_res = client.post(
        f"/api/characters/{char['id']}/reference-image",
        files={"file": ("ref.png", b"ref-image-bytes", "image/png")},
    )
    assert ref_res.status_code == 200
    assert ref_res.json()["reference_image_path"].startswith("/media/characters/")

    proj = client.post(
        "/api/projects",
        json={"title": "Phase 3 Test", "topic": "Test topic", "language": "hi"},
    ).json()
    s1 = client.post(
        f"/api/projects/{proj['id']}/scenes",
        json={"order_index": 1, "story_phase": "DECLARE", "title": "First"},
    ).json()
    s2 = client.post(
        f"/api/projects/{proj['id']}/scenes",
        json={"order_index": 2, "story_phase": "REVEAL", "title": "Second"},
    ).json()

    # Reorder scenes
    reorder_res = client.post(
        f"/api/projects/{proj['id']}/scenes/reorder",
        json=[{"id": s1["id"], "order_index": 2}, {"id": s2["id"], "order_index": 1}],
    )
    assert reorder_res.status_code == 200
    assert reorder_res.json()[0]["id"] == s2["id"]

    # Upload and replace voiceover asset
    up = client.post(
        "/api/assets/upload",
        data={
            "project_id": str(proj["id"]),
            "scene_id": str(s1["id"]),
            "asset_type": "voiceover",
            "source_tool": "Manual Mic",
        },
        files={"file": ("vo1.mp3", b"old-audio", "audio/mpeg")},
    ).json()

    rep = client.post(
        f"/api/assets/{up['id']}/replace",
        files={"file": ("vo1_v2.mp3", b"new-longer-audio", "audio/mpeg")},
    )
    assert rep.status_code == 200
    assert rep.json()["file_name"] == "vo1_v2.mp3"
    assert rep.json()["file_size_bytes"] == len(b"new-longer-audio")


def test_phase4_subtitles_and_export_job(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)

    ff = client.get("/api/exports/ffmpeg-status")
    assert ff.status_code == 200
    assert "installed" in ff.json()

    proj = client.post(
        "/api/projects",
        json={"title": "Export Test", "topic": "Charger", "language": "hi"},
    ).json()
    sc = client.post(
        f"/api/projects/{proj['id']}/scenes",
        json={
            "order_index": 1,
            "story_phase": "DECLARE",
            "title": "Hook",
            "narration_text": "क्या आपने कभी सोचा है?",
            "duration_seconds": 5,
        },
    ).json()

    # SRT preview
    srt = client.get(f"/api/exports/projects/{proj['id']}/subtitles.srt")
    assert srt.status_code == 200
    assert "00:00:00,000 --> 00:00:05,000" in srt.text
    assert "क्या आपने कभी सोचा है?" in srt.text

    # Upload an image so fallback assembly builds full FFmpeg command
    client.post(
        "/api/assets/upload",
        data={
            "project_id": str(proj["id"]),
            "scene_id": str(sc["id"]),
            "asset_type": "image",
            "source_tool": "Meta AI",
        },
        files={"file": ("s1.png", b"fake-img", "image/png")},
    )

    render_res = client.post(
        f"/api/exports/projects/{proj['id']}/render",
        json={
            "resolution": "1080x1920",
            "fps": 30,
            "include_subtitles": True,
            "bgm_volume": 0.18,
            "use_images_as_fallback": True,
        },
    )
    assert render_res.status_code == 201
    job = render_res.json()
    assert job["subtitle_file_path"].endswith(".srt")
    assert "ffmpeg" in job["ffmpeg_command"]

    history = client.get(f"/api/exports?project_id={proj['id']}")
    assert history.status_code == 200
    assert len(history.json()) == 1


def test_phase5_qa_approval_and_phase6_integrations(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)

    proj = client.post(
        "/api/projects",
        json={"title": "QA Test", "topic": "Battery", "language": "hi"},
    ).json()

    # QA before scenes/audio -> overall_ready False
    qa_empty = client.get(f"/api/review/projects/{proj['id']}/qa")
    assert qa_empty.status_code == 200
    assert qa_empty.json()["overall_ready"] is False

    # Add scene + image + voiceover
    sc = client.post(
        f"/api/projects/{proj['id']}/scenes",
        json={
            "order_index": 1,
            "story_phase": "DECLARE",
            "title": "Hook",
            "narration_text": "टेस्ट नैरेशन",
            "duration_seconds": 5,
        },
    ).json()
    client.post(
        "/api/assets/upload",
        data={"project_id": str(proj["id"]), "scene_id": str(sc["id"]), "asset_type": "image"},
        files={"file": ("s1.png", b"img", "image/png")},
    )
    client.post(
        "/api/assets/upload",
        data={"project_id": str(proj["id"]), "asset_type": "voiceover"},
        files={"file": ("vo.mp3", b"aud", "audio/mpeg")},
    )

    qa_ready = client.get(f"/api/review/projects/{proj['id']}/qa")
    assert qa_ready.status_code == 200
    assert qa_ready.json()["overall_ready"] is True

    # Manual approve
    app_res = client.post(f"/api/review/projects/{proj['id']}/approve")
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved"

    # Phase 6 integrations list
    int_res = client.get("/api/integrations")
    assert int_res.status_code == 200
    ids = {item["id"] for item in int_res.json()}
    assert "youtube_data_api" in ids
    assert "meta_graph_api" in ids
    assert "meta_ai_web" in ids


def test_shared_gemini_service_and_six_agents(tmp_path: Path) -> None:
    import asyncio
    from app.services.agents import (
        AnimationPromptAgent,
        ContentScriptAgent,
        ImagePromptAgent,
        QualityControlAgent,
        ResearchAgent,
        ScenePlanningAgent,
    )
    from app.services.providers.gemini_service import shared_gemini_service

    client = _make_test_client(tmp_path)
    orig_key = settings.gemini_api_key
    settings.gemini_api_key = ""
    try:
        # Run all 6 agents (deterministic fallback + per-agent usage tracking without live network calls)
        ideas, _, _ = asyncio.run(ResearchAgent().run("TunTunToli Kids Moral Stories", "hi", "youtube_shorts", 3))
        assert len(ideas) == 3

        script_data, _, _ = asyncio.run(ContentScriptAgent().run("TunTunToli: ईमानदारी की कहानी", "hi", "warm", 45))
        assert "[DECLARE]" in script_data["script_text"]

        scenes_data, _, _ = asyncio.run(
            ScenePlanningAgent().run("TunTunToli", script_data["script_text"], "Cute bird TunTun", "3D Pixar", 10)
        )
        assert len(scenes_data) == 10

        img_data, _ = asyncio.run(ImagePromptAgent().refine("Hook", "Bird in forest", "Cute bird TunTun", "3D Pixar"))
        assert "image_prompt" in img_data

        anim_data, _ = asyncio.run(AnimationPromptAgent().refine("Hook", img_data["image_prompt"], 5))
        assert "video_prompt" in anim_data

        # Verify per-agent usage tracking endpoint
        usage_res = client.get("/api/ai/usage")
        assert usage_res.status_code == 200
        usage = usage_res.json()
        for agent_key in ["research_agent", "content_script_agent", "scene_planning_agent", "image_prompt_agent", "animation_prompt_agent"]:
            assert agent_key in usage
            assert usage[agent_key]["calls"] >= 1
    finally:
        settings.gemini_api_key = orig_key


def test_content_script_agent_gemini_parsing_and_story_fallback(monkeypatch) -> None:
    import asyncio
    from app.services.agents import ContentScriptAgent
    from app.services.providers.gemini_service import shared_gemini_service

    topic_obj = {
        "title": "TunTun aur Sona Anda",
        "hook_question": "Kya lalach ka fal meetha hota hai?",
        "angle": "A short fable about a greedy crow trying to steal TunTun's shiny golden egg.",
        "suggested_phases": ["DECLARE", "ASSESSMENT", "ISOLATE", "PROCESS", "BUILD", "REVEAL"],
    }

    # 1. Successful Gemini parsing (even when Gemini returns nested phases dict & list tags/hashtags)
    async def mock_generate_ok(agent_name: str, prompt: str):
        assert "TunTun aur Sona Anda" in prompt
        return (
            {
                "phases": {
                    "DECLARE": "क्या लालच का फल सच में मीठा होता है?",
                    "ASSESSMENT": "जंगल में नन्ही टुनटुन चिड़िया और एक लालची कौआ रहते थे।",
                    "ISOLATE": "एक दिन टुनटुन को सुनहरा अंडा मिला।",
                    "PROCESS": "कौए ने कहा — यह मुझे दे दो!",
                    "BUILD": "कौआ लालच में फंस गया और टुनटुन ने मदद की।",
                    "REVEAL": "ईमानदारी में ही सच्ची खुशी है।",
                },
                "seo_title": "TunTun और सुनहरा अंडा | Hindi Moral Story",
                "seo_description": "टुनटुन चिड़िया और लालची कौए की प्यारी कहानी।",
                "hashtags": ["TunTunToli", "HindiKahaniya"],
                "tags": ["tuntuntoli", "moral story"],
            },
            "ok",
        )

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_generate_ok)
    data, src, _ = asyncio.run(ContentScriptAgent().run(topic_obj, "hi", "warm_emotional", 45))
    assert src == "gemini"
    assert "[DECLARE]" in data["script_text"]
    assert "[REVEAL]" in data["script_text"]
    assert "#TunTunToli" in data["hashtags"]
    assert "tuntuntoli, moral story" == data["tags"]

    # 2. Fallback behavior preserves story topic & avoids science tags
    async def mock_generate_fail(agent_name: str, prompt: str):
        return None, "simulated_parse_error"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_generate_fail)
    fb_data, fb_src, _ = asyncio.run(ContentScriptAgent().run(topic_obj, "hi", "warm_emotional", 45))
    assert fb_src.startswith("fallback")
    assert "TunTun aur Sona Anda" in fb_data["seo_title"]
    assert "टुनटुन" in fb_data["script_text"]
    assert "#ScienceInHindi" not in fb_data["hashtags"]
    assert "#HowItWorks" not in fb_data["hashtags"]


def test_content_script_agent_phase_label_validation(monkeypatch) -> None:
    import asyncio
    import re
    from app.services.agents import ContentScriptAgent, REQUIRED_PHASES
    from app.services.providers.gemini_service import shared_gemini_service

    topic_obj = {
        "title": "लालची कौवा और सुनहरे अंडे का सच",
        "hook_question": "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
        "angle": "सस्पेंस और लालच का परिणाम",
    }

    # 1. Malformed phase label [ISولات] must be rejected by validation (not silently accepted)
    async def mock_malformed(agent_name: str, prompt: str):
        return (
            {
                "script_text": (
                    "[DECLARE] हुक [ASSESSMENT] जांच [ISولات] चोरी "
                    "[PROCESS] खोज [BUILD] धूप [REVEAL] अंत"
                ),
                "seo_title": "Test Title",
                "seo_description": "Test description for story.",
                "hashtags": "#TunTunToli",
            },
            "ok",
        )

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_malformed)
    mal_data, mal_src, _ = asyncio.run(ContentScriptAgent().run(topic_obj, "hi", "warm", 38))
    assert mal_src.startswith("fallback")
    assert "Malformed or unexpected phase label(s)" in mal_src
    assert tuple(re.findall(r"\[([^\]]+)\]", mal_data["script_text"])) == REQUIRED_PHASES

    # 2. Missing phase (BUILD omitted) must be rejected by validation
    async def mock_missing(agent_name: str, prompt: str):
        return (
            {
                "script_text": "[DECLARE] हुक [ASSESSMENT] जांच [ISOLATE] चोरी [PROCESS] खोज [REVEAL] अंत",
                "seo_title": "Test Title",
                "seo_description": "Test description for story.",
                "hashtags": "#TunTunToli",
            },
            "ok",
        )

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_missing)
    miss_data, miss_src, _ = asyncio.run(ContentScriptAgent().run(topic_obj, "hi", "warm", 38))
    assert miss_src.startswith("fallback")
    assert "missing: ['BUILD']" in miss_src
    assert tuple(re.findall(r"\[([^\]]+)\]", miss_data["script_text"])) == REQUIRED_PHASES


def test_agent2_to_agent3_structured_handoff_and_validation(monkeypatch) -> None:
    import asyncio
    from app.services.agents import ContentScriptAgent, ScenePlanningAgent
    from app.services.providers.gemini_service import shared_gemini_service
    from app.services.providers.text_providers import fallback_story_script_payload

    # 1. Generate structured Agent 2 fallback handoff (multi-character + object)
    fb = fallback_story_script_payload(
        "लालची कौवा और सुनहरे अंडे का सच",
        "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
        "सस्पेंस और लालच का परिणाम",
        "hi",
        37,
    )
    handoff = fb["handoff"]
    assert len(handoff["phases"]) == 6
    assert len(handoff["characters"]) == 2
    assert len(handoff["objects"]) == 1

    # 2. Valid multi-shot Agent 3 response from Gemini
    valid_scenes = [
        {
            "order_index": idx + 1,
            "story_phase": p["phase_name"],
            "title": f"Shot {idx + 1}",
            "narration_text": p["narration"],
            "dialogues": p["dialogues"],
            "visual_description": p["visual_description"],
            "character_ids": ["tuntun", "kallu_crow"] if idx == 5 else (["kallu_crow"] if idx in (2, 4) else ["tuntun"]),
            "object_ids": [] if p["phase_name"] == "PROCESS" else ["golden_fruit"],
            "character_actions": "Expressive action",
            "camera_angle": "Medium close-up, 9:16 vertical",
            "lighting_environment": "Warm forest sunlight",
            "duration_seconds": p["duration_seconds"],
        }
        for idx, p in enumerate(handoff["phases"])
    ]

    async def mock_sb_ok(agent_name: str, prompt: str):
        return valid_scenes, "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_sb_ok)
    scenes, src, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    assert src == "gemini"
    assert len(scenes) == 6
    assert sum(s["duration_seconds"] for s in scenes) == handoff["target_duration_seconds"]

    # 3. Undefined character_id must trigger validation_error -> fallback
    bad_char_scenes = [dict(s) for s in valid_scenes]
    bad_char_scenes[0]["character_ids"] = ["unknown_fox"]

    async def mock_sb_bad_char(agent_name: str, prompt: str):
        return bad_char_scenes, "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_sb_bad_char)
    _, src_bad_char, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    assert src_bad_char.startswith("fallback")
    assert "undefined character_id" in src_bad_char

    # 4. Duration mismatch (>2s) must trigger validation_error -> fallback
    bad_dur_scenes = [dict(s) for s in valid_scenes]
    bad_dur_scenes[0]["duration_seconds"] = 20

    async def mock_sb_bad_dur(agent_name: str, prompt: str):
        return bad_dur_scenes, "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_sb_bad_dur)
    _, src_bad_dur, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    assert src_bad_dur.startswith("fallback")
    assert "outside +/-2s tolerance" in src_bad_dur

    # 5. Backwards compatibility with legacy Agent 3 callers
    async def mock_legacy_none(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_legacy_none)
    legacy_scenes, legacy_src, _ = asyncio.run(
        ScenePlanningAgent().run("Legacy Topic", "Line 1\nLine 2", "Blue Orb", "3D Pixar", 4)
    )
    assert legacy_src.startswith("fallback")
    assert len(legacy_scenes) == 4


def test_api_structured_handoff_persistence_and_error_cases(tmp_path: Path, monkeypatch) -> None:
    import json
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    from app.services.providers.gemini_service import shared_gemini_service
    from app.services.providers.text_providers import fallback_story_script_payload

    client = _make_test_client(tmp_path)

    # 1. Create project
    proj = client.post(
        "/api/projects",
        json={
            "title": "लालची कौवा और सुनहरे अंडे का सच",
            "topic": "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
            "language": "hi",
            "notes": "Angle: सस्पेंस और लालच का परिणाम",
        },
    ).json()

    # 2. Missing handoff when strict mode (use_legacy_if_no_handoff=False) -> 400
    no_ho = client.post(
        f"/api/ai/projects/{proj['id']}/generate-storyboard",
        json={"use_legacy_if_no_handoff": False},
    )
    assert no_ho.status_code == 400

    # 3. Generate Script (Gemini failure -> story fallback still persists valid StoryHandoffPayload!)
    async def mock_fail(agent_name: str, prompt: str):
        return None, "simulated_gemini_503"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_fail)
    gs_res = client.post(
        f"/api/ai/projects/{proj['id']}/generate-script",
        json={"language": "hi", "target_duration_seconds": 38},
    )
    assert gs_res.status_code == 200
    saved_proj = gs_res.json()["project"]
    assert saved_proj["story_handoff_json"] != ""

    # 4. Reopen project (GET /api/projects/{id}) and generate storyboard from saved handoff
    reopened = client.get(f"/api/projects/{proj['id']}").json()
    assert reopened["story_handoff_json"] == saved_proj["story_handoff_json"]

    sb_res = client.post(
        f"/api/ai/projects/{proj['id']}/generate-storyboard",
        json={"visual_style": "3D Pixar, vertical 9:16", "replace_existing": True},
    )
    assert sb_res.status_code == 200
    scenes = sb_res.json()["scenes"]
    assert len(scenes) == 6
    assert sum(s["duration_seconds"] for s in scenes) == 38
    dlgs = json.loads(scenes[2]["dialogues_json"])
    assert len(dlgs) == 1
    assert dlgs[0]["speaker"] == "कालू कौवा"

    # 5. Invalid saved handoff JSON -> 422 (must NOT silently switch to legacy)
    client.patch(f"/api/projects/{proj['id']}", json={"story_handoff_json": "{corrupt-json"})
    bad_ho = client.post(
        f"/api/ai/projects/{proj['id']}/generate-storyboard",
        json={"use_legacy_if_no_handoff": True},
    )
    assert bad_ho.status_code == 422

    # 6. Database persistence failure -> 500
    client.patch(f"/api/projects/{proj['id']}", json={"story_handoff_json": saved_proj["story_handoff_json"]})

    def broken_commit(self):
        raise SQLAlchemyError("disk full")

    monkeypatch.setattr(Session, "commit", broken_commit)
    db_err = client.post(
        f"/api/ai/projects/{proj['id']}/generate-storyboard",
        json={"replace_existing": True},
    )
    assert db_err.status_code == 500


def test_agent3_visibility_and_canonical_character_validation(monkeypatch) -> None:
    import asyncio
    from app.services.agents import ScenePlanningAgent
    from app.services.providers.gemini_service import shared_gemini_service
    from app.services.providers.text_providers import fallback_story_script_payload

    fb = fallback_story_script_payload(
        "लालची कौवा और सुनहरे अंडे का सच",
        "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
        "सस्पेंस और लालच का परिणाम",
        "hi",
        37,
    )
    handoff = fb["handoff"]

    base_scenes = [
        {
            "order_index": idx + 1,
            "story_phase": p["phase_name"],
            "title": f"Shot {idx + 1}",
            "narration_text": p["narration"],
            "dialogues": p["dialogues"],
            "visual_description": p["visual_description"],
            "character_ids": ["tuntun", "kallu_crow"] if idx == 5 else (["kallu_crow"] if idx in (2, 4) else ["tuntun"]),
            "object_ids": [] if p["phase_name"] == "PROCESS" else ["golden_fruit"],
            "character_description": "cute bird",  # Intentionally generic to test canonical enforcement
            "character_actions": "Expressive action",
            "object_position": "Center" if p["phase_name"] != "PROCESS" else "Not present",
            "foreground_background": "FG: character; BG: forest",
            "camera_angle": "Medium close-up, 9:16 vertical",
            "lighting_environment": "Warm forest sunlight",
            "duration_seconds": p["duration_seconds"],
        }
        for idx, p in enumerate(handoff["phases"])
    ]

    # 1. Valid visibility enforces canonical TunTun & Kallu descriptions
    async def mock_ok(agent_name: str, prompt: str):
        return base_scenes, "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_ok)
    scenes, src, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    assert src == "gemini"
    assert "sky-blue head crest" in scenes[0]["character_description"]
    assert "crooked tail feather" not in scenes[0]["character_description"]  # Kallu not in Scene 1
    assert "crooked tail feather" in scenes[2]["character_description"]
    assert scenes[3]["object_ids"] == []  # Empty nest has no golden_fruit

    # 2. Empty-nest scene falsely including golden_fruit must be rejected
    bad_empty_nest = [dict(s) for s in base_scenes]
    bad_empty_nest[3]["object_ids"] = ["golden_fruit"]

    async def mock_bad_empty(agent_name: str, prompt: str):
        return bad_empty_nest, "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_bad_empty)
    fb_scenes, fb_src, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    assert fb_src.startswith("fallback")
    assert "empty nest" in fb_src.lower()
    assert fb_scenes[3]["object_ids"] == []

    # 3. Undefined object_id must be rejected
    bad_obj = [dict(s) for s in base_scenes]
    bad_obj[0]["object_ids"] = ["magic_wand"]

    async def mock_bad_obj(agent_name: str, prompt: str):
        return bad_obj, "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_bad_obj)
    _, fb_obj_src, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    assert fb_obj_src.startswith("fallback")
    assert "undefined object_id" in fb_obj_src


def test_agent4_image_prompt_identity_locking_and_validation(monkeypatch) -> None:
    import asyncio
    import pytest
    from app.services.agents import ImagePromptAgent, REQUIRED_PHASES, ScenePlanningAgent
    from app.services.providers.gemini_service import shared_gemini_service
    from app.services.providers.text_providers import fallback_story_script_payload

    fb = fallback_story_script_payload(
        "लालची कौवा और सुनहरे अंडे का सच",
        "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
        "सस्पेंस और लालच का परिणाम",
        "hi",
        38,
    )
    handoff = fb["handoff"]

    async def mock_none(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_none)
    scenes, _, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    orig_durations = [s["duration_seconds"] for s in scenes]

    # Mock Gemini enrichment for Agent 4
    async def mock_enrich(agent_name: str, prompt: str):
        return [
            {
                "order_index": i + 1,
                "frame_composition": f"Crisp 3D focal depth for scene {i + 1}",
                "extra_negatives": "split screen",
            }
            for i in range(6)
        ], "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_enrich)
    enriched, src = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    assert src == "gemini"

    # 1, 2, 3, 4: Visible identity locking & absent exclusion
    # Scene 3 (ISOLATE): Kallu present, TunTun absent
    assert "कालू कौवा" in enriched[2]["image_prompt"]
    assert "Crooked tail feather".lower() in enriched[2]["image_prompt"].lower()
    assert "टुनटुन" not in enriched[2]["image_prompt"].split("Objects:")[0]
    assert "no टुनटुन" in enriched[2]["negative_prompt"]

    # Scene 4 (PROCESS): TunTun present, golden_fruit absent
    assert "sky-blue head crest" in enriched[3]["image_prompt"]
    assert "Objects:" not in enriched[3]["image_prompt"]
    assert "no चमकीला सुनहरा जंगली फल" in enriched[3]["negative_prompt"]

    # Scene 5 (BUILD) & Scene 6 (REVEAL): Golden fruit & both characters locked
    assert "lemon-sized" in enriched[4]["image_prompt"]
    assert "sky-blue head crest" in enriched[5]["image_prompt"]
    assert "crooked tail feather" in enriched[5]["image_prompt"]

    # 5, 6, 7: Negative prompts, phase order, duration preservation
    for idx, sc in enumerate(enriched):
        assert "watermarks" in sc["negative_prompt"]
        assert "extra wings" in sc["negative_prompt"]
        assert sc["story_phase"] == REQUIRED_PHASES[idx]
        assert sc["duration_seconds"] == orig_durations[idx]

    # 8: Missing/malformed character or object reference raises ValueError
    bad_scenes = [dict(scenes[0])]
    bad_scenes[0]["character_ids"] = ["missing_char"]
    with pytest.raises(ValueError, match="undefined character_id"):
        asyncio.run(ImagePromptAgent().enrich_storyboard(bad_scenes, handoff))

    bad_obj_scenes = [dict(scenes[0])]
    bad_obj_scenes[0]["object_ids"] = ["missing_obj"]
    with pytest.raises(ValueError, match="undefined object_id"):
        asyncio.run(ImagePromptAgent().enrich_storyboard(bad_obj_scenes, handoff))


def test_agent5_animation_prompt_continuity_and_validation(monkeypatch) -> None:
    import asyncio
    import pytest
    from app.services.agents import (
        AnimationPromptAgent,
        ImagePromptAgent,
        REQUIRED_PHASES,
        ScenePlanningAgent,
    )
    from app.services.providers.gemini_service import shared_gemini_service
    from app.services.providers.text_providers import fallback_story_script_payload

    fb = fallback_story_script_payload(
        "लालची कौवा और सुनहरे अंडे का सच",
        "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
        "सस्पेंस और लालच का परिणाम",
        "hi",
        38,
    )
    handoff = fb["handoff"]

    async def mock_none(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_none)
    scenes, _, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    scenes, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    orig_durations = [s["duration_seconds"] for s in scenes]

    async def mock_anim(agent_name: str, prompt: str):
        return [
            {
                "order_index": i + 1,
                "start_pose": f"Opening pose {i + 1}",
                "character_movement": f"Expressive movement {i + 1}",
                "object_motion": f"Object behavior {i + 1}",
                "environmental_motion": "Gentle breeze in forest",
                "camera_movement": "Smooth push-in with ease-out",
                "motion_pacing": "Balanced",
                "end_pose": f"Ending pose {i + 1}",
                "transition_continuity": "Clean cut to next beat",
            }
            for i in range(6)
        ], "ok"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_anim)
    animated, anim_src = asyncio.run(AnimationPromptAgent().enrich_storyboard(scenes, handoff))
    assert anim_src == "gemini"

    for idx, sc in enumerate(animated):
        assert sc["story_phase"] == REQUIRED_PHASES[idx]
        assert sc["duration_seconds"] == orig_durations[idx]
        assert sc["video_prompt"] != ""
        assert f"{orig_durations[idx]} seconds" in sc["video_prompt"]
        assert sc["start_pose"] != ""
        assert sc["end_pose"] != ""

    # Character & object presence/absence checks
    assert "कालू कौवा" in animated[2]["video_prompt"]
    assert "टुनटुन" not in animated[2]["video_prompt"]  # Absent in Scene 3
    assert "sky-blue head crest" in animated[3]["video_prompt"]
    assert "No story object present in frame" in animated[3]["video_prompt"]  # Absent in Scene 4
    assert "melts into sticky sweet fruit juice" in animated[4]["video_prompt"]  # Object physics in BUILD
    assert "sky-blue head crest" in animated[5]["video_prompt"]
    assert "crooked tail feather" in animated[5]["video_prompt"]

    # Undefined character_id raises ValueError
    bad = [dict(scenes[0])]
    bad[0]["character_ids"] = ["unknown_char"]
    with pytest.raises(ValueError, match="undefined character_id"):
        asyncio.run(AnimationPromptAgent().enrich_storyboard(bad, handoff))


def test_agent6_final_quality_control_agent(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    from app.services.agents import (
        AnimationPromptAgent,
        FinalQualityControlAgent,
        ImagePromptAgent,
        ScenePlanningAgent,
    )
    from app.services.providers.gemini_service import shared_gemini_service
    from app.services.providers.text_providers import fallback_story_script_payload

    fb = fallback_story_script_payload(
        "लालची कौवा और सुनहरे अंडे का सच",
        "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
        "सस्पेंस और लालच का परिणाम",
        "hi",
        38,
    )
    handoff = fb["handoff"]

    async def mock_none(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_none)
    scenes, _, _ = asyncio.run(ScenePlanningAgent().run(handoff=handoff))
    scenes, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    scenes, _ = asyncio.run(AnimationPromptAgent().enrich_storyboard(scenes, handoff))

    qc = FinalQualityControlAgent()

    # 1. Valid 6-phase pipeline -> PASS 100/100
    ok_report = qc.evaluate(scenes, handoff)
    assert ok_report.qc_status == "PASS"
    assert ok_report.overall_score == 100
    assert ok_report.critical_errors == []

    # 2. Missing phase -> FAIL
    missing_phase = [dict(s) for s in scenes[:-1]]
    r_miss = qc.evaluate(missing_phase, handoff)
    assert r_miss.qc_status == "FAIL"
    assert any("Six-phase sequence invalid" in e for e in r_miss.critical_errors)

    # 3. Invalid character ID -> FAIL
    bad_char = [dict(s) for s in scenes]
    bad_char[0]["character_ids"] = ["ghost_char"]
    r_char = qc.evaluate(bad_char, handoff)
    assert r_char.qc_status == "FAIL"
    assert any("undefined character_id" in e for e in r_char.critical_errors)

    # 4. Invalid object ID -> FAIL
    bad_obj = [dict(s) for s in scenes]
    bad_obj[0]["object_ids"] = ["fake_obj"]
    r_obj = qc.evaluate(bad_obj, handoff)
    assert r_obj.qc_status == "FAIL"
    assert any("undefined object_id" in e for e in r_obj.critical_errors)

    # 5. Character continuity violation (absent character injected) -> FAIL
    abs_char = [dict(s) for s in scenes]
    abs_char[2]["image_prompt"] = "Characters: टुनटुन, कालू कौवा. " + abs_char[2]["image_prompt"]
    r_abs_c = qc.evaluate(abs_char, handoff)
    assert r_abs_c.qc_status == "FAIL"
    assert any("absent character" in e for e in r_abs_c.critical_errors)

    # 6. Object continuity violation (empty nest includes golden_fruit) -> FAIL
    abs_obj = [dict(s) for s in scenes]
    abs_obj[3]["object_ids"] = ["golden_fruit"]
    r_abs_o = qc.evaluate(abs_obj, handoff)
    assert r_abs_o.qc_status == "FAIL"

    # 7. Image/animation contradiction (wings stuck vs fruit stuck in beak/mouth) -> FAIL + recommendation
    contra = [dict(s) for s in scenes]
    contra[5]["video_prompt"] = "Duration: 7 seconds. Kalu sits with the fruit stuck in his mouth while TunTun laughs."
    r_contra = qc.evaluate(contra, handoff)
    assert r_contra.qc_status == "FAIL"
    assert r_contra.overall_score > 70  # Critical failure overrides high score!
    assert any("wings vs. beak" in rec.problem for rec in r_contra.correction_recommendations)

    # 8 & 9. Missing duration & duration mismatch -> FAIL
    bad_dur = [dict(s) for s in scenes]
    bad_dur[0]["duration_seconds"] = 0
    r_dur = qc.evaluate(bad_dur, handoff)
    assert r_dur.qc_status == "FAIL"
    assert r_dur.timing_drift_seconds != 0

    # 10. Missing start/end poses -> warning
    no_pose = [dict(s) for s in scenes]
    no_pose[0]["start_pose"] = ""
    r_pose = qc.evaluate(no_pose, handoff)
    assert any("start_pose" in w for w in r_pose.warnings)

    # 11. API persistence & legacy compatibility
    client = _make_test_client(tmp_path)
    legacy_proj = client.post(
        "/api/projects",
        json={"title": "Legacy", "topic": "Charger", "language": "hi"},
    ).json()
    assert client.get(f"/api/ai/projects/{legacy_proj['id']}/qc-report").json() is None
    leg_sb = client.post(
        f"/api/ai/projects/{legacy_proj['id']}/generate-storyboard",
        json={"scene_count": 6},
    )
    assert leg_sb.status_code == 200
    assert leg_sb.json()["qc_report"] is None


def test_master_orchestrator_pipeline_retry_resume_and_qc_gate(tmp_path: Path, monkeypatch) -> None:
    import httpx
    from app.database import SessionLocal
    from app.models import OrchestrationJob
    from app.schemas import FinalQcReport, QcCategoryScore
    from app.services.agents import (
        FinalQualityControlAgent,
        ResearchAgent,
        ScenePlanningAgent,
    )
    from app.services.providers.gemini_service import shared_gemini_service

    client = _make_test_client(tmp_path)

    async def mock_none(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_none)

    # 1. Transient retry on ResearchAgent -> succeeds on 2nd attempt
    call_counter = {"n": 0}
    orig_research_run = ResearchAgent.run

    async def flaky_research(self, niche: str, language: str, platform_target: str, count: int):
        call_counter["n"] += 1
        if call_counter["n"] == 1:
            raise httpx.ConnectError("transient network hiccup")
        return await orig_research_run(self, niche, language, platform_target, count)

    monkeypatch.setattr(ResearchAgent, "run", flaky_research)

    res = client.post(
        "/api/orchestrate",
        json={
            "topic": "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?",
            "title": "लालची कौवा और सुनहरे अंडे का सच",
            "language": "hi",
            "target_duration_seconds": 38,
        },
    )
    assert res.status_code == 201
    job = res.json()
    assert job["status"] == "completed"
    assert job["current_stage"] == "done"
    assert job["stage_statuses"]["research"]["attempts"] == 2
    assert job["qc_report"]["qc_status"] == "PASS"
    assert len(client.get(f"/api/projects/{job['project_id']}/scenes").json()) == 6

    # 2. Invalid agent output (ResearchAgent returns empty list) -> fails fast without retrying
    async def empty_research(self, niche: str, language: str, platform_target: str, count: int):
        return [], "offline", ""

    monkeypatch.setattr(ResearchAgent, "run", empty_research)
    fail_res = client.post(
        "/api/orchestrate",
        json={"topic": "Empty Test", "language": "hi"},
    )
    assert fail_res.status_code == 201
    fail_job = fail_res.json()
    assert fail_job["status"] == "failed"
    assert fail_job["stage_statuses"]["research"]["attempts"] == 1

    # 3. Failure in ScenePlanningAgent -> resume skips completed research & script stages!
    monkeypatch.setattr(ResearchAgent, "run", orig_research_run)
    orig_sb_run = ScenePlanningAgent.run

    async def broken_sb(self, *args, **kwargs):
        raise ValueError("simulated storyboard failure")

    monkeypatch.setattr(ScenePlanningAgent, "run", broken_sb)
    partial = client.post(
        "/api/orchestrate",
        json={"topic": "Resume Test", "title": "Resume Title", "language": "hi"},
    ).json()
    assert partial["status"] == "failed"
    assert partial["stage_statuses"]["research"]["status"] == "completed"
    assert partial["stage_statuses"]["script"]["status"] == "completed"
    assert partial["stage_statuses"]["storyboard"]["status"] == "failed"

    monkeypatch.setattr(ScenePlanningAgent, "run", orig_sb_run)
    resumed = client.post(f"/api/orchestrate/{partial['job_id']}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "completed"

    # 4. Duplicate running job prevention -> 409
    # Temporarily set job status to running via override DB
    from app.database import get_db
    from app.main import app

    db_gen = app.dependency_overrides[get_db]()
    db = next(db_gen)
    running_job = db.get(OrchestrationJob, partial["job_id"])
    running_job.status = "running"
    db.commit()

    dup = client.post(
        "/api/orchestrate",
        json={"topic": "Dup", "project_id": partial["project_id"]},
    )
    assert dup.status_code == 409
    running_job.status = "completed"
    db.commit()

    # 5. QC critical failure -> job.status == 'qc_failed' & project.status != 'waiting_for_external_asset'
    def forced_qc_fail(self, scenes, handoff):
        return FinalQcReport(
            qc_status="FAIL",
            overall_score=85,
            category_scores=[QcCategoryScore(category="Story Structure", score=20, max_score=20, notes="ok")],
            critical_errors=["Critical continuity failure"],
            warnings=[],
            correction_recommendations=[],
            timing_drift_seconds=0,
        )

    monkeypatch.setattr(FinalQualityControlAgent, "evaluate", forced_qc_fail)
    qc_fail_res = client.post(
        "/api/orchestrate",
        json={"topic": "QC Fail Test", "language": "hi"},
    ).json()
    assert qc_fail_res["status"] == "qc_failed"
    proj_after = client.get(f"/api/projects/{qc_fail_res['project_id']}").json()
    assert proj_after["status"] == "in_progress"


def test_browser_manager_and_meta_ai_connection_mocked(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import pytest
    from app.services.image_generation.browser_manager import BrowserConnectionError, BrowserManager, BrowserSession
    from app.services.image_generation.meta_ai_client import MetaAiClient

    # 1. Missing Chrome executable raises clear BrowserConnectionError
    mgr_missing = BrowserManager(
        cdp_url="",
        executable_path=str(tmp_path / "NonExistentChrome"),
        profile_dir=str(tmp_path / "profile"),
        headless=True,
    )
    with pytest.raises(BrowserConnectionError, match="Google Chrome executable not found"):
        asyncio.run(mgr_missing.connect(fallback_to_profile=False))

    # 2. Mocked MetaAiClient inspection (logged in + prompt input found)
    class FakeLocator:
        def __init__(self, count_val: int = 0, text_val: str = "Ask Meta AI anything", visible: bool = True):
            self._count = count_val
            self._text = text_val
            self._visible = visible
            self.first = self

        async def count(self) -> int:
            return self._count

        async def is_visible(self) -> bool:
            return self._visible

        async def inner_text(self, timeout: int = 5000) -> str:
            return self._text

    class FakePage:
        def __init__(self, body_text: str, has_login: bool, has_prompt: bool):
            self._body_text = body_text
            self._has_login = has_login
            self._has_prompt = has_prompt

        async def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 20000):
            return None

        async def wait_for_timeout(self, ms: int):
            return None

        async def screenshot(self, path: str, full_page: bool = False):
            Path(path).write_bytes(b"fake-png")

        def locator(self, selector: str):
            if selector == "body":
                return FakeLocator(1, self._body_text)
            if "Log in" in selector:
                return FakeLocator(1 if self._has_login else 0)
            if "Ask" in selector and self._has_prompt:
                return FakeLocator(1, visible=True)
            return FakeLocator(0, visible=False)

        def is_closed(self) -> bool:
            return False

        async def close(self):
            return None

    class FakeManager:
        def __init__(self, page):
            self._page = page

        async def connect(self):
            return BrowserSession(playwright=None, context=None, page=self._page, mode="persistent_profile", owns_browser=False)

        async def close(self, session):
            return None

    client = _make_test_client(tmp_path)
    ok_report = asyncio.run(
        MetaAiClient(FakeManager(FakePage("Welcome to Meta AI", has_login=False, has_prompt=True))).inspect_connection()
    )
    assert ok_report.browser_connected is True
    assert ok_report.browser_mode == "persistent_profile"
    assert ok_report.meta_ai_page_loaded is True
    assert ok_report.login_detected is True
    assert ok_report.prompt_input_detected is True
    assert ok_report.screenshot_path.startswith("/media/debug/")

    # 3. False positive check: generic "something went wrong" text when prompt IS visible -> NOT page_error
    fp_report = asyncio.run(
        MetaAiClient(
            FakeManager(FakePage("Ask Meta AI | something went wrong in background toast", has_login=False, has_prompt=True))
        ).inspect_connection()
    )
    assert fp_report.prompt_input_detected is True
    assert fp_report.access_restriction_detected is False
    assert fp_report.restriction_type == ""
    assert "usable" in fp_report.diagnostic_reason

    # 4. Genuine page_error when prompt is unavailable
    err_report = asyncio.run(
        MetaAiClient(FakeManager(FakePage("This page isn't available", has_login=False, has_prompt=False))).inspect_connection()
    )
    assert err_report.access_restriction_detected is True
    assert err_report.restriction_type == "page_error"

    # 5. Mocked CAPTCHA detection
    cap_report = asyncio.run(
        MetaAiClient(FakeManager(FakePage("Please verify you are human (CAPTCHA)", has_login=True, has_prompt=False))).inspect_connection()
    )
    assert cap_report.access_restriction_detected is True
    assert cap_report.restriction_type == "captcha"

    # 6. Endpoint test with mocked MetaAiClient
    async def mock_inspect(self, timeout_ms: int = 20000):
        return ok_report

    monkeypatch.setattr(MetaAiClient, "inspect_connection", mock_inspect)
    api_res = client.post("/api/browser/meta-ai/connection-test")
    assert api_res.status_code == 200
    assert api_res.json()["prompt_input_detected"] is True


def test_manual_login_profile_lock_and_endpoints(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import os
    import pytest
    import app.services.image_generation.browser_manager as bm

    profile_dir = tmp_path / "chrome_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    # Preserve unrelated profile data
    cookies_file = profile_dir / "Cookies"
    cookies_file.write_text("session-data")

    mgr = bm.BrowserManager(
        cdp_url="",
        executable_path=str(tmp_path / "FakeChrome"),
        profile_dir=str(profile_dir),
        headless=False,
    )

    # 1. No lock
    assert mgr.get_profile_lock_state() == "none"
    assert mgr.is_profile_locked() is False
    assert mgr.recover_stale_lock() is False

    # 2. Stale lock (dead PID + symlinks) -> recovered safely, Cookies preserved
    (profile_dir / "SingletonLock").symlink_to("MacBook.local-999999")
    (profile_dir / "SingletonSocket").symlink_to("/tmp/fake.sock")
    (profile_dir / "SingletonCookie").symlink_to("123456")
    monkeypatch.setattr(mgr, "_has_active_chrome_process", lambda: False)

    assert mgr.get_profile_lock_state() == "stale"
    assert mgr.is_profile_locked() is False
    assert mgr.recover_stale_lock() is True
    assert not (profile_dir / "SingletonLock").is_symlink()
    assert not (profile_dir / "SingletonSocket").is_symlink()
    assert not (profile_dir / "SingletonCookie").is_symlink()
    assert cookies_file.read_text() == "session-data"
    assert mgr.get_profile_lock_state() == "none"

    # 3. Active lock (live PID) -> never removed, connect() raises BrowserConnectionError
    (profile_dir / "SingletonLock").symlink_to(f"MacBook.local-{os.getpid()}")
    assert mgr.get_profile_lock_state() == "active"
    assert mgr.is_profile_locked() is True
    assert mgr.recover_stale_lock() is False
    assert (profile_dir / "SingletonLock").is_symlink()
    with pytest.raises(bm.BrowserConnectionError, match="already open in another session"):
        asyncio.run(mgr.connect(fallback_to_profile=True))

    # 4. API endpoints: open -> 409 when locked, status & close work cleanly
    client = _make_test_client(tmp_path)

    async def mock_open(target_url: str = "https://www.meta.ai/"):
        raise bm.BrowserConnectionError("Manual login session already open")

    monkeypatch.setattr("app.routers.browser_test.open_manual_login_session", mock_open)
    open_conflict = client.post("/api/browser/meta-ai/login-session/open")
    assert open_conflict.status_code == 409

    status_res = client.get("/api/browser/meta-ai/login-session/status")
    assert status_res.status_code == 200
    assert "session_open" in status_res.json()

    close_res = client.post("/api/browser/meta-ai/login-session/close")
    assert close_res.status_code == 200
    assert close_res.json()["session_open"] is False


def test_meta_ai_single_image_generation_mocked(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import json
    import struct
    import zlib
    import pytest
    from app.services.image_generation.browser_manager import BrowserSession
    from app.services.image_generation.meta_ai_client import MetaAiClient, validate_image_bytes

    def _make_valid_png(w: int = 512, h: int = 512) -> bytes:
        sig = b"\x89PNG\r\n\x1a\n"
        ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data))
        iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND"))
        return sig + ihdr + iend

    # 1. File validation
    ext, w, h = validate_image_bytes(_make_valid_png(512, 768))
    assert (ext, w, h) == ("png", 512, 768)
    with pytest.raises(ValueError):
        validate_image_bytes(b"not-an-image-at-all-bytes")

    # 2. Mocked Playwright page for prompt submission -> image detection -> download
    valid_png = _make_valid_png(512, 512)

    class FakeResp:
        def __init__(self, ok: bool, status: int, body: bytes):
            self.ok = ok
            self.status = status
            self._body = body

        async def body(self) -> bytes:
            return self._body

    class FakeRequest:
        def __init__(self, ok: bool = True, status: int = 200, body: bytes = valid_png):
            self._ok = ok
            self._status = status
            self._body = body

        async def get(self, url: str, timeout: int = 20000):
            return FakeResp(self._ok, self._status, self._body)

    class FakeImgElem:
        def __init__(self, src: str, w: int, h: int):
            self._src = src
            self._w = w
            self._h = h

        async def get_attribute(self, name: str):
            return self._src if name == "src" else None

        async def evaluate(self, script: str):
            return {"w": self._w, "h": self._h}

    class FakeImgList:
        def __init__(self, items: list[FakeImgElem]):
            self._items = items

        async def count(self) -> int:
            return len(self._items)

        def nth(self, idx: int):
            return self._items[idx]

    class FakeTextbox:
        def __init__(self, page):
            self._page = page
            self.first = self

        async def count(self) -> int:
            return 1

        async def is_visible(self) -> bool:
            return True

        async def click(self):
            return None

        async def fill(self, text: str):
            self._page.submitted_prompt = text

        async def press(self, key: str):
            self._page.submitted = True

    class FakeBody:
        async def inner_text(self, timeout: int = 3000) -> str:
            return "Meta AI"

    class FakeGenPage:
        def __init__(self, download_ok: bool = True):
            self.submitted_prompt = ""
            self.submitted = False
            self.request = FakeRequest(ok=download_ok, status=200 if download_ok else 500, body=valid_png)

        async def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: int = 25000):
            return None

        async def wait_for_timeout(self, ms: int):
            return None

        def locator(self, selector: str):
            if selector == "body":
                return FakeBody()
            if selector == "img":
                if self.submitted:
                    return FakeImgList([FakeImgElem("https://cdn.meta.ai/generated_1.png", 512, 512)])
                return FakeImgList([])
            return FakeTextbox(self)

        def is_closed(self) -> bool:
            return False

        async def close(self):
            return None

    class FakeMgr:
        def __init__(self, page):
            self._page = page

        async def connect(self):
            return BrowserSession(playwright=None, context=None, page=self._page, mode="persistent_profile", owns_browser=False)

        async def close(self, session):
            return None

    out_dir = tmp_path / "img_out"
    res1 = asyncio.run(
        MetaAiClient(FakeMgr(FakeGenPage(download_ok=True))).generate_single_image(
            "Cute yellow-blue songbird", timeout_seconds=15, output_dir=out_dir
        )
    )
    assert res1.status == "completed"
    assert res1.width == 512 and res1.height == 512
    assert (out_dir / "image_001.png").is_file()
    meta = json.loads((out_dir / "metadata.json").read_text())
    assert len(meta) == 1 and meta[0]["file_name"] == "image_001.png"

    # Second run must not overwrite image_001.png
    res2 = asyncio.run(
        MetaAiClient(FakeMgr(FakeGenPage(download_ok=True))).generate_single_image(
            "Second prompt", timeout_seconds=15, output_dir=out_dir
        )
    )
    assert res2.status == "completed"
    assert (out_dir / "image_002.png").is_file()

    # 3. Download failure -> failed status
    fail_dl = asyncio.run(
        MetaAiClient(FakeMgr(FakeGenPage(download_ok=False))).generate_single_image(
            "Fail dl", timeout_seconds=15, output_dir=out_dir
        )
    )
    assert fail_dl.status == "failed"
    assert "HTTP 500" in fail_dl.error_message


def test_bulk_image_generation_manager_comprehensive(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import json
    import struct
    import zlib
    from sqlalchemy.orm import sessionmaker
    from app.database import get_db
    from app.main import app
    from app.models import BulkImageJob
    from app.schemas import BulkImageStartRequest, BulkSceneInput
    from app.services.image_generation.browser_manager import BrowserConnectionError, BrowserSession
    from app.services.image_generation.image_generation_manager import (
        ImageGenerationManager,
        bulk_image_manager,
        extract_agent4_tasks,
    )
    from app.services.image_generation.meta_ai_client import MetaAiClient, MetaAiImageGenerationReport

    def _png(w: int = 512, h: int = 512) -> bytes:
        sig = b"\x89PNG\r\n\x1a\n"
        ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data))
        iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND"))
        return sig + ihdr + iend

    client = _make_test_client(tmp_path)
    db_gen = app.dependency_overrides[get_db]()
    db = next(db_gen)
    sf = sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)

    # 1. Agent 4 adapter test
    req_scenes = [
        BulkSceneInput(
            scene_id=1,
            order_index=1,
            story_phase="DECLARE",
            title="Hook",
            image_prompt="TunTun peeking behind leaves",
            negative_prompt="no text",
            character_ids=["tuntun"],
            object_ids=["golden_fruit"],
            character_description="Yellow-blue bird",
            lighting_environment="Morning glow",
            foreground_background="FG: leaves",
            aspect_ratio="9:16",
        ),
        BulkSceneInput(
            scene_id=2,
            order_index=2,
            story_phase="ASSESSMENT",
            title="Inspect",
            image_prompt="TunTun inspecting fruit",
            negative_prompt="no text",
            character_ids=["tuntun"],
            object_ids=["golden_fruit"],
            aspect_ratio="9:16",
        ),
    ]
    tasks = extract_agent4_tasks("TunTun Story", None, [], req_scenes)
    assert len(tasks) == 2
    assert tasks[0]["character_ids"] == ["tuntun"]
    assert tasks[0]["aspect_ratio"] == "9:16"

    # Mock BrowserManager & MetaAiClient
    class FakeBM:
        async def connect(self):
            return BrowserSession(playwright=None, context=None, page=object(), mode="persistent_profile", owns_browser=False)

        async def close(self, session):
            return None

    class FakeMetaClient(MetaAiClient):
        def __init__(self, mode: str = "ok"):
            super().__init__(FakeBM())
            self.mode = mode
            self.calls: list[str] = []

        async def generate_single_image(
            self,
            prompt: str,
            timeout_seconds: int = 60,
            output_dir: Path | None = None,
            public_url_prefix: str | None = None,
            reuse_session=None,
            extra_metadata: dict | None = None,
        ) -> MetaAiImageGenerationReport:
            self.calls.append(prompt)
            if self.mode == "captcha":
                return MetaAiImageGenerationReport(status="failed", prompt=prompt, error_message="CAPTCHA detected during image generation.")
            if self.mode == "login":
                return MetaAiImageGenerationReport(status="failed", prompt=prompt, error_message="Meta AI login required.")
            if self.mode == "flaky_once" and len(self.calls) == 1:
                return MetaAiImageGenerationReport(status="failed", prompt=prompt, error_message="Download failed (HTTP 500).")
            output_dir.mkdir(parents=True, exist_ok=True)
            img_file = output_dir / "image_001.png"
            img_file.write_bytes(_png(512, 512))
            (output_dir / "metadata.json").write_text(json.dumps([{"file_name": "image_001.png"}]))
            return MetaAiImageGenerationReport(
                status="completed",
                prompt=prompt,
                image_path=f"{public_url_prefix}/image_001.png",
                metadata_path=f"{public_url_prefix}/metadata.json",
                image_format="png",
                width=512,
                height=512,
                file_size_bytes=img_file.stat().st_size,
            )

    # 2. Sequential multi-scene generation + retry + folder + manifest + skip on resume
    mgr = ImageGenerationManager(client=FakeMetaClient(mode="flaky_once"))
    job = mgr.start_job(
        BulkImageStartRequest(story_title="TunTun Golden Fruit", scenes=req_scenes, max_retries=1, retry_delay_seconds=0),
        db,
        sf,
        run_in_background=False,
    )
    asyncio.run(mgr.process_job(job.job_id, sf, timeout_seconds=15))
    done_job = mgr.get_job(job.job_id, db)
    assert done_job.status == "completed"
    assert done_job.completed_scenes == 2
    assert (tmp_path / "media" / "output" / "tuntun_golden_fruit" / "project_manifest.json").is_file()
    assert (tmp_path / "media" / "output" / "tuntun_golden_fruit" / "scene_01" / "image_001.png").is_file()
    assert (tmp_path / "media" / "output" / "tuntun_golden_fruit" / "scene_02" / "image_001.png").is_file()

    # Resume skips completed scenes (0 new calls!)
    db.expire_all()
    raw_job = db.get(BulkImageJob, job.job_id)
    raw_job.status = "paused"
    db.commit()
    calls_before = len(mgr._client.calls)
    mgr.resume_job(job.job_id, db, sf, run_in_background=False)
    asyncio.run(mgr.process_job(job.job_id, sf, timeout_seconds=15))
    assert len(mgr._client.calls) == calls_before

    # 3. Duplicate job prevention (409)
    db.expire_all()
    raw_job = db.get(BulkImageJob, job.job_id)
    raw_job.status = "running"
    db.commit()
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc_info:
        mgr.start_job(BulkImageStartRequest(story_title="TunTun Golden Fruit", scenes=req_scenes), db, sf, run_in_background=False)
    assert exc_info.value.status_code == 409
    raw_job.status = "completed"
    db.commit()

    # 4. CAPTCHA pauses job immediately without retrying
    cap_mgr = ImageGenerationManager(client=FakeMetaClient(mode="captcha"))
    cap_job = cap_mgr.start_job(
        BulkImageStartRequest(story_title="Captcha Story", scenes=req_scenes, max_retries=3, retry_delay_seconds=0),
        db,
        sf,
        run_in_background=False,
    )
    asyncio.run(cap_mgr.process_job(cap_job.job_id, sf, timeout_seconds=15))
    cap_after = cap_mgr.get_job(cap_job.job_id, db)
    assert cap_after.status == "paused"
    assert cap_after.scenes[0].attempts == 1  # No repeated retries on CAPTCHA!

    # 5. Pause & Cancel API endpoints
    cancel_res = client.post(f"/api/images/bulk/{cap_job.job_id}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"


















