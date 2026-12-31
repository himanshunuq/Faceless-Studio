"""Milestone 2 Agents for Gyaankegolu AI Cartoon Music Video Studio.

Implements three independent agents:
  - CharacterDesignerAgent  -> characters/character_manifest.json
  - CreativeDirectorAgent   -> storyboard/storyboard.json
  - ScenePromptAgent        -> prompts/scene_prompts.json

Strict rules:
  - Original characters ONLY (never copyrighted brands, logos, or game assets).
  - Scene count & durations derive dynamically from real MusicAnalysis sections
    (never assumes 60s or a fixed number of scenes).
  - Verbatim user lyrics are preserved exactly across vocal sections.
  - Never fakes generated reference images (`reference_image_path=""` until Milestone 3).
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.music_video.schemas import (
    CharacterDesign,
    CharacterManifest,
    MusicAnalysis,
    MusicProjectMeta,
    ScenePromptItem,
    ScenePromptsPack,
    SectionType,
    Storyboard,
    StoryboardScene,
)
from app.services.agents import _sanitize_image_prompt_text
from app.services.agents.prompt_library_skill import build_agent4_style_hint
from app.services.providers.gemini_service import shared_gemini_service

_BASE_NEGATIVE_PROMPT = (
    "no humans, no human faces, no people, no text, no subtitles, no captions, no lyrics overlay, "
    "no watermark, no logo, no copyrighted characters, no recognizable brand logos, no blurry faces, "
    "no deformed paws, no extra limbs, no inconsistent clothing, no color drift, "
    "no duplicate characters, no cropped heads, no low resolution"
)


_DISTINCT_ENVIRONMENTS: tuple[str, ...] = (
    "Colorful sunlit festive street bazaar with marigold garlands, hanging brass bells, and floating paper flags",
    "Vibrant pastel rooftop terrace at golden hour with string lights, fluttering dupattas, and colorful kites overhead",
    "Lively decorated village courtyard stage with swirling marigold petals and warm spotlights",
    "Glowing twilight carnival promenade with warm bokeh bulbs, wet cobblestone reflections, and lanterns",
    "Bougainvillea-draped colonial balcony overlooking a sunset town with drifting golden dust motes",
    "Golden mustard-flower field swaying in warm breeze with volumetric sunbeams piercing low mist",
    "Rain-slicked festive alley reflecting colorful neon and warm lantern lights with soft ripples",
    "Mirror-lake wooden rowboat at twilight with live sky reflections, floating diyas, and golden fireflies",
    "Sparkling bangle bazaar glowing with jewel-toned glass displays, warm rim light, and floating petals",
    "Cozy sunset chai tapri street corner with warm tungsten bulbs, rising steam wisps, and cheerful bunting",
    "Flower market bursting with vibrant roses and marigolds, drifting pollen particles, and crisp morning shadows",
    "Grand stone riverside boulevard at dusk with arched lanterns, gentle mist over water, and fireworks in the distance",
)

_DISTINCT_CAMERA_ANGLES: tuple[str, ...] = (
    "Wide establishing low-angle hero shot",
    "Dynamic medium two-shot",
    "Expressive extreme close-up reaction shot",
    "Playful Dutch-angle beat-drop shot",
    "High-angle swirling crane orbit shot",
    "Energetic side-tracking sprint shot",
    "Hero three-quarter waist-up shot",
    "Sweeping aerial pull-back reveal shot",
)

_DISTINCT_CAMERA_MOVES: tuple[str, ...] = (
    "smooth rhythmic dolly push-in synced to beat",
    "fast lateral tracking glide following the footwork",
    "playful subtle arc orbit around lead dancers",
    "upbeat crane pull-back revealing festive lights and particles",
    "dynamic gentle tilt-up from stepping paws to grinning faces",
    "breezy whip-pan transition sweep across colorful garlands",
)

_CINEMA_FINISH_LAYERS: tuple[str, ...] = (
    "volumetric golden god-rays through soft atmospheric mist, fluttering marigold petals, cool teal shadows and warm golden filmic color grading",
    "wet-stone specular reflections, drifting fireflies and glowing lanterns, soft directional rim shadows, crisp filmic contrast",
    "multi-layer sparkling confetti and golden bokeh particles, gentle haze backlighting, rich vibrant ACES-style color grading",
    "reflective water surface highlights, rising warm spark particles, soft diffused key shadow, balanced warm-vs-cool cinema grading",
)


_DISTINCT_CHOREO_ROTATION: tuple[str, ...] = (
    "playful call-and-response duet: hero hops back shrugging apologetically with paws out while co-star taps foot and waves paw cheekily, then both laugh and swap spots",
    "graceful mirror-image groove: co-star twirls in a smooth arc with fluttering festive ribbons while hero mirrors every arm wave in sync, ears bobbing on beat",
    "energetic side-by-side bounce party: upbeat rhythmic knee-lifts and overhead paw claps, joyful hops kicking up colorful marigold petals and sparkling confetti",
    "smooth gliding footwork toward center frame: playful side-slide step, dramatic freeze pose with bright grins, ending in a happy synchronized twirl and dual wave",
    "circle-dance around glowing lanterns: lively alternating spins with tail swooshes, clapping pauses on the off-beat, cheerful head-tilts and wink",
    "dynamic step-touch groove: rhythmic shoulder-shimmies facing each other, playful pretend-tug on festive scarf ends, synchronized joyful jump at the climax",
    "breezy promenade strut: upbeat walking bounce side-by-side down the lane, spinning under fluttering paper flags, big expressive smiles to the camera",
    "celebratory finale showcase: staggered alternating dance poses, rapid happy tail wags, playful high-five paw-bump, warm smiling bow under gentle golden confetti",
)


def _derive_lyric_body_movement(
    lyric_lines: list[str],
    section_type: SectionType,
    bpm: float,
    scene_index: int = 0,
) -> str:
    """Derive expressive, DISTINCT anthropomorphic animal body movement synced to lyrics & beat."""
    joined = " ".join(lyric_lines or []).lower()
    moves: list[str] = []
    if any(k in joined for k in ("sorry", "सॉरी")):
        moves.append("cute apologetic paw-press together, drooping ears popping back up, sheepish head-tilt and playful sorry bounce")
    if any(k in joined for k in ("नैन", "कजरारी", "eye", "eyes", "बंबारी")):
        moves.append("dramatic blink, mischievous ear twitch, playful glance over shoulder with sparkling eyes")
    if any(k in joined for k in ("कमर", "लपकेला", "सवारी", "dance", "नाच")):
        moves.append("rhythmic tail wag, bouncy hip sway, crisp synchronized paw-steps, joyful mid-shot spin")
    if any(k in joined for k in ("जान", "दिल", "दीवाना", "diwana")):
        moves.append("paw placed dramatically over chest, exaggerated comic swoon step, fast happy tail thump")
    if any(k in joined for k in ("स्वीटी", "कोयल", "बोल", "sweet")):
        moves.append("cheerful head-bob on beat, expressive lip-singing pose, rhythmic paw claps")
    if any(k in joined for k in ("ना ना", "अँगुरी", "शरमा", "चबा")):
        moves.append("cheeky side-to-side paw wave, coy shy head turn, playful little hop backward")
    if any(k in joined for k in ("जादू", "चुम्बक", "खींच")):
        moves.append("magnetic gliding slide-step toward co-star, swirling paw flourish, wide surprised grin")
    if any(k in joined for k in ("कम हियर", "come here", "डियर")):
        moves.append("beckoning paw wave, energetic leap into center frame, triumphant finale spin and dual wink")

    if moves:
        return "; ".join(moves[:3]) + f" (synced to {bpm:.0f} BPM beat)"
    if section_type == SectionType.INTRO:
        return "dramatic playful entrance hop, ears perking up, cheeky wink and slow paw-wave"
    if section_type == SectionType.OUTRO:
        return "warm smiling wave with both paws, joyful gentle bounce, slow golden confetti fall"
    return _DISTINCT_CHOREO_ROTATION[scene_index % len(_DISTINCT_CHOREO_ROTATION)] + f" ({bpm:.0f} BPM)"


_IP_SAFE_STYLE_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    (r"\bpixar[- ]?(?:inspired|style)?\b", "stylized 3D animated"),
    (r"\bdisney[- ]?(?:inspired|style)?\b", "vibrant 3D animated"),
    (r"\bdreamworks[- ]?(?:inspired|style)?\b", "cinematic 3D animated"),
    (r"\bghibli[- ]?(?:inspired|style)?\b", "hand-crafted animated"),
    (r"\b(?:zootopia|illumination|marvel|nickelodeon|cartoon network)\b", "original animated"),
)


def _make_ip_safe(text: str) -> str:
    """Remove studio/franchise words that trigger Gemini third-party content filters."""
    out = _sanitize_image_prompt_text(text)
    for pat, repl in _IP_SAFE_STYLE_REPLACEMENTS:
        out = re.sub(pat, repl, out, flags=re.IGNORECASE)
    return re.sub(r"\s{2,}", " ", out).strip()


def _clean_text_field(val: object) -> str:
    """Flatten dicts/lists returned by Gemini cleanly so Python braces never leak into prompts."""
    if isinstance(val, dict):
        return ", ".join(f"{k} {v}" for k, v in val.items() if str(v).strip())
    if isinstance(val, list):
        return ", ".join(_clean_text_field(x) for x in val if _clean_text_field(x))
    return str(val or "").strip()


def _split_lyrics_lines(lyrics_raw: str) -> list[str]:
    return [ln.strip() for ln in (lyrics_raw or "").splitlines() if ln.strip()]


def _distribute_lyrics_to_sections(
    lyric_lines: list[str],
    vocal_section_indices: list[int],
) -> dict[int, list[str]]:
    """Evenly assign verbatim user lyric lines across vocal sections in order."""
    mapping: dict[int, list[str]] = {i: [] for i in vocal_section_indices}
    if not lyric_lines or not vocal_section_indices:
        return mapping
    n_sec = len(vocal_section_indices)
    n_lines = len(lyric_lines)
    for i, line in enumerate(lyric_lines):
        bucket = min(n_sec - 1, int(i * n_sec / max(1, n_lines)))
        mapping[vocal_section_indices[bucket]].append(line)
    return mapping


def _fallback_characters(project: MusicProjectMeta) -> list[CharacterDesign]:
    style = _make_ip_safe(project.visual_style)
    return [
        CharacterDesign(
            character_id="lead_hero",
            name="Golu Pup",
            role="Lead male anthropomorphic animal dancer",
            visual_appearance="Original cute anthropomorphic 3D cartoon golden-brown puppy walking upright, floppy ears, curly wagging tail, big expressive brown eyes, cheerful grin (NO human)",
            facial_features="Warm expressive brown eyes, bouncy floppy ears, cute dark button nose, joyful smile",
            body_proportions="Stylized 3D animated bipedal animal proportions, agile dancer build, wagging tail for expressive movement",
            clothing_lock="Teal embroidered sleeveless festive vest over crisp white tee, indigo jogger pants, bright yellow high-top sneakers",
            colors_lock="warm golden-brown fur, teal #0F766E, crisp white, indigo, bright yellow accents",
            personality_energy="Charming, upbeat, playful goofy dance energy",
            reference_image_prompt=(
                f"{style}, character reference sheet showing front view, side profile, and 3 animal dance expressions "
                "(laughing, apologetic oops-sorry pose with paws together, winking) on clean neutral studio background. "
                "Original anthropomorphic 3D cartoon golden-brown puppy (NOT human), floppy ears, curly tail, "
                "teal embroidered sleeveless festive vest, white tee, indigo joggers, yellow sneakers. "
                f"{_BASE_NEGATIVE_PROMPT}"
            ),
            reference_image_path="",
        ),
        CharacterDesign(
            character_id="lead_heroine",
            name="Chinki Squirrel",
            role="Lead female anthropomorphic animal dancer & playful co-star",
            visual_appearance="Original cute anthropomorphic 3D cartoon cheerful brown-and-cream squirrel walking upright, big fluffy striped tail, tiny marigold flower near ear, sparkling dark eyes (NO human)",
            facial_features="Sparkling expressive eyes, rosy cheeks, cheeky teasing smile, cute tiny nose, lively perked ears",
            body_proportions="Stylized 3D animated bipedal animal proportions, graceful energetic dancer posture, big expressive fluffy tail",
            clothing_lock="Vibrant coral-pink Indo-western festive top with gold trim, flowy royal-blue pleated skirt, white mini juttis, tiny gold hoop ear-cuff",
            colors_lock="warm brown-and-cream fur, coral-pink #EC4899, royal blue #1D4ED8, warm gold accents",
            personality_energy="Confident, witty, teasing smile, graceful tail-swishing dance moves",
            reference_image_prompt=(
                f"{style}, character reference sheet showing front view, side profile, and 3 animal dance expressions "
                "(playful tease, laughing, cheeky paw-wave) on clean neutral studio background. "
                "Original anthropomorphic 3D cartoon squirrel (NOT human), big fluffy tail, marigold flower by ear, "
                "coral-pink Indo-western top with gold trim, royal-blue pleated skirt, gold hoop. "
                f"{_BASE_NEGATIVE_PROMPT}"
            ),
            reference_image_path="",
        ),
    ]


class CharacterDesignerAgent:
    """Agent 3 (Music Video): Designs consistent original 3D cartoon ANIMAL lead characters."""

    name = "mv_character_designer_agent"

    async def design(
        self,
        *,
        project: MusicProjectMeta,
        analysis: MusicAnalysis,
    ) -> CharacterManifest:
        prompt = (
            "Design 2 original, non-copyrighted lead 3D cartoon ANTHROPOMORPHIC ANIMAL characters "
            "(walking upright, wearing festive outfits — e.g. fox, cat, bunny, puppy, panda, monkey, squirrel) "
            "for an upbeat music video.\n"
            f"Song: {project.song_name}\n"
            f"Language: {project.language}\n"
            f"Visual Style: {project.visual_style}\n"
            f"Tempo: {analysis.bpm} BPM, Duration: {analysis.duration_seconds}s\n"
            f"Lyrics Snippet:\n{(project.lyrics_raw or '')[:800]}\n\n"
            "STRICT RULES:\n"
            "- ANIMALS ONLY — strictly NO human characters!\n"
            "- 100% ORIGINAL & IP-SAFE: NEVER pair a fox + bunny (triggers Zootopia filter), cat + mouse (Tom & Jerry), or any famous movie/studio duo!\n"
            "- Prefer safe original duos like: golden puppy + cheerful squirrel, colorful peacock + baby deer, red panda + otter, or baby elephant + parrot.\n"
            "- NEVER use studio names (Disney, Pixar, DreamWorks, Ghibli, Zootopia) or copyrighted names.\n"
            "- Lock fixed fur colors, ears/tail, clothing, and body proportions so every scene matches.\n"
            "Return strict JSON with key 'characters' (array of 2 objects), each having: "
            "character_id, name, role, visual_appearance, facial_features, body_proportions, "
            "clothing_lock, colors_lock, personality_energy."
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        chars: list[CharacterDesign] = []
        provider_used = f"fallback ({status})"

        if isinstance(parsed, dict) and isinstance(parsed.get("characters"), list) and parsed["characters"]:
            for idx, item in enumerate(parsed["characters"][:3], start=1):
                if not isinstance(item, dict):
                    continue
                cid = re.sub(r"[^a-z0-9_]+", "_", str(item.get("character_id") or f"char_{idx}").lower()).strip("_") or f"char_{idx}"
                name = _sanitize_image_prompt_text(str(item.get("name") or f"Character {idx}"))
                app_txt = _sanitize_image_prompt_text(_clean_text_field(item.get("visual_appearance")))
                face_txt = _sanitize_image_prompt_text(_clean_text_field(item.get("facial_features")))
                prop_txt = _sanitize_image_prompt_text(_clean_text_field(item.get("body_proportions")))
                cloth_txt = _sanitize_image_prompt_text(_clean_text_field(item.get("clothing_lock")))
                color_txt = _sanitize_image_prompt_text(_clean_text_field(item.get("colors_lock")))
                ref_prompt = (
                    f"{project.visual_style}, character reference sheet showing front view, side profile, "
                    f"and 3 expressive poses on clean neutral studio background. "
                    f"{name}: {app_txt}. Face: {face_txt}. Proportions: {prop_txt}. "
                    f"Fixed outfit: {cloth_txt}. Palette: {color_txt}. {_BASE_NEGATIVE_PROMPT}"
                )
                chars.append(
                    CharacterDesign(
                        character_id=cid,
                        name=name,
                        role=str(item.get("role") or "lead dancer"),
                        visual_appearance=app_txt,
                        facial_features=face_txt,
                        body_proportions=prop_txt,
                        clothing_lock=cloth_txt,
                        colors_lock=color_txt,
                        personality_energy=str(item.get("personality_energy") or ""),
                        reference_image_prompt=ref_prompt,
                        reference_image_path="",
                    )
                )
            if chars:
                provider_used = "gemini"

        if not chars:
            chars = _fallback_characters(project)

        return CharacterManifest(
            project_slug=project.project_slug,
            song_name=project.song_name,
            visual_style=project.visual_style,
            original_characters_only=True,
            characters=chars,
            provider_used=provider_used,
        )


def _split_section_into_clip_windows(
    start_s: float,
    end_s: float,
    max_clip_seconds: float = 10.0,
) -> list[tuple[float, float]]:
    """Split a musical section into Gemini-matched clip windows (default 10s) matching real audio timing."""
    dur = end_s - start_s
    if dur <= max_clip_seconds:
        return [(round(start_s, 2), round(end_s, 2))]
    n_clips = max(2, int(round(dur / max_clip_seconds)))
    step = dur / n_clips
    windows: list[tuple[float, float]] = []
    for i in range(n_clips):
        w_start = round(start_s + i * step, 2)
        w_end = round(end_s if i == n_clips - 1 else start_s + (i + 1) * step, 2)
        windows.append((w_start, w_end))
    return windows


class CreativeDirectorAgent:
    """Agent 2 (Music Video): Turns lyrics + real audio sections into a cohesive storyboard."""

    name = "mv_creative_director_agent"

    async def plan_storyboard(
        self,
        *,
        project: MusicProjectMeta,
        analysis: MusicAnalysis,
        characters: CharacterManifest,
        max_clip_seconds: float = 10.0,
    ) -> Storyboard:
        char_ids = [c.character_id for c in characters.characters]
        lyric_lines = _split_lyrics_lines(project.lyrics_raw)
        vocal_indices = [i for i, s in enumerate(analysis.sections) if s.has_vocals]
        if not vocal_indices and analysis.sections:
            vocal_indices = list(range(len(analysis.sections)))
        lyric_map = _distribute_lyrics_to_sections(lyric_lines, vocal_indices)

        # Build timing-locked scene skeletons from real musical sections
        skeletons: list[dict[str, Any]] = []
        s_num = 1
        for sec_idx, sec in enumerate(analysis.sections):
            windows = _split_section_into_clip_windows(
                sec.start_seconds, sec.end_seconds, max_clip_seconds=max_clip_seconds
            )
            sec_lyrics = lyric_map.get(sec_idx, [])
            for w_idx, (ws, we) in enumerate(windows):
                # Sub-slice section lyrics across clips in the section
                assigned: list[str] = []
                if sec_lyrics:
                    for li, line in enumerate(sec_lyrics):
                        target_w = min(len(windows) - 1, int(li * len(windows) / max(1, len(sec_lyrics))))
                        if target_w == w_idx:
                            assigned.append(line)
                skeletons.append(
                    {
                        "scene_id": f"scene_{s_num:02d}",
                        "scene_number": s_num,
                        "section_id": sec.section_id,
                        "section_label": sec.label,
                        "section_type": sec.section_type.value,
                        "start_seconds": ws,
                        "end_seconds": we,
                        "duration_seconds": round(we - ws, 2),
                        "energy": sec.avg_energy,
                        "lyric_lines": assigned,
                    }
                )
                s_num += 1

        prompt = (
            "You are a Creative Director for a colorful cinematic 3D cartoon music video.\n"
            f"Song: {project.song_name} ({project.language}), {analysis.bpm} BPM, {analysis.duration_seconds}s.\n"
            f"Visual Style: {project.visual_style}\n"
            f"Characters: {json.dumps([{'id': c.character_id, 'name': c.name, 'role': c.role} for c in characters.characters], ensure_ascii=False)}\n"
            f"Locked Timing Scenes ({len(skeletons)} total):\n"
            f"{json.dumps(skeletons, ensure_ascii=False)[:4500]}\n\n"
            "STRICT RULES:\n"
            "- Keep exact scene_number, start_seconds, end_seconds, and NEVER alter lyric_lines.\n"
            "- Characters are anthropomorphic 3D cartoon ANIMALS ONLY (NO humans!).\n"
            "- Choreograph SPECIFIC animal body movements matching the lyrics (ear twitches, tail wags, paw-press 'sorry' poses, bouncy footwork, hip sways, hops, spins, expressive eyes).\n"
            "- Use original playful locations (festive street fair, colorful rooftop terrace, marigold courtyard, glowing night stage).\n"
            "Return strict JSON with keys:\n"
            "- mood_summary (string)\n"
            "- visual_story_arc (string)\n"
            "- scenes (array of objects matching scene_number with keys: scene_number, mood, visual_description, dance_or_action, environment, character_ids)"
        )
        parsed, status = await shared_gemini_service.generate_json(self.name, prompt)
        by_num: dict[int, dict[str, Any]] = {}
        mood_summary = f"Upbeat, colorful, playful romantic energy at {analysis.bpm} BPM"
        visual_arc = (
            "Starts with a cheeky festive street-fair hook, escalates into high-energy group dance "
            "choruses across vibrant marigold courtyards and neon rooftop stages, and ends with a "
            "joyful sunset confetti celebration."
        )
        provider_used = f"fallback ({status})"

        if isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list) and parsed["scenes"]:
            mood_summary = str(parsed.get("mood_summary") or mood_summary).strip()
            visual_arc = str(parsed.get("visual_story_arc") or visual_arc).strip()
            for item in parsed["scenes"]:
                if isinstance(item, dict) and item.get("scene_number") is not None:
                    by_num[int(item["scene_number"])] = item
            if by_num:
                provider_used = "gemini"

        scenes: list[StoryboardScene] = []
        for idx, sk in enumerate(skeletons):
            ai = by_num.get(sk["scene_number"], {})
            stype = SectionType(sk["section_type"])
            default_action = _derive_lyric_body_movement(sk["lyric_lines"], stype, analysis.bpm, scene_index=idx)
            default_env = _DISTINCT_ENVIRONMENTS[idx % len(_DISTINCT_ENVIRONMENTS)]
            default_vis = (
                f"{characters.characters[0].name} and {characters.characters[-1].name} perform in a "
                f"{default_env.lower()}, matching the {sk['section_type']} energy."
            )
            raw_cids = ai.get("character_ids")
            valid_cids = (
                [str(cid) for cid in raw_cids if str(cid) in char_ids]
                if isinstance(raw_cids, list) and raw_cids
                else char_ids
            )
            if not valid_cids:
                valid_cids = char_ids

            scenes.append(
                StoryboardScene(
                    scene_id=sk["scene_id"],
                    scene_number=sk["scene_number"],
                    section_id=sk["section_id"],
                    section_label=sk["section_label"],
                    section_type=stype,
                    start_seconds=sk["start_seconds"],
                    end_seconds=sk["end_seconds"],
                    duration_seconds=sk["duration_seconds"],
                    energy=sk["energy"],
                    mood=str(ai.get("mood") or ("energetic joyful" if sk["energy"] >= 0.7 else "playful warm")).strip(),
                    visual_description=_sanitize_image_prompt_text(str(ai.get("visual_description") or default_vis)),
                    dance_or_action=_sanitize_image_prompt_text(str(ai.get("dance_or_action") or default_action)),
                    environment=_sanitize_image_prompt_text(str(ai.get("environment") or default_env)),
                    lyric_lines=sk["lyric_lines"],
                    character_ids=valid_cids,
                )
            )

        return Storyboard(
            project_slug=project.project_slug,
            song_name=project.song_name,
            language=project.language,
            total_duration_seconds=analysis.duration_seconds,
            bpm=analysis.bpm,
            mood_summary=mood_summary,
            visual_story_arc=visual_arc,
            scenes=scenes,
            provider_used=provider_used,
        )


class ScenePromptAgent:
    """Agent 4 (Music Video): Generates character-locked image & video prompts per scene."""

    name = "mv_scene_prompt_agent"

    def build_prompts(
        self,
        *,
        project: MusicProjectMeta,
        storyboard: Storyboard,
        characters: CharacterManifest,
    ) -> ScenePromptsPack:
        char_map = {c.character_id: c for c in characters.characters}
        style_hint = build_agent4_style_hint(f"3D cartoon dance celebration {project.visual_style}")
        style_cue = _sanitize_image_prompt_text(str(style_hint.get("style_cues") or ""))

        items: list[ScenePromptItem] = []
        for idx, sc in enumerate(storyboard.scenes):
            angle = _DISTINCT_CAMERA_ANGLES[idx % len(_DISTINCT_CAMERA_ANGLES)]
            move = _DISTINCT_CAMERA_MOVES[idx % len(_DISTINCT_CAMERA_MOVES)]
            cinema_layer = _CINEMA_FINISH_LAYERS[idx % len(_CINEMA_FINISH_LAYERS)]
            lighting = (
                f"Vibrant golden-magenta festive rim lighting, {cinema_layer}"
                if sc.energy >= 0.72
                else f"Warm sunlit cinematic lighting with soft rim glow, {cinema_layer}"
            )

            # Deterministic character identity lock reused in every relevant scene
            char_blocks: list[str] = []
            for cid in sc.character_ids:
                c = char_map.get(cid)
                if not c:
                    continue
                char_blocks.append(
                    f"{c.name} ({c.visual_appearance}; outfit: {c.clothing_lock}; palette: {c.colors_lock})"
                )
            char_str = " | ".join(char_blocks)
            clean_vis = _make_ip_safe(sc.visual_description)
            clean_env = _make_ip_safe(sc.environment)
            clean_action = _make_ip_safe(sc.dance_or_action)
            char_str = _make_ip_safe(char_str)

            fmt_tag = "vertical 9:16" if project.primary_format.value == "1080x1920" else "horizontal 16:9"
            safe_style = _make_ip_safe(project.visual_style)
            style_header = (
                safe_style
                if fmt_tag.split()[0] in safe_style.lower()
                else f"{safe_style}, {fmt_tag}"
            )
            cue_part = f" Visual mood & lighting: {style_cue}." if style_cue else ""

            image_prompt = (
                f"{style_header}. Shot: {angle}. Environment: {clean_env}. "
                f"Characters (keep identical across every scene): {char_str}. "
                f"Action & pose: {clean_action}. Scene: {clean_vis}. "
                f"Lighting: {lighting}.{cue_part} "
                f"No text, no subtitles, no logos, no watermark."
            )
            video_prompt = (
                f"Duration: 10 seconds ({fmt_tag}). "
                f"Single continuous 10-second animated shot with energetic beginning, playful mid-beat flourish, and clean ending hold. "
                f"Camera (single smooth move): {angle}, {move}. "
                f"Beat-synced action ({storyboard.bpm} BPM): {clean_action}. "
                f"Consistent characters: {char_str}. "
                f"Environment: {clean_env}. Lighting: {lighting}. "
                f"Avoid: no humans, no human faces, no text, no watermark, no outfit change, no extra limbs, no warped faces."
            )

            items.append(
                ScenePromptItem(
                    scene_id=sc.scene_id,
                    scene_number=sc.scene_number,
                    section_id=sc.section_id,
                    start_seconds=sc.start_seconds,
                    end_seconds=sc.end_seconds,
                    duration_seconds=sc.duration_seconds,
                    character_ids=sc.character_ids,
                    camera_angle=angle,
                    camera_movement=move,
                    lighting=lighting,
                    environment=clean_env,
                    dance_action=clean_action,
                    image_prompt=image_prompt,
                    video_prompt=video_prompt,
                    negative_prompt=_BASE_NEGATIVE_PROMPT,
                    style_cue_used=style_cue,
                )
            )

        return ScenePromptsPack(
            project_slug=project.project_slug,
            song_name=project.song_name,
            visual_style=project.visual_style,
            primary_format=project.primary_format,
            secondary_format=project.secondary_format,
            prompts=items,
            provider_used="deterministic+style_library" if style_cue else "deterministic",
        )
