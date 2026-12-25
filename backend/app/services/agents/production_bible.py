"""Shared Production Bible, Script Quality Report, Image Prompt Validator, and Motion Strategies."""

from __future__ import annotations

import re
from typing import Any

CONTENT_TYPES = (
    "moral_story",
    "comedy_story",
    "educational_explainer",
    "science_fact",
    "process_transformation",
)

MOTION_STRATEGIES: dict[str, dict[str, str]] = {
    "dialogue": {
        "pacing": "Measured, expressive conversational rhythm",
        "camera": "Steady eye-level medium shot with subtle push-in on emotional beats",
        "focus": "Natural facial expressions, subtle gestures, gentle blinks, and clear speaker presence",
    },
    "comedy": {
        "pacing": "Snappy comedic timing with brief reaction pause before payoff",
        "camera": "Balanced framing with quick gentle whip or settle on funny reaction",
        "focus": "Exaggerated playful cartoon expressions, lively body language, crisp reaction holds",
    },
    "emotional": {
        "pacing": "Gentle, unhurried, reflective movement",
        "camera": "Slow empathetic push-in with smooth ease-out",
        "focus": "Soft breathing, warm eye contact, subtle posture shift, gentle environmental sway",
    },
    "action": {
        "pacing": "Brisk, energetic momentum starting immediately in the first second",
        "camera": "Dynamic smooth tracking pan following primary movement",
        "focus": "Clear directional motion, secondary motion on cloth/leaves, balanced start-to-end pose",
    },
    "educational": {
        "pacing": "Clear, deliberate visual progression synced to narration beats",
        "camera": "Clean stable framing with smooth gentle reveal",
        "focus": "Highlight cause-and-effect clearly without distracting background motion",
    },
    "process": {
        "pacing": "Steady step-by-step physical transformation",
        "camera": "Macro or eye-level locked framing showing exact material changes",
        "focus": "Hands/object interaction, authentic texture change, continuous object state",
    },
}

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_FACTUAL_CLAIM_RE = re.compile(
    r"(\d+\s*%|वैज्ञानिक|विज्ञान|शोध|अध्ययन|रिसर्च|डिग्री|साल|करोड़|लाख|किलो|मीटर|percent|study|research|scientists?)",
    re.IGNORECASE,
)


def classify_motion_strategy(
    *,
    content_type: str = "moral_story",
    emotion: str = "",
    story_phase: str = "",
    speaker: str = "narrator",
) -> tuple[str, dict[str, str]]:
    """Select the most appropriate motion strategy for a scene."""
    ct = (content_type or "moral_story").strip().lower()
    emo = (emotion or "").strip().lower()
    if ct == "process_transformation":
        key = "process"
    elif ct in ("educational_explainer", "science_fact"):
        key = "educational"
    elif ct == "comedy_story" or any(w in emo for w in ("funny", "playful", "comic", "giggle", "laugh")):
        key = "comedy"
    elif any(w in emo for w in ("sad", "warm", "heartfelt", "kind", "emotional", "proud")):
        key = "emotional"
    elif any(w in emo for w in ("urgent", "excited", "shock", "action", "chase", "energetic")):
        key = "action"
    elif (speaker or "").strip().lower() not in ("", "narrator"):
        key = "dialogue"
    else:
        key = "action" if (story_phase or "").upper() in ("ISOLATE", "BUILD") else "emotional"
    return key, MOTION_STRATEGIES[key]


def build_production_bible(
    handoff: dict[str, Any],
    *,
    visual_style: str = "High-quality 3D animated family-friendly cartoon style, vertical 9:16",
    content_type: str = "moral_story",
    version_id: str = "bible_v1",
) -> dict[str, Any]:
    """
    Construct a structured, versioned Production Bible strictly from the approved handoff.
    Never injects unrelated channel mascot characters (e.g., TunTun/Kallu/crows) unless present
    in the approved script/handoff.
    """
    characters = []
    for idx, c in enumerate(handoff.get("characters") or [], start=1):
        cid = str(c.get("character_id") or f"char_{idx}").strip()
        characters.append(
            {
                "character_id": cid,
                "name": str(c.get("name") or f"Character {idx}").strip(),
                "age_category": str(c.get("age_category") or "unspecified").strip(),
                "physical_appearance": str(c.get("visual_appearance") or "").strip(),
                "body_proportions": str(c.get("body_proportions") or "consistent natural proportions").strip(),
                "colors": str(c.get("colors") or "consistent across all scenes").strip(),
                "clothing_accessories": str(c.get("clothing_accessories") or "").strip(),
                "distinguishing_features": str(c.get("distinguishing_features") or "").strip(),
                "personality": str(c.get("personality") or "").strip(),
                "expressions": str(c.get("expressions") or "expressive and consistent").strip(),
                "voice_identity": str(c.get("voice_identity") or f"voice_{cid}").strip(),
                "reference_image_path": str(c.get("reference_image_path") or "").strip(),
            }
        )

    objects = []
    for idx, o in enumerate(handoff.get("objects") or [], start=1):
        objects.append(
            {
                "object_id": str(o.get("object_id") or f"obj_{idx}").strip(),
                "name": str(o.get("name") or f"Object {idx}").strip(),
                "shape": str(o.get("shape") or "").strip(),
                "size": str(o.get("size") or "").strip(),
                "material": str(o.get("material") or o.get("texture") or "").strip(),
                "color": str(o.get("color") or "").strip(),
                "texture": str(o.get("texture") or "").strip(),
                "initial_state": str(o.get("initial_state") or "present").strip(),
                "transformation_rules": str(o.get("transformation_rules") or "").strip(),
            }
        )

    return {
        "version_id": version_id,
        "content_type": content_type if content_type in CONTENT_TYPES else "moral_story",
        "story_title": str(handoff.get("story_title") or "").strip(),
        "character_bible": characters,
        "environment_bible": {
            "location": str(handoff.get("location") or "Primary scene setting matching the approved script").strip(),
            "architecture": str(handoff.get("architecture") or "").strip(),
            "background": str(handoff.get("background") or "Consistent natural depth and props").strip(),
            "time_of_day": str(handoff.get("time_of_day") or "Warm daylight").strip(),
            "weather": str(handoff.get("weather") or "Clear").strip(),
            "lighting": str(handoff.get("lighting") or "Natural cohesive volumetric light").strip(),
            "color_palette": str(handoff.get("color_palette") or "Warm harmonious tones").strip(),
            "continuity_note": "Maintain lighting direction, time of day, and background landmarks across consecutive scenes.",
        },
        "object_bible": objects,
        "art_direction_bible": {
            "visual_style": visual_style,
            "rendering_style": "High-detail clean 3D render or authentic cinematic photography (no mixed styles)",
            "lighting_style": "Cohesive cinematic key + soft fill",
            "camera_language": "Vertical 9:16 framing, steady motivated moves, clear subject separation",
            "depth_of_field": "Shallow to medium cinematic depth of field",
            "color_grading": "Warm balanced contrast",
            "aspect_ratio": str(handoff.get("aspect_ratio") or "9:16"),
            "no_text_policy": "No text, no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks.",
        },
    }


def build_script_quality_report(
    script_text: str,
    *,
    handoff: dict[str, Any] | None = None,
    content_type: str = "moral_story",
    target_duration_seconds: int = 60,
) -> dict[str, Any]:
    """Produce measurable script quality checks for Agent 2."""
    text = (script_text or "").strip()
    required_phases = ("DECLARE", "ASSESSMENT", "ISOLATE", "PROCESS", "BUILD", "REVEAL")
    found_phases = re.findall(r"\[([A-Z]+)\]", text)
    phases_ok = tuple(found_phases) == required_phases

    devanagari_chars = len(_DEVANAGARI_RE.findall(text))
    alpha_chars = len(re.findall(r"[A-Za-z]", text))
    is_hindi_primary = devanagari_chars >= max(10, alpha_chars // 2)

    words = [w for w in re.split(r"\s+", text) if w]
    est_duration_sec = round(len(words) / 2.4, 1)  # ~144 Hindi words/min natural pace
    duration_ok = 25 <= est_duration_sec <= max(65, target_duration_seconds + 10)

    factual_claims = sorted(
        {
            sent.strip()
            for sent in re.split(r"[।.!?\n]+", text)
            if sent.strip() and _FACTUAL_CLAIM_RE.search(sent)
        }
    )

    hook_ok = bool((handoff or {}).get("hook_line", "").strip()) or len(text) > 40
    seekh_ok = bool((handoff or {}).get("seekh", "").strip()) or "[REVEAL]" in text

    checks = [
        {"key": "six_phase_order", "passed": phases_ok, "detail": f"Found phases: {found_phases}"},
        {"key": "hindi_devanagari", "passed": is_hindi_primary, "detail": f"Devanagari={devanagari_chars}, Latin={alpha_chars}"},
        {"key": "duration_window", "passed": duration_ok, "detail": f"Estimated spoken duration={est_duration_sec}s (target <= {target_duration_seconds}s)"},
        {"key": "hook_present", "passed": hook_ok, "detail": "Opening hook present" if hook_ok else "Missing opening hook"},
        {"key": "ending_payoff", "passed": seekh_ok, "detail": "Ending/payoff present" if seekh_ok else "Missing ending/payoff"},
    ]
    passed_count = sum(1 for c in checks if c["passed"])
    score = round((passed_count / len(checks)) * 100)
    return {
        "content_type": content_type,
        "score": score,
        "word_count": len(words),
        "estimated_duration_seconds": est_duration_sec,
        "checks": checks,
        "factual_claims_requiring_verification": factual_claims,
        "passed": all(c["passed"] for c in checks),
    }


def validate_image_prompt_quality(prompt: str, story_title: str = "") -> dict[str, Any]:
    """Structured quality validator for Agent 4 image prompts."""
    text = (prompt or "").strip()
    low = text.lower()
    issues: list[str] = []

    if len(text) < 40:
        issues.append("Image prompt is too short to describe a complete visual scene.")
    if "no text, no titles, no subtitles, no badges, no logos, no ui overlays, no watermarks" not in low:
        issues.append("Missing required no-text/no-titles/no-badges/no-UI-overlays suffix.")
    for meta in ("विज़ुअल गाइड", "visual guide", "(part 1/2)", "(part 2/2)"):
        if meta in low:
            issues.append(f"Contains forbidden meta-label: '{meta}'.")
    if story_title and len(story_title.strip()) >= 6 and story_title.strip().lower() in low:
        issues.append("Contains raw video title inside image prompt.")

    return {
        "passed": len(issues) == 0,
        "score": max(0, 100 - len(issues) * 25),
        "issues": issues,
        "visual_evaluation_status": "not_evaluated",
        "visual_evaluation_note": (
            "Prompt syntax validated deterministically. Actual rendered image requires "
            "separate visual inspection before marking visually approved."
        ),
    }
