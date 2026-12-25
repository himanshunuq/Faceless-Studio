"""Comprehensive tests for the TunTunToli Video Storytelling & Production Quality Skill."""

from __future__ import annotations

from app.services.agents.storytelling_skill import (
    DEFAULT_HINDI_CTA,
    audit_pacing_and_duration,
    audit_story_and_media_quality,
    build_cta_config,
    evaluate_opening_hook,
    validate_cta,
    validate_transition_contracts,
)


def _complete_scene(order: int, phase: str, dur: int = 5, **overrides) -> dict:
    base = {
        "scene_id": order,
        "order_index": order,
        "story_phase": phase,
        "narrative_purpose": f"Advance {phase} beat",
        "previous_scene_connection": "Continues directly from previous action" if order > 1 else "",
        "current_scene_action": "Character reacts sharply and steps forward",
        "next_scene_setup": "Sets up the next beat" if phase != "REVEAL" else "",
        "character_state_before": "Alert",
        "character_state_after": "Surprised",
        "location": "Sunny park",
        "important_objects": ["golden_box"],
        "emotional_state": "curious",
        "transition_type": "action_continuation",
        "duration_seconds": dur,
        "visual_description": "Close-up of hero gasping as a glowing golden box opens suddenly.",
        "character_actions": "Hero jumps back in surprise and reaches toward the light.",
        "dialogue_hindi": "अरे ये क्या चमक रहा है?",
        "character_ids": ["hero"],
        "image_prompt": "Vertical 9:16 3D cartoon shot of hero reacting to glowing box.",
        "video_prompt": "Hero steps forward quickly as soft golden light glows from the box.",
    }
    base.update(overrides)
    return base


def test_weak_and_strong_opening_hook() -> None:
    weak = evaluate_opening_hook(
        {
            "visual_description": "Random forest landscape with slow camera movement and empty environment.",
            "character_actions": "Just standing still.",
            "dialogue_hindi": "",
            "duration_seconds": 8,
        }
    )
    assert weak["strong"] is False
    assert len(weak["issues"]) >= 3

    strong = evaluate_opening_hook(_complete_scene(1, "DECLARE", dur=3))
    assert strong["strong"] is True
    assert strong["hook_style"] == "question"
    assert strong["score"] >= 85


def test_transition_contracts_missing_and_invalid() -> None:
    bad = [_complete_scene(1, "DECLARE", transition_type="random_spin", emotional_state="")]
    res = validate_transition_contracts(bad)
    assert res["passed"] is False
    assert res["missing_by_scene"][0]["missing_fields"] == ["emotional_state"]
    assert res["invalid_transition_types"]

    good = [_complete_scene(1, "DECLARE"), _complete_scene(2, "REVEAL")]
    assert validate_transition_contracts(good)["passed"] is True


def test_character_consistency_and_invalid_order() -> None:
    bible = {"character_bible": [{"character_id": "hero", "name": "Hero"}]}
    # Undefined character_id + invalid scene order
    scenes = [
        _complete_scene(2, "DECLARE", character_ids=["unknown_villain"]),
        _complete_scene(1, "ASSESSMENT", character_ids=["hero"]),
    ]
    report = audit_story_and_media_quality(scenes=scenes, visual_bible=bible)
    assert report["passed"] is False
    assert any("character_id 'unknown_villain'" in c for c in report["critical_failures"])
    assert any("Invalid or duplicate scene order" in c for c in report["critical_failures"])
    assert any("Missing final REVEAL" in c for c in report["critical_failures"])
    assert report["subjective_ai_evaluation_performed"] is False


def test_narration_missing_and_overrun() -> None:
    scenes = [
        _complete_scene(1, "DECLARE", dur=3, dialogue_hindi=""),
        _complete_scene(
            2,
            "REVEAL",
            dur=3,
            dialogue_hindi="यह एक बहुत लंबा हिंदी संवाद है जो तीन सेकंड के दृश्य से कहीं अधिक समय लेगा और पूरी गति खराब कर देगा दोस्तों",
        ),
    ]
    pacing = audit_pacing_and_duration(scenes, cta_config=build_cta_config({"duration_seconds": 4.0}))
    assert 1 in pacing["missing_narration_scenes"]
    assert any(o["scene_number"] == 2 for o in pacing["narration_overruns"])
    assert pacing["passed"] is False


def test_cta_missing_disabled_and_timing() -> None:
    # Default Hindi CTA present
    cfg_default = build_cta_config()
    assert cfg_default.script == DEFAULT_HINDI_CTA
    assert validate_cta(cfg_default)["passed"] is True

    # Missing CTA script when enabled -> critical failure
    cfg_empty = build_cta_config({"enabled": True, "script": ""})
    r_empty = validate_cta(cfg_empty)
    assert r_empty["passed"] is False and r_empty["critical_failure"] is True

    # Explicitly disabled by user -> passes cleanly
    cfg_off = build_cta_config({"enabled": False, "script": ""})
    r_off = validate_cta(cfg_off)
    assert r_off["passed"] is True and r_off["enabled"] is False

    # CTA audio longer than slot
    r_timing = validate_cta(build_cta_config({"duration_seconds": 3.0}), audio_duration_seconds=5.5)
    assert r_timing["passed"] is False


def test_duration_over_60s_and_incomplete_export_block() -> None:
    scenes = [_complete_scene(i, "DECLARE" if i == 1 else ("REVEAL" if i == 10 else "PROCESS"), dur=6) for i in range(1, 11)]
    # 10*6s + 4s CTA = 64s > 60s hard maximum
    report = audit_story_and_media_quality(
        scenes=scenes,
        cta_config=build_cta_config({"enabled": True, "duration_seconds": 4.0}),
        export_meta={"output_file_path": "", "has_audio_stream": False, "verified_duration_seconds": 64.0},
    )
    assert report["passed"] is False
    assert any("exceeds hard maximum" in c for c in report["critical_failures"])
    assert any("output file path is missing" in c.lower() for c in report["critical_failures"])
    assert any("missing an audio stream" in c.lower() for c in report["critical_failures"])


def test_legacy_scenes_backward_compatible_and_clean_pass() -> None:
    # Minimal legacy scene dicts still produce a valid report without crashing
    legacy_scenes = [
        {"order_index": 1, "story_phase": "DECLARE", "duration_seconds": 5, "narration_text": "क्या हुआ?", "image_prompt": "x", "video_prompt": "y"},
        {"order_index": 2, "story_phase": "REVEAL", "duration_seconds": 5, "narration_text": "यही सच है।", "image_prompt": "x", "video_prompt": "y"},
    ]
    res = audit_story_and_media_quality(scenes=legacy_scenes, cta_config=build_cta_config({"duration_seconds": 4.0}))
    assert "scores" in res and "overall_production_quality" in res["scores"]
    assert res["passed"] is True  # No critical blockers
