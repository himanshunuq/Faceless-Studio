"""Gyaankegolu Curated Visual Prompt Library Skill.

Lightweight Python adaptation of the relevant parts of:
  https://github.com/YouMind-OpenLab/nano-banana-pro-prompts-recommend-skill (MIT License)

Only Gyaankegolu-relevant categories are bundled:
  - comic-storyboard       (storytelling frames & scene composition)
  - infographic-edu-visual (science & educational explainer visuals)
  - youtube-thumbnail      (YouTube Shorts / video cover frames)

Design rules carried over from the skill:
  1. Never dump full category JSON files into LLM context — search & return top N (<= 5).
  2. Require preview image URL (`sourceMedia[0]`) for recommendations by default.
  3. Keep attribution metadata pointing to YouMind.com (MIT License).
  4. Only extract style/lighting/camera cues when feeding Agent 4 — never override
     Production Bible, Character Consistency, or no-text safety rules.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any

ATTRIBUTION_FOOTER = "Prompts curated from the open community by YouMind.com (MIT License)"
PROMPT_REFERENCES_DIR = Path(__file__).resolve().parent / "prompt_references"

ALLOWED_CATEGORIES: tuple[str, ...] = (
    "comic-storyboard",
    "infographic-edu-visual",
    "youtube-thumbnail",
)

_THUMBNAIL_KEYWORDS = (
    "thumbnail",
    "cover",
    "poster",
    "youtube",
    "shorts",
    "click",
    "viral",
    "title card",
    "banner",
)

_EDU_KEYWORDS = (
    "infographic",
    "diagram",
    "chart",
    "science",
    "fact",
    "explain",
    "educational",
    "anatomy",
    "space",
    "biology",
    "history",
    "process",
    "timeline",
    "comparison",
    "how it works",
)

_STORY_KEYWORDS = (
    "storyboard",
    "comic",
    "cartoon",
    "scene",
    "character",
    "story",
    "pixar",
    "3d",
    "animation",
    "manga",
    "illustration",
    "forest",
    "adventure",
)

_STOP_WORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "into", "your",
        "about", "have", "will", "what", "when", "where", "how", "why", "are",
        "was", "were", "can", "could", "should", "would", "make", "create",
        "generate", "image", "prompt", "scene", "video", "look", "just", "right",
        "now", "does", "almost", "every", "instead", "more", "less", "give",
        "you", "above", "below", "here", "there", "really", "actually", "wouldn",
        "don", "doesn", "isn", "aren", "has", "had", "been", "being", "than",
        "then", "also", "only", "very", "much", "many", "some", "most", "like",
        "want", "need", "know", "think", "tell", "show", "let", "its", "our",
        "their", "they", "them", "who", "which", "while", "after", "before",
        "because", "between", "through", "during", "under", "over", "again",
        "once", "one", "two", "three", "four", "five", "six", "seven", "eight",
        "part", "visual", "high", "quality", "family", "friendly",
    }
)


def extract_visual_search_context(text: str, max_terms: int = 6) -> str:
    """Distill a long script/paragraph into 4-6 meaningful visual topic keywords."""
    raw = re.sub(r"https?://\S+", " ", text or "")
    raw = re.sub(r"[\[\]()#*_`~]", " ", raw)
    # Use the first line/title sentence if text is a huge multi-paragraph script
    first_chunk = re.split(r"[\n?!।]", raw.strip())[0] if len(raw) > 120 else raw
    tokens = re.findall(r"[a-zA-Z0-9]+", first_chunk.lower())
    picked: list[str] = []
    seen: set[str] = set()
    for t in tokens:
        if (len(t) < 3 and t != "3d") or t.isdigit() or t in _STOP_WORDS or t in seen:
            continue
        seen.add(t)
        picked.append(t)
        if len(picked) >= max_terms:
            break
    if not picked and len(raw) > len(first_chunk):
        for t in re.findall(r"[a-zA-Z0-9]+", raw.lower()):
            if (len(t) < 3 and t != "3d") or t.isdigit() or t in _STOP_WORDS or t in seen:
                continue
            seen.add(t)
            picked.append(t)
            if len(picked) >= max_terms:
                break
    return " ".join(picked)


@dataclass(frozen=True)
class PromptTemplate:
    id: int | str
    category: str
    title: str
    description: str
    content: str
    preview_image_url: str
    need_reference_images: bool = False
    score: float = 0.0

    def to_dict(self, *, preview_chars: int | None = None) -> dict[str, Any]:
        data = asdict(self)
        if preview_chars and len(data["content"]) > preview_chars:
            data["content_preview"] = data["content"][:preview_chars].rstrip() + "..."
        else:
            data["content_preview"] = data["content"]
        return data


@lru_cache(maxsize=1)
def load_manifest() -> dict[str, Any]:
    manifest_path = PROMPT_REFERENCES_DIR / "manifest.json"
    if not manifest_path.is_file():
        return {"totalPrompts": 0, "categories": []}
    return json.loads(manifest_path.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _load_category_entries(category: str) -> tuple[dict[str, Any], ...]:
    if category not in ALLOWED_CATEGORIES:
        return ()
    file_path = PROMPT_REFERENCES_DIR / f"{category}.json"
    if not file_path.is_file():
        return ()
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        return ()
    return tuple(raw)


def list_categories() -> list[dict[str, Any]]:
    manifest = load_manifest()
    return list(manifest.get("categories") or [])


def infer_category(query: str, mode: str | None = None) -> str:
    """Infer the best Gyaankegolu-relevant prompt category from text or explicit mode."""
    m = (mode or "").strip().lower()
    if m in ALLOWED_CATEGORIES:
        return m
    if m in ("thumbnail", "cover", "youtube"):
        return "youtube-thumbnail"
    if m in ("edu", "infographic", "fact", "explainer", "science"):
        return "infographic-edu-visual"
    if m in ("story", "storyboard", "comic", "scene"):
        return "comic-storyboard"

    q = (query or "").strip().lower()
    thumb_hits = sum(1 for kw in _THUMBNAIL_KEYWORDS if kw in q)
    edu_hits = sum(1 for kw in _EDU_KEYWORDS if kw in q)
    story_hits = sum(1 for kw in _STORY_KEYWORDS if kw in q)

    if thumb_hits > edu_hits and thumb_hits > story_hits:
        return "youtube-thumbnail"
    if edu_hits > story_hits:
        return "infographic-edu-visual"
    return "comic-storyboard"


def _tokenize_query(query: str) -> list[str]:
    compact = extract_visual_search_context(query, max_terms=6)
    return [t for t in compact.split() if len(t) >= 3 or t == "3d"]


def recommend_prompts(
    query: str,
    *,
    category: str | None = None,
    limit: int = 3,
    require_preview_image: bool = True,
) -> list[PromptTemplate]:
    """
    Search curated prompt templates and return at most `limit` (clamped 1..5) matches.
    Uses lightweight keyword scoring across title, description, and prompt content.
    """
    safe_limit = max(1, min(5, int(limit or 3)))
    target_category = (
        category.strip().lower()
        if category and category.strip().lower() in ALLOWED_CATEGORIES
        else infer_category(query, mode=category)
    )

    tokens = _tokenize_query(query)
    search_order = [target_category] + [c for c in ALLOWED_CATEGORIES if c != target_category]

    scored: list[PromptTemplate] = []
    seen_ids: set[str] = set()

    for cat in search_order:
        cat_bonus = 1.5 if cat == target_category else 0.0
        for item in _load_category_entries(cat):
            media = item.get("sourceMedia") or []
            preview_url = str(media[0]).strip() if media else ""
            if require_preview_image and not preview_url:
                continue
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            item_id = str(item.get("id") or "")
            if item_id and item_id in seen_ids:
                continue

            title = str(item.get("title") or "").strip()
            desc = str(item.get("description") or "").strip()
            title_l = title.lower()
            desc_l = desc.lower()
            content_l = content.lower()

            if tokens:
                score = cat_bonus
                token_hits = 0
                for tok in tokens:
                    if tok in title_l:
                        score += 4.0
                        token_hits += 1
                    elif tok in desc_l:
                        score += 2.5
                        token_hits += 1
                    elif tok in content_l:
                        score += 1.0
                        token_hits += 1
                if token_hits == 0:
                    continue
            else:
                # No meaningful keywords: return curated items from the target category only
                if cat != target_category:
                    continue
                score = cat_bonus + 1.0

            if item_id:
                seen_ids.add(item_id)
            scored.append(
                PromptTemplate(
                    id=item.get("id", ""),
                    category=cat,
                    title=title or "Untitled Prompt Template",
                    description=desc,
                    content=content,
                    preview_image_url=preview_url,
                    need_reference_images=bool(item.get("needReferenceImages", False)),
                    score=round(score, 2),
                )
            )
        # If we already have plenty of matches in the primary category, stop early
        if len(scored) >= safe_limit * 5 and tokens:
            break

    scored.sort(key=lambda t: (-t.score, len(t.content)))
    return scored[:safe_limit]


_TEMPLATE_NOISE_PATTERNS = (
    "{argument",
    "provided image",
    "uploaded image",
    "reference image",
    "your photo",
    "this photo",
    "original photo",
    "attached image",
    "user's face",
    "keep the face",
    "exact same face",
    "replace the",
    "default=",
    "argument name=",
)

_FORBIDDEN_CUE_WORDS = (
    "person",
    "woman",
    "man ",
    "girl",
    "boy",
    "face",
    "facial",
    "portrait of",
    "subject",
    "provided",
    "uploaded",
    "reference",
    "argument",
    "default",
    "palette",
    "template",
    "placeholder",
    "text",
    "logo",
    "watermark",
    "caption",
    "title",
    "label",
    "button",
)


def _is_noisy_template(text: str) -> bool:
    low = (text or "").lower()
    if "{" in low or "}" in low:
        return True
    return any(pat in low for pat in _TEMPLATE_NOISE_PATTERNS)


def extract_style_cues(
    template: PromptTemplate | str,
    max_chars: int = 180,
    prefer_3d: bool = False,
) -> str:
    """
    Extract concise, clean lighting, camera, and visual-style phrasing from a prompt
    template for safe injection into Agent 4 without overriding character/object identity
    locks or leaking template placeholders (`{argument ...}`, `provided image`, etc.).
    """
    raw = template.content if isinstance(template, PromptTemplate) else str(template or "")
    # Reject/strip URLs and any placeholder syntax first
    cleaned = re.sub(r"https?://\S+", "", raw)
    cleaned = re.sub(r"\{[^}]*\}", "", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", "", cleaned)
    cleaned = re.sub(r"<[^>]*>", "", cleaned)
    cleaned = re.sub(r'["\'`]', "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Keep only pure lighting/camera/rendering clauses (no subjects/placeholders/text)
    clauses = [c.strip(" .;,:") for c in re.split(r"[,;.\n]+", cleaned) if c.strip()]
    style_terms = (
        "lighting", "light", "cinematic", "camera", "angle", "lens", "macro",
        "close-up", "wide shot", "depth of field", "bokeh", "3d", "pixar",
        "render", "glow", "warm", "vibrant", "volumetric", "dramatic",
        "pastel", "mood", "shadow", "rim", "studio", "soft", "crisp",
        "composition", "framing", "backlit", "sunlight", "golden hour",
    )
    picked: list[str] = []
    seen_low: set[str] = set()
    for c in clauses:
        low = c.lower()
        if len(c) < 6 or len(c) > 65:
            continue
        if any(bad in low for bad in _FORBIDDEN_CUE_WORDS):
            continue
        if any(pat in low for pat in _TEMPLATE_NOISE_PATTERNS):
            continue
        if prefer_3d and ("flat color" in low or "vector" in low or "2d" in low):
            continue
        if not any(term in low for term in style_terms):
            continue
        if low in seen_low:
            continue
        seen_low.add(low)
        picked.append(c)
        if len(", ".join(picked)) >= max_chars:
            break

    # Join only whole complete clauses so we never truncate mid-phrase
    final_parts: list[str] = []
    total = 0
    for c in picked:
        add_len = len(c) + (2 if final_parts else 0)
        if total + add_len > max_chars:
            break
        final_parts.append(c)
        total += add_len
    return ", ".join(final_parts).strip()


def build_agent4_style_hint(
    query: str,
    *,
    category: str | None = None,
) -> dict[str, Any]:
    """
    Convenience helper for Agent 4: picks the best CLEAN matching template (skipping
    placeholder/edit-my-photo templates) and returns concise lighting/camera cues plus
    source attribution. Never injects malformed placeholders.
    """
    prefer_3d = "3d" in (query or "").lower() or "pixar" in (query or "").lower()
    candidates = recommend_prompts(query, category=category, limit=5, require_preview_image=True)
    for cand in candidates:
        if _is_noisy_template(cand.content):
            continue
        cues = extract_style_cues(cand, prefer_3d=prefer_3d)
        if len(cues) >= 12:
            return {
                "style_cues": cues,
                "template_id": cand.id,
                "template_title": cand.title,
                "category": cand.category,
                "preview_image_url": cand.preview_image_url,
                "attribution": ATTRIBUTION_FOOTER,
            }
    return {
        "style_cues": "",
        "template_id": None,
        "template_title": "",
        "category": infer_category(query, mode=category),
        "preview_image_url": "",
        "attribution": ATTRIBUTION_FOOTER,
    }
