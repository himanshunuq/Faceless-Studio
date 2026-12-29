"""Unit tests for Agent 8 — Video-to-Audio Script Rewriter (TTS-Ready Hindi)."""

from __future__ import annotations

import asyncio

from app.services.agents.audio_script_agent import (
    AudioScriptAgent,
    compute_delivery_notes,
    sanitize_tts_audio_script,
)


def test_sanitize_tts_audio_script_strips_cues_markdown_emojis_and_expands_symbols() -> None:
    raw = (
        "## Hook\n"
        "[Cut to wide shot] क्या आप जानते हैं ₹500 & 90% लोग यह गलती करते हैं? 😲 #Hindi #Facts\n"
        "(Zoom in) **यह सच है** — https://example.com\n\n"
        "- उदाहरण: e.g. 00:05 - 00:10\n"
        "Narrator: आज हम इस राज़ को समझेंगे...."
    )
    cleaned = sanitize_tts_audio_script(raw, language="hi")
    assert "[Cut to" not in cleaned
    assert "(Zoom in)" not in cleaned
    assert "#" not in cleaned
    assert "**" not in cleaned
    assert "😲" not in cleaned
    assert "https://" not in cleaned
    assert "00:05" not in cleaned
    assert "Narrator:" not in cleaned
    assert "500 रुपये" in cleaned
    assert "90 प्रतिशत" in cleaned
    assert "और" in cleaned
    assert "...." not in cleaned
    assert "..." in cleaned


def test_sanitize_tts_audio_script_english_expansions() -> None:
    raw = "It's $1,500 vs. 20% growth & fast UI/UX."
    cleaned = sanitize_tts_audio_script(raw, language="en")
    assert "1,500 dollars" in cleaned
    assert "versus" in cleaned
    assert "20 percent" in cleaned
    assert "and" in cleaned
    assert "U-I and U-X" in cleaned


def test_compute_delivery_notes_checks_60s_shorts_cap() -> None:
    short_text = " ".join(["शब्द"] * 110)
    notes_short = compute_delivery_notes(short_text, target_duration_seconds=55)
    assert notes_short.word_count == 110
    assert notes_short.fits_60s_shorts is True
    assert notes_short.estimated_read_seconds == 47

    long_text = " ".join(["शब्द"] * 190)
    notes_long = compute_delivery_notes(long_text, target_duration_seconds=60)
    assert notes_long.fits_60s_shorts is False
    assert "over the 60s Shorts cap" in notes_long.pacing_note


def test_audio_script_agent_fallback_groups_paragraphs_and_dedupes(monkeypatch) -> None:
    from app.services.agents import audio_script_agent as mod

    async def fake_none(agent_name: str, prompt: str):
        return None, "disabled"

    monkeypatch.setattr(mod.shared_gemini_service, "generate_json", fake_none)
    scenes = [
        {"order_index": 1, "story_phase": "DECLARE", "dialogue_hindi": "क्या आप जानते हैं बिल्ली और चूहे की दोस्ती का राज़?"},
        {"order_index": 2, "story_phase": "ASSESSMENT", "dialogue_hindi": "[Zoom in] एक दिन चूहे का जन्मदिन था। 🎂"},
        {"order_index": 3, "story_phase": "ISOLATE", "dialogue_hindi": "एक दिन चूहे का जन्मदिन था।"},  # duplicate
        {"order_index": 4, "story_phase": "PROCESS", "dialogue_hindi": "बिल्ली ने उसके लिए 100% स्वादिष्ट केक बनाया।"},
        {"order_index": 5, "story_phase": "BUILD", "dialogue_hindi": "सब दोस्तों ने मिलकर गाना गाया & जश्न मनाया।"},
        {"order_index": 6, "story_phase": "REVEAL", "dialogue_hindi": "दोस्ती हर चीज़ से बड़ी होती है।"},
    ]
    res = asyncio.run(
        AudioScriptAgent().generate(
            project_title="बिल्ली और चूहे का जन्मदिन",
            topic="बिल्ली और चूहे की दोस्ती",
            script_text="",
            scenes=scenes,
            language="hi",
            target_duration_seconds=45,
        )
    )
    assert "[Zoom in]" not in res.audio_script
    assert "🎂" not in res.audio_script
    assert "100 प्रतिशत" in res.audio_script
    assert res.audio_script.count("एक दिन चूहे का जन्मदिन था") == 1
    assert "\n\n" in res.audio_script  # smooth paragraphs
    assert res.delivery_notes.word_count > 10
    assert res.delivery_notes.fits_60s_shorts is True
