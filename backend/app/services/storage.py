from pathlib import Path
import re
import uuid
from fastapi import UploadFile

from app.config import settings


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(name).name)
    return cleaned or "asset.bin"


def ensure_media_dir(project_id: int, asset_type: str) -> Path:
    target_dir = settings.media_root_path / f"project_{project_id}" / asset_type
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


async def save_upload_file(project_id: int, asset_type: str, upload: UploadFile) -> tuple[str, int]:
    """Persist an uploaded asset on disk and return (relative_url_path, size_bytes)."""
    target_dir = ensure_media_dir(project_id, asset_type)
    safe_name = _sanitize_filename(upload.filename or "upload.bin")
    unique_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    dest = target_dir / unique_name

    content = await upload.read()
    dest.write_bytes(content)

    relative_path = f"/media/project_{project_id}/{asset_type}/{unique_name}"
    return relative_path, len(content)


async def save_character_image(character_id: int, upload: UploadFile) -> str:
    """Persist a character reference image on disk and return its relative URL path."""
    target_dir = settings.media_root_path / "characters" / f"char_{character_id}"
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _sanitize_filename(upload.filename or "reference.png")
    unique_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    dest = target_dir / unique_name
    content = await upload.read()
    dest.write_bytes(content)
    return f"/media/characters/char_{character_id}/{unique_name}"


def delete_media_file(relative_url_path: str) -> None:
    """Remove a media file if it exists inside MEDIA_ROOT."""
    if not relative_url_path.startswith("/media/"):
        return
    rel = relative_url_path.removeprefix("/media/")
    candidate = (settings.media_root_path / rel).resolve()
    if settings.media_root_path in candidate.parents and candidate.is_file():
        candidate.unlink()
