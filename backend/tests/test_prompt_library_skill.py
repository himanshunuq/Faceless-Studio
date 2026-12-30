"""Unit tests for the curated Gyaankegolu Prompt Library Skill."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.main import app
from app.services.agents import ImagePromptAgent
from app.services.agents.prompt_library_skill import (
    ALLOWED_CATEGORIES,
    ATTRIBUTION_FOOTER,
    build_agent4_style_hint,
    extract_style_cues,
    infer_category,
    list_categories,
    recommend_prompts,
)


def test_only_relevant_categories_are_bundled() -> None:
    cats = list_categories()
    slugs = [c["slug"] for c in cats]
    assert set(slugs) == set(ALLOWED_CATEGORIES)
    assert all(c["count"] > 0 for c in cats)


def test_infer_category_routes_intent() -> None:
    assert infer_category("dramatic YouTube Shorts thumbnail cover") == "youtube-thumbnail"
    assert infer_category("science diagram infographic explaining galaxy") == "infographic-edu-visual"
    assert infer_category("3D cartoon character walking through forest story") == "comic-storyboard"
    assert infer_category("anything", mode="thumbnail") == "youtube-thumbnail"
    assert infer_category("anything", mode="edu") == "infographic-edu-visual"


def test_recommend_prompts_limits_and_includes_preview_images() -> None:
    matches = recommend_prompts("galaxy macro droplet", category="youtube-thumbnail", limit=3)
    assert 1 <= len(matches) <= 3
    for m in matches:
        assert m.preview_image_url.startswith("http")
        assert len(m.content) > 0

    clamped = recommend_prompts("story", limit=99)
    assert len(clamped) <= 5


def test_extract_style_cues_strips_urls_and_bounds_length() -> None:
    raw = (
        "Cinematic volumetric lighting, warm rim glow, macro lens, "
        "shallow depth of field, https://example.com/ignored [note], "
        '{argument name="art style" default="flat vector"}, person in the provided image, '
        "ultra detailed 3D render"
    )
    cues = extract_style_cues(raw, max_chars=120, prefer_3d=True)
    assert "http" not in cues
    assert "[note]" not in cues
    assert "{" not in cues and "}" not in cues
    assert "argument" not in cues.lower()
    assert "provided image" not in cues.lower()
    assert "flat vector" not in cues.lower()
    assert len(cues) <= 120
    assert "lighting" in cues.lower()


def test_build_agent4_style_hint_skips_placeholder_templates() -> None:
    hint = build_agent4_style_hint(
        "बिल्ली और चूहे का जन्मदिन Modern 3D educational explainer animation style"
    )
    cues = hint["style_cues"]
    assert "{" not in cues and "}" not in cues
    assert "argument" not in cues.lower()
    assert "provided image" not in cues.lower()
    assert "flat color" not in cues.lower()


def test_build_agent4_style_hint_returns_attribution() -> None:
    hint = build_agent4_style_hint("dramatic spotlight thumbnail")
    assert hint["attribution"] == ATTRIBUTION_FOOTER
    assert hint["category"] == "youtube-thumbnail"
    assert hint["preview_image_url"].startswith("http")
    assert len(hint["style_cues"]) > 0


def test_image_prompt_agent_accepts_optional_style_cues(monkeypatch) -> None:
    from app.services.agents import shared_gemini_service

    async def fake_none(agent_name: str, prompt: str):
        return None, "disabled"

    monkeypatch.setattr(shared_gemini_service, "generate_json", fake_none)
    agent = ImagePromptAgent()
    result, _ = asyncio.run(
        agent.refine(
            scene_title="Scene 1",
            visual_description="A curious tardigrade floating in deep space",
            character_desc="Tiny translucent water bear with cute eyes",
            visual_style="3D Pixar animation",
            style_cues="dramatic rim lighting, volumetric nebula glow",
        )
    )
    assert "dramatic rim lighting" in result["image_prompt"]
    assert "no text" in result["image_prompt"].lower()


def test_prompt_template_api_endpoints() -> None:
    client = TestClient(app)
    r_cats = client.get("/api/ai/prompt-templates/categories")
    assert r_cats.status_code == 200
    body_cats = r_cats.json()
    assert len(body_cats["categories"]) == 3
    assert body_cats["attribution"] == ATTRIBUTION_FOOTER

    r_search = client.get("/api/ai/prompt-templates?query=galaxy+thumbnail&limit=2")
    assert r_search.status_code == 200
    body = r_search.json()
    assert body["count"] <= 2
    assert body["attribution"] == ATTRIBUTION_FOOTER
    assert all(t["preview_image_url"].startswith("http") for t in body["templates"])


def test_enrich_storyboard_auto_applies_curated_style_cues(monkeypatch) -> None:
    from app.schemas import StoryCharacter, StoryHandoffPayload, StoryPhase, StructuredPhase
    from app.services.agents import shared_gemini_service

    async def fake_none(agent_name: str, prompt: str):
        return None, "disabled"

    monkeypatch.setattr(shared_gemini_service, "generate_json", fake_none)
    handoff = StoryHandoffPayload(
        story_title="Galaxy Cartoon Adventure",
        hook_line="Watch this tiny hero explore space!",
        seekh="Curiosity opens new worlds.",
        target_duration_seconds=36,
        language="en",
        aspect_ratio="9:16",
        characters=[
            StoryCharacter(
                character_id="hero",
                name="Golu",
                role="protagonist",
                personality="Curious and brave",
                visual_appearance="Cute small 3D explorer",
                distinguishing_features="Bright yellow scarf",
            )
        ],
        objects=[],
        phases=[
            StructuredPhase(
                phase_name=p,
                duration_seconds=6,
                narration="Test narration line.",
                visual_description="Golu floats near glowing stars",
                story_purpose="Advance the story",
            )
            for p in StoryPhase
        ],
    )
    scenes = [
        {
            "order_index": 1,
            "story_phase": "DECLARE",
            "visual_description": "Golu floats near glowing stars",
            "character_ids": ["hero"],
            "object_ids": [],
            "camera_angle": "Wide Shot",
            "lighting_environment": "Cosmic glow",
        }
    ]
    enriched, _ = asyncio.run(ImagePromptAgent().enrich_storyboard(scenes, handoff))
    prompt = enriched[0]["image_prompt"]
    assert "Visual mood & lighting:" in prompt
    assert "Golu: Cute small 3D explorer" in prompt
    assert "no text" in prompt.lower()


def test_agent4_neutralizes_copyrighted_names_and_dedupes_vertical_916() -> None:
    from app.services.agents import _sanitize_image_prompt_text
    from app.services.agents.script_intake import _infer_dynamic_visual_style

    cleaned = _sanitize_image_prompt_text(
        "कार्टून में तो Tom और Jerry रोज केक काटते हैं, Mickey Mouse aur Doraemon bhi"
    )
    assert "tom" not in cleaned.lower()
    assert "jerry" not in cleaned.lower()
    assert "original playful cartoon cat and mouse" in cleaned.lower()
    assert "mickey mouse" not in cleaned.lower()
    assert "doraemon" not in cleaned.lower()

    style = _infer_dynamic_visual_style(
        "बिल्ली और चूहे का जन्मदिन! Happy Birthday Celebration",
        content_type="educational_explainer",
    )
    assert "cartoon" in style.lower()
    assert "educational explainer" not in style.lower()
