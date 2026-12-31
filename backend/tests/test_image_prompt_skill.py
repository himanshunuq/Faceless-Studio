"""Unit tests for the Wick Production Edition Image-prompt skill."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.services.agents.image_prompt_skill import (
    CHANNEL_BLOCKS,
    build_character_sheet_prompt,
    build_poster_prompt,
    build_scene_image_prompt,
)


def test_gyaankegolu_poster_formula_matches_locked_block() -> None:
    res = build_poster_prompt(
        channel="gyaankegolu",
        surface="poster_9x16",
        pose_and_expression="pointing up amazed",
        topic_object="a tall electric pole with a stack of round ceramic insulator discs where thick cable meets metal frame",
        visual_effect="blue electric sparks around discs",
        poster_point="rain droplets on one side showing umbrella-like discs keeping underside dry",
    )
    prompt = res["prompt"]
    assert prompt.startswith("Vertical 9:16 ")
    assert CHANNEL_BLOCKS["gyaankegolu"].style_and_colors in prompt
    assert "no text, no watermark" in prompt
    assert "Same mascot as reference image: cheerful young Indian boy scientist in yellow hoodie with blue atom symbol, dark navy pants, white sneakers" in prompt
    assert "pointing up amazed" in prompt
    assert "\n" not in prompt
    assert all(item["passed"] for item in res["qc_checklist"])


def test_tuntuntoli_scene_and_character_sheet_prompts() -> None:
    scene = build_scene_image_prompt(
        channel="tuntuntoli",
        pose_and_expression="laughing with hands up",
        topic_object="wooden village kitchen counter with steaming brass pot",
        visual_effect="gentle steam wisps",
        scene_action="stirring spicy curry cheerfully",
        costume_state="chef hat and red apron from Episode 2 scene 3",
    )
    assert "Same characters as reference image:" in scene["prompt"]
    assert "Bhains Mausi" in scene["prompt"]
    assert "chef hat and red apron" in scene["prompt"]

    sheet = build_character_sheet_prompt(channel="gyaankegolu")
    assert sheet["prompt"].startswith("Character reference sheet, vertical composition:")
    assert "No text, no watermark, no logo, no extra characters." in sheet["prompt"]


def test_image_prompt_api_endpoints() -> None:
    client = TestClient(app)
    r_ch = client.get("/api/ai/image-prompt/channels")
    assert r_ch.status_code == 200
    assert len(r_ch.json()["channels"]) == 2

    r_build = client.post(
        "/api/ai/image-prompt/build",
        json={
            "channel": "gyaankegolu",
            "surface": "poster_9x16",
            "pose_and_expression": "holding the object shocked",
            "topic_object": "tiny translucent tardigrade floating near glowing water drop",
            "visual_effect": "soft blue glowing particles",
            "poster_point": "water droplet magnifying the creature",
        },
    )
    assert r_build.status_code == 200
    assert "Vertical 9:16" in r_build.json()["prompt"]
