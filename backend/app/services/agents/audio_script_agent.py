"""Agent 8 — Video-to-Audio Script Rewriter (TTS-Ready Hindi Voiceover Agent).

Deeply reviews the complete project context (topic, title, approved script,
storyboard scenes, image & video descriptions, target duration) and writes a
clean, conversational, TTS-ready spoken Hindi audio script in smooth paragraphs
ready to copy-paste directly into Kokoro, Chatterbox, Qwen3-TTS, ElevenLabs,
or browser TTS generators.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any

from app.services.providers.gemini_service import shared_gemini_service

DEFAULT_WPM = 140
SHORTS_MAX_SECONDS = 60


def _redact_secrets(text: str) -> str:
    """Never leak API keys inside provider_used status badges returned to the UI."""
    return re.sub(r"(key=)[^&\s'\"]+", r"\1***", str(text or ""))


@dataclass
class AudioDeliveryNotes:
    word_count: int
    estimated_read_seconds: int
    estimated_read_display: str
    wpm: int
    suggested_tone: str
    fits_60s_shorts: bool
    pacing_note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AudioScriptResult:
    audio_script: str
    delivery_notes: AudioDeliveryNotes
    provider_used: str
    rules_applied: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "audio_script": self.audio_script,
            "delivery_notes": self.delivery_notes.to_dict(),
            "provider_used": self.provider_used,
            "rules_applied": self.rules_applied,
        }


# Common emoji / pictograph unicode ranges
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

_SYMBOL_REPLACEMENTS_HI = (
    (r"₹\s*(\d[\d,]*)", r"\1 रुपये"),
    (r"\$\s*(\d[\d,]*)", r"\1 डॉलर"),
    (r"(\d+(?:\.\d+)?)\s*%", r"\1 प्रतिशत"),
    (r"%", " प्रतिशत "),
    (r"\s*&\s*", " और "),
    (r"\bvs\.?\b", "बनाम"),
    (r"\be\.g\.\b", "उदाहरण के लिए"),
    (r"\bi\.e\.\b", "यानी"),
    (r"\betc\.?\b", "वगैरह"),
    (r"\bUI/UX\b", "यू-आई और यू-एक्स"),
    (r"\bSQL\b", "एस-क्यू-एल"),
    (r"\bAI\b", "ए-आई"),
)

_SYMBOL_REPLACEMENTS_EN = (
    (r"₹\s*(\d[\d,]*)", r"\1 rupees"),
    (r"\$\s*(\d[\d,]*)", r"\1 dollars"),
    (r"(\d+(?:\.\d+)?)\s*%", r"\1 percent"),
    (r"%", " percent "),
    (r"\s*&\s*", " and "),
    (r"\bvs\.?\b", "versus"),
    (r"\be\.g\.\b", "for example"),
    (r"\bi\.e\.\b", "that is"),
    (r"\betc\.?\b", "etcetera"),
    (r"\bUI/UX\b", "U-I and U-X"),
)


def sanitize_tts_audio_script(text: str, language: str = "hi") -> str:
    """
    Deterministically guarantee the output is plain, spoken, copy-paste TTS-safe text:
    - Removes camera/stage cues in [brackets] or (parentheticals like 'Cut to' / timestamps)
    - Strips URLs, hashtags, emojis, markdown (** / __ / ## / bullets / backticks)
    - Expands symbols & abbreviations (%, &, ₹, $, vs., e.g.) into spoken words
    - Preserves paragraph breaks, commas, Hindi danda (।), periods, em-dashes (—), and rare ellipses (...)
    """
    if not text:
        return ""

    out = text.replace("\r\n", "\n").replace("\r", "\n")

    # 1. Strip URLs, hashtags, and emojis
    out = re.sub(r"https?://\S+", "", out)
    out = re.sub(r"(?<!\w)#[^\s#]+", "", out)
    out = _EMOJI_RE.sub("", out)

    # 2. Strip stage/camera/visual cues in square brackets and timestamp markers
    out = re.sub(r"\[[^\]]*\]", " ", out)
    out = re.sub(r"\b\d{1,2}:\d{2}(?:\s*[-–—]\s*\d{1,2}:\d{2})?\b", " ", out)
    out = re.sub(
        r"\(\s*(?:cut to|zoom in|zoom out|pan|fade|sfx|bgm|music|scene\s*\d+|part\s*\d+/\d+|visual guide)[^)]*\)",
        " ",
        out,
        flags=re.IGNORECASE,
    )

    # 3. Strip markdown formatting symbols & bullet markers per line
    cleaned_lines: list[str] = []
    for raw_line in out.split("\n"):
        line = raw_line.strip()
        if not line:
            cleaned_lines.append("")
            continue
        # Remove leading markdown heading/bullet prefixes
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^[-*•]\s+", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line)
        # Remove inline markdown emphasis/backticks
        line = re.sub(r"[*_`~]+", "", line)
        # Skip pure meta header lines like "Scene 1:" or "Visual:"
        if re.match(r"^(?:scene\s*\d+|visual|camera|narration|audio\s*script|delivery\s*notes)\s*:\s*$", line, re.IGNORECASE):
            continue
        line = re.sub(r"^(?:narrator|speaker|voiceover|audio|vo)\s*:\s*", "", line, flags=re.IGNORECASE)
        cleaned_lines.append(line)

    out = "\n".join(cleaned_lines)

    # 4. Expand symbols & abbreviations for natural TTS speech
    is_hi = (language or "hi").lower().startswith("hi")
    replacements = _SYMBOL_REPLACEMENTS_HI if is_hi else _SYMBOL_REPLACEMENTS_EN
    for pattern, repl in replacements:
        out = re.sub(pattern, repl, out, flags=re.IGNORECASE)

    # 5. Normalize paragraph breaks and horizontal whitespace
    paragraphs: list[str] = []
    for block in re.split(r"\n{2,}", out):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        p = " ".join(lines)
        p = re.sub(r"\s{2,}", " ", p)
        p = re.sub(r"\s+([,.?!।—])", r"\1", p)
        # Collapse excessive ellipses
        p = re.sub(r"\.{4,}", "...", p)
        p = p.strip(" -–")
        if p:
            paragraphs.append(p)

    return "\n\n".join(paragraphs).strip()


def compute_delivery_notes(
    audio_script: str,
    *,
    target_duration_seconds: int = 60,
    suggested_tone: str = "",
    wpm: int = DEFAULT_WPM,
) -> AudioDeliveryNotes:
    words = [w for w in re.split(r"\s+", (audio_script or "").strip()) if w]
    word_count = len(words)
    est_seconds = int(round((word_count / max(80, wpm)) * 60)) if word_count else 0
    mins, secs = divmod(est_seconds, 60)
    est_display = f"{mins}m {secs:02d}s" if mins else f"~{secs}s"
    fits_60s = est_seconds <= SHORTS_MAX_SECONDS

    if not suggested_tone.strip():
        if target_duration_seconds <= 60:
            suggested_tone = "Energetic Shorts hook, warm and clear storytelling"
        else:
            suggested_tone = "Calm, curious explainer with natural pauses"

    if est_seconds == 0:
        pacing_note = "No spoken words generated yet."
    elif fits_60s:
        pacing_note = f"Fits cleanly inside a 60s Short ({est_display} at ~{wpm} WPM)."
    else:
        over = est_seconds - SHORTS_MAX_SECONDS
        pacing_note = (
            f"About {over}s over the 60s Shorts cap ({est_display} at ~{wpm} WPM) — "
            "trim a few lines or read slightly faster for Shorts."
        )

    return AudioDeliveryNotes(
        word_count=word_count,
        estimated_read_seconds=est_seconds,
        estimated_read_display=est_display,
        wpm=wpm,
        suggested_tone=suggested_tone.strip(),
        fits_60s_shorts=fits_60s,
        pacing_note=pacing_note,
    )


def _fallback_hindi_audio_script(
    *,
    project_title: str,
    topic: str,
    script_text: str,
    scenes: list[dict[str, Any]],
    language: str,
) -> str:
    """Build a clean paragraph-style spoken script deterministically when Gemini is unavailable."""
    seen: set[str] = set()
    beats: list[str] = []

    for sc in scenes:
        raw_line = str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
        clean = sanitize_tts_audio_script(raw_line, language=language)
        if not clean:
            continue
        key = re.sub(r"\s+", " ", clean.lower())
        if key in seen:
            continue
        seen.add(key)
        beats.append(clean)

    if not beats and (script_text or "").strip():
        clean_full = sanitize_tts_audio_script(script_text, language=language)
        if clean_full:
            beats = [p.strip() for p in re.split(r"\n{2,}", clean_full) if p.strip()]

    if not beats:
        base = (topic or project_title or "यह कहानी").strip()
        if (language or "hi").lower().startswith("hi"):
            return sanitize_tts_audio_script(
                f"क्या आप जानते हैं {base} के पीछे का असली राज़?\n\n"
                f"आज हम {base} की दिलचस्प कहानी को आसान शब्दों में समझेंगे। "
                "हर एक पल आपको कुछ नया सिखाने वाला है।\n\n"
                "अगर यह कहानी पसंद आई, तो ऐसे ही रोचक वीडियो के लिए हमारे साथ जुड़े रहें।",
                language=language,
            )
        return sanitize_tts_audio_script(
            f"Have you ever wondered about the real story behind {base}?\n\n"
            f"Today, let's break down {base} in a simple, engaging way.\n\n"
            "If you enjoyed this story, stay tuned for more!",
            language=language,
        )

    # Group spoken beats into smooth, natural paragraphs (~2-3 beats per paragraph)
    paragraphs: list[str] = []
    if len(beats) <= 3:
        paragraphs = beats
    else:
        paragraphs.append(beats[0])  # Strong opening hook paragraph
        mid = beats[1:-1]
        for i in range(0, len(mid), 3):
            paragraphs.append(" ".join(mid[i : i + 3]))
        paragraphs.append(beats[-1])  # Clean closing outro paragraph

    return sanitize_tts_audio_script("\n\n".join(paragraphs), language=language)


class AudioScriptAgent:
    """Agent 8: Deeply synthesizes topic + script + scenes into a TTS-ready Hindi paragraph script."""

    name = "audio_script_agent"

    async def generate(
        self,
        *,
        project_title: str,
        topic: str,
        script_text: str,
        scenes: list[dict[str, Any]],
        language: str = "hi",
        target_duration_seconds: int = 55,
    ) -> AudioScriptResult:
        is_hi = (language or "hi").lower().startswith("hi")
        lang_instruction = (
            "Write strictly in natural, conversational spoken Hindi (Devanagari script). "
            "Use everyday words people actually speak — avoid stiff textbook Hindi."
            if is_hi
            else "Write in natural, conversational spoken English with contractions."
        )

        # Build compact complete-context digest (topic + script + visual/video flow)
        scene_lines: list[str] = []
        for idx, sc in enumerate(scenes, start=1):
            phase = str(sc.get("story_phase") or "").strip()
            dur = int(sc.get("duration_seconds") or 6)
            title = str(sc.get("title") or f"Scene {idx}").strip()
            vis = str(sc.get("image_prompt") or sc.get("visual_description") or "").strip()[:180]
            vid = str(sc.get("video_prompt") or "").strip()[:140]
            line = str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
            scene_lines.append(
                f"Scene {idx} ({phase}, {dur}s) — {title}\n"
                f"  Spoken draft: {line}\n"
                f"  Visual context: {vis}\n"
                f"  Motion context: {vid}"
            )

        target_words = max(40, int(round((target_duration_seconds / 60.0) * DEFAULT_WPM)))
        prompt = (
            "You are a master Video-to-Audio Script Rewriter for TTS engines "
            "(Kokoro, Chatterbox, Qwen3-TTS, ElevenLabs).\n"
            f"Deeply think through the COMPLETE project below — topic, approved script, "
            f"every image visual, and every video clip flow — then write ONE seamless, "
            f"deeply engaging, copy-paste-ready audio script in smooth paragraphs.\n\n"
            f"Language Rule: {lang_instruction}\n"
            f"Target Duration: ~{target_duration_seconds} seconds (~{target_words} words at ~{DEFAULT_WPM} WPM).\n\n"
            "STRICT CORE RULES:\n"
            "1. Strip ALL visual/production cues: NO [brackets], NO camera notes, NO timestamps, NO scene labels.\n"
            "2. Write for the ear, not the eye: crisp 8-to-15-word spoken beats, varied sentence rhythm.\n"
            "3. Make text 100% TTS-safe: expand symbols/abbreviations into spoken words "
            "('%' -> 'प्रतिशत', '&' -> 'और', '₹500' -> 'पांच सौ रुपये', 'e.g.' -> 'उदाहरण के लिए'), "
            "NO URLs, NO hashtags, NO emojis, NO markdown (** / # / bullets).\n"
            "4. Control pacing naturally with commas (short breath), periods or '।' / em-dashes '—' (shifts), "
            "and rare ellipses '...' (suspense).\n"
            "5. Retention structure: punchy 1-2 sentence Hook paragraph -> smooth Body paragraphs "
            "(one clear idea per paragraph, zero duplicate lines) -> warm, natural Outro paragraph.\n\n"
            f"Project Title: {project_title}\n"
            f"Topic: {topic}\n"
            f"Approved Script:\n{(script_text or '').strip()[:2500]}\n\n"
            f"Scene Sequence (Image + Video Context):\n"
            + ("\n".join(scene_lines) if scene_lines else "No scenes planned yet.")
            + "\n\nReturn strict JSON with keys:\n"
            "- audio_script (plain text paragraphs separated by blank lines, ZERO markdown/brackets/emojis)\n"
            "- suggested_tone (brief 1-line pacing & tone recommendation)"
        )

        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        suggested_tone = ""
        if isinstance(parsed, dict) and str(parsed.get("audio_script") or "").strip():
            raw_script = str(parsed["audio_script"])
            suggested_tone = str(parsed.get("suggested_tone") or "").strip()
            clean_script = sanitize_tts_audio_script(raw_script, language=language)
            provider_used = "gemini"
        else:
            clean_script = _fallback_hindi_audio_script(
                project_title=project_title,
                topic=topic,
                script_text=script_text,
                scenes=scenes,
                language=language,
            )
            provider_used = f"fallback ({_redact_secrets(status)})"

        notes = compute_delivery_notes(
            clean_script,
            target_duration_seconds=target_duration_seconds,
            suggested_tone=suggested_tone,
        )
        return AudioScriptResult(
            audio_script=clean_script,
            delivery_notes=notes,
            provider_used=provider_used,
            rules_applied=[
                "visual_cues_stripped",
                "tts_safe_symbols_expanded",
                "ear_friendly_sentence_pacing",
                "hook_body_outro_paragraphs",
            ],
        )
