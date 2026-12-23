"""Modular AI Agents backed by SharedGeminiService with deterministic fallbacks."""

import logging
from pydantic import BaseModel, Field, ValidationError

from app.models import Asset, ExportJob, Project, Scene
from app.schemas import QaReportResponse
from app.services.providers.gemini_service import shared_gemini_service
from app.services.providers.text_providers import (
    build_script_prompt,
    build_storyboard_prompt,
    build_topic_prompt,
    fallback_script_payload,
    fallback_story_script_payload,
    fallback_storyboard_scenes,
    fallback_topic_ideas,
)
from app.services.qa_checker import run_project_qa

logger = logging.getLogger(__name__)


class GeneratedScriptSchema(BaseModel):
    script_text: str = Field(..., min_length=40)
    seo_title: str = Field(..., min_length=5)
    seo_description: str = Field(..., min_length=10)
    hashtags: str = Field(..., min_length=3)
    tags: str = ""


def _normalize_script_text(raw_script: object, phases_obj: object = None) -> str:
    """Normalize string, dict of phases, or list of phase objects into labeled script text."""
    candidate = raw_script if raw_script is not None else phases_obj
    if isinstance(candidate, str):
        return candidate.strip()
    if isinstance(candidate, dict):
        lines = []
        for key, val in candidate.items():
            tag = str(key).upper().strip()
            lines.append(f"[{tag}] {str(val).strip()}")
        return "\n".join(lines).strip()
    if isinstance(candidate, list):
        lines = []
        for item in candidate:
            if isinstance(item, dict):
                phase = str(item.get("phase") or item.get("story_phase") or item.get("name") or "").upper().strip()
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


class ContentScriptAgent:
    name = "content_script_agent"

    async def run(
        self,
        topic: str | dict,
        language: str,
        tone: str,
        duration_seconds: int,
        custom_instructions: str = "",
    ) -> tuple[dict[str, str], str, str]:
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
            normalized = {
                "script_text": _normalize_script_text(parsed.get("script_text"), parsed.get("phases")),
                "seo_title": str(parsed.get("seo_title") or parsed.get("title") or "").strip(),
                "seo_description": str(parsed.get("seo_description") or parsed.get("description") or "").strip(),
                "hashtags": _normalize_hashtags_field(parsed.get("hashtags")),
                "tags": _normalize_tag_field(parsed.get("tags")),
            }
            try:
                validated = GeneratedScriptSchema.model_validate(normalized)
                return validated.model_dump(), "gemini", prompt
            except ValidationError as exc:
                reason = f"validation_error: {exc.errors()[0]['loc']} - {exc.errors()[0]['msg']}"
                logger.warning("ContentScriptAgent validation failed: %s", reason)
                status = reason
        else:
            logger.warning("ContentScriptAgent non-dict response (%s)", status)

        if topic_title or topic_angle:
            return (
                fallback_story_script_payload(topic_title or hook_question, hook_question, topic_angle, language),
                f"fallback ({status})",
                prompt,
            )
        return fallback_script_payload(hook_question, language), f"fallback ({status})", prompt


class ScenePlanningAgent:
    name = "scene_planning_agent"

    async def run(
        self, topic: str, script_text: str, character_desc: str, visual_style: str, scene_count: int
    ) -> tuple[list[dict], str, str]:
        prompt = build_storyboard_prompt(topic, script_text, character_desc, visual_style, scene_count)
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, list) and parsed:
            return parsed[:scene_count], "gemini", prompt
        return (
            fallback_storyboard_scenes(topic, script_text, character_desc, visual_style, scene_count),
            f"fallback ({status})",
            prompt,
        )


class ImagePromptAgent:
    name = "image_prompt_agent"

    async def refine(self, scene_title: str, visual_description: str, character_desc: str, visual_style: str) -> tuple[dict[str, str], str]:
        prompt = (
            f"Refine an image-generation prompt (Meta AI / Muse AI) for scene '{scene_title}'.\n"
            f"Visual: {visual_description}\nCharacter: {character_desc}\nStyle: {visual_style}\n"
            "Return JSON with keys: image_prompt, negative_prompt, camera_angle, lighting_environment."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and parsed.get("image_prompt"):
            return parsed, "gemini"
        return (
            {
                "image_prompt": f"{visual_style}, {character_desc}, {visual_description}, vertical 9:16, no text",
                "negative_prompt": "text, watermark, blurry, low resolution",
                "camera_angle": "Dramatic close-up, 9:16 vertical",
                "lighting_environment": "Volumetric studio lighting",
            },
            f"fallback ({status})",
        )


class AnimationPromptAgent:
    name = "animation_prompt_agent"

    async def refine(self, scene_title: str, image_prompt: str, duration_seconds: int = 5) -> tuple[dict[str, str], str]:
        prompt = (
            f"Generate an image-to-video motion prompt (Google Flow / Veo) for '{scene_title}' ({duration_seconds}s).\n"
            f"Base image: {image_prompt}\nReturn JSON with key: video_prompt."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and parsed.get("video_prompt"):
            return parsed, "gemini"
        return (
            {"video_prompt": f"Smooth cinematic push-in with subtle particle motion, {duration_seconds} seconds"},
            f"fallback ({status})",
        )


class QualityControlAgent:
    name = "quality_control_agent"

    def run_deterministic_qa(
        self, project: Project, scenes: list[Scene], assets: list[Asset], latest_export: ExportJob | None
    ) -> QaReportResponse:
        return run_project_qa(project, scenes, assets, latest_export)
