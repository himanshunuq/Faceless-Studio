"""Modular AI Agents backed by SharedGeminiService with deterministic fallbacks."""

from app.models import Asset, ExportJob, Project, Scene
from app.schemas import QaReportResponse
from app.services.providers.gemini_service import shared_gemini_service
from app.services.providers.text_providers import (
    build_script_prompt,
    build_storyboard_prompt,
    build_topic_prompt,
    fallback_script_payload,
    fallback_storyboard_scenes,
    fallback_topic_ideas,
)
from app.services.qa_checker import run_project_qa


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
        self, topic: str, language: str, tone: str, duration_seconds: int, custom_instructions: str = ""
    ) -> tuple[dict[str, str], str, str]:
        prompt = build_script_prompt(topic, language, tone, duration_seconds, custom_instructions)
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        if isinstance(parsed, dict) and parsed.get("script_text"):
            return parsed, "gemini", prompt
        return fallback_script_payload(topic, language), f"fallback ({status})", prompt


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
