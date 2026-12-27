"""Regression tests for Agent 1–7 accuracy guards (Honey & Egyptian Tombs post-mortem).

All tests are strictly deterministic and zero-credit (no live Gemini/Meta AI/Flow calls).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from app.services.agents import (
    AnimationPromptAgent,
    ImagePromptAgent,
    _BASE_NEGATIVE_PROMPT,
    _IMAGE_PROMPT_NO_TEXT_SUFFIX,
)
from app.services.agents.qc_agent import FinalQualityControlAgent
from app.services.agents.script_intake import (
    _deterministic_revised_script,
    build_handoff_from_approved_script,
)
from app.services.providers.text_providers import fallback_structured_storyboard
from app.services.video_generation.claude_editor_client import build_claude_editor_prompt


_HONEY_SCRIPT = """[DECLARE] कल्पना कीजिए, आप ३,००० साल पुराने मिस्र के किसी मकबरे की खुदाई करते हैं, वहाँ रखा शहद का जार खोलते हैं और वो आज भी सुरक्षित निकलता है!
[ASSESSMENT] यह कहानी बहुत प्रचलित है। पर सवाल यह है कि शहद ख़राब क्यों नहीं होता?
[ISOLATE] क्योंकि शहद प्रकृति का बनाया एक अभेद्य किला है।
[PROCESS] इसके अंदर पानी बहुत कम होता है और यह अम्लीय होता है। बैक्टीरिया को पनपने के लिए नमी चाहिए होती है, जो यहाँ नहीं मिलती।
[BUILD] पर असली आश्चर्य इसके निर्माण में है! सिर्फ़ आधा किलो शहद के लिए मधुमक्खियों को लगभग २० लाख फूलों का चक्कर लगाना पड़ता है। इसके लिए वे करीब ५५ हज़ार मील उड़ती हैं!
[REVEAL] अगली बार जब आप एक चम्मच शहद चखें, तो याद रखिएगा—वह सिर्फ़ मिठास नहीं, बल्कि कुदरत का अनोखा विज्ञान है।"""


def test_no_duplicate_lines_no_dropped_sentences_and_clean_titles() -> None:
    handoff = build_handoff_from_approved_script(
        title="Honey & Egyptian Tombs",
        approved_script=_HONEY_SCRIPT,
        language="hindi",
    )
    handoff["target_duration_seconds"] = 60
    scenes = fallback_structured_storyboard(handoff, "3D cartoon")

    assert len(scenes) == 10
    lines = [s["dialogue_hindi"].strip() for s in scenes]
    # 1. Zero duplicate lines across all 10 scenes
    assert len(lines) == len(set(lines)), f"Duplicate dialogue lines detected: {lines}"
    # 2. Third BUILD sentence (55,000 miles) is never dropped
    assert any("५५ हज़ार" in ln for ln in lines), "BUILD 3rd sentence was dropped!"
    # 3. No mid-word truncated titles like 'DECLARE ph' / 'BUILD phas'
    for s in scenes:
        assert not s["title"].endswith((" ph", " pha", " phas")), f"Truncated title: {s['title']}"


def test_reveal_phase_has_no_cta_in_fallback_script() -> None:
    revised = _deterministic_revised_script(
        original_input=_HONEY_SCRIPT,
        title="Honey & Egyptian Tombs",
        content_type="educational_explainer",
    )
    reveal_line = [ln for ln in revised.splitlines() if ln.startswith("[REVEAL]")][0]
    assert "लाइक" not in reveal_line
    assert "सब्सक्राइब" not in reveal_line
    assert "कमेंट" not in reveal_line


def test_image_prompts_block_numbers_percentages_and_labels() -> None:
    for term in ("no text", "no numbers", "no percentages", "no gauges", "no charts", "no infographics"):
        assert term in _IMAGE_PROMPT_NO_TEXT_SUFFIX.lower()
        assert term in _BASE_NEGATIVE_PROMPT.lower()

    handoff = build_handoff_from_approved_script(
        title="Honey & Egyptian Tombs",
        approved_script=_HONEY_SCRIPT,
        language="hindi",
    )
    handoff["target_duration_seconds"] = 60
    scenes = fallback_structured_storyboard(handoff, "3D cartoon")
    with patch(
        "app.services.providers.gemini_service.shared_gemini_service.generate_json",
        new=AsyncMock(return_value=(None, "mocked")),
    ):
        enriched, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    assert "no numbers" in enriched[0]["image_prompt"].lower()
    assert "no percentages" in enriched[0]["negative_prompt"].lower()
    assert "no text, no watermark, no logo, no extra main character" in enriched[0]["negative_prompt"].lower()


def test_qc_blocks_duplicate_dialogue_even_with_different_camera_angles() -> None:
    handoff = build_handoff_from_approved_script(
        title="Honey & Egyptian Tombs",
        approved_script=_HONEY_SCRIPT,
        language="hindi",
    )
    handoff["target_duration_seconds"] = 60
    scenes = fallback_structured_storyboard(handoff, "3D cartoon")
    # Inject duplicate line on Scene 10 with different camera angle
    scenes[9]["dialogue_hindi"] = scenes[8]["dialogue_hindi"]
    scenes[9]["narration_text"] = scenes[8]["narration_text"]
    scenes[9]["camera_angle"] = "Completely different hero angle"

    report = FinalQualityControlAgent().evaluate(scenes, handoff)
    assert report.qc_status == "FAIL"
    assert any("repeats the exact narration/dialogue line" in e for e in report.critical_errors)
    item7 = next(c for c in report.checklist if c.key == "no_consecutive_identical_scenes")
    assert item7.passed is False
    assert 10 in item7.failed_scenes


def test_agent7_prompt_includes_accuracy_and_clean_visual_guards() -> None:
    prompt = build_claude_editor_prompt(
        project_title="Honey & Egyptian Tombs",
        script_text=_HONEY_SCRIPT,
        scenes=[{"story_phase": "PROCESS", "title": "Process (part 1/2)", "dialogue_hindi": "test", "duration_seconds": 6}],
        clip_files=[],
        language="hi",
    )
    assert "0% Humidity" in prompt
    assert "Never repeat or speak an identical narration line" in prompt
    assert "Verify factual claims" in prompt


def test_tardigrade_script_strips_english_cta_from_reveal() -> None:
    tardigrade_input = (
        "Imagine being so tough that you could survive in outer space without a spacesuit. "
        "Meet the tardigrade, also known as the water bear. "
        "This tiny creature is smaller than a grain of sand, but it’s basically indestructible. "
        "It can survive freezing cold, boiling heat, and even radiation levels that would wipe out humans. "
        "And here’s the craziest part: when things get too dry, it curls up into a dry ball, shuts down its body, and goes into a deep sleep called a \"tun\" state. "
        "Tell us in the comments, and follow Gyaan Ke Golu for more fun facts!"
    )
    revised = _deterministic_revised_script(
        original_input=tardigrade_input,
        title="Tardigrade",
        content_type="science_fact",
    )
    reveal_line = [ln for ln in revised.splitlines() if ln.startswith("[REVEAL]")][0]
    assert "comment" not in reveal_line.lower()
    assert "follow" not in reveal_line.lower()
    assert "gyaan ke golu" not in reveal_line.lower()
    assert reveal_line != "[REVEAL] ।"


def test_reveal_keeps_real_conclusion_sentence_and_drops_trailing_cta() -> None:
    mixed = (
        "Hook line. Setup line. Twist line. Process line. Build line. "
        "That is how the water bear survives decades without water. "
        "Tell us in the comments, and follow Gyaan Ke Golu for more fun facts!"
    )
    revised = _deterministic_revised_script(
        original_input=mixed,
        title="Tardigrade",
        content_type="science_fact",
    )
    reveal_line = [ln for ln in revised.splitlines() if ln.startswith("[REVEAL]")][0]
    assert "water bear survives decades" in reveal_line
    assert "gyaan ke golu" not in reveal_line.lower()


def test_single_sentence_phases_never_collide_on_fallback_lines() -> None:
    short_script = """[DECLARE] क्या आप अंतरिक्ष में बिना स्पेससूट के ज़िंदा रह सकते हैं?
[ASSESSMENT] यह टार्डिग्रेड एक सूक्ष्म जीव है।
[ISOLATE] यह रेत के कण से भी छोटा है।
[PROCESS] यह भीषण ठंड और गर्मी झेल सकता है।
[BUILD] सूखने पर यह ट्यून अवस्था में चला जाता है।
[REVEAL] एक बूँद पानी से यह सालों बाद फिर जाग उठता है।"""
    handoff = build_handoff_from_approved_script(
        title="Tardigrade",
        approved_script=short_script,
        language="hindi",
    )
    handoff["target_duration_seconds"] = 60
    scenes = fallback_structured_storyboard(handoff, "3D cartoon")
    assert len(scenes) == 10
    lines = [s["dialogue_hindi"].strip() for s in scenes]
    assert len(lines) == len(set(lines)), f"Duplicate fallback lines found: {lines}"


def test_animation_prompt_follows_google_veo_prompt_guide() -> None:
    handoff = build_handoff_from_approved_script(
        title="Honey & Egyptian Tombs",
        approved_script=_HONEY_SCRIPT,
        language="hindi",
    )
    handoff["target_duration_seconds"] = 60
    scenes = fallback_structured_storyboard(handoff, "3D cartoon")
    scenes[0]["speaker"] = "explorer"
    scenes[0]["dialogue_hindi"] = '"यह शहद तो आज भी ताज़ा है!"'
    with patch(
        "app.services.providers.gemini_service.shared_gemini_service.generate_json",
        new=AsyncMock(return_value=(None, "mocked")),
    ):
        anim_scenes, _ = asyncio.run(
            AnimationPromptAgent().enrich_storyboard(scenes, handoff, audio_mode="character_voice")
        )
    vp = anim_scenes[0]["video_prompt"]
    assert "9:16 vertical" in vp
    assert "single unified moment" in vp
    assert "Lighting & Mood:" in vp
    assert "explorer (" in vp and "says: यह शहद तो आज भी ताज़ा है!" in vp
    assert 'says: "' not in vp
    assert "no speech bubbles" in vp
    assert "no numbers, no percentages" in vp
    assert "mouth moves in sync with the Hindi dialogue" in vp
