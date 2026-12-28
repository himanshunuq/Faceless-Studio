"""Reusable TunTunToli Video Storytelling & Production Quality Skill.

Provides deterministic, persistent storytelling, hook, transition contract,
pacing/duration, branded CTA, and multi-category production quality checks
shared across Agents 1-7. Never fakes subjective AI vision/audio evaluation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any

HARD_MAX_DURATION_SECONDS = 60.0

SHORT_HINDI_CTA = (
    "कहानी पसंद आई? लाइक करें, टुनटुन टोली को सब्सक्राइब करें और कमेंट करें। धन्यवाद!"
)

EXTENDED_HINDI_CTA = (
    "अगर आपको हमारी कहानी पसंद आई हो, तो लाइक करें, टुनटुन टोली को सब्सक्राइब करें "
    "और कमेंट में बताएं कि कहानी कैसी लगी। फिर मिलेंगे नई कहानी के साथ!"
)

DEFAULT_HINDI_CTA = EXTENDED_HINDI_CTA

CTA_PROFILES: dict[str, str] = {
    "short": SHORT_HINDI_CTA,
    "extended": EXTENDED_HINDI_CTA,
}

HOOK_STYLES = (
    "mystery",
    "visual_surprise",
    "emotional",
    "question",
    "outcome_first",
)

TRANSITION_TYPES = (
    "action_continuation",
    "match_cut",
    "camera_movement",
    "character_movement",
    "object_handoff",
    "environmental_transition",
    "reaction_shot",
    "time_transition",
)

REQUIRED_TRANSITION_FIELDS = (
    "scene_id",
    "story_phase",
    "narrative_purpose",
    "previous_scene_connection",
    "current_scene_action",
    "next_scene_setup",
    "character_state_before",
    "character_state_after",
    "location",
    "important_objects",
    "emotional_state",
    "transition_type",
)

_WEAK_HOOK_PATTERNS = (
    r"\brandom\s+forest\b",
    r"\bempty\s+environment\b",
    r"\bslow\s+camera\s+movement\b",
    r"\bgeneric\s+establishing\s+shot\b",
    r"\bstanding\s+still\b",
    r"\bjust\s+standing\b",
    r"\bpeaceful\s+landscape\b",
    r"\bnothing\s+happens\b",
)

_REQUIRED_PHASES = ("DECLARE", "ASSESSMENT", "ISOLATE", "PROCESS", "BUILD", "REVEAL")


@dataclass
class CtaConfig:
    enabled: bool = True
    profile: str = "extended"  # short | extended | custom
    script: str = DEFAULT_HINDI_CTA
    duration_seconds: float = 4.0
    voice_profile: str = "voice_narrator_hi_primary"
    visual_style: str = "Main character faces camera, smiles and waves naturally with readable Like/Subscribe/Comment graphics"
    channel_branding: str = "Gyaankegolu"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_cta_config(overrides: dict[str, Any] | None = None) -> CtaConfig:
    cfg = CtaConfig()
    if overrides:
        if "enabled" in overrides:
            cfg.enabled = bool(overrides["enabled"])
        if overrides.get("profile"):
            prof = str(overrides["profile"]).strip().lower()
            cfg.profile = prof
            if prof in CTA_PROFILES and overrides.get("script") is None:
                cfg.script = CTA_PROFILES[prof]
        if overrides.get("script") is not None:
            cfg.script = str(overrides["script"]).strip()
        if overrides.get("duration_seconds") is not None:
            cfg.duration_seconds = float(overrides["duration_seconds"])
        if overrides.get("voice_profile"):
            cfg.voice_profile = str(overrides["voice_profile"]).strip()
        if overrides.get("visual_style"):
            cfg.visual_style = str(overrides["visual_style"]).strip()
        if overrides.get("channel_branding"):
            cfg.channel_branding = str(overrides["channel_branding"]).strip()
    return cfg


def measure_audio_duration_seconds(audio_path: str | Any) -> float | None:
    """Measure real audio artifact duration via ffprobe (never guesses from word count)."""
    import subprocess
    from pathlib import Path

    p = Path(str(audio_path or ""))
    if not p.is_file():
        return None
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return round(float(proc.stdout.strip()), 2)
    except Exception:
        pass
    return None


def evaluate_opening_hook(scene: dict[str, Any]) -> dict[str, Any]:
    """Evaluate the first 1-3 seconds opening hook for retention strength."""
    vis = str(scene.get("visual_description") or scene.get("image_prompt") or "").strip()
    act = str(scene.get("character_actions") or scene.get("current_scene_action") or "").strip()
    narr = str(scene.get("dialogue_hindi") or scene.get("narration_text") or "").strip()
    combined = f"{vis} {act}".lower()

    issues: list[str] = []
    for pat in _WEAK_HOOK_PATTERNS:
        if re.search(pat, combined):
            issues.append(f"Weak opening pattern detected: matches '{pat}'.")

    hook_style = str(scene.get("hook_style") or "").strip().lower()
    if not hook_style:
        if "?" in narr or "क्या" in narr:
            hook_style = "question"
        elif any(w in combined for w in ("shock", "surpris", "sudden", "unexpected", "चमत्क", "हैरान")):
            hook_style = "visual_surprise"
        elif any(w in combined for w in ("danger", "scared", "happy", "laugh", "worried", "cry", "डर", "खुश")):
            hook_style = "emotional"
        elif any(w in combined for w in ("mystery", "secret", "glow", "unusual", "रहस्य")):
            hook_style = "mystery"
        else:
            hook_style = "unspecified"

    if not act and len(vis) < 25:
        issues.append("Opening scene lacks clear immediate visual action.")
    if not narr:
        issues.append("Opening hook is missing narration/dialogue.")
    dur = float(scene.get("duration_seconds") or 0)
    if dur > 6:
        issues.append(f"Opening hook duration ({dur}s) is slow; aim for 1-3s hook beat within first scene.")

    score = max(0, 100 - len(issues) * 25)
    if hook_style == "unspecified" and score > 70:
        score -= 10
    return {
        "hook_style": hook_style,
        "strong": len(issues) == 0 and score >= 75,
        "score": score,
        "issues": issues,
        "evaluation_type": "deterministic",
    }


def validate_transition_contracts(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate transition contract completeness and valid transition types for every scene."""
    missing_by_scene: list[dict[str, Any]] = []
    invalid_types: list[str] = []

    for idx, sc in enumerate(scenes, start=1):
        missing = [
            f for f in REQUIRED_TRANSITION_FIELDS
            if f not in sc or sc.get(f) in (None, "", [])
        ]
        # Scene 1 does not strictly require previous_scene_connection
        if idx == 1 and "previous_scene_connection" in missing:
            missing.remove("previous_scene_connection")
        if idx == len(scenes) and "next_scene_setup" in missing:
            missing.remove("next_scene_setup")
        if missing:
            missing_by_scene.append({"scene_number": idx, "missing_fields": missing})

        t_type = str(sc.get("transition_type") or "").strip().lower()
        if t_type and t_type not in TRANSITION_TYPES:
            invalid_types.append(f"Scene {idx}: invalid transition_type '{t_type}'.")

    passed = len(missing_by_scene) == 0 and len(invalid_types) == 0
    return {
        "passed": passed,
        "missing_by_scene": missing_by_scene,
        "invalid_transition_types": invalid_types,
    }


def validate_cta(cta_config: CtaConfig, *, audio_duration_seconds: float | None = None) -> dict[str, Any]:
    """Validate branded CTA configuration and audio timing."""
    if not cta_config.enabled:
        return {
            "enabled": False,
            "passed": True,
            "critical_failure": False,
            "issues": [],
            "note": "CTA explicitly disabled by user.",
        }

    issues: list[str] = []
    if not cta_config.script.strip():
        issues.append("CTA is enabled but script is empty.")
    if not (2.5 <= cta_config.duration_seconds <= 6.0):
        issues.append(f"CTA duration ({cta_config.duration_seconds}s) should be between 3 and 5 seconds.")
    if not cta_config.channel_branding.strip():
        issues.append("CTA channel branding is missing.")
    if audio_duration_seconds is not None and audio_duration_seconds > cta_config.duration_seconds + 1.0:
        issues.append(
            f"CTA audio ({audio_duration_seconds:.1f}s) exceeds configured CTA slot ({cta_config.duration_seconds:.1f}s)."
        )
    critical = any("empty" in i.lower() or "missing" in i.lower() for i in issues)
    return {
        "enabled": True,
        "passed": len(issues) == 0,
        "critical_failure": critical,
        "issues": issues,
        "config": cta_config.to_dict(),
    }


def audit_pacing_and_duration(
    scenes: list[dict[str, Any]],
    *,
    cta_config: CtaConfig,
) -> dict[str, Any]:
    """Audit scene pacing, narration timing vs clip duration, and hard 60s total cap."""
    issues: list[str] = []
    critical_failures: list[str] = []
    narration_overruns: list[dict[str, Any]] = []
    missing_narration_scenes: list[int] = []

    total_scene_dur = 0.0
    for idx, sc in enumerate(scenes, start=1):
        dur = float(sc.get("duration_seconds") or 0)
        total_scene_dur += dur
        narr = str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
        if not narr:
            missing_narration_scenes.append(idx)
            issues.append(f"Scene {idx} is missing narration/dialogue.")
            continue
        words = len([w for w in narr.split() if w])
        est_narr = round(words / 2.4, 2)
        if dur > 0 and est_narr > dur + 0.8:
            narration_overruns.append(
                {"scene_number": idx, "estimated_seconds": est_narr, "scene_seconds": dur}
            )
            issues.append(
                f"Scene {idx} narration (~{est_narr}s) exceeds scene duration ({dur}s)."
            )

    cta_dur = cta_config.duration_seconds if cta_config.enabled else 0.0
    total_with_cta = round(total_scene_dur + cta_dur, 2)
    if total_with_cta > HARD_MAX_DURATION_SECONDS:
        msg = f"Total duration including CTA ({total_with_cta}s) exceeds hard maximum of {HARD_MAX_DURATION_SECONDS}s."
        issues.append(msg)
        critical_failures.append(msg)

    return {
        "total_scene_seconds": round(total_scene_dur, 2),
        "cta_seconds": round(cta_dur, 2),
        "total_duration_seconds": total_with_cta,
        "within_60s_cap": total_with_cta <= HARD_MAX_DURATION_SECONDS,
        "missing_narration_scenes": missing_narration_scenes,
        "narration_overruns": narration_overruns,
        "issues": issues,
        "critical_failures": critical_failures,
        "passed": len(issues) == 0,
    }


def audit_story_and_media_quality(
    *,
    scenes: list[dict[str, Any]],
    visual_bible: dict[str, Any] | None = None,
    cta_config: CtaConfig | None = None,
    cta_audio_duration_seconds: float | None = None,
    export_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Complete TunTunToli production audit returning separate category scores,
    critical blockers, and honest automated vs subjective AI evaluation flags.
    """
    cta = cta_config or CtaConfig()
    critical_failures: list[str] = []
    warnings: list[str] = []

    if not scenes:
        critical_failures.append("No scenes present in project.")
        return {
            "passed": False,
            "critical_failures": critical_failures,
            "warnings": warnings,
            "scores": {
                "story_quality": 0,
                "visual_quality": 0,
                "animation_quality": 0,
                "audio_quality": 0,
                "continuity": 0,
                "overall_production_quality": 0,
            },
            "subjective_ai_evaluation_performed": False,
        }

    # 1. Scene order & 6-phase / Final Reveal check
    order_indices = [int(s.get("order_index", i + 1)) for i, s in enumerate(scenes)]
    if order_indices != sorted(order_indices) or len(set(order_indices)) != len(order_indices):
        critical_failures.append(f"Invalid or duplicate scene order: {order_indices}.")

    phases = [str(s.get("story_phase") or "").upper() for s in scenes]
    has_reveal = "REVEAL" in phases
    if not has_reveal:
        critical_failures.append("Missing final REVEAL phase/scene.")

    # 2. Opening hook
    hook = evaluate_opening_hook(scenes[0])
    if not hook["strong"]:
        warnings.extend(hook["issues"])

    # 3. Transition contracts
    transitions = validate_transition_contracts(scenes)
    if not transitions["passed"]:
        warnings.append("One or more scenes are missing complete transition contract fields.")

    # 4. Character consistency vs Visual Bible
    bible_chars = {
        str(c.get("character_id") or "").strip()
        for c in (visual_bible or {}).get("character_bible") or []
        if str(c.get("character_id") or "").strip()
    }
    char_issues: list[str] = []
    if bible_chars:
        for idx, sc in enumerate(scenes, start=1):
            for cid in sc.get("character_ids") or []:
                if cid not in bible_chars:
                    char_issues.append(f"Scene {idx} references undefined character_id '{cid}'.")
        if char_issues:
            critical_failures.extend(char_issues)

    # 5. Pacing & duration (hard 60s max)
    pacing = audit_pacing_and_duration(scenes, cta_config=cta)
    critical_failures.extend(pacing["critical_failures"])
    warnings.extend(i for i in pacing["issues"] if i not in pacing["critical_failures"])

    # 6. CTA completeness
    cta_res = validate_cta(cta, audio_duration_seconds=cta_audio_duration_seconds)
    if cta_res["critical_failure"]:
        critical_failures.extend(cta_res["issues"])
    elif cta_res["issues"]:
        warnings.extend(cta_res["issues"])

    # 7. Export completeness (if export_meta supplied)
    export_issues: list[str] = []
    if export_meta is not None:
        if not export_meta.get("output_file_path"):
            export_issues.append("Export output file path is missing.")
        if export_meta.get("has_audio_stream") is False:
            export_issues.append("Export is missing an audio stream.")
        exp_dur = float(export_meta.get("verified_duration_seconds") or 0)
        if exp_dur > HARD_MAX_DURATION_SECONDS:
            export_issues.append(f"Export duration ({exp_dur}s) exceeds 60s hard maximum.")
        if export_issues:
            critical_failures.extend(export_issues)

    # Compute transparent category scores
    story_score = max(0, min(100, round(hook["score"] * 0.4 + (100 if has_reveal else 40) * 0.3 + (100 if pacing["within_60s_cap"] else 40) * 0.3)))
    continuity_score = 100 if (transitions["passed"] and not char_issues) else max(30, 100 - len(char_issues) * 20 - len(transitions["missing_by_scene"]) * 8)
    visual_score = 100 if all((s.get("image_prompt") or "").strip() for s in scenes) else 65
    animation_score = 100 if all((s.get("video_prompt") or "").strip() for s in scenes) else 65
    audio_score = max(0, 100 - len(pacing["missing_narration_scenes"]) * 15 - len(pacing["narration_overruns"]) * 10 - (0 if cta_res["passed"] else 20))
    overall = round((story_score + continuity_score + visual_score + animation_score + audio_score) / 5)

    return {
        "passed": len(critical_failures) == 0,
        "critical_failures": critical_failures,
        "warnings": sorted(set(warnings)),
        "scores": {
            "story_quality": story_score,
            "visual_quality": visual_score,
            "animation_quality": animation_score,
            "audio_quality": audio_score,
            "continuity": continuity_score,
            "overall_production_quality": overall,
        },
        "hook": hook,
        "transitions": transitions,
        "pacing": pacing,
        "cta": cta_res,
        "export_issues": export_issues,
        "subjective_ai_evaluation_performed": False,
        "evaluation_note": (
            "All checks above are deterministic automated checks. "
            "No subjective vision-model image/video aesthetic evaluation was executed."
        ),
    }
