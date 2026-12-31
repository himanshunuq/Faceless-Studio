"""Poster, Thumbnail, Character Sheet & Scene Image Prompt Skill (Wick Production Edition).

Implements the exact fixed-slot formula so every Gyaankegolu and TunTunToli visual
looks like it belongs to the same channel:

  [Size] + [Style] + [Channel colors] + [No text, no watermark]
  + [Same character as reference image + locked character description]
  + [Pose and expression] + [Topic object in plain exact words]
  + [One visual effect] + [One video point shown in the poster]
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any, Literal

SurfaceType = Literal["poster_9x16", "banner_16x9", "profile_square", "character_sheet", "scene_9x16"]

SIZE_SLOTS: dict[str, str] = {
    "poster_9x16": "Vertical 9:16",
    "scene_9x16": "Vertical 9:16",
    "banner_16x9": "Wide 16:9 banner composition",
    "profile_square": "Square composition, character face centered",
    "character_sheet": "Character reference sheet, vertical composition",
}


@dataclass(frozen=True)
class LockedChannelBlock:
    channel_id: str
    display_name: str
    style_and_colors: str
    reference_prefix: str
    character_description: str
    sheet_background_color: str
    thumbnail_text_rule: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


CHANNEL_BLOCKS: dict[str, LockedChannelBlock] = {
    "gyaankegolu": LockedChannelBlock(
        channel_id="gyaankegolu",
        display_name="Gyaankegolu (Science Explainer)",
        style_and_colors="premium 3D cinematic cartoon poster, dark navy electric blue yellow and white",
        reference_prefix="Same mascot as reference image",
        character_description=(
            "cheerful young Indian boy scientist in yellow hoodie with blue atom symbol, "
            "dark navy pants, white sneakers"
        ),
        sheet_background_color="dark navy electric blue",
        thumbnail_text_rule="Max 3-5 big words, yellow on dark navy, proofread character by character.",
    ),
    "tuntuntoli": LockedChannelBlock(
        channel_id="tuntuntoli",
        display_name="TunTunToli (Family Cartoon)",
        style_and_colors="premium cinematic 3D cartoon poster, colorful Indian village, warm daylight",
        reference_prefix="Same characters as reference image",
        character_description=(
            "Bhains Mausi, funny black cartoon buffalo with big expressive eyes, black sunglasses, "
            "red ribbon and shiny necklace; Tuntun, small cheerful Indian village boy in yellow kurta; "
            "Toli, one brown dog with orange and white cats"
        ),
        sheet_background_color="warm sunlit Indian village courtyard",
        thumbnail_text_rule="Max 3-5 big words, pure Hindi from Episode 4 onward (no Bhojpuri).",
    ),
}


def get_channel_block(channel: str = "gyaankegolu") -> LockedChannelBlock:
    key = (channel or "gyaankegolu").strip().lower()
    if key not in CHANNEL_BLOCKS:
        return CHANNEL_BLOCKS["gyaankegolu"]
    return CHANNEL_BLOCKS[key]


def _clean_slot(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).strip(" .;,")


def build_poster_prompt(
    *,
    channel: str = "gyaankegolu",
    surface: SurfaceType = "poster_9x16",
    pose_and_expression: str,
    topic_object: str,
    visual_effect: str,
    poster_point: str,
    allow_text: str = "",
    extra_accessories: str = "",
) -> dict[str, Any]:
    """Build a locked-formula poster/thumbnail/banner/profile prompt ready to copy-paste."""
    block = get_channel_block(channel)
    size_phrase = SIZE_SLOTS.get(surface, SIZE_SLOTS["poster_9x16"])
    pose = _clean_slot(pose_and_expression) or "pointing up amazed with wide curious eyes"
    obj = _clean_slot(topic_object) or "main subject object shown clearly in frame"
    fx = _clean_slot(visual_effect) or "glowing particles"
    point = _clean_slot(poster_point) or "a clear surprising visual detail opening curiosity"
    acc = _clean_slot(extra_accessories)

    text_clause = (
        f'large clean bold title reading "{_clean_slot(allow_text)}", no watermark'
        if _clean_slot(allow_text)
        else "no text, no watermark"
    )
    char_desc = f"{block.character_description}, {acc}" if acc else block.character_description

    prompt = (
        f"{size_phrase} {block.style_and_colors}, {text_clause}. "
        f"{block.reference_prefix}: {char_desc}, {pose} at {obj}, {fx}, {point}."
    )
    qc = [
        {"label": "Size slot matches surface", "passed": prompt.startswith(size_phrase)},
        {"label": "Locked style & colors present", "passed": block.style_and_colors in prompt},
        {"label": "Reference image anchor included", "passed": block.reference_prefix in prompt},
        {"label": "No watermark guard included", "passed": "no watermark" in prompt.lower()},
        {"label": "No text guard (or explicit 3-5 words)", "passed": ("no text" in prompt.lower()) or (len(_clean_slot(allow_text).split()) <= 5)},
        {"label": "Single self-contained paragraph", "passed": "\n" not in prompt},
    ]
    return {
        "channel": block.channel_id,
        "surface": surface,
        "prompt": prompt,
        "thumbnail_text_rule": block.thumbnail_text_rule,
        "qc_checklist": qc,
        "reminder": "Attach the locked channel character reference sheet to every generation.",
    }


def build_character_sheet_prompt(
    *,
    channel: str = "gyaankegolu",
    character_description: str = "",
    background_color: str = "",
    multiple_characters: bool = False,
) -> dict[str, Any]:
    """Build the canonical character reference sheet prompt before generating posters."""
    block = get_channel_block(channel)
    desc = _clean_slot(character_description) or block.character_description
    bg = _clean_slot(background_color) or block.sheet_background_color
    lead = (
        "consistent premium 3D cinematic cartoon characters"
        if multiple_characters
        else "one consistent premium 3D cinematic cartoon mascot"
    )
    prompt = (
        f"Character reference sheet, vertical composition: {lead} — {desc}. "
        f"Front view, three-quarter view and excited close-up expression of the same character(s) "
        f"on a {bg} background with glowing particles. No text, no watermark, no logo, no extra characters."
    )
    return {
        "channel": block.channel_id,
        "surface": "character_sheet",
        "prompt": prompt,
        "reminder": "Inspect this sheet by eye before using it; regenerate the sheet if any clothing or accessory drifts.",
    }


def build_scene_image_prompt(
    *,
    channel: str = "gyaankegolu",
    pose_and_expression: str,
    topic_object: str,
    visual_effect: str,
    scene_action: str,
    costume_state: str = "",
) -> dict[str, Any]:
    """Build a locked-formula scene image prompt (replaces poster hook with exact scene action)."""
    return build_poster_prompt(
        channel=channel,
        surface="scene_9x16",
        pose_and_expression=pose_and_expression,
        topic_object=topic_object,
        visual_effect=visual_effect,
        poster_point=scene_action,
        extra_accessories=costume_state,
    )
