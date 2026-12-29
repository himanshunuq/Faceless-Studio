"""Unit tests for Agent 8 — Video-to-Audio Script Rewriter (Wick Production Edition)."""

from __future__ import annotations

import asyncio

from app.services.agents.audio_script_agent import (
    AudioScriptAgent,
    compute_delivery_notes,
    compute_scene_word_budget,
    sanitize_tts_audio_script,
)


def test_scene_word_budgets_match_wick_spec() -> None:
    assert compute_scene_word_budget(3) == (6, 8)
    assert compute_scene_word_budget(6) == (12, 14)
    assert compute_scene_word_budget(7) == (14, 16)
    assert compute_scene_word_budget(10) == (20, 23)


def test_sanitize_tts_audio_script_strips_cues_em_dash_digits_and_expands_acronyms() -> None:
    raw = (
        "## Hook\n"
        "[Cut to wide shot] NASA ने 2026 में ₹500 & 60% AI GPS डेटा 30°C पर 10 km भेजा! 😲 #Hindi\n"
        "(Zoom in) **यह सच है** — और यही; कमाल है https://example.com\n\n"
        "Narrator: पहली बार... दूसरी बार... तीसरी बार।"
    )
    cleaned = sanitize_tts_audio_script(raw, language="hi", single_paragraph=True)
    assert "[Cut to" not in cleaned
    assert "(Zoom in)" not in cleaned
    assert "#" not in cleaned
    assert "**" not in cleaned
    assert "😲" not in cleaned
    assert "https://" not in cleaned
    assert "—" not in cleaned
    assert ";" not in cleaned
    assert "\n" not in cleaned  # ONE copy-paste paragraph
    assert "नासा" in cleaned
    assert "दो हज़ार छब्बीस" in cleaned
    assert "पाँच सौ रुपये" in cleaned
    assert "साठ प्रतिशत" in cleaned
    assert "एआई" in cleaned
    assert "जीपीएस" in cleaned
    assert "तीस डिग्री सेल्सियस" in cleaned
    assert "दस किलोमीटर" in cleaned
    assert cleaned.count("...") == 1  # max one ellipsis per script


def test_compute_delivery_notes_130wpm_and_qc_checklist() -> None:
    text = " ".join(["शब्द"] * 130)
    notes = compute_delivery_notes(text, target_duration_seconds=60)
    assert notes.wpm == 130
    assert notes.estimated_read_seconds == 60
    assert notes.fits_60s_shorts is True
    assert "Indic Parler-TTS" in notes.voice_license_note
    assert "Piper Hindi" in notes.voice_license_note
    checks = {c["label"]: c["passed"] for c in notes.qc_checklist}
    assert checks["Target runtime ≤ 60s"] is True
    assert checks["Total 125–135 words (60s)"] is True
    assert checks["No digits in spoken paragraph"] is True


def test_audio_script_agent_returns_all_three_parts(monkeypatch) -> None:
    from app.services.agents import audio_script_agent as mod

    async def fake_none(agent_name: str, prompt: str):
        return None, "disabled"

    monkeypatch.setattr(mod.shared_gemini_service, "generate_json", fake_none)
    scenes = [
        {"order_index": 1, "duration_seconds": 6, "speaker": "कैमला देवी", "dialogue_hindi": "अरे राजू, आज केक कहाँ है?"},
        {"order_index": 2, "duration_seconds": 6, "speaker": "राजू", "dialogue_hindi": "माँ, अभी 50% तैयार हो गया है!"},
        {"order_index": 3, "duration_seconds": 6, "speaker": "पिंकी", "dialogue_hindi": "चुटकी ने सब दोस्तों को बुला लिया है।"},
    ]
    res = asyncio.run(
        AudioScriptAgent().generate(
            project_title="बिल्ली और चूहे का जन्मदिन",
            topic="बिल्ली और चूहे की दोस्ती",
            script_text="",
            scenes=scenes,
            language="hi",
            channel_format="tuntuntoli",
        )
    )
    assert res.channel_format == "tuntuntoli"
    assert len(res.per_scene_lines) == 3
    assert res.per_scene_lines[0].time_window == "00–06s"
    assert res.per_scene_lines[0].speaker == "कैमला देवी"
    assert "\n" not in res.audio_script
    assert "पचास प्रतिशत" in res.audio_script
    assert res.delivery_notes.scene_math == "3 scenes × 6s = 18s"
