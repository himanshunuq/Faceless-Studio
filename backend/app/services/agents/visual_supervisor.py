"""Visual Production Supervisor (Option A — lean, credit-safe).

Reuses existing `production_bible.validate_image_prompt_quality` and
`visual_evaluator` without duplicating Agents 1–7. Provides:
1. Pre-submit image prompt guard (originality, franchise/copyright, minor-safety, contradictions).
2. Pre-submit video prompt guard (source-image compatibility, 6s action budget, no text/dialogue bloat).
3. Lightweight immutable Scene Context Snapshot + revision preservation check.
4. Honest generation failure classifier + smallest-fix recommendation.
5. Non-destructive asset/prompt version recording (v1, v2, ...).
6. Bulk job completion status sync (prevents jobs staying stuck in 'paused' when all scenes complete).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from app.services.agents.production_bible import validate_image_prompt_quality
from app.services.agents.visual_evaluator import (
    VisualEvaluationResult,
    evaluate_image_visual_quality,
    evaluate_video_visual_quality,
)

ReviewStatus = Literal["passed", "needs_revision", "failed_validation"]
FailureClass = Literal[
    "IMAGE_QUALITY_ISSUE",
    "IMAGE_CONTEXT_MISMATCH",
    "VIDEO_PROMPT_CONFLICT",
    "POSSIBLE_THIRD_PARTY_CONTENT_RESTRICTION",
    "PROVIDER_TEMPORARY_FAILURE",
    "UPLOAD_OR_BROWSER_FAILURE",
    "UNKNOWN",
]
RepairStrategy = Literal[
    "revise_video_prompt_only",
    "replace_image_and_video_prompt",
    "revise_both_prompts",
    "controlled_retry",
    "manual_review",
]

# Recognizable protected franchises / brands / characters commonly triggering
# third-party content provider restrictions on Google Flow / Veo and Meta AI.
_PROTECTED_TERMS_RE = re.compile(
    r"\b("
    r"marvel|avengers|doomsday|iron\s*man|captain\s*america|spider[-\s]*man|"
    r"batman|superman|wonder\s*woman|joker|thanos|doctor\s*doom|dr\.?\s*doom|"
    r"hulk|thor|loki|deadpool|wolverine|disney|pixar|dreamworks|nickelodeon|"
    r"pokemon|pikachu|naruto|goku|dragon\s*ball|harry\s*potter|hogwarts|"
    r"star\s*wars|darth\s*vader|yoda|mickey\s*mouse|doraemon|chhota\s*bheem|"
    r"shinchan|motu\s*patlu|ben\s*10|peppa\s*pig|paw\s*patrol|cocomelon|"
    r"netflix|sony\s*pictures|warner\s*bros|dc\s*comics|nike|coca[-\s]*cola"
    r")\b",
    re.IGNORECASE,
)

# Phrases that make a video prompt try to invent a brand-new scene instead of
# animating the supplied start frame.
_NEW_SCENE_PHRASES_RE = re.compile(
    r"\b("
    r"create a completely new|new scene with|cut to another|switch scene to|"
    r"multiple camera transitions|montage of|teleport to|flashback to|"
    r"suddenly changes into|different forest|different room"
    r")\b",
    re.IGNORECASE,
)

# Contradictory camera/motion directives inside one short clip.
_CONTRADICTION_PAIRS: list[tuple[str, str, str]] = [
    ("static camera", "fast tracking", "Contradictory camera directives: static vs fast tracking."),
    ("locked camera", "orbiting camera", "Contradictory camera directives: locked vs orbiting."),
    ("bright daylight", "pitch black night", "Contradictory lighting directives: daylight vs night."),
    ("close-up", "extreme wide shot", "Contradictory framing directives: close-up vs extreme wide shot."),
    ("no text", "add subtitle", "Contradictory text directive: 'no text' vs 'add subtitle'."),
]

_SAFE_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bmarvel studios?\b|\bmarvel\b", re.IGNORECASE), "original cinematic studio"),
    (re.compile(r"\bavengers\b", re.IGNORECASE), "original hero team"),
    (re.compile(r"\bdoctor\s*doom\b|\bdr\.?\s*doom\b", re.IGNORECASE), "armored masked antagonist"),
    (re.compile(r"\biron\s*man\b", re.IGNORECASE), "red-and-gold armored inventor"),
    (re.compile(r"\bspider[-\s]*man\b", re.IGNORECASE), "acrobatic masked hero"),
    (re.compile(r"\bcaptain\s*america\b", re.IGNORECASE), "shield-bearing heroic leader"),
    (re.compile(r"\bthor\b", re.IGNORECASE), "storm-powered warrior"),
    (re.compile(r"\bhulk\b", re.IGNORECASE), "towering green-skinned powerhouse"),
    (re.compile(r"\bbatman\b", re.IGNORECASE), "cloaked night vigilante"),
    (re.compile(r"\bsuperman\b", re.IGNORECASE), "caped flying hero"),
    (re.compile(r"\bdisney\b|\bpixar\b|\bdreamworks\b", re.IGNORECASE), "high-end original 3D animated"),
    (re.compile(r"\bpikachu\b|\bpokemon\b", re.IGNORECASE), "small original forest creature"),
    (re.compile(r"\bdoraemon\b", re.IGNORECASE), "friendly original blue robot helper"),
    (re.compile(r"\bchhota\s*bheem\b", re.IGNORECASE), "brave original village boy"),
]

_NO_TEXT_SUFFIX = (
    "No text, no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks."
)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_protected_terms(text: str) -> list[str]:
    found = {m.group(0).strip() for m in _PROTECTED_TERMS_RE.finditer(text or "")}
    return sorted(found)


def _find_contradictions(text: str) -> list[str]:
    low = (text or "").lower()
    issues: list[str] = []
    for a, b, msg in _CONTRADICTION_PAIRS:
        if a in low and b in low:
            issues.append(msg)
    return issues


def _sanitize_protected_terms(text: str) -> str:
    out = (text or "").strip()
    for pattern, repl in _SAFE_REPLACEMENTS:
        out = pattern.sub(repl, out)
    # Catch any remaining term cleanly without inventing new story events.
    out = _PROTECTED_TERMS_RE.sub("original fictional character", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out


def create_scene_context_snapshot(
    *,
    project_id: int,
    scene_number: int,
    approved_script_version_id: str = "",
    scene_phase: str = "",
    narrative_purpose: str = "",
    narration: str = "",
    characters: list[str] | None = None,
    environment: str = "",
    important_objects: list[str] | None = None,
    previous_scene_summary: str = "",
    next_scene_summary: str = "",
) -> dict[str, Any]:
    """Lightweight immutable snapshot used to verify prompt revisions keep story context."""
    return {
        "project_id": project_id,
        "scene_number": scene_number,
        "approved_script_version_id": approved_script_version_id,
        "scene_phase": scene_phase,
        "narrative_purpose": narrative_purpose,
        "narration": narration,
        "characters": [c.strip() for c in (characters or []) if c and c.strip()],
        "environment": (environment or "").strip(),
        "important_objects": [o.strip() for o in (important_objects or []) if o and o.strip()],
        "previous_scene_summary": (previous_scene_summary or "").strip(),
        "next_scene_summary": (next_scene_summary or "").strip(),
        "locked_at": _utcnow_iso(),
    }


def validate_revision_preserves_context(
    revised_prompt: str,
    context_snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """Verify a revised prompt does not silently drop required characters or environment."""
    if not context_snapshot:
        return {"preserved": True, "warnings": [], "missing_elements": []}

    low = (revised_prompt or "").lower()
    missing: list[str] = []
    warnings: list[str] = []

    for ch in context_snapshot.get("characters") or []:
        if ch and ch.lower() not in low and not _PROTECTED_TERMS_RE.search(ch):
            missing.append(f"character:{ch}")
    env = (context_snapshot.get("environment") or "").strip()
    if env:
        env_tokens = [t for t in re.split(r"\W+", env.lower()) if len(t) >= 4]
        if env_tokens and not any(t in low for t in env_tokens):
            warnings.append(f"Environment reference '{env}' may be missing from revised prompt.")

    preserved = len(missing) == 0
    return {
        "preserved": preserved,
        "missing_elements": missing,
        "warnings": warnings,
    }


def supervise_image_prompt(
    *,
    image_prompt: str,
    story_title: str = "",
    scene_number: int = 1,
    context_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Review an image prompt before Meta AI submission and propose a clean revision if needed."""
    original = (image_prompt or "").strip()
    if not original:
        return {
            "scene_number": scene_number,
            "status": "failed_validation",
            "issues": ["Image prompt is empty."],
            "warnings": [],
            "protected_terms": [],
            "original_prompt": original,
            "revised_prompt": "",
            "revision_needed": True,
            "context_check": {"preserved": False, "missing_elements": ["prompt"], "warnings": []},
        }

    # Reuse existing Production Bible image-prompt validator
    base_check = validate_image_prompt_quality(original, story_title=story_title)
    issues = list(base_check.get("issues") or [])
    warnings = list(base_check.get("warnings") or [])

    protected_terms = _find_protected_terms(original)
    if protected_terms:
        issues.append(
            f"Contains recognizable protected franchise/character terms ({', '.join(protected_terms)}). "
            "Use original character designs to reduce third-party restrictions."
        )

    contradictions = _find_contradictions(original)
    issues.extend(contradictions)

    revised = original
    if protected_terms:
        revised = _sanitize_protected_terms(revised)
    if "no text" not in revised.lower():
        revised = f"{revised.rstrip('. ')}. {_NO_TEXT_SUFFIX}"
    if "9:16" not in revised.lower() and "vertical" not in revised.lower():
        revised = f"Vertical 9:16 cinematic frame. {revised}"

    revision_needed = revised != original or bool(issues)
    status: ReviewStatus = "needs_revision" if revision_needed else "passed"
    context_check = validate_revision_preserves_context(revised, context_snapshot)

    return {
        "scene_number": scene_number,
        "status": status,
        "issues": issues,
        "warnings": warnings,
        "protected_terms": protected_terms,
        "original_prompt": original,
        "revised_prompt": revised if revision_needed else original,
        "revision_needed": revision_needed,
        "context_check": context_check,
    }


def supervise_video_prompt(
    *,
    video_prompt: str,
    image_prompt: str = "",
    scene_number: int = 1,
    duration_seconds: float = 6.0,
    context_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Review an animation prompt against Flow/Veo guidelines and source image compatibility."""
    original = (video_prompt or "").strip()
    if not original:
        return {
            "scene_number": scene_number,
            "status": "failed_validation",
            "issues": ["Video animation prompt is empty."],
            "warnings": [],
            "protected_terms": [],
            "original_prompt": original,
            "revised_prompt": "",
            "revision_needed": True,
            "context_check": {"preserved": False, "missing_elements": ["prompt"], "warnings": []},
        }

    issues: list[str] = []
    warnings: list[str] = []

    protected_terms = _find_protected_terms(original)
    if protected_terms:
        issues.append(
            f"Contains recognizable protected terms ({', '.join(protected_terms)}) that may trigger "
            "Google Flow third-party content restrictions."
        )

    if _NEW_SCENE_PHRASES_RE.search(original):
        issues.append(
            "Animation prompt asks for a new scene or multiple transitions instead of animating the supplied start frame."
        )

    issues.extend(_find_contradictions(original))

    # Avoid overloading a short 5–6s clip with too many independent actions.
    if duration_seconds <= 7.0 and len(original.split()) > 120:
        warnings.append(
            f"Prompt is long ({len(original.split())} words) for a {duration_seconds:.0f}s clip; "
            "prefer 1 primary action + 1 optional secondary action + 1 calm camera move."
        )

    low = original.lower()
    # Ignore explicit negative constraints like "no subtitles, no logos, no watermarks"
    positive_low = re.sub(
        r"\bno\s+(?:text|titles?|subtitles?|captions?|badges?|logos?|ui\s+overlays?|watermarks?)\b",
        "",
        low,
    )
    if any(k in positive_low for k in ("add subtitle", "burn caption", "on-screen text", "show logo", "watermark")):
        issues.append("Avoid asking the video model to render subtitles, logos, or UI text.")

    # Quick compatibility check against image prompt keywords
    if image_prompt:
        img_tokens = {
            t for t in re.findall(r"[a-z]{5,}", image_prompt.lower())
            if t not in {"vertical", "cinematic", "frame", "image", "scene", "lighting", "titles", "badges", "logos", "overlays", "watermarks"}
        }
        vid_tokens = set(re.findall(r"[a-z]{5,}", low))
        if len(img_tokens) >= 6 and len(img_tokens & vid_tokens) == 0:
            warnings.append(
                "Video prompt shares almost no visual keywords with the image prompt; verify it animates the uploaded frame."
            )

    revised = original
    if protected_terms:
        revised = _sanitize_protected_terms(revised)
    had_start_frame_anchor = "animate the supplied" in low or "same frame" in low
    revised = _NEW_SCENE_PHRASES_RE.sub("continuing smoothly within the same frame", revised)
    if not had_start_frame_anchor:
        issues.append(
            "Missing start-frame animation anchor (recommended: 'Animate the supplied start frame...')."
        )
        revised = (
            f"Animate the supplied start frame naturally over {int(round(duration_seconds))} seconds, "
            f"preserving character identity, clothing, objects, and setting. {revised}"
        )
    if "no text" not in revised.lower() and "no subtitle" not in revised.lower():
        issues.append("Missing negative text constraint ('No text, no subtitles, no logos, no watermarks.').")
        revised = f"{revised.rstrip('. ')}. No text, no subtitles, no logos, no watermarks."

    revision_needed = bool(issues) or revised != original
    status: ReviewStatus = "needs_revision" if revision_needed else "passed"
    context_check = validate_revision_preserves_context(revised, context_snapshot)

    return {
        "scene_number": scene_number,
        "status": status,
        "issues": issues,
        "warnings": warnings,
        "protected_terms": protected_terms,
        "original_prompt": original,
        "revised_prompt": revised if revision_needed else original,
        "revision_needed": revision_needed,
        "context_check": context_check,
    }


def diagnose_generation_failure(
    *,
    scene_number: int,
    error_message: str,
    image_prompt: str = "",
    video_prompt: str = "",
    image_exists: bool = True,
) -> dict[str, Any]:
    """Honestly classify a Flow/Meta generation failure and recommend the smallest safe fix.

    Never claims to know Google's internal moderation reason unless explicitly exposed.
    """
    err = (error_message or "").strip()
    low = err.lower()

    failure_class: FailureClass = "UNKNOWN"
    repair_strategy: RepairStrategy = "manual_review"
    explanation = (
        "The provider did not expose a specific cause. Review the original image, prompts, and exact error before retrying."
    )
    requires_new_image = False

    if any(
        k in low
        for k in (
            "third-party content",
            "third party content",
            "content provider",
            "minor in an unsafe context",
            "violates our policies",
            "safety policy",
            "blocked because",
        )
    ):
        failure_class = "POSSIBLE_THIRD_PARTY_CONTENT_RESTRICTION"
        img_terms = _find_protected_terms(image_prompt)
        vid_terms = _find_protected_terms(video_prompt)
        if img_terms:
            repair_strategy = "replace_image_and_video_prompt"
            requires_new_image = True
            explanation = (
                "Provider reported a content/policy restriction. We cannot see internal moderation signals, "
                f"but the image prompt contains protected terms ({', '.join(img_terms)}). "
                "Recommend replacing the image with an original character design and pairing a matching video prompt."
            )
        elif vid_terms:
            repair_strategy = "revise_video_prompt_only"
            explanation = (
                "Provider reported a content/policy restriction. We cannot see internal moderation signals, "
                f"but the video prompt contains protected terms ({', '.join(vid_terms)}). "
                "Keep the existing image and revise only the video prompt first."
            )
        else:
            repair_strategy = "revise_both_prompts"
            requires_new_image = False
            explanation = (
                "Provider reported a content/policy restriction without exposing the exact trigger. "
                "Try simplifying the video prompt to calm, original motion first; if it still fails, replace the image with a more original composition."
            )
    elif not image_exists:
        failure_class = "IMAGE_QUALITY_ISSUE"
        repair_strategy = "replace_image_and_video_prompt"
        requires_new_image = True
        explanation = "Source image file is missing or unreadable. Restore or regenerate the image before retrying video."
    elif any(
        k in low
        for k in (
            "upload",
            "add media",
            "chip-image",
            "prosemirror",
            "selector",
            "timeout waiting for",
            "browser",
            "cdp",
            "disconnected",
            "target closed",
        )
    ):
        failure_class = "UPLOAD_OR_BROWSER_FAILURE"
        repair_strategy = "controlled_retry"
        explanation = (
            "Failure occurred during browser automation or file upload before confirmed generation. "
            "No prompt or image change is required; verify Chrome CDP session and retry."
        )
    elif any(
        k in low
        for k in ("429", "rate limit", "temporarily unavailable", "try again later", "503", "502", "500", "network")
    ):
        failure_class = "PROVIDER_TEMPORARY_FAILURE"
        repair_strategy = "controlled_retry"
        explanation = (
            "Provider reported a temporary or rate-limit failure. Keep the existing image and prompt unchanged, wait briefly, and retry."
        )
    elif _NEW_SCENE_PHRASES_RE.search(video_prompt or "") or _find_contradictions(video_prompt or ""):
        failure_class = "VIDEO_PROMPT_CONFLICT"
        repair_strategy = "revise_video_prompt_only"
        explanation = (
            "The video prompt contains conflicting directives or asks for a new scene instead of animating the source image. "
            "Keep the existing image and revise only the video prompt."
        )
    elif image_prompt and video_prompt:
        img_check = supervise_image_prompt(image_prompt=image_prompt, scene_number=scene_number)
        if img_check["protected_terms"]:
            failure_class = "IMAGE_CONTEXT_MISMATCH"
            repair_strategy = "revise_both_prompts"
            explanation = "Image prompt contains terms that may conflict with safe video generation. Review both prompts before retrying."

    return {
        "scene_number": scene_number,
        "failure_class": failure_class,
        "repair_strategy": repair_strategy,
        "requires_new_image": requires_new_image,
        "requires_user_approval": True,  # Always credit-safe: never auto-spend credits
        "provider_error": err,
        "explanation": explanation,
        "diagnosed_at": _utcnow_iso(),
    }


def record_asset_version(
    history: list[dict[str, Any]] | None,
    *,
    kind: Literal["image", "video", "image_prompt", "video_prompt"],
    scene_number: int,
    value: str,
    note: str = "",
    approved: bool = False,
) -> list[dict[str, Any]]:
    """Append a non-destructive version entry (v1, v2, ...) without overwriting prior entries."""
    items = list(history or [])
    existing_for_kind = [x for x in items if x.get("kind") == kind and x.get("scene_number") == scene_number]
    version_num = len(existing_for_kind) + 1
    items.append(
        {
            "version_id": f"scene_{scene_number:03d}_{kind}_v{version_num}",
            "version": version_num,
            "kind": kind,
            "scene_number": scene_number,
            "value": value,
            "note": note,
            "approved": approved,
            "created_at": _utcnow_iso(),
        }
    )
    return items


def inspect_media_honestly(
    *,
    scene_number: int,
    image_path: str | None = None,
    video_path: str | None = None,
    expected_prompt: str = "",
    vision_evaluator: Any = None,
) -> dict[str, Any]:
    """Delegate to existing visual_evaluator; never fabricates a visual inspection score."""
    image_eval: VisualEvaluationResult | None = None
    video_eval: VisualEvaluationResult | None = None
    if image_path is not None:
        image_eval = evaluate_image_visual_quality(
            scene_id=scene_number,
            image_path=image_path,
            expected_prompt=expected_prompt,
            vision_evaluator=vision_evaluator,
        )
    if video_path is not None:
        video_eval = evaluate_video_visual_quality(
            scene_id=scene_number,
            video_path=video_path,
            expected_prompt=expected_prompt,
            reference_image_path=image_path,
            vision_evaluator=vision_evaluator,
        )
    return {
        "scene_number": scene_number,
        "image_evaluation": image_eval.to_dict() if image_eval else None,
        "video_evaluation": video_eval.to_dict() if video_eval else None,
    }


def sync_bulk_job_completion_status(
    current_status: str,
    scenes: list[dict[str, Any]],
) -> tuple[str, bool]:
    """Return `(new_status, changed)` so paused/stale jobs flip to 'completed' when all scenes succeed."""
    if not scenes:
        return current_status, False
    all_completed = all(str(s.get("status") or "").lower() == "completed" for s in scenes)
    if all_completed and current_status in {"paused", "failed", "running", "pending"}:
        return "completed", True
    return current_status, False
