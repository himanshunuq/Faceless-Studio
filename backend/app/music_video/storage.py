"""Project directory storage manager for Music Video Studio.

Every song gets its own isolated workspace under:
  backend/projects/{project_slug}/
    - input/
    - characters/
    - storyboard/
    - prompts/
    - clips/
    - audio/
    - renders/
    - reports/
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from app.music_video.schemas import (
    CharacterManifest,
    ClipJobStatus,
    HighlightPlan,
    MusicAnalysis,
    MusicProjectMeta,
    ScenePromptsPack,
    Storyboard,
    utc_now_iso,
)

REQUIRED_SUBDIRS: tuple[str, ...] = (
    "input",
    "characters",
    "storyboard",
    "prompts",
    "clips",
    "audio",
    "renders",
    "reports",
)

# Default root: <repo>/backend/projects (configurable in tests via env/param)
DEFAULT_PROJECTS_ROOT = Path(__file__).resolve().parents[2] / "projects"


def slugify_project_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return cleaned[:64] or "music_video_project"


def get_project_dir(project_slug: str, root: Path | None = None) -> Path:
    base = (root or DEFAULT_PROJECTS_ROOT).resolve()
    safe_slug = slugify_project_name(project_slug)
    if safe_slug != project_slug:
        raise ValueError(f"Invalid project slug: {project_slug!r}")
    target = (base / safe_slug).resolve()
    if not target.is_relative_to(base):
        raise ValueError("Project path escapes projects root.")
    return target


def ensure_project_structure(project_slug: str, root: Path | None = None) -> Path:
    pdir = get_project_dir(project_slug, root=root)
    pdir.mkdir(parents=True, exist_ok=True)
    for sub in REQUIRED_SUBDIRS:
        (pdir / sub).mkdir(exist_ok=True)
    return pdir


def save_project_meta(meta: MusicProjectMeta, root: Path | None = None) -> Path:
    pdir = ensure_project_structure(meta.project_slug, root=root)
    meta.updated_at = utc_now_iso()
    meta_path = pdir / "project.json"
    meta_path.write_text(meta.model_dump_json(indent=2), encoding="utf-8")
    # Preserve raw lyrics file verbatim inside input/
    if meta.lyrics_raw is not None:
        (pdir / "input" / "lyrics.txt").write_text(meta.lyrics_raw, encoding="utf-8")
    return meta_path


def load_project_meta(project_slug: str, root: Path | None = None) -> MusicProjectMeta | None:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return None
    meta_path = pdir / "project.json"
    if not meta_path.is_file():
        return None
    return MusicProjectMeta.model_validate_json(meta_path.read_text(encoding="utf-8"))


def list_projects(root: Path | None = None) -> list[MusicProjectMeta]:
    base = (root or DEFAULT_PROJECTS_ROOT).resolve()
    if not base.is_dir():
        return []
    items: list[MusicProjectMeta] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        meta_path = child / "project.json"
        if meta_path.is_file():
            try:
                items.append(MusicProjectMeta.model_validate_json(meta_path.read_text(encoding="utf-8")))
            except Exception:
                continue
    items.sort(key=lambda p: p.updated_at, reverse=True)
    return items


def save_music_analysis(analysis: MusicAnalysis, root: Path | None = None) -> Path:
    pdir = ensure_project_structure(analysis.project_slug, root=root)
    analysis.updated_at = utc_now_iso()
    out_path = pdir / "reports" / "music_analysis.json"
    out_path.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
    return out_path


def load_music_analysis(project_slug: str, root: Path | None = None) -> MusicAnalysis | None:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return None
    path = pdir / "reports" / "music_analysis.json"
    if not path.is_file():
        return None
    return MusicAnalysis.model_validate_json(path.read_text(encoding="utf-8"))


def save_character_manifest(manifest: CharacterManifest, root: Path | None = None) -> Path:
    pdir = ensure_project_structure(manifest.project_slug, root=root)
    manifest.updated_at = utc_now_iso()
    out = pdir / "characters" / "character_manifest.json"
    out.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return out


def load_character_manifest(project_slug: str, root: Path | None = None) -> CharacterManifest | None:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return None
    path = pdir / "characters" / "character_manifest.json"
    return CharacterManifest.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def save_storyboard(storyboard: Storyboard, root: Path | None = None) -> Path:
    pdir = ensure_project_structure(storyboard.project_slug, root=root)
    storyboard.updated_at = utc_now_iso()
    out = pdir / "storyboard" / "storyboard.json"
    out.write_text(storyboard.model_dump_json(indent=2), encoding="utf-8")
    return out


def load_storyboard(project_slug: str, root: Path | None = None) -> Storyboard | None:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return None
    path = pdir / "storyboard" / "storyboard.json"
    return Storyboard.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def save_scene_prompts(pack: ScenePromptsPack, root: Path | None = None) -> Path:
    pdir = ensure_project_structure(pack.project_slug, root=root)
    pack.updated_at = utc_now_iso()
    out = pdir / "prompts" / "scene_prompts.json"
    out.write_text(pack.model_dump_json(indent=2), encoding="utf-8")
    return out


def load_scene_prompts(project_slug: str, root: Path | None = None) -> ScenePromptsPack | None:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return None
    path = pdir / "prompts" / "scene_prompts.json"
    return ScenePromptsPack.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def save_highlight_plan(plan: HighlightPlan, root: Path | None = None) -> Path:
    pdir = ensure_project_structure(plan.project_slug, root=root)
    plan.updated_at = utc_now_iso()
    out = pdir / "storyboard" / "highlight_plan.json"
    out.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return out


def load_highlight_plan(project_slug: str, root: Path | None = None) -> HighlightPlan | None:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return None
    path = pdir / "storyboard" / "highlight_plan.json"
    return HighlightPlan.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def save_clip_jobs(project_slug: str, jobs: list[ClipJobStatus], root: Path | None = None) -> Path:
    pdir = ensure_project_structure(project_slug, root=root)
    out = pdir / "reports" / "clip_jobs.json"
    out.write_text(
        json.dumps([j.model_dump() for j in jobs], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return out


def load_clip_jobs(project_slug: str, root: Path | None = None) -> list[ClipJobStatus]:
    try:
        pdir = get_project_dir(project_slug, root=root)
    except ValueError:
        return []
    path = pdir / "reports" / "clip_jobs.json"
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [ClipJobStatus.model_validate(item) for item in raw]
    except Exception:
        return []


def describe_project_outputs(project_slug: str, root: Path | None = None) -> dict[str, bool]:
    pdir = get_project_dir(project_slug, root=root)
    return {
        "music_analysis.json": (pdir / "reports" / "music_analysis.json").is_file(),
        "storyboard.json": (pdir / "storyboard" / "storyboard.json").is_file(),
        "character_manifest.json": (pdir / "characters" / "character_manifest.json").is_file(),
        "scene_prompts.json": (pdir / "prompts" / "scene_prompts.json").is_file(),
        "timeline.json": (pdir / "storyboard" / "timeline.json").is_file(),
        "final.mp4": (pdir / "renders" / "final.mp4").is_file(),
        "qc_report.json": (pdir / "reports" / "qc_report.json").is_file(),
    }


def _safe_json_write(path: Path, data: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
