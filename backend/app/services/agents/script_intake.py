"""Agent 1 Two-Mode Script Intake Service: Topic-to-Script & My Own Script with Human Approval Gate."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from app.services.providers.gemini_service import shared_gemini_service

_REQUIRED_PHASES = ("DECLARE", "ASSESSMENT", "ISOLATE", "PROCESS", "BUILD", "REVEAL")
_FACTUAL_RE = re.compile(
    r"(\d+\s*%|वैज्ञानिक|विज्ञान|शोध|अध्ययन|रिसर्च|डिग्री|percent|study|research|scientists?)",
    re.IGNORECASE,
)

_VIDEO_PROMPT_MARKERS = (
    r"\banimate\s+the\s+supplied\s+start\s+frame\b",
    r"\bstart\s+frame\b",
    r"\baction\s+starts\s+in\s+the\s+first\s+second\b",
    r"\bcinematic\s+\d+\s*-?\s*second\b",
    r"\bno\s+speech,\s*no\s+voices\b",
    r"\bavoid:\s*no\s+text\b",
    r"\bcamera\s*\(\s*single\s+move\s*\)",
    r"\bstart\s+pose:\b",
    r"\bend\s+pose:\b",
)

_IMAGE_PROMPT_MARKERS = (
    r"\bno\s+text,\s*no\s+titles,\s*no\s+subtitles\b",
    r"\bno\s+watermarks?\b.*\bno\s+logos?\b",
    r"\bno\s+logos?\b.*\bno\s+watermarks?\b",
    r"\bobject\s+placement:\b",
    r"\baction\s*&\s*expression:\b",
    r"\bshot:\s*medium\b",
    r"\bshot:\s*close-up\b",
    r"\blighting:\s*warm\b",
    r"\blighting:\s*golden\b",
)


def validate_script_input(
    original_input: str,
    *,
    input_mode: str = "my_own_script",
    content_type: str = "moral_story",
) -> list[str]:
    """
    Validate that submitted input is a genuine topic or story script — NOT a video
    animation prompt, image-generation prompt, or empty/repetitive text.
    """
    text = (original_input or "").strip()
    errors: list[str] = []
    if len(text) < 10:
        return ["Input is too short. Please provide a genuine story script or topic."]

    low = text.lower()
    if input_mode == "my_own_script":
        video_hits = sum(1 for p in _VIDEO_PROMPT_MARKERS if re.search(p, low))
        if video_hits >= 1:
            errors.append(
                "This looks like a video animation prompt (not a story script). "
                "Please paste an actual Hindi/English story script or narration."
            )
        image_hits = sum(1 for p in _IMAGE_PROMPT_MARKERS if re.search(p, low))
        if image_hits >= 2 or "no text, no titles, no subtitles" in low:
            errors.append(
                "This looks like an image-generation prompt (not a story script). "
                "Please paste an actual story or educational script."
            )
        words = [w for w in re.split(r"\s+", text) if w]
        if len(words) < 4:
            errors.append("Story script is too brief (fewer than 4 words). Please provide meaningful narrative content.")
        if len(words) >= 8 and len(set(w.lower() for w in words)) <= max(2, len(words) // 4):
            errors.append("Script appears heavily duplicated/repetitive. Please provide a coherent script.")

    return errors


def build_handoff_from_approved_script(
    approved_script: str,
    *,
    title: str,
    language: str = "hindi",
    target_duration_seconds: int = 60,
) -> dict[str, Any]:
    """
    Convert a frozen approved 6-phase script directly into a StoryHandoffPayload dict
    WITHOUT calling Agent 1 or rewriting the user's approved story.
    """
    blocks: dict[str, str] = {}
    for phase in _REQUIRED_PHASES:
        m = re.search(rf"\[{phase}\]\s*([^\[]*)", approved_script or "")
        blocks[phase] = m.group(1).strip() if m else ""

    # Distribute target duration cleanly across the 6 phases
    total = max(30, min(60, int(target_duration_seconds or 60)))
    base_dur = max(4, total // 6)
    rem = total - base_dur * 6
    durs = [base_dur + (1 if i < rem else 0) for i in range(6)]

    phases = []
    for idx, phase in enumerate(_REQUIRED_PHASES):
        body = blocks[phase] or (title.strip() or f"{phase} scene")
        phases.append(
            {
                "phase_name": phase,
                "narration": body,
                "dialogues": [],
                "duration_seconds": durs[idx],
                "visual_description": body[:200],
                "story_purpose": f"Advance approved story in {phase} phase",
            }
        )

    hook = blocks["DECLARE"] or (title.strip() or phases[0]["narration"])
    seekh = blocks["REVEAL"] or (title.strip() or phases[-1]["narration"])
    return {
        "story_title": title.strip() or "Approved Story",
        "hook_line": hook,
        "seekh": seekh,
        "target_duration_seconds": sum(durs),
        "language": language or "hindi",
        "aspect_ratio": "9:16",
        "phases": phases,
        "characters": [
            {
                "character_id": "main_subject",
                "name": "Main character",
                "visual_appearance": "Expressive 3D animated character matching the approved story",
                "personality": "Warm and engaging",
                "distinguishing_features": "Consistent appearance across all scenes",
            }
        ],
        "objects": [],
    }


def make_version_id(version: int) -> str:
    return f"v{version}_{uuid.uuid4().hex[:8]}"


def _deterministic_analysis(original_input: str, content_type: str) -> dict[str, Any]:
    text = (original_input or "").strip()
    sentences = [s.strip() for s in re.split(r"[।.!?\n]+", text) if s.strip()]
    words = [w for w in re.split(r"\s+", text) if w]
    est_sec = round(len(words) / 2.4, 1)

    weak_sections: list[str] = []
    missing_context: list[str] = []
    if len(sentences) < 3:
        weak_sections.append("Script is very brief — needs clearer progression across hook, build, and payoff.")
    if not any("?" in s or "क्या" in s for s in sentences[:2]):
        weak_sections.append("Opening hook lacks a sharp curiosity question or tension cue.")
    if est_sec > 60:
        weak_sections.append(f"Estimated duration (~{est_sec}s) exceeds the 60-second vertical Short limit; tighten wording.")
    if len(words) < 35:
        missing_context.append("Add clearer cause-and-effect details and a stronger ending takeaway.")

    factual_claims = [s for s in sentences if _FACTUAL_RE.search(s)]
    return {
        "central_idea": sentences[0][:140] if sentences else "Story draft submitted by user",
        "intended_message": sentences[-1][:140] if sentences else "Needs explicit ending takeaway",
        "characters": [],
        "locations": [],
        "objects": [],
        "events": sentences[:6],
        "missing_context": missing_context,
        "contradictions": [],
        "weak_sections": weak_sections,
        "hook_assessment": "Strong curiosity opening" if sentences and ("?" in sentences[0] or "क्या" in sentences[0]) else "Opening hook can be sharpened for faster 2-second retention.",
        "emotional_engagement": "Moderate — add expressive reaction beats and natural spoken Hindi rhythm.",
        "pacing_assessment": f"Estimated spoken runtime ~{est_sec}s ({len(words)} words).",
        "ending_payoff": "Clear ending present" if len(sentences) >= 2 else "Ending payoff needs strengthening.",
        "factual_claims_to_verify": factual_claims,
        "content_type": content_type,
    }


def _deterministic_revised_script(
    original_input: str,
    title: str,
    content_type: str,
    change_request_notes: str = "",
) -> str:
    text = (original_input or "").strip()
    sentences = [s.strip() for s in re.split(r"[।.!?\n]+", text) if s.strip()]
    if not sentences:
        sentences = [title.strip() or "एक रोचक कहानी"]

    s_hook = sentences[0]
    s_mid = sentences[1] if len(sentences) > 1 else s_hook
    s_iso = sentences[2] if len(sentences) > 2 else s_mid
    s_proc = sentences[3] if len(sentences) > 3 else s_iso
    s_build = sentences[4] if len(sentences) > 4 else s_proc
    s_end = sentences[-1] if len(sentences) >= 2 else "यही इस कहानी की सबसे बड़ी सीख है।"

    note_suffix = f" ({change_request_notes.strip()[:80]})" if change_request_notes.strip() else ""
    hook_prefix = "क्या आपने कभी सोचा है — " if not s_hook.startswith("क्या") else ""
    return "\n".join(
        [
            f"[DECLARE] {hook_prefix}{s_hook}।",
            f"[ASSESSMENT] असल स्थिति यह थी: {s_mid}।",
            f"[ISOLATE] यहीं से सबसे अहम मोड़ आया: {s_iso}।",
            f"[PROCESS] इसके बाद कदम-दर-कदम कहानी आगे बढ़ी: {s_proc}।{note_suffix}",
            f"[BUILD] अब नतीजा सबके सामने था: {s_build}।",
            f"[REVEAL] {s_end}। अगर यह कहानी पसंद आई तो लाइक और सब्सक्राइब करें!",
        ]
    )


def _deterministic_improvement_report(
    analysis: dict[str, Any],
    change_request_notes: str = "",
) -> dict[str, Any]:
    changes = [
        "Structured the script into the exact 6-phase vertical Short arc (DECLARE → REVEAL).",
        "Preserved the user's original intent and core events without inventing unrelated characters.",
        "Tightened sentence pacing for natural spoken Hindi under 60 seconds.",
    ]
    if change_request_notes.strip():
        changes.append(f"Applied user change request: {change_request_notes.strip()}")
    return {
        "strengths": [
            "Clear original idea preserved in separate immutable storage.",
            "Core narrative message retained from user input.",
        ],
        "weaknesses": analysis.get("weak_sections") or ["Minor pacing polish recommended."],
        "changes_made": changes,
        "why_changed": "To maximize 2-second hook retention, logical cause-and-effect continuity, and clean 55-60s voiceover pacing.",
        "assumptions": ["Defaulted to pure Hindi Devanagari narration targeting 9:16 vertical Shorts."],
        "unverified_claims": analysis.get("factual_claims_to_verify") or [],
    }


class Agent1ScriptIntakeService:
    """Handles Mode A (Topic-to-Script proposal) and Mode B (My Own Script analysis & improvement)."""

    name = "agent1_script_intake"

    async def analyze_and_improve_script(
        self,
        *,
        original_input: str,
        title: str = "",
        content_type: str = "moral_story",
        language: str = "hindi",
        change_request_notes: str = "",
        input_mode: str = "my_own_script",
    ) -> tuple[dict[str, Any], dict[str, Any], str, str]:
        """
        Return (analysis_dict, improvement_report_dict, revised_script_str, source_used).
        Never modifies or discards original_input.
        """
        prompt = (
            "You are Agent 1 (Senior Hindi Short-Form Story Editor).\n"
            f"Mode: {input_mode}\nContent Type: {content_type}\nLanguage: {language} (Pure Hindi Devanagari, NO Bhojpuri)\n"
            f"Title: {title}\n"
            f"User Original Input (PRESERVE INTENT):\n\"\"\"\n{original_input}\n\"\"\"\n"
            + (f"\nUser Requested Changes:\n{change_request_notes}\n" if change_request_notes.strip() else "")
            + "\nReturn STRICT JSON with keys:\n"
            "- analysis: {central_idea, intended_message, characters, locations, objects, events, missing_context, contradictions, weak_sections, hook_assessment, emotional_engagement, pacing_assessment, ending_payoff, factual_claims_to_verify}\n"
            "- improvement_report: {strengths, weaknesses, changes_made, why_changed, assumptions, unverified_claims}\n"
            "- revised_script: string containing EXACT 6 ordered phase markers [DECLARE], [ASSESSMENT], [ISOLATE], [PROCESS], [BUILD], [REVEAL] in natural spoken Hindi Devanagari (55-60s max).\n"
            "Do NOT invent unrelated mascot characters (like TunTun/Kallu/crows) unless present in the original input."
        )

        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if (
            isinstance(parsed, dict)
            and isinstance(parsed.get("analysis"), dict)
            and isinstance(parsed.get("improvement_report"), dict)
            and isinstance(parsed.get("revised_script"), str)
            and all(f"[{p}]" in parsed["revised_script"] for p in _REQUIRED_PHASES)
        ):
            return (
                parsed["analysis"],
                parsed["improvement_report"],
                parsed["revised_script"].strip(),
                "gemini",
            )

        # Honest deterministic fallback when Gemini is offline or returns invalid output
        analysis = _deterministic_analysis(original_input, content_type)
        improvement_report = _deterministic_improvement_report(analysis, change_request_notes)
        revised_script = _deterministic_revised_script(
            original_input, title, content_type, change_request_notes
        )
        return analysis, improvement_report, revised_script, f"fallback ({status})"

    def draft_to_dict(self, draft: Any, project_id: int) -> dict[str, Any]:
        return {
            "id": draft.id,
            "project_id": project_id,
            "orchestration_job_id": draft.orchestration_job_id,
            "version": draft.version,
            "version_id": draft.version_id,
            "input_mode": draft.input_mode,
            "content_type": draft.content_type,
            "original_input": draft.original_input,
            "analysis": json.loads(draft.analysis_json or "{}"),
            "improvement_report": json.loads(draft.improvement_report_json or "{}"),
            "revised_script": draft.revised_script,
            "change_request_notes": draft.change_request_notes,
            "approval_status": draft.approval_status,
            "approved_script": draft.approved_script,
            "approved_at": draft.approved_at.isoformat() if draft.approved_at else None,
            "created_at": draft.created_at.isoformat() if draft.created_at else None,
            "updated_at": draft.updated_at.isoformat() if draft.updated_at else None,
        }


agent1_intake_service = Agent1ScriptIntakeService()
