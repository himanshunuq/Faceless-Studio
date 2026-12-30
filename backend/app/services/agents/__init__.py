"""Modular AI Agents backed by SharedGeminiService with deterministic fallbacks."""

import logging
import re
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.models import Asset, ExportJob, Project, Scene
from app.schemas import (
    DialogueLine,
    PlannedScene,
    QaReportResponse,
    StoryCharacter,
    StoryHandoffPayload,
    StoryObject,
    StoryPhase,
    StructuredPhase,
)
from app.services.providers.gemini_service import shared_gemini_service
from app.services.providers.text_providers import (
    build_script_prompt,
    build_storyboard_prompt,
    build_structured_storyboard_prompt,
    build_topic_prompt,
    fallback_script_payload,
    fallback_story_script_payload,
    fallback_storyboard_scenes,
    fallback_structured_storyboard,
    fallback_topic_ideas,
)
from app.services.agents.qc_agent import FinalQualityControlAgent
from app.services.qa_checker import run_project_qa

logger = logging.getLogger(__name__)


REQUIRED_PHASES: tuple[str, ...] = (
    "DECLARE",
    "ASSESSMENT",
    "ISOLATE",
    "PROCESS",
    "BUILD",
    "REVEAL",
)
_BRACKET_TAG_RE = re.compile(r"\[([^\]]+)\]")


class GeneratedScriptSchema(BaseModel):
    script_text: str = Field(..., min_length=40)
    seo_title: str = Field(..., min_length=5)
    seo_description: str = Field(..., min_length=10)
    hashtags: str = Field(..., min_length=3)
    tags: str = ""

    @field_validator("script_text")
    @classmethod
    def validate_exact_six_phases(cls, value: str) -> str:
        found_tags = [tag.strip() for tag in _BRACKET_TAG_RE.findall(value)]
        unexpected = [tag for tag in found_tags if tag not in REQUIRED_PHASES]
        if unexpected:
            raise ValueError(f"Malformed or unexpected phase label(s): {unexpected}")
        if tuple(found_tags) != REQUIRED_PHASES:
            missing = [p for p in REQUIRED_PHASES if p not in found_tags]
            raise ValueError(
                f"Expected exact 6 phases in order {list(REQUIRED_PHASES)}, got {found_tags} (missing: {missing})"
            )
        return value


def _normalize_script_text(raw_script: object, phases_obj: object = None) -> str:
    """Prefer structured phases data when present; otherwise normalize string script_text in canonical order."""
    if isinstance(phases_obj, dict) and phases_obj:
        # Validate keys strictly without silently discarding any key/content
        unexpected = [str(k).strip() for k in phases_obj.keys() if str(k).strip() not in REQUIRED_PHASES]
        if unexpected:
            return "\n".join(f"[{str(k).strip()}] {str(v).strip()}" for k, v in phases_obj.items())
        lines = []
        for phase in REQUIRED_PHASES:
            if phase in phases_obj and str(phases_obj[phase]).strip():
                lines.append(f"[{phase}] {str(phases_obj[phase]).strip()}")
        return "\n".join(lines).strip()

    candidate = raw_script if raw_script is not None else phases_obj
    if isinstance(candidate, str):
        return candidate.strip()
    if isinstance(candidate, dict):
        lines = []
        for key, val in candidate.items():
            tag = str(key).strip()
            lines.append(f"[{tag}] {str(val).strip()}")
        return "\n".join(lines).strip()
    if isinstance(candidate, list):
        lines = []
        for item in candidate:
            if isinstance(item, dict):
                phase = str(item.get("phase") or item.get("story_phase") or item.get("name") or "").strip()
                text = str(item.get("text") or item.get("content") or item.get("narration") or "").strip()
                if phase and text:
                    lines.append(f"[{phase}] {text}")
                elif text:
                    lines.append(text)
            elif isinstance(item, str) and item.strip():
                lines.append(item.strip())
        return "\n".join(lines).strip()
    return ""


def _normalize_tag_field(val: object) -> str:
    if isinstance(val, list):
        return ", ".join(str(x).strip() for x in val if str(x).strip())
    if isinstance(val, str):
        return val.strip()
    return ""


def _normalize_hashtags_field(val: object) -> str:
    if isinstance(val, list):
        return " ".join(
            (str(x).strip() if str(x).strip().startswith("#") else f"#{str(x).strip()}")
            for x in val
            if str(x).strip()
        )
    if isinstance(val, str):
        return val.strip()
    return ""


class ResearchAgent:
    name = "research_agent"

    async def run(self, niche: str, language: str, platform_target: str, count: int) -> tuple[list[dict], str, str]:
        prompt = build_topic_prompt(niche, language, platform_target, count)
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, list) and parsed:
            return parsed[:count], "gemini", prompt
        fallback = [idea.model_dump() for idea in fallback_topic_ideas(niche, language, count)]
        return fallback, f"fallback ({status})", prompt


def _build_handoff_from_parsed(
    parsed: dict,
    story_title: str,
    language: str,
    target_duration_seconds: int,
    script_text: str,
) -> StoryHandoffPayload:
    """Construct and validate StoryHandoffPayload from structured Gemini JSON or legacy phases."""
    raw_phases = parsed.get("phases")
    structured_phases: list[StructuredPhase] = []

    if isinstance(raw_phases, list) and len(raw_phases) == 6 and all(isinstance(p, dict) for p in raw_phases):
        for idx, p in enumerate(raw_phases):
            pname = str(p.get("phase_name") or p.get("phase") or "").strip()
            if pname not in REQUIRED_PHASES:
                raise ValueError(f"Malformed or unexpected phase label(s): [{pname}]")
            if pname != REQUIRED_PHASES[idx]:
                raise ValueError(f"Phase out of order at index {idx}: expected {REQUIRED_PHASES[idx]}, got {pname}")
            dialogues = [
                DialogueLine(speaker=str(d.get("speaker", "")).strip(), line=str(d.get("line", "")).strip())
                for d in (p.get("dialogues") or [])
                if isinstance(d, dict) and str(d.get("speaker", "")).strip() and str(d.get("line", "")).strip()
            ]
            structured_phases.append(
                StructuredPhase(
                    phase_name=StoryPhase(pname),
                    narration=str(p.get("narration", "")).strip(),
                    dialogues=dialogues,
                    duration_seconds=max(2, min(30, int(p.get("duration_seconds", 6)))),
                    visual_description=str(p.get("visual_description") or f"Visual for {pname}").strip(),
                    story_purpose=str(p.get("story_purpose") or f"Advance story in {pname}").strip(),
                )
            )
    else:
        # Derive structured phases from validated script_text [LABEL] blocks
        matches = list(re.finditer(r"\[([A-Z]+)\]\s*([^\[]*)", script_text))
        per_dur = max(3, round(target_duration_seconds / 6))
        for m in matches:
            pname = m.group(1).strip()
            body = m.group(2).strip()
            structured_phases.append(
                StructuredPhase(
                    phase_name=StoryPhase(pname),
                    narration=body,
                    dialogues=[],
                    duration_seconds=per_dur,
                    visual_description=f"Scene illustrating {pname}: {body[:100]}",
                    story_purpose=f"Story progression for {pname}",
                )
            )

    raw_chars = parsed.get("characters") or []
    characters: list[StoryCharacter] = []
    for idx, c in enumerate(raw_chars):
        if isinstance(c, dict) and str(c.get("name", "")).strip():
            characters.append(
                StoryCharacter(
                    character_id=str(c.get("character_id") or f"char_{idx+1}").strip(),
                    name=str(c.get("name")).strip(),
                    visual_appearance=str(c.get("visual_appearance") or "Expressive 3D cartoon character").strip(),
                    personality=str(c.get("personality") or "Expressive").strip(),
                    distinguishing_features=str(c.get("distinguishing_features") or "Distinct silhouette").strip(),
                )
            )
    if not characters:
        is_tuntun = any(tok in story_title.lower() for tok in ("tuntun", "टुनटुन", "chidiya", "चिड़िया"))
        characters.append(
            StoryCharacter(
                character_id="protagonist" if is_tuntun else "main_subject",
                name="टुनटुन" if is_tuntun else "Main subject",
                visual_appearance="Cute 3D cartoon songbird in vibrant colors" if is_tuntun else "Expressive cinematic 3D cartoon subject matching the scene",
                personality="Curious and kind" if is_tuntun else "Clear and engaging",
                distinguishing_features="Expressive eyes" if is_tuntun else "Sharp detail and natural lighting",
            )
        )

    raw_objs = parsed.get("objects") or []
    objects: list[StoryObject] = []
    for idx, o in enumerate(raw_objs):
        if isinstance(o, dict) and str(o.get("name", "")).strip():
            objects.append(
                StoryObject(
                    object_id=str(o.get("object_id") or f"obj_{idx+1}").strip(),
                    name=str(o.get("name")).strip(),
                    size=str(o.get("size") or "medium").strip(),
                    shape=str(o.get("shape") or "oval").strip(),
                    color=str(o.get("color") or "golden").strip(),
                    texture=str(o.get("texture") or "smooth").strip(),
                    visual_appearance=str(o.get("visual_appearance") or "Distinctive story object").strip(),
                    transformation_rules=str(o.get("transformation_rules") or "").strip(),
                )
            )

    hook_val = str(parsed.get("hook_line") or (structured_phases[0].narration if structured_phases else "")).strip()
    seekh_val = str(parsed.get("seekh") or (structured_phases[-1].narration if structured_phases else "")).strip()
    if not hook_val or not seekh_val:
        raise ValueError("StoryHandoffPayload requires non-empty hook_line and seekh.")

    return StoryHandoffPayload(
        story_title=str(parsed.get("story_title") or story_title).strip(),
        hook_line=hook_val,
        seekh=seekh_val,
        target_duration_seconds=int(parsed.get("target_duration_seconds") or sum(p.duration_seconds for p in structured_phases)),
        language=str(parsed.get("language") or language).strip(),
        aspect_ratio=str(parsed.get("aspect_ratio") or "9:16").strip(),
        phases=structured_phases,
        characters=characters,
        objects=objects,
    )


class ContentScriptAgent:
    name = "content_script_agent"

    async def run(
        self,
        topic: str | dict,
        language: str,
        tone: str,
        duration_seconds: int,
        custom_instructions: str = "",
    ) -> tuple[dict, str, str]:
        if isinstance(topic, dict):
            topic_title = str(topic.get("title", "")).strip()
            hook_question = str(topic.get("hook_question") or topic_title).strip()
            topic_angle = str(topic.get("angle", "")).strip()
            suggested_phases = [str(p) for p in topic.get("suggested_phases", [])] or None
        else:
            topic_title = ""
            hook_question = str(topic).strip()
            topic_angle = ""
            suggested_phases = None

        prompt = build_script_prompt(
            topic=hook_question,
            language=language,
            tone=tone,
            duration_seconds=duration_seconds,
            custom=custom_instructions,
            topic_title=topic_title,
            topic_angle=topic_angle,
            suggested_phases=suggested_phases,
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)

        # Support list-wrapped single dict if Gemini returns [ {...} ]
        if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
            parsed = parsed[0]

        if isinstance(parsed, dict):
            raw_phases = parsed.get("phases")
            if isinstance(raw_phases, list) and raw_phases:
                lines = []
                for p in raw_phases:
                    if isinstance(p, dict):
                        pname = str(p.get("phase_name") or p.get("phase") or "").strip()
                        narr = str(p.get("narration", "")).strip()
                        dlgs = " ".join(
                            f"{d.get('speaker')}: \"{d.get('line')}\""
                            for d in (p.get("dialogues") or [])
                            if isinstance(d, dict)
                        )
                        lines.append(f"[{pname}] {narr}" + (f" {dlgs}" if dlgs else ""))
                script_text_candidate = "\n".join(lines).strip()
            else:
                script_text_candidate = _normalize_script_text(parsed.get("script_text"), raw_phases)

            normalized = {
                "script_text": script_text_candidate,
                "seo_title": str(parsed.get("seo_title") or parsed.get("title") or parsed.get("story_title") or "").strip(),
                "seo_description": str(parsed.get("seo_description") or parsed.get("description") or "").strip(),
                "hashtags": _normalize_hashtags_field(parsed.get("hashtags")),
                "tags": _normalize_tag_field(parsed.get("tags")),
            }
            try:
                validated = GeneratedScriptSchema.model_validate(normalized)
                handoff = _build_handoff_from_parsed(
                    parsed,
                    topic_title or hook_question,
                    language,
                    duration_seconds,
                    validated.script_text,
                )
                result = validated.model_dump()
                result["handoff"] = handoff.model_dump()
                return result, "gemini", prompt
            except (ValidationError, ValueError) as exc:
                reason = str(exc)
                if isinstance(exc, ValidationError):
                    reason = f"validation_error: {exc.errors()[0]['loc']} - {exc.errors()[0]['msg']}"
                logger.warning("ContentScriptAgent validation failed: %s", reason)
                status = reason
        else:
            logger.warning("ContentScriptAgent non-dict response (%s)", status)

        if topic_title or topic_angle:
            return (
                fallback_story_script_payload(
                    topic_title or hook_question, hook_question, topic_angle, language, duration_seconds
                ),
                f"fallback ({status})",
                prompt,
            )
        return fallback_script_payload(hook_question, language), f"fallback ({status})", prompt


def _validate_structured_storyboard(scenes_raw: list[dict], handoff: StoryHandoffPayload) -> list[dict]:
    """Validate Agent 3 scenes against StoryHandoffPayload visibility, identity, and duration rules."""
    char_map = {c.character_id: c for c in handoff.characters}
    valid_char_ids = set(char_map.keys())
    valid_obj_ids = {o.object_id for o in handoff.objects}
    validated: list[PlannedScene] = []

    for idx, item in enumerate(scenes_raw, start=1):
        c_ids = [str(cid) for cid in (item.get("character_ids") or []) if str(cid).strip()]
        o_ids = [str(oid) for oid in (item.get("object_ids") or []) if str(oid).strip()]
        unknown_chars = [cid for cid in c_ids if cid not in valid_char_ids]
        unknown_objs = [oid for oid in o_ids if oid not in valid_obj_ids]
        if unknown_chars:
            raise ValueError(f"Scene {idx} references undefined character_id(s): {unknown_chars}")
        if unknown_objs:
            raise ValueError(f"Scene {idx} references undefined object_id(s): {unknown_objs}")

        vis_desc = str(item.get("visual_description", "")).strip()
        vis_lower = vis_desc.lower()
        if o_ids and ("empty nest" in vis_lower or "खाली घोंसला" in vis_desc):
            raise ValueError(
                f"Scene {idx} describes an empty nest but falsely includes object_ids={o_ids}"
            )

        # Enforce canonical character descriptions for only the visibly present characters
        canonical_char_desc = "; ".join(
            f"{char_map[cid].name}: {char_map[cid].visual_appearance} ({char_map[cid].distinguishing_features})"
            for cid in c_ids
        )

        dlgs = [
            DialogueLine(speaker=str(d.get("speaker", "")).strip(), line=str(d.get("line", "")).strip())
            for d in (item.get("dialogues") or [])
            if isinstance(d, dict) and str(d.get("speaker", "")).strip() and str(d.get("line", "")).strip()
        ]
        narr_txt = str(item.get("narration_text", "")).strip()
        dlg_hi = str(item.get("dialogue_hindi") or "").strip()
        if not dlg_hi:
            dlg_hi = dlgs[0].line if dlgs else narr_txt
        spk = str(item.get("speaker") or "").strip()
        if not spk:
            spk = dlgs[0].speaker if dlgs else "narrator"

        ph_str = str(item.get("story_phase", "")).strip()
        c_phase = str(item.get("phase") or "").strip().lower()
        if c_phase not in {"hook", "setup", "escalation", "payoff", "seekh"}:
            if idx == 1:
                c_phase = "hook"
            elif ph_str in ("DECLARE", "ASSESSMENT"):
                c_phase = "setup"
            elif ph_str in ("ISOLATE", "PROCESS", "BUILD"):
                c_phase = "escalation"
            elif idx == len(scenes_raw):
                c_phase = "seekh"
            else:
                c_phase = "payoff"

        validated.append(
            PlannedScene(
                order_index=int(item.get("order_index", idx)),
                story_phase=StoryPhase(ph_str),
                phase=c_phase,
                title=str(item.get("title", f"Scene {idx}")).strip(),
                narration_text=narr_txt or dlg_hi,
                dialogue_hindi=dlg_hi,
                speaker=spk,
                emotion=str(item.get("emotion") or "curious").strip(),
                sound_effect=str(item.get("sound_effect") or "").strip(),
                dialogues=dlgs,
                visual_description=vis_desc,
                character_ids=c_ids,
                object_ids=o_ids,
                character_description=canonical_char_desc or str(item.get("character_description", "")).strip(),
                character_actions=str(item.get("character_actions", "")).strip(),
                object_position=str(item.get("object_position", "")).strip(),
                foreground_background=str(item.get("foreground_background", "")).strip(),
                camera_angle=str(item.get("camera_angle", "Medium shot, 9:16 vertical")).strip(),
                lighting_environment=str(item.get("lighting_environment", "Topic-matched natural cinematic lighting")).strip(),
                visual_style=str(item.get("visual_style", "3D cartoon animation, vertical 9:16")).strip(),
                start_pose=str(item.get("start_pose", "")).strip(),
                end_pose=str(item.get("end_pose", "")).strip(),
                start_object_state=str(item.get("start_object_state", "")).strip(),
                end_object_state=str(item.get("end_object_state", "")).strip(),
                image_prompt=str(item.get("image_prompt", "")).strip(),
                negative_prompt=str(item.get("negative_prompt", "")).strip(),
                video_prompt=str(item.get("video_prompt", "")).strip(),
                duration_seconds=int(item.get("duration_seconds", 7)),
            )
        )

    # Check object state continuity across consecutive scenes
    for idx in range(1, len(validated)):
        prev_end_obj = (validated[idx - 1].end_object_state or "").strip().lower()
        cur_start_obj = (validated[idx].start_object_state or "").strip().lower()
        if prev_end_obj and cur_start_obj and prev_end_obj != cur_start_obj:
            raise ValueError(
                f"Object state discontinuity at Scene {idx + 1}: start_object_state='{cur_start_obj}' != Scene {idx} end_object_state='{prev_end_obj}'."
            )
        if cur_start_obj == "gone" and validated[idx].object_ids:
            raise ValueError(
                f"Contradiction at Scene {idx + 1}: start_object_state is 'gone' but object_ids={validated[idx].object_ids} is non-empty."
            )

    # Check 6-phase progression in order (allowing multiple scenes per phase)
    distinct_phases: list[str] = []
    for sc in validated:
        if not distinct_phases or distinct_phases[-1] != sc.story_phase.value:
            distinct_phases.append(sc.story_phase.value)
    if tuple(distinct_phases) != REQUIRED_PHASES:
        raise ValueError(f"Storyboard phases out of order or missing: {distinct_phases}")

    # Check total duration within +/- 2s tolerance
    total_dur = sum(sc.duration_seconds for sc in validated)
    if abs(total_dur - handoff.target_duration_seconds) > 2:
        raise ValueError(
            f"Total scene duration {total_dur}s outside +/-2s tolerance of target {handoff.target_duration_seconds}s"
        )

    # Check no dialogue line from handoff was lost
    expected_lines = {
        d.line.strip()
        for p in handoff.phases
        for d in p.dialogues
    }
    if expected_lines:
        present_text = " ".join(
            [sc.narration_text for sc in validated]
            + [d.line for sc in validated for d in sc.dialogues]
        )
        missing_dlgs = [ln for ln in expected_lines if ln not in present_text]
        if missing_dlgs:
            raise ValueError(f"Lost dialogue line(s) during storyboard conversion: {missing_dlgs}")

    return [sc.model_dump() for sc in validated]


class ScenePlanningAgent:
    name = "scene_planning_agent"

    async def run(
        self,
        topic: str = "",
        script_text: str = "",
        character_desc: str = "",
        visual_style: str = "3D cartoon animation, vertical 9:16",
        scene_count: int = 8,
        handoff: StoryHandoffPayload | dict | None = None,
    ) -> tuple[list[dict], str, str]:
        if handoff is not None:
            handoff_model = (
                handoff if isinstance(handoff, StoryHandoffPayload) else StoryHandoffPayload.model_validate(handoff)
            )
            handoff_dict = handoff_model.model_dump()
            prompt = build_structured_storyboard_prompt(handoff_dict, visual_style)
            parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
            if isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list):
                parsed = parsed["scenes"]
            if isinstance(parsed, list) and parsed:
                try:
                    return _validate_structured_storyboard(parsed, handoff_model), "gemini", prompt
                except (ValidationError, ValueError) as exc:
                    status = f"validation_error: {exc}"
                    logger.warning("ScenePlanningAgent structured validation failed: %s", status)
            return fallback_structured_storyboard(handoff_dict, visual_style), f"fallback ({status})", prompt

        # Backwards-compatible legacy path
        prompt = build_storyboard_prompt(topic, script_text, character_desc, visual_style, scene_count)
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, list) and parsed:
            return parsed[:scene_count], "gemini", prompt
        return (
            fallback_storyboard_scenes(topic, script_text, character_desc, visual_style, scene_count),
            f"fallback ({status})",
            prompt,
        )


_IMAGE_PROMPT_NO_TEXT_SUFFIX = (
    "No text, no numbers, no percentages, no measurement labels, no gauges, no charts, "
    "no infographics, no HUD readouts, no captions, no titles, no subtitles, no badges, "
    "no logos, no UI overlays, no watermarks."
)

_META_LABEL_PATTERNS = (
    r"\(\s*part\s*\d+\s*/\s*\d+\s*\)",
    r"\bpart\s*\d+\s*/\s*\d+\b",
    r"विज़ुअल\s*गाइड",
    r"\bvisual\s+guide\b",
    r"\bsubscribe\b[^.,;]*",
    r"असली\s*विज्ञान\s*जो\s*कोई\s*नहीं\s*बताता",
)


_COPYRIGHT_CHARACTER_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (r"\btom\s+(?:and|&|और)\s+jerry\b", "original playful cartoon cat and mouse"),
    (r"\bmickey\s+mouse\b", "original cheerful cartoon mouse"),
    (r"\bminnie\s+mouse\b", "original cheerful cartoon mouse with a bow"),
    (r"\bdoraemon\b", "original round blue robotic cartoon cat"),
    (r"\bshin\s*-?\s*chan\b", "original mischievous little cartoon boy"),
    (r"\bchhota\s+bheem\b", "original brave young cartoon hero"),
    (r"\bpikachu\b", "original cute yellow electric cartoon creature"),
    (r"\bsponge\s*bob\b", "original cheerful yellow cartoon sponge"),
    (r"\bspider\s*-?\s*man\b", "original agile masked superhero"),
    (r"\bbat\s*man\b", "original caped night superhero"),
    (r"\bsuper\s*man\b", "original flying caped superhero"),
    (r"\bnaruto\b", "original energetic young ninja hero"),
)


def _sanitize_image_prompt_text(text: str, story_title: str = "") -> str:
    """
    Strip video titles, subtitles, meta-labels, and copyrighted franchise character
    names from image prompt fields so image generators render clean, policy-safe
    original visual scenes with zero baked-in text.
    """
    out = str(text or "").strip()
    if not out:
        return ""

    # Replace copyrighted franchise names with safe original visual descriptions
    for pat, repl in _COPYRIGHT_CHARACTER_REPLACEMENTS:
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)

    # Strip full story_title and colon/dash-separated sub-titles
    candidates: list[str] = []
    if (story_title or "").strip():
        raw_title = story_title.strip()
        candidates.append(raw_title)
        for seg in re.split(r"[:|\-–—]", raw_title):
            seg_clean = seg.strip()
            if len(seg_clean) >= 4:
                candidates.append(seg_clean)
    for cand in sorted(set(candidates), key=len, reverse=True):
        out = re.sub(re.escape(cand), "", out, flags=re.IGNORECASE)

    for pat in _META_LABEL_PATTERNS:
        out = re.sub(pat, "", out, flags=re.IGNORECASE)

    # Tidy punctuation, empty prepositions, and spacing left by removals
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\b(of|for|about)\s+(in|with|under|taking|takes)\b", r"\2", out, flags=re.IGNORECASE)
    out = re.sub(r"\bas\s+takes\b", "taking", out, flags=re.IGNORECASE)
    out = re.sub(r"\s*:\s*(?=[.;,]|$)", "", out)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([.,;:])", r"\1", out)
    return out.strip(" .,;:-")


_BASE_NEGATIVE_PROMPT = (
    "no text, no watermark, no logo, no extra main character, "
    "no numbers, no percentages, no labels, no charts, no gauges, no infographics, no HUD readouts, "
    "no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks, "
    "text, numbers, percentages, labels, charts, gauges, infographics, captions, "
    "titles, subtitles, badges, logos, UI overlays, watermarks, "
    "signatures, blurry, low resolution, extra wings, extra beaks, extra limbs, extra eyes, "
    "deformed anatomy, inconsistent character colors, duplicate characters, cropped heads, missing body parts"
)


class ImagePromptAgent:
    name = "image_prompt_agent"

    def build_character_reference_sheet_prompt(
        self,
        handoff: StoryHandoffPayload,
        visual_style: str = "High-quality 3D animated family-friendly cartoon style, vertical 9:16",
    ) -> str:
        """Build a canonical character reference sheet prompt (front, side, expression)."""
        char_blocks = [
            f"{c.name}: {c.visual_appearance}, {c.distinguishing_features}"
            for c in handoff.characters
        ]
        return (
            f"{visual_style}, character reference sheet showing front view, side profile view, and 3 facial expressions "
            f"(happy, surprised, worried) on a clean neutral studio background. "
            f"Characters: {'; '.join(char_blocks)}. "
            f"Negative: no text, no watermark, no logo, no extra main character."
        )

    async def refine(
        self,
        scene_title: str,
        visual_description: str,
        character_desc: str,
        visual_style: str,
        style_cues: str = "",
    ) -> tuple[dict[str, str], str]:
        clean_vis = _sanitize_image_prompt_text(visual_description)
        clean_char = _sanitize_image_prompt_text(character_desc)
        clean_cues = _sanitize_image_prompt_text(style_cues) if style_cues else ""
        cues_line = f"Optional lighting/camera style cues (do NOT change character identity): {clean_cues}\n" if clean_cues else ""
        prompt = (
            f"Refine an image-generation prompt (Meta AI / Muse AI) for a pure visual scene.\n"
            f"Visual: {clean_vis}\nCharacter: {clean_char}\nStyle: {visual_style}\n"
            f"{cues_line}"
            "STRICT: Do NOT include video titles, subtitles, meta-labels (like 'Visual Guide', 'विज़ुअल गाइड', '(part 2/2)'), or text instructions.\n"
            f"End image_prompt with: {_IMAGE_PROMPT_NO_TEXT_SUFFIX}\n"
            "Return JSON with keys: image_prompt, negative_prompt, camera_angle, lighting_environment."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and parsed.get("image_prompt"):
            cleaned_prompt = _sanitize_image_prompt_text(str(parsed["image_prompt"]))
            if _IMAGE_PROMPT_NO_TEXT_SUFFIX.lower() not in cleaned_prompt.lower():
                cleaned_prompt = f"{cleaned_prompt}. {_IMAGE_PROMPT_NO_TEXT_SUFFIX}"
            parsed["image_prompt"] = cleaned_prompt
            return parsed, "gemini"
        fallback_style = f"{visual_style}, {clean_cues}" if clean_cues else visual_style
        return (
            {
                "image_prompt": f"{fallback_style}, {clean_char}, {clean_vis}, vertical 9:16. {_IMAGE_PROMPT_NO_TEXT_SUFFIX}",
                "negative_prompt": _BASE_NEGATIVE_PROMPT,
                "camera_angle": "Dramatic close-up, 9:16 vertical",
                "lighting_environment": "Volumetric studio lighting",
            },
            f"fallback ({status})",
        )

    async def enrich_storyboard(
        self,
        scenes: list[dict],
        handoff: StoryHandoffPayload | dict,
        visual_style: str = "High-quality 3D animated family-friendly cartoon style, vertical 9:16",
    ) -> tuple[list[dict], str]:
        """
        Transform validated Agent 3 scenes into production-ready image & negative prompts.
        Enforces canonical character/object identity blocks deterministically from handoff.
        """
        import json as _json

        handoff_model = (
            handoff if isinstance(handoff, StoryHandoffPayload) else StoryHandoffPayload.model_validate(handoff)
        )
        effective_style = (handoff_model.visual_style or "").strip() or visual_style
        char_map = {c.character_id: c for c in handoff_model.characters}
        obj_map = {o.object_id: o for o in handoff_model.objects}

        # Validate all scene character/object references upfront
        for idx, sc in enumerate(scenes, start=1):
            for cid in sc.get("character_ids") or []:
                if cid not in char_map:
                    raise ValueError(f"Scene {idx} references undefined character_id: '{cid}'")
            for oid in sc.get("object_ids") or []:
                if oid not in obj_map:
                    raise ValueError(f"Scene {idx} references undefined object_id: '{oid}'")

        compact_scenes = [
            {
                "order_index": sc.get("order_index", idx),
                "story_phase": sc.get("story_phase"),
                "visual_description": sc.get("visual_description"),
                "character_actions": sc.get("character_actions"),
                "object_position": sc.get("object_position"),
                "foreground_background": sc.get("foreground_background"),
                "camera_angle": sc.get("camera_angle"),
                "lighting_environment": sc.get("lighting_environment"),
            }
            for idx, sc in enumerate(scenes, start=1)
        ]
        from app.services.agents.prompt_library_skill import build_agent4_style_hint

        auto_hint = build_agent4_style_hint(
            f"{handoff_model.story_title or ''} {effective_style}"
        )
        auto_style_cues = _sanitize_image_prompt_text(
            str(auto_hint.get("style_cues") or ""),
            handoff_model.story_title or "",
        )
        auto_cues_line = (
            f"Optional curated lighting/camera cues from '{auto_hint.get('template_title')}' "
            f"(NEVER change character/object identity or add text/labels): {auto_style_cues}\n"
            if auto_style_cues
            else ""
        )

        prompt = (
            f"Enrich single-frame pure visual storytelling composition and scene-specific negative terms for {len(scenes)} scenes.\n"
            f"Style: {effective_style}, vertical {handoff_model.aspect_ratio}.\n"
            f"{auto_cues_line}"
            "STRICT RULES:\n"
            "1. Do NOT include any video titles, subtitles, or meta-labels (e.g. 'Visual Guide', 'विज़ुअल गाइड', '(part 1/2)', '(part 2/2)').\n"
            "2. Describe only the pure visual scene: characters, physical actions, expressions, lighting, props, environment, and camera framing.\n"
            "3. NEVER use copyrighted franchise character names (e.g. Tom and Jerry, Mickey Mouse, Doraemon); describe original characters instead.\n"
            f"Scenes:\n{_json.dumps(compact_scenes, ensure_ascii=False, indent=2)}\n\n"
            "Return strict JSON array of objects (one per scene in order) with keys: "
            "order_index, frame_composition (concise English single-frame visual detail), extra_negatives (comma-separated string)."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list):
            parsed = parsed["scenes"]

        enrichment_by_order: dict[int, dict] = {}
        source = "gemini" if isinstance(parsed, list) and parsed else f"fallback ({status})"
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict) and item.get("order_index") is not None:
                    enrichment_by_order[int(item["order_index"])] = item

        ref_sheet_prompt = self.build_character_reference_sheet_prompt(handoff_model, effective_style)

        enriched_scenes: list[dict] = []
        for idx, sc in enumerate(scenes, start=1):
            updated = dict(sc)
            order_idx = int(updated.get("order_index", idx))
            c_ids = list(updated.get("character_ids") or [])
            o_ids = list(updated.get("object_ids") or [])

            story_title = handoff_model.story_title or ""

            # Deterministic Character Identity Lock (sanitized of titles/meta-labels)
            locked_chars = []
            for cid in c_ids:
                c_name = _sanitize_image_prompt_text(char_map[cid].name, story_title)
                c_app = _sanitize_image_prompt_text(char_map[cid].visual_appearance, story_title)
                c_feat = _sanitize_image_prompt_text(char_map[cid].distinguishing_features, story_title)
                parts_c = [x for x in (c_app, c_feat) if x]
                if c_name and parts_c:
                    locked_chars.append(f"{c_name}: {', '.join(parts_c)}")
                elif parts_c:
                    locked_chars.append(", ".join(parts_c))

            # Deterministic Object Identity Lock (sanitized; never inject video titles or meta-labels)
            obj_start_state = str(updated.get("start_object_state") or "").strip().lower()
            obj_end_state = str(updated.get("end_object_state") or "").strip().lower()
            locked_objs = []
            if obj_start_state != "gone":
                for oid in o_ids:
                    obj = obj_map[oid]
                    o_name = _sanitize_image_prompt_text(obj.name, story_title)
                    o_details = ", ".join(
                        x for x in (
                            _sanitize_image_prompt_text(obj.size, story_title),
                            _sanitize_image_prompt_text(obj.shape, story_title),
                            _sanitize_image_prompt_text(obj.color, story_title),
                            _sanitize_image_prompt_text(obj.texture, story_title),
                            _sanitize_image_prompt_text(obj.visual_appearance, story_title),
                        ) if x
                    )
                    if not o_name and not o_details:
                        continue
                    desc = f"{o_name}: {o_details}" if (o_name and o_details) else (o_name or o_details)
                    if obj_start_state or obj_end_state:
                        desc += f" (state: {obj_start_state or 'present'} -> {obj_end_state or obj_start_state or 'present'})"
                    locked_objs.append(desc)

            extra = enrichment_by_order.get(order_idx, {})
            frame_comp = _sanitize_image_prompt_text(str(extra.get("frame_composition") or ""), story_title)

            style_header = (
                effective_style
                if "vertical" in effective_style.lower() or handoff_model.aspect_ratio.lower() in effective_style.lower()
                else f"{effective_style}, vertical {handoff_model.aspect_ratio}"
            )
            prompt_parts = [
                style_header,
                f"Shot: {_sanitize_image_prompt_text(str(updated.get('camera_angle', 'Medium Shot, 9:16 vertical')), story_title)}",
                f"Lighting: {_sanitize_image_prompt_text(str(updated.get('lighting_environment', 'Warm natural daylight')), story_title)}",
            ]
            if locked_chars:
                prompt_parts.append("Characters: " + "; ".join(locked_chars))
            if locked_objs:
                prompt_parts.append("Objects: " + "; ".join(locked_objs))
            elif obj_start_state == "gone":
                prompt_parts.append("Object State: No story object present.")
            clean_actions = _sanitize_image_prompt_text(str(updated.get("character_actions") or ""), story_title)
            if clean_actions:
                prompt_parts.append(f"Action & Expression: {clean_actions}")
            clean_obj_pos = _sanitize_image_prompt_text(str(updated.get("object_position") or ""), story_title)
            if clean_obj_pos:
                prompt_parts.append(f"Object Placement: {clean_obj_pos}")
            clean_fg_bg = _sanitize_image_prompt_text(str(updated.get("foreground_background") or ""), story_title)
            if clean_fg_bg:
                prompt_parts.append(f"Composition: {clean_fg_bg}")
            clean_vis_desc = _sanitize_image_prompt_text(str(updated.get("visual_description") or ""), story_title)
            if clean_vis_desc:
                prompt_parts.append(f"Scene: {clean_vis_desc}")
            if auto_style_cues:
                prompt_parts.append(f"Visual mood & lighting: {auto_style_cues}")
            if frame_comp:
                prompt_parts.append(f"Detail: {frame_comp}")
            prompt_parts.append(_IMAGE_PROMPT_NO_TEXT_SUFFIX)

            updated["character_reference_sheet_prompt"] = ref_sheet_prompt
            updated["image_prompt"] = ". ".join(p.rstrip(".") for p in prompt_parts if p).rstrip(".") + "."

            # Deterministic Scene-Aware Negative Prompt
            absent_exclusions = [
                f"no {char_map[cid].name}" for cid in char_map if cid not in c_ids
            ] + [
                f"no {obj_map[oid].name}" for oid in obj_map if oid not in o_ids
            ]
            neg_parts = [_BASE_NEGATIVE_PROMPT]
            if absent_exclusions:
                neg_parts.append(", ".join(absent_exclusions))
            extra_neg = str(extra.get("extra_negatives") or "").strip()
            if extra_neg:
                neg_parts.append(extra_neg)
            updated["negative_prompt"] = ", ".join(neg_parts)

            enriched_scenes.append(updated)

        return enriched_scenes, source


_DEFAULT_PHASE_ANIMATIONS: dict[str, dict[str, str]] = {
    "DECLARE": {
        "start_pose": "Main subject positioned clearly in the opening frame",
        "character_movement": "Subtle expressive movement matching the opening hook action",
        "object_motion": "Gentle focal highlight or subtle motion on the scene's primary object",
        "environmental_motion": "Natural ambient background motion matching the scene setting",
        "camera_movement": "Slow smooth push-in with gentle ease-out",
        "motion_pacing": "Calm, mysterious, gentle buildup",
        "end_pose": "Subject leaning into the next beat with clear visual focus",
        "transition_continuity": "Matches close inspection framing of next scene",
    },
    "ASSESSMENT": {
        "start_pose": "Subject focused closely on the key element being inspected",
        "character_movement": "Thoughtful head tilt and subtle attentive eye/hand movement",
        "object_motion": "Subtle light shimmer and micro-detail emphasis on the inspected element",
        "environmental_motion": "Soft ambient lighting shift across the background",
        "camera_movement": "Slow macro arc around the focal element with smooth easing",
        "motion_pacing": "Measured, curious inspection",
        "end_pose": "Subject reacting to what was observed in the frame",
        "transition_continuity": "Sets up space for the key turn in the next scene",
    },
    "ISOLATE": {
        "start_pose": "Focal subject isolated clearly before the key change begins",
        "character_movement": "Focused purposeful motion emphasizing the critical step",
        "object_motion": "Primary element visibly isolated or shifting position smoothly",
        "environmental_motion": "Subtle atmospheric movement keeping attention on the subject",
        "camera_movement": "Smooth tracking pan following the isolated action with crisp ease-out",
        "motion_pacing": "Brisk, energetic, decisive action",
        "end_pose": "Key element clearly separated and ready for the process stage",
        "transition_continuity": "Leads directly into the active transformation stage",
    },
    "PROCESS": {
        "start_pose": "Active transformation setup clearly visible in frame",
        "character_movement": "Focused purposeful motion driving the main process forward",
        "object_motion": "Visible step-by-step physical motion matching the scene description",
        "environmental_motion": "Dynamic but controlled ambient motion consistent with the setting",
        "camera_movement": "Eye-level medium shot transitioning into smooth forward tracking",
        "motion_pacing": "Urgent, focused, active progression",
        "end_pose": "Process progressing smoothly toward the build-up stage",
        "transition_continuity": "Leads directly into the culmination scene",
    },
    "BUILD": {
        "start_pose": "Scene elements coming together in rising visual tension",
        "character_movement": "Expressive anticipation and clear directional focus",
        "object_motion": "Gradual visible build-up on the main subject matching the scene",
        "environmental_motion": "Warm or dramatic lighting subtly intensifying across the frame",
        "camera_movement": "Slow tense push-in tightening on the main subject",
        "motion_pacing": "Rising anticipation accelerating smoothly toward the reveal",
        "end_pose": "Peak pre-reveal framing held briefly before the payoff",
        "transition_continuity": "Carries directly into the final reveal shot",
    },
    "REVEAL": {
        "start_pose": "Final state framed clearly for the payoff reveal",
        "character_movement": "Warm satisfied reaction matching the story outcome",
        "object_motion": "Final resolved state clearly visible and stable in frame",
        "environmental_motion": "Clean balanced ambient motion and soft lighting",
        "camera_movement": "Balanced hero shot with subtle pull-back and soft ease-out",
        "motion_pacing": "Clear, upbeat, satisfying payoff",
        "end_pose": "Clean final hold for Short loop or ending",
        "transition_continuity": "Clean final hold for Short loop/ending",
    },
}


class AnimationPromptAgent:
    name = "animation_prompt_agent"

    async def refine(self, scene_title: str, image_prompt: str, duration_seconds: int = 5) -> tuple[dict[str, str], str]:
        prompt = (
            f"Generate an image-to-video motion prompt (Google Flow / Veo) for '{scene_title}' ({duration_seconds}s, vertical 9:16).\n"
            "Follow Google Cloud's official Veo prompt anatomy: Subject, single concrete Action (one unified moment, no multi-arc sequence), "
            "Scene/Context, Camera angle + single smooth movement (e.g. slow push-in, macro arc, tracking pan), "
            "Lighting/Mood/Style, and explicit negative guidance (no text, no numbers, no watermarks, no quote bubbles).\n"
            "If dialogue is included, use a colon without quotation marks (e.g. Speaker says: line).\n"
            f"Base image: {image_prompt}\nReturn JSON with key: video_prompt."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and parsed.get("video_prompt"):
            return parsed, "gemini"
        return (
            {
                "video_prompt": (
                    f"Duration: {duration_seconds} seconds. Vertical 9:16. "
                    "Single continuous cinematic moment with smooth slow push-in, shallow depth of field, "
                    "consistent lighting, and subtle natural ambient motion. "
                    "Avoid: no text, no numbers, no percentages, no watermark, no speech bubbles, no frozen subject."
                )
            },
            f"fallback ({status})",
        )

    async def enrich_storyboard(
        self,
        scenes: list[dict],
        handoff: StoryHandoffPayload | dict,
        audio_mode: str = "narrator",
    ) -> tuple[list[dict], str]:
        """
        Convert enriched Agent 4 scenes into detailed, duration-locked animation prompts.
        Preserves Agent 3 durations, character identities, and object physics.
        """
        import json as _json

        handoff_model = (
            handoff if isinstance(handoff, StoryHandoffPayload) else StoryHandoffPayload.model_validate(handoff)
        )
        char_map = {c.character_id: c for c in handoff_model.characters}
        obj_map = {o.object_id: o for o in handoff_model.objects}

        for idx, sc in enumerate(scenes, start=1):
            for cid in sc.get("character_ids") or []:
                if cid not in char_map:
                    raise ValueError(f"Scene {idx} references undefined character_id: '{cid}'")
            for oid in sc.get("object_ids") or []:
                if oid not in obj_map:
                    raise ValueError(f"Scene {idx} references undefined object_id: '{oid}'")

        compact = [
            {
                "order_index": sc.get("order_index", idx),
                "story_phase": sc.get("story_phase"),
                "duration_seconds": sc.get("duration_seconds"),
                "character_ids": sc.get("character_ids", []),
                "object_ids": sc.get("object_ids", []),
                "character_actions": sc.get("character_actions"),
                "camera_angle": sc.get("camera_angle"),
                "image_prompt": sc.get("image_prompt", "")[:350],
            }
            for idx, sc in enumerate(scenes, start=1)
        ]
        prompt = (
            f"Generate Google Veo / Flow image-to-video animation specs for {len(scenes)} scenes, preserving each scene's image, duration_seconds, and vertical {handoff_model.aspect_ratio} aspect ratio.\n"
            "Follow Google Cloud's official Video Generation Prompt Guide strictly:\n"
            "1. Structure every scene around: Subject (specific who/what), Action (ONE concrete unified moment with verbs suited to the clip length — never cram A-then-B-then-C multi-arc stories into one short clip), Scene/Context, Camera angle + single smooth movement (e.g. slow push-in, pan, arc shot, tracking shot, rack focus, shallow depth of field), Lighting/Mood, and Artistic Style.\n"
            "2. Use concrete, specific visual language — no conversational filler words ('I envision', 'kind of', 'like').\n"
            "3. Never include quotation marks around spoken dialogue (use colon format: Speaker says: line) to prevent rendered text bubbles.\n"
            "4. Animate ONLY characters in character_ids and objects in object_ids (never animate absent characters/objects).\n"
            f"Scenes:\n{_json.dumps(compact, ensure_ascii=False, indent=2)}\n\n"
            "Return strict JSON array (one per scene) with keys: order_index, start_pose, character_movement, "
            "object_motion, environmental_motion, camera_movement, motion_pacing, end_pose, transition_continuity."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list):
            parsed = parsed["scenes"]

        anim_by_order: dict[int, dict] = {}
        source = "gemini" if isinstance(parsed, list) and parsed else f"fallback ({status})"
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict) and item.get("order_index") is not None:
                    anim_by_order[int(item["order_index"])] = item

        enriched: list[dict] = []
        seen_video_prompts: set[str] = set()
        for idx, sc in enumerate(scenes, start=1):
            updated = dict(sc)
            order_idx = int(updated.get("order_index", idx))
            phase_raw = updated.get("story_phase", "DECLARE")
            phase = phase_raw.value if hasattr(phase_raw, "value") else str(phase_raw)
            dur = int(updated.get("duration_seconds", 5))
            c_ids = list(updated.get("character_ids") or [])
            o_ids = list(updated.get("object_ids") or [])

            defaults = _DEFAULT_PHASE_ANIMATIONS.get(phase, _DEFAULT_PHASE_ANIMATIONS["DECLARE"])
            gem = anim_by_order.get(order_idx, {})

            start_pose = str(gem.get("start_pose") or updated.get("start_pose") or defaults["start_pose"]).strip()
            char_move = str(gem.get("character_movement") or updated.get("character_actions") or defaults["character_movement"]).strip()
            obj_move = (
                str(gem.get("object_motion") or defaults["object_motion"]).strip()
                if o_ids
                else "No story object present in frame"
            )
            env_move = str(gem.get("environmental_motion") or defaults["environmental_motion"]).strip()
            cam_move = str(gem.get("camera_movement") or updated.get("camera_angle") or defaults["camera_movement"]).strip()
            pacing = str(gem.get("motion_pacing") or defaults["motion_pacing"]).strip()
            end_pose = str(gem.get("end_pose") or updated.get("end_pose") or defaults["end_pose"]).strip()
            trans = str(gem.get("transition_continuity") or defaults["transition_continuity"]).strip()

            # Enforce visible character identity & per-scene object state (never copy transformation_rules blindly)
            obj_start_state = str(updated.get("start_object_state") or "").strip().lower()
            obj_end_state = str(updated.get("end_object_state") or "").strip().lower()
            char_lock = "; ".join(
                f"{char_map[cid].name} ({char_map[cid].distinguishing_features})" for cid in c_ids
            )
            obj_lock = ""
            if obj_start_state != "gone" and o_ids:
                obj_lock = "; ".join(
                    f"{obj_map[oid].name} ({obj_map[oid].size}"
                    + (
                        f", state: {obj_start_state or 'present'} -> {obj_end_state or obj_start_state or 'present'}"
                        if (obj_start_state or obj_end_state)
                        else (f", {obj_map[oid].transformation_rules}" if phase in ("BUILD", "REVEAL") and obj_map[oid].transformation_rules else "")
                    )
                    + ")"
                    for oid in o_ids
                )

            # Remove video titles, meta-labels, and subscribe mentions from video prompts too
            story_title = handoff_model.story_title or ""
            start_pose = _sanitize_image_prompt_text(start_pose, story_title) or defaults["start_pose"]
            end_pose = _sanitize_image_prompt_text(end_pose, story_title) or defaults["end_pose"]
            clean_char_move = _sanitize_image_prompt_text(char_move, story_title)
            clean_dlg = re.sub(r"(?i)subscribe[^.।!]*[.।!]?", "", str(updated.get("dialogue_hindi") or "")).strip()

            lighting_env = _sanitize_image_prompt_text(str(updated.get("lighting_environment") or ""), story_title)
            parts = [
                f"Duration: {dur} seconds ({handoff_model.aspect_ratio} vertical).",
                f"Start Pose: {start_pose}.",
                f"Action starts in the first second (single unified moment): {clean_char_move or char_move}.",
            ]
            if char_lock:
                parts.append(f"Visible Characters: {char_lock}.")
            if obj_lock:
                parts.append(f"Object Physics ({obj_lock}): {obj_move}.")
            else:
                parts.append("Object State: No story object present in frame (character has no object).")

            mode = (audio_mode or "narrator").strip().lower()
            if mode == "character_voice":
                spk = str(updated.get("speaker") or "narrator").strip()
                emo = str(updated.get("emotion") or "expressive").strip()
                words = clean_dlg.split()
                if len(words) > 12:
                    clean_dlg = " ".join(words[:12])
                # Official Veo/Gemini guide: use colon format WITHOUT quotation marks to prevent text bubbles
                clean_dlg_no_quotes = clean_dlg.replace('"', "").replace("“", "").replace("”", "").strip()
                if clean_dlg_no_quotes and spk.lower() != "narrator":
                    audio_rule = (
                        f"{spk} ({emo}) says: {clean_dlg_no_quotes}. "
                        "mouth moves in sync with the Hindi dialogue, one speaker at a time"
                    )
                else:
                    audio_rule = "no speech, no voices, ambient sound only, mouth closed"
            else:
                audio_rule = "no speech, no voices, ambient sound only, mouth closed"

            if lighting_env:
                parts.append(f"Lighting & Mood: {lighting_env}.")
            parts.extend([
                f"Environment: {env_move}.",
                f"Camera (single move): {cam_move}.",
                f"Pacing: {pacing}.",
                f"End Pose: {end_pose}.",
                f"Transition: {trans}.",
                f"Audio & Lip Sync: {audio_rule}.",
                "Avoid: no text, no numbers, no percentages, no labels, no speech bubbles, no quote marks, no watermark, no subscribe button, no extra characters, no changed face, no frozen character.",
            ])

            video_prompt_str = " ".join(parts)
            if video_prompt_str in seen_video_prompts:
                shot_note = str(updated.get("camera_angle") or updated.get("title") or f"beat {order_idx}").strip()
                video_prompt_str = f"Scene {order_idx} ({shot_note}): {video_prompt_str}"
            seen_video_prompts.add(video_prompt_str)

            updated["start_pose"] = start_pose
            updated["end_pose"] = end_pose
            updated["camera_movement"] = cam_move
            updated["motion_pacing"] = pacing
            updated["video_prompt"] = video_prompt_str
            enriched.append(updated)

        return enriched, source


class QualityControlAgent(FinalQualityControlAgent):
    name = "quality_control_agent"

    def run_deterministic_qa(
        self, project: Project, scenes: list[Scene], assets: list[Asset], latest_export: ExportJob | None
    ) -> QaReportResponse:
        return run_project_qa(project, scenes, assets, latest_export)
