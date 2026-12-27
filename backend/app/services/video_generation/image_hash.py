"""SHA-256 and perceptual dHash helpers using FFmpeg (no extra Python image deps required)."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile


def compute_sha256(file_path: Path) -> str:
    return hashlib.sha256(file_path.read_bytes()).hexdigest()


def compute_dhash_from_file(file_path: Path, *, center_crop_square: bool = False) -> int | None:
    """Compute 64-bit difference hash (dHash) via FFmpeg grayscale 9x8 downscale.

    When `center_crop_square=True`, crops to a centered square first so 9:16 source
    images match square CSS thumbnails (`object-fit: cover`) reliably.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not file_path.is_file():
        return None
    vf = (
        "crop=min(iw\\,ih):min(iw\\,ih),scale=9:8,format=gray"
        if center_crop_square
        else "scale=9:8,format=gray"
    )
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-v",
            "error",
            "-i",
            str(file_path),
            "-vf",
            vf,
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or len(proc.stdout) != 72:
        return None
    px = proc.stdout
    val = 0
    for r in range(8):
        row_off = r * 9
        for c in range(8):
            val = (val << 1) | (1 if px[row_off + c] > px[row_off + c + 1] else 0)
    return val


def compute_dhash_from_bytes(raw: bytes, suffix: str = ".png") -> int | None:
    if not raw:
        return None
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(raw)
        tmp.flush()
        return compute_dhash_from_file(Path(tmp.name))


def hamming_distance(h1: int, h2: int) -> int:
    return (h1 ^ h2).bit_count()
