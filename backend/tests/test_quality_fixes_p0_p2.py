import asyncio
from pathlib import Path
import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, ensure_schema_migrations
from app.models import Asset, Project, Scene
from app.services.agents import (
    AnimationPromptAgent,
    ImagePromptAgent,
    _build_handoff_from_parsed,
    _validate_structured_storyboard,
)
from app.services.agents.qc_agent import FinalQualityControlAgent
from app.services.ffmpeg_assembler import assemble_project_video
from app.services.providers.text_providers import (
    fallback_story_script_payload,
    fallback_structured_storyboard,
)
from app.services.video_generation.google_flow_client import FlowPreSubmitError, GoogleFlowClient
from app.services.video_generation.video_generation_manager import BulkVideoGenerationManager


def _make_distinct_png(path: Path, color: str) -> None:
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s=128x128:d=0.1",
            "-frames:v", "1", str(path),
        ],
        check=True,
    )


def test_p0_pre_submit_rejects_duplicate_sha256_and_dhash(tmp_path: Path) -> None:
    settings.media_root = str(tmp_path / "media")
    settings.media_root_path.mkdir(parents=True, exist_ok=True)

    img1 = settings.media_root_path / "s1.png"
    img2 = settings.media_root_path / "s2.png"
    _make_distinct_png(img1, "red")
    img2.write_bytes(img1.read_bytes())  # Identical bytes -> duplicate SHA-256

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)
    SL = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

    mgr = BulkVideoGenerationManager()
    tasks = [
        {"scene_number": 1, "scene_id": None, "video_prompt": "Prompt one", "image_path": "/media/s1.png"},
        {"scene_number": 2, "scene_id": None, "video_prompt": "Prompt two", "image_path": "/media/s2.png"},
    ]
    with SL() as db:
        with pytest.raises(HTTPException) as exc_info:
            mgr.verify_scene_batch_before_submit(db, None, [], tasks)
        assert exc_info.value.status_code == 400
        assert "duplicate image file" in exc_info.value.detail.lower()


def test_p0_google_flow_upload_rejects_stale_thumbnail_when_no_new_src(tmp_path: Path) -> None:
    img_path = tmp_path / "scene.png"
    _make_distinct_png(img_path, "blue")

    mock_loc = MagicMock()
    mock_loc.first = mock_loc
    mock_loc.last = mock_loc
    mock_loc.count = AsyncMock(return_value=1)
    mock_loc.is_visible = AsyncMock(return_value=True)
    mock_loc.click = AsyncMock()
    mock_loc.set_input_files = AsyncMock()
    mock_loc.evaluate = AsyncMock(return_value=["https://existing-old-image.png"])
    mock_loc.locator = MagicMock(return_value=mock_loc)

    mock_page = MagicMock()
    mock_page.locator = MagicMock(return_value=mock_loc)

    client = GoogleFlowClient()
    with pytest.raises(FlowPreSubmitError, match="refusing to select an existing/stale thumbnail"):
        asyncio.run(client._upload_scene_image(mock_page, img_path))


def test_p0_story_state_continuity_contradiction_and_hook_seekh() -> None:
    with pytest.raises(ValueError):
        _build_handoff_from_parsed(
            {"story_title": "Test", "hook_line": "", "seekh": ""},
            "Test",
            "hindi",
            60,
            "[DECLARE] \n[ASSESSMENT] b\n[ISOLATE] c\n[PROCESS] d\n[BUILD] e\n[REVEAL] ",
        )

    fb = fallback_story_script_payload("टॉमी और हड्डी", "क्या टॉमी की हड्डी खो जाएगी?", "लालच", "hindi", 60)
    handoff = fb["handoff"]
    scenes = fallback_structured_storyboard(handoff, "3D cartoon, 9:16")

    # Inject discontinuity: Scene 1 ends with 'in_mouth', Scene 2 starts with 'gone'
    scenes[0]["end_object_state"] = "in_mouth"
    scenes[1]["start_object_state"] = "gone"
    with pytest.raises(ValueError, match="Object state discontinuity"):
        _validate_structured_storyboard(scenes, type("H", (), {"characters": [], "objects": [], "target_duration_seconds": 60, "phases": []})() if False else __import__("app.schemas", fromlist=["StoryHandoffPayload"]).StoryHandoffPayload.model_validate(handoff))

    # When start_object_state == "gone", ImagePromptAgent and AnimationPromptAgent must say No story object present
    scenes[0]["end_object_state"] = "gone"
    scenes[1]["start_object_state"] = "gone"
    scenes[1]["object_ids"] = []
    img_scenes, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes[:2], handoff))
    assert "No story object present" in img_scenes[1]["image_prompt"]

    anim_narr, _ = asyncio.run(AnimationPromptAgent().enrich_storyboard(img_scenes, handoff, audio_mode="narrator"))
    assert "no speech, no voices, ambient sound only, mouth closed" in anim_narr[1]["video_prompt"]
    assert "Preserve Agent 4 frame" not in anim_narr[1]["video_prompt"]

    img_scenes[1]["speaker"] = "टॉमी"
    img_scenes[1]["dialogue_hindi"] = "अरे मेरी हड्डी पानी में गिर गई!"
    anim_char, _ = asyncio.run(AnimationPromptAgent().enrich_storyboard(img_scenes, handoff, audio_mode="character_voice"))
    assert "अरे मेरी हड्डी पानी में गिर गई!" in anim_char[1]["video_prompt"]
    assert "mouth moves in sync with the Hindi dialogue" in anim_char[1]["video_prompt"]

    # All 10 scenes in a 60s story must have unique video_prompts (no duplicate Scene 2/3)
    all_10_anim, _ = asyncio.run(AnimationPromptAgent().enrich_storyboard(scenes, handoff))
    assert len(all_10_anim) == 10
    assert len({s["video_prompt"] for s in all_10_anim}) == 10


def test_p1_ffmpeg_quality_flags_and_real_media_qc(tmp_path: Path) -> None:
    settings.media_root = str(tmp_path / "media")
    settings.media_root_path.mkdir(parents=True, exist_ok=True)

    # Create 2 MP4 clips with identical first frames to verify Real Media QC catches duplicate start frames
    clip1 = settings.media_root_path / "c1.mp4"
    clip2 = settings.media_root_path / "c2.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=green:s=360x640:d=2", "-f", "lavfi", "-i", "sine=f=440:d=2", "-c:v", "libx264", "-c:a", "aac", "-ar", "48000", str(clip1)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=green:s=360x640:d=2", "-f", "lavfi", "-i", "sine=f=440:d=2", "-c:v", "libx264", "-c:a", "aac", "-ar", "44100", str(clip2)],
        check=True,
    )

    qc = FinalQualityControlAgent().evaluate_generated_media([{}, {}], [clip1, clip2])
    assert qc.qc_status == "FAIL"
    assert any(c.key == "media_distinct_start_frames" and not c.passed for c in qc.checklist)
    assert any(c.key == "media_format_consistency" and not c.passed for c in qc.checklist)

    # Verify FFmpegAssembler builds Lanczos + CRF 18 + faststart + loudnorm command
    sc1 = Scene(id=1, project_id=1, order_index=1, title="S1", duration_seconds=2)
    sc2 = Scene(id=2, project_id=1, order_index=2, title="S2", duration_seconds=2)
    a1 = Asset(project_id=1, scene_id=1, asset_type="video_clip", source_tool="Flow", file_name="c1.mp4", file_path="/media/c1.mp4", mime_type="video/mp4")
    a2 = Asset(project_id=1, scene_id=2, asset_type="video_clip", source_tool="Flow", file_name="c2.mp4", file_path="/media/c2.mp4", mime_type="video/mp4")

    status, out_rel, _, cmd_str, _, probe_meta = assemble_project_video(
        project_id=1,
        scenes=[sc1, sc2],
        assets=[a1, a2],
        resolution="1080x1920",
        fps=30,
        include_subtitles=False,
        bgm_volume=0.18,
        use_images_as_fallback=False,
        audio_mode="character_voice",
        include_subscribe_overlay=True,
    )
    assert status == "completed"
    assert "flags=lanczos" in cmd_str
    assert "-crf 18" in cmd_str
    assert "+faststart" in cmd_str
    assert "loudnorm=I=-16" in cmd_str
    assert probe_meta["verified_resolution"] == "1080x1920"
    assert probe_meta["has_audio_stream"] is True


def test_image_prompt_strips_titles_and_meta_labels(monkeypatch) -> None:
    from app.services.agents import ImagePromptAgent, _IMAGE_PROMPT_NO_TEXT_SUFFIX
    from app.services.providers.gemini_service import shared_gemini_service

    async def mock_none(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", mock_none)

    title = "Hanuma Jee Vs Ravan: असली विज्ञान जो कोई नहीं बताता"
    fb = fallback_story_script_payload(title, "क्या सच में ऐसा हुआ?", "पौराणिक दृश्य", "hi", 60)
    handoff = fb["handoff"]
    handoff["characters"][0]["name"] = "विज़ुअल गाइड"
    scenes = fallback_structured_storyboard(handoff, "3D cartoon, 9:16")
    scenes[0]["visual_description"] = (
        f"Bright golden sky battle for {title} (part 2/2) with Visual Guide lighting."
    )

    enriched, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    ip = enriched[0]["image_prompt"]
    assert "विज़ुअल गाइड" not in ip
    assert "visual guide" not in ip.lower()
    assert "hanuma jee vs ravan" not in ip.lower()
    assert "असली विज्ञान जो कोई नहीं बताता" not in ip
    assert "(part 2/2)" not in ip.lower()
    assert ip.endswith(_IMAGE_PROMPT_NO_TEXT_SUFFIX)
