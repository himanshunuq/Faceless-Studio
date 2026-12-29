"""Agent 8 — Video-to-Audio Script Rewriter (Wick Production Edition).

Transforms project scripts, scene plans, image visuals, and video prompts into
conversational, scene-timed, TTS-ready spoken Hindi for Gyaankegolu explainers
and TunTunToli cartoon dialogue.

Always returns all 3 deliverables:
  1. per_scene_lines      — compact scene sync table with word budget status
  2. audio_script         — ONE clean copy-paste plain paragraph (no brackets/symbols/digits)
  3. delivery_notes       — ~130 WPM read time, scene math, license note & QC checklist
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any

from app.services.providers.gemini_service import shared_gemini_service

DEFAULT_WPM = 130  # ~2.2 Hindi words/second
SHORTS_MAX_SECONDS = 60
TARGET_60S_WORDS_MIN = 125
TARGET_60S_WORDS_MAX = 135

VOICE_LICENSE_NOTES = {
    "primary": "Indic Parler-TTS (AI4Bharat) — Apache 2.0 (primary Hindi commercial provider; reverify checkpoint license before release).",
    "fallback": "Kokoro-82M — Apache 2.0 (fallback only after listening test on hf_alpha/hf_beta/hm_omega/hm_psi).",
    "blocked": "Blocked for monetization: Piper Hindi (hi_IN-pratham/priyamvada/rohan), MMS-TTS, XTTS (non-commercial). Chatterbox/Qwen3-TTS unverified.",
}


def _redact_secrets(text: str) -> str:
    """Never leak API keys inside provider_used status badges returned to the UI."""
    return re.sub(r"(key=)[^&\s'\"]+", r"\1***", str(text or ""))


def _count_words(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def compute_scene_word_budget(duration_seconds: int) -> tuple[int, int]:
    """Return (min_words, max_words) for a scene duration at ~2.2 Hindi words/sec."""
    dur = max(1, int(duration_seconds or 6))
    if dur <= 3:
        return (6, 8)
    if dur == 6:
        return (12, 14)
    if dur == 7:
        return (14, 16)
    if dur == 10:
        return (20, 23)
    return (max(2, round(dur * 2.0)), max(3, round(dur * 2.33)))


@dataclass
class SceneAudioLine:
    scene_number: int
    time_window: str
    duration_seconds: int
    speaker: str
    spoken_line: str
    word_count: int
    budget_min: int
    budget_max: int
    budget_status: str  # ok | short | over

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AudioDeliveryNotes:
    channel_format: str
    word_count: int
    estimated_read_seconds: int
    estimated_read_display: str
    wpm: int
    scene_count: int
    scene_math: str
    target_runtime_seconds: int
    target_word_range: str
    suggested_tone: str
    fits_60s_shorts: bool
    pacing_note: str
    script_choice: str
    voice_license_note: str
    qc_checklist: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AudioScriptResult:
    channel_format: str
    per_scene_lines: list[SceneAudioLine]
    audio_script: str
    delivery_notes: AudioDeliveryNotes
    provider_used: str
    rules_applied: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel_format": self.channel_format,
            "per_scene_lines": [s.to_dict() for s in self.per_scene_lines],
            "audio_script": self.audio_script,
            "delivery_notes": self.delivery_notes.to_dict(),
            "provider_used": self.provider_used,
            "rules_applied": self.rules_applied,
        }


_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "\U0000200D"
    "]+",
    flags=re.UNICODE,
)

# Common Hindi number words for spoken TTS safety
_HI_UNITS = {
    0: "शून्य", 1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पाँच", 6: "छह",
    7: "सात", 8: "आठ", 9: "नौ", 10: "दस", 11: "ग्यारह", 12: "बारह",
    13: "तेरह", 14: "चौदह", 15: "पंद्रह", 16: "सोलह", 17: "सत्रह", 18: "अठारह",
    19: "उन्नीस", 20: "बीस", 25: "पच्चीस", 30: "तीस", 40: "चालीस", 50: "पचास",
    60: "साठ", 70: "सत्तर", 80: "अस्सी", 90: "नब्बे", 100: "सौ",
    500: "पाँच सौ", 1000: "एक हज़ार", 1500: "पंद्रह सौ", 2025: "दो हज़ार पच्चीस",
    2026: "दो हज़ार छब्बीस",
}


def _number_to_spoken_hi(num_str: str) -> str:
    clean = num_str.replace(",", "").strip()
    if clean == "3.5":
        return "साढ़े तीन"
    if clean.isdigit():
        val = int(clean)
        if val in _HI_UNITS:
            return _HI_UNITS[val]
    return num_str


_SYMBOL_REPLACEMENTS_HI = (
    (r"₹\s*(\d[\d,]*)", lambda m: f"{_number_to_spoken_hi(m.group(1))} रुपये"),
    (r"\$\s*(\d[\d,]*)", lambda m: f"{_number_to_spoken_hi(m.group(1))} डॉलर"),
    (r"(\d+(?:\.\d+)?)\s*°\s*C\b", lambda m: f"{_number_to_spoken_hi(m.group(1))} डिग्री सेल्सियस"),
    (r"(\d+(?:\.\d+)?)\s*km\b", lambda m: f"{_number_to_spoken_hi(m.group(1))} किलोमीटर"),
    (r"(\d+(?:\.\d+)?)\s*%", lambda m: f"{_number_to_spoken_hi(m.group(1))} प्रतिशत"),
    (r"%", " प्रतिशत "),
    (r"\s*&\s*", " और "),
    (r"\s*\+\s*", " प्लस "),
    (r"\s*=\s*", " बराबर "),
    (r"\bvs\.?\b", "बनाम"),
    (r"\be\.g\.\b", "उदाहरण के लिए"),
    (r"\bi\.e\.\b", "यानी"),
    (r"\betc\.?\b", "वगैरह"),
    (r"\bNASA\b", "नासा"),
    (r"\bGPS\b", "जीपीएस"),
    (r"\bUSB\b", "यूएसबी"),
    (r"\bUI/UX\b", "यूआई और यूएक्स"),
    (r"\bSQL\b", "एसक्यूएल"),
    (r"\bAI\b", "एआई"),
)

_SYMBOL_REPLACEMENTS_EN = (
    (r"₹\s*(\d[\d,]*)", r"\1 rupees"),
    (r"\$\s*(\d[\d,]*)", r"\1 dollars"),
    (r"(\d+(?:\.\d+)?)\s*°\s*C\b", r"\1 degrees Celsius"),
    (r"(\d+(?:\.\d+)?)\s*km\b", r"\1 kilometers"),
    (r"(\d+(?:\.\d+)?)\s*%", r"\1 percent"),
    (r"%", " percent "),
    (r"\s*&\s*", " and "),
    (r"\s*\+\s*", " plus "),
    (r"\s*=\s*", " equals "),
    (r"\bvs\.?\b", "versus"),
    (r"\be\.g\.\b", "for example"),
    (r"\bi\.e\.\b", "that is"),
    (r"\betc\.?\b", "etcetera"),
    (r"\bUI/UX\b", "U-I and U-X"),
)


def sanitize_tts_audio_script(
    text: str,
    language: str = "hi",
    *,
    single_paragraph: bool = False,
) -> str:
    """
    Deterministically enforce Wick Production Edition TTS safety rules:
    - Strips [brackets], camera/stage cues, timestamps, URLs, hashtags, emojis, markdown
    - Replaces em-dashes and semicolons with commas/danda for predictable Hindi TTS pacing
    - Expands acronyms, units, currencies, and common numbers into spoken Hindi words
    - Caps ellipsis to at most once per script
    - Optionally flattens output into ONE copy-paste plain paragraph
    """
    if not text:
        return ""

    out = text.replace("\r\n", "\n").replace("\r", "\n")
    out = re.sub(r"https?://\S+", "", out)
    out = re.sub(r"(?<!\w)#[^\s#]+", "", out)
    out = _EMOJI_RE.sub("", out)

    # Strip stage/camera cues in brackets and timestamp markers
    out = re.sub(r"\[[^\]]*\]", " ", out)
    out = re.sub(r"\b\d{1,2}:\d{2}(?:\s*[-–—]\s*\d{1,2}:\d{2})?\b", " ", out)
    out = re.sub(
        r"\(\s*(?:cut to|zoom in|zoom out|pan|fade|sfx|bgm|music|scene\s*\d+|part\s*\d+/\d+|visual guide)[^)]*\)",
        " ",
        out,
        flags=re.IGNORECASE,
    )

    cleaned_lines: list[str] = []
    for raw_line in out.split("\n"):
        line = raw_line.strip()
        if not line:
            cleaned_lines.append("")
            continue
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^[-*•]\s+", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line)
        line = re.sub(r"[*_`~]+", "", line)
        if re.match(
            r"^(?:scene\s*\d+|visual|camera|narration|audio\s*script|delivery\s*notes)\s*:\s*$",
            line,
            re.IGNORECASE,
        ):
            continue
        line = re.sub(
            r"^(?:narrator|speaker|voiceover|audio|vo)\s*:\s*",
            "",
            line,
            flags=re.IGNORECASE,
        )
        cleaned_lines.append(line)

    out = "\n".join(cleaned_lines)

    # Replace em-dashes and semicolons (Hindi TTS reads them unpredictably)
    out = out.replace("—", ", ").replace("–", ", ").replace(";", ",")

    is_hi = (language or "hi").lower().startswith("hi")
    replacements = _SYMBOL_REPLACEMENTS_HI if is_hi else _SYMBOL_REPLACEMENTS_EN
    for pattern, repl in replacements:
        out = re.sub(pattern, repl, out, flags=re.IGNORECASE)

    # Replace remaining standalone known Hindi numbers
    if is_hi:
        out = re.sub(
            r"\b(\d[\d,]*(?:\.\d+)?)\b",
            lambda m: _number_to_spoken_hi(m.group(1)),
            out,
        )

    # Normalize ellipsis to max 1 occurrence per script
    out = out.replace("…", "...")
    out = re.sub(r"\.{4,}", "...", out)
    ellipsis_seen = False

    def _keep_first_ellipsis(match: re.Match) -> str:
        nonlocal ellipsis_seen
        if not ellipsis_seen:
            ellipsis_seen = True
            return "..."
        return ","

    out = re.sub(r"\.\.\.", _keep_first_ellipsis, out)

    paragraphs: list[str] = []
    for block in re.split(r"\n{2,}", out):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        p = " ".join(lines)
        p = re.sub(r"\s{2,}", " ", p)
        p = re.sub(r"\s+([,.?!।])", r"\1", p)
        p = re.sub(r",{2,}", ",", p)
        p = p.strip(" -")
        if p:
            paragraphs.append(p)

    if single_paragraph:
        return re.sub(r"\s{2,}", " ", " ".join(paragraphs)).strip()
    return "\n\n".join(paragraphs).strip()


def _format_window(start_s: int, end_s: int) -> str:
    return f"{start_s:02d}–{end_s:02d}s"


def _build_scene_line_objects(
    raw_lines: list[dict[str, Any]],
    scenes: list[dict[str, Any]],
    *,
    language: str,
) -> list[SceneAudioLine]:
    out: list[SceneAudioLine] = []
    cursor = 0
    for idx, sc in enumerate(scenes):
        dur = max(1, int(sc.get("duration_seconds") or 6))
        s_num = int(sc.get("order_index") or (idx + 1))
        match = next(
            (ln for ln in raw_lines if int(ln.get("scene_number") or 0) == s_num),
            raw_lines[idx] if idx < len(raw_lines) else {},
        )
        raw_spoken = str(
            match.get("spoken_line") or sc.get("dialogue_hindi") or sc.get("narration_text") or ""
        )
        spoken = sanitize_tts_audio_script(raw_spoken, language=language, single_paragraph=True)
        speaker = str(match.get("speaker") or sc.get("speaker") or "").strip()
        wc = _count_words(spoken)
        b_min, b_max = compute_scene_word_budget(dur)
        if wc < b_min:
            b_status = "short"
        elif wc > b_max:
            b_status = "over"
        else:
            b_status = "ok"
        out.append(
            SceneAudioLine(
                scene_number=s_num,
                time_window=_format_window(cursor, cursor + dur),
                duration_seconds=dur,
                speaker=speaker,
                spoken_line=spoken,
                word_count=wc,
                budget_min=b_min,
                budget_max=b_max,
                budget_status=b_status,
            )
        )
        cursor += dur
    return out


def compute_delivery_notes(
    audio_script: str,
    *,
    channel_format: str = "gyaankegolu",
    per_scene_lines: list[SceneAudioLine] | None = None,
    target_duration_seconds: int = 60,
    suggested_tone: str = "",
    wpm: int = DEFAULT_WPM,
    language: str = "hi",
) -> AudioDeliveryNotes:
    word_count = _count_words(audio_script)
    est_seconds = int(round((word_count / max(80, wpm)) * 60)) if word_count else 0
    mins, secs = divmod(est_seconds, 60)
    est_display = f"{mins}m {secs:02d}s" if mins else f"~{secs}s"
    fits_60s = est_seconds <= SHORTS_MAX_SECONDS

    lines = per_scene_lines or []
    scene_count = len(lines)
    total_scene_s = sum(s.duration_seconds for s in lines)
    avg_dur = (total_scene_s // scene_count) if scene_count else 6
    scene_math = (
        f"{scene_count} scenes × {avg_dur}s = {total_scene_s}s"
        if scene_count
        else f"Target {target_duration_seconds}s"
    )

    if not suggested_tone.strip():
        if channel_format == "tuntuntoli":
            suggested_tone = "Character-driven Hindi cartoon dialogue, expressive register per speaker"
        else:
            suggested_tone = "Energetic Gyaankegolu explainer hook, clear friendly Hindi cadence"

    if est_seconds == 0:
        pacing_note = "No spoken words generated yet."
    elif fits_60s:
        pacing_note = f"Fits cleanly inside 60s ({est_display} at ~{wpm} WPM)."
    else:
        over = est_seconds - SHORTS_MAX_SECONDS
        pacing_note = (
            f"About {over}s over the 60s Shorts cap ({est_display} at ~{wpm} WPM) — "
            "trim words per scene to hit 125–135 words."
        )

    has_forbidden_chars = bool(re.search(r"[\[\]#*_`~]|—|;", audio_script or ""))
    has_digits = bool(re.search(r"\d", audio_script or ""))
    over_scenes = [s.scene_number for s in lines if s.budget_status == "over"]
    all_lines_unique = len({s.spoken_line.lower() for s in lines if s.spoken_line}) == len(
        [s for s in lines if s.spoken_line]
    )
    qc_checklist = [
        {"label": "Target runtime ≤ 60s", "passed": fits_60s},
        {"label": "Total 125–135 words (60s)", "passed": TARGET_60S_WORDS_MIN <= word_count <= TARGET_60S_WORDS_MAX},
        {"label": "All scenes within word budget", "passed": len(over_scenes) == 0},
        {"label": "Zero duplicate lines", "passed": all_lines_unique},
        {"label": "No brackets/markdown/em-dashes", "passed": not has_forbidden_chars},
        {"label": "No digits in spoken paragraph", "passed": not has_digits},
    ]

    return AudioDeliveryNotes(
        channel_format=channel_format,
        word_count=word_count,
        estimated_read_seconds=est_seconds,
        estimated_read_display=est_display,
        wpm=wpm,
        scene_count=scene_count,
        scene_math=scene_math,
        target_runtime_seconds=total_scene_s or target_duration_seconds,
        target_word_range=f"{TARGET_60S_WORDS_MIN}–{TARGET_60S_WORDS_MAX} words (60s)",
        suggested_tone=suggested_tone.strip(),
        fits_60s_shorts=fits_60s,
        pacing_note=pacing_note,
        script_choice="Devanagari Hindi" if (language or "hi").lower().startswith("hi") else "English",
        voice_license_note=f"{VOICE_LICENSE_NOTES['primary']} {VOICE_LICENSE_NOTES['fallback']} {VOICE_LICENSE_NOTES['blocked']}",
        qc_checklist=qc_checklist,
    )


class AudioScriptAgent:
    """Agent 8: Wick Production Edition Video-to-Audio Hindi Script Rewriter."""

    name = "audio_script_agent"

    async def generate(
        self,
        *,
        project_title: str,
        topic: str,
        script_text: str,
        scenes: list[dict[str, Any]],
        language: str = "hi",
        target_duration_seconds: int = 60,
        channel_format: str = "gyaankegolu",
    ) -> AudioScriptResult:
        fmt = "tuntuntoli" if (channel_format or "").strip().lower() == "tuntuntoli" else "gyaankegolu"
        is_hi = (language or "hi").lower().startswith("hi")

        format_rules = (
            "Format: TunTunToli (55-60s Hindi-only cartoon dialogue, NO Bhojpuri, one speaker at a time, "
            "distinct register per character, 6s scene = 8-12 word line, seekh/moral spoken aloud in the final scene)."
            if fmt == "tuntuntoli"
            else "Format: Gyaankegolu (60s Hindi explainer with spoken English technical terms, 6 phases: "
            "Declare, Assessment, Isolate, Process, Build, Reveal; universal CTA inside the 60s budget at the end: "
            "like, share, follow/subscribe to Gyaankegolu, comment the next topic)."
        )

        budget_lines: list[str] = []
        cursor = 0
        for idx, sc in enumerate(scenes, start=1):
            dur = max(1, int(sc.get("duration_seconds") or 6))
            b_min, b_max = compute_scene_word_budget(dur)
            phase = str(sc.get("story_phase") or "").strip()
            speaker = str(sc.get("speaker") or "").strip()
            line = str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
            vis = str(sc.get("image_prompt") or sc.get("visual_description") or "").strip()[:140]
            budget_lines.append(
                f"Scene {idx} ({_format_window(cursor, cursor + dur)}, {dur}s, budget {b_min}-{b_max} words, phase={phase}, speaker={speaker}):\n"
                f"  Draft: {line}\n  Visual: {vis}"
            )
            cursor += dur

        total_dur = cursor or target_duration_seconds or 60
        prompt = (
            "You are Wick's Video-to-Audio Script Rewriter (Production Edition).\n"
            f"{format_rules}\n"
            f"Target runtime: {total_dur}s (~{DEFAULT_WPM} Hindi words/min; total 125-135 words for 60s INCLUDING CTA).\n\n"
            "STRICT RULES:\n"
            "1. One idea per scene, fit each scene's EXACT word budget. ZERO duplicate lines across scenes.\n"
            "2. Delete filler transition lines ('आइए इसे थोड़ा और करीब से समझते हैं').\n"
            "3. Hook in line one — no 'नमस्ते दोस्तों' intro.\n"
            "4. Devanagari Hindi for TTS safety. Transliterate acronyms/brands phonetically (NASA->नासा, AI->एआई, GPS->जीपीएस). "
            "Write numbers as spoken Hindi words (NO digits in spoken output). Expand %, &, +, =, °C, km, ₹.\n"
            "5. Punctuation: use comma and Hindi danda '।' (avoid em-dashes and semicolons). Max ONE ellipsis '...' in entire script.\n"
            "6. Strip ALL brackets, timestamps, hashtags, emojis, markdown, and camera notes from spoken text.\n"
            "7. Frame unverified viral claims as 'कहा जाता है कि…'.\n\n"
            f"Project Title: {project_title}\nTopic: {topic}\n"
            f"Approved Script:\n{(script_text or '').strip()[:2200]}\n\n"
            "Scenes & Word Budgets:\n"
            + ("\n".join(budget_lines) if budget_lines else f"No scenes yet — write 10 scenes x 6s for {topic}.")
            + "\n\nReturn strict JSON with keys:\n"
            "- per_scene_lines: array of {scene_number, speaker, spoken_line}\n"
            "- audio_script: ONE single copy-paste plain paragraph string joining all spoken lines smoothly\n"
            "- suggested_tone: brief 1-line tone/pacing note"
        )

        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        suggested_tone = ""
        raw_scene_lines: list[dict[str, Any]] = []
        raw_paragraph = ""
        if isinstance(parsed, dict) and (parsed.get("audio_script") or parsed.get("per_scene_lines")):
            raw_scene_lines = list(parsed.get("per_scene_lines") or [])
            raw_paragraph = str(parsed.get("audio_script") or "")
            suggested_tone = str(parsed.get("suggested_tone") or "").strip()
            provider_used = "gemini"
        else:
            provider_used = f"fallback ({_redact_secrets(status)})"

        per_scene = _build_scene_line_objects(raw_scene_lines, scenes, language=language) if scenes else []
        if raw_paragraph.strip():
            copy_paste = sanitize_tts_audio_script(raw_paragraph, language=language, single_paragraph=True)
        elif per_scene:
            seen_lines: set[str] = set()
            deduped: list[str] = []
            for s in per_scene:
                key = re.sub(r"\s+", " ", s.spoken_line.lower()).strip()
                if key and key not in seen_lines:
                    seen_lines.add(key)
                    deduped.append(s.spoken_line)
            copy_paste = sanitize_tts_audio_script(" ".join(deduped), language=language, single_paragraph=True)
        else:
            base = (topic or project_title or "यह कहानी").strip()
            copy_paste = sanitize_tts_audio_script(
                f"क्या आप जानते हैं {base} के पीछे का असली राज़? आज हम इसे आसान हिंदी में समझते हैं। "
                "ऐसी ही जानकारी के लिए वीडियो लाइक करें, शेयर करें, ज्ञानकेगोलू को सब्सक्राइब करें और कमेंट में अगला टॉपिक बताएं।",
                language=language,
                single_paragraph=True,
            )

        notes = compute_delivery_notes(
            copy_paste,
            channel_format=fmt,
            per_scene_lines=per_scene,
            target_duration_seconds=total_dur,
            suggested_tone=suggested_tone,
            language=language,
        )
        return AudioScriptResult(
            channel_format=fmt,
            per_scene_lines=per_scene,
            audio_script=copy_paste,
            delivery_notes=notes,
            provider_used=provider_used,
            rules_applied=[
                f"format_locked:{fmt}",
                "scene_word_budget_130wpm",
                "devanagari_tts_safe_no_digits",
                "no_em_dash_no_semicolon",
                "single_copy_paste_paragraph",
                "license_guardrails_attached",
            ],
        )
