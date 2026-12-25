"""Mocked unit & API tests for Visual Production Supervisor (Option A).

Zero live Meta AI / Google Flow credits are consumed.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.services.agents.visual_supervisor import (
    create_scene_context_snapshot,
    diagnose_generation_failure,
    inspect_media_honestly,
    record_asset_version,
    supervise_image_prompt,
    supervise_video_prompt,
    sync_bulk_job_completion_status,
    validate_revision_preserves_context,
)


def test_clean_image_prompt_passes_without_issues() -> None:
    prompt = (
        "Vertical 9:16 cinematic frame. A cheerful original forest squirrel standing on a mossy stone "
        "by a clear stream, warm golden sunlight, soft bokeh background. "
        "No text, no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks."
    )
    res = supervise_image_prompt(image_prompt=prompt, story_title="Squirrel Adventure", scene_number=1)
    assert res["status"] == "passed"
    assert res["protected_terms"] == []
    assert res["issues"] == []


def test_image_prompt_with_protected_terms_and_contradictions_is_revised() -> None:
    prompt = (
        "Marvel Avengers Iron Man standing in bright daylight and pitch black night, "
        "close-up and extreme wide shot together."
    )
    res = supervise_image_prompt(image_prompt=prompt, story_title="Hero Clip", scene_number=3)
    assert res["status"] == "needs_revision"
    assert "Marvel" in res["protected_terms"] or "marvel" in [t.lower() for t in res["protected_terms"]]
    assert len(res["issues"]) >= 2
    assert "marvel" not in res["revised_prompt"].lower()
    assert "no text" in res["revised_prompt"].lower()
    assert "9:16" in res["revised_prompt"].lower()


def test_video_prompt_clean_passes_and_preserves_context() -> None:
    ctx = create_scene_context_snapshot(
        project_id=1,
        scene_number=2,
        characters=["squirrel"],
        environment="sunny forest stream",
    )
    img_prompt = "Vertical 9:16 frame of a squirrel beside a sunny forest stream, soft moss."
    vid_prompt = (
        "Animate the supplied start frame naturally over 6 seconds, preserving character identity, "
        "clothing, objects, and setting. The squirrel slowly turns its head toward the forest stream, "
        "blinks gently, and raises one paw. Leaves rustle softly. Subtle forward camera push. "
        "No text, no subtitles, no logos, no watermarks."
    )
    res = supervise_video_prompt(
        video_prompt=vid_prompt,
        image_prompt=img_prompt,
        scene_number=2,
        duration_seconds=6.0,
        context_snapshot=ctx,
    )
    assert res["status"] == "passed"
    assert res["context_check"]["preserved"] is True


def test_video_prompt_asking_for_new_scene_is_flagged_and_revised() -> None:
    vid_prompt = "Create a completely new forest scene with a castle, flying dragons, and multiple camera transitions."
    res = supervise_video_prompt(video_prompt=vid_prompt, scene_number=4, duration_seconds=6.0)
    assert res["status"] == "needs_revision"
    assert any("new scene" in i.lower() for i in res["issues"])
    assert "animate the supplied start frame" in res["revised_prompt"].lower()


def test_failure_diagnosis_classifies_honestly_and_requires_approval() -> None:
    # Case A: third-party restriction with protected term in image prompt -> replace image & prompt
    diag_img = diagnose_generation_failure(
        scene_number=1,
        error_message="I can't generate the video due to interests of third-party content providers.",
        image_prompt="Marvel Avengers hero standing on rooftop",
        video_prompt="Hero turns head slowly",
    )
    assert diag_img["failure_class"] == "POSSIBLE_THIRD_PARTY_CONTENT_RESTRICTION"
    assert diag_img["repair_strategy"] == "replace_image_and_video_prompt"
    assert diag_img["requires_new_image"] is True
    assert diag_img["requires_user_approval"] is True
    assert "cannot see internal moderation" in diag_img["explanation"].lower()

    # Case B: browser/upload failure -> controlled retry without changing prompt/image
    diag_upload = diagnose_generation_failure(
        scene_number=2,
        error_message="Timeout waiting for flow-image-ingredient-chip img.chip-image after upload",
    )
    assert diag_upload["failure_class"] == "UPLOAD_OR_BROWSER_FAILURE"
    assert diag_upload["repair_strategy"] == "controlled_retry"
    assert diag_upload["requires_new_image"] is False

    # Case C: unknown provider error -> never falsely diagnosed
    diag_unknown = diagnose_generation_failure(
        scene_number=5,
        error_message="Something unexpected occurred.",
    )
    assert diag_unknown["failure_class"] == "UNKNOWN"
    assert diag_unknown["repair_strategy"] == "manual_review"


def test_context_snapshot_catches_missing_character_in_revision() -> None:
    ctx = create_scene_context_snapshot(
        project_id=7,
        scene_number=3,
        characters=["Rohan", "Golden Retriever"],
        environment="central park bench",
    )
    check = validate_revision_preserves_context("A solo boy sits in a city street.", ctx)
    assert check["preserved"] is False
    assert "character:Rohan" in check["missing_elements"]


def test_asset_versioning_is_non_destructive() -> None:
    history = record_asset_version(None, kind="image", scene_number=3, value="scene_3_v1.webp", note="initial")
    history = record_asset_version(history, kind="image", scene_number=3, value="scene_3_v2.webp", note="replaced", approved=True)
    assert len(history) == 2
    assert history[0]["version_id"] == "scene_003_image_v1"
    assert history[1]["version_id"] == "scene_003_image_v2"
    assert history[0]["value"] == "scene_3_v1.webp"


def test_inspect_media_honestly_without_vision_provider() -> None:
    out = inspect_media_honestly(scene_number=1, image_path="scene_1.webp", video_path="scene_1.mp4")
    assert out["image_evaluation"]["status"] == "not_evaluated"
    assert out["image_evaluation"]["score"] is None
    assert out["video_evaluation"]["status"] == "not_evaluated"
    assert out["video_evaluation"]["score"] is None


def test_sync_bulk_job_completion_status_fixes_stale_paused_job() -> None:
    all_done = [{"scene_number": i, "status": "completed"} for i in range(1, 11)]
    new_status, changed = sync_bulk_job_completion_status("paused", all_done)
    assert new_status == "completed"
    assert changed is True

    partial = [{"scene_number": 1, "status": "completed"}, {"scene_number": 2, "status": "pending"}]
    still_paused, changed2 = sync_bulk_job_completion_status("paused", partial)
    assert still_paused == "paused"
    assert changed2 is False


def test_supervisor_api_endpoints_are_credit_safe() -> None:
    client = TestClient(app)
    r1 = client.post(
        "/api/supervisor/review-image-prompt",
        json={"image_prompt": "Marvel superhero in neon city", "scene_number": 1},
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "needs_revision"

    r2 = client.post(
        "/api/supervisor/diagnose-failure",
        json={
            "scene_number": 1,
            "error_message": "429 rate limit exceeded, try again later",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["failure_class"] == "PROVIDER_TEMPORARY_FAILURE"
    assert r2.json()["requires_user_approval"] is True


def test_placeholder_gemini_key_and_neutral_fallbacks() -> None:
    from app.config import _is_placeholder_key
    from app.services.agents import _DEFAULT_PHASE_ANIMATIONS
    from app.services.providers.text_providers import (
        fallback_story_script_payload,
        fallback_structured_storyboard,
    )

    assert _is_placeholder_key("agy-byom-local") is True
    assert _is_placeholder_key("") is True
    assert _is_placeholder_key("AQ.real_key_example_123456") is False

    payload = fallback_story_script_payload(
        "How Mobile Charging Works",
        "How does mobile charging actually work?",
        "Step-by-step tech explainer",
        "hi",
        target_duration_seconds=60,
    )
    assert "लालच और जल्दबाज़ी" not in str(payload)
    handoff = payload.get("handoff") or payload
    scenes = fallback_structured_storyboard(handoff, "3D animated style")
    joined = " ".join(s.get("foreground_background", "") for s in scenes)
    assert "sunlit forest canopy" not in joined
    anim_text = " ".join(str(v) for v in _DEFAULT_PHASE_ANIMATIONS.values())
    assert "Sticky melted fruit" not in anim_text
    assert "antagonist's feathers" not in anim_text
