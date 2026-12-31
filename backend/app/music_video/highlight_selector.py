"""Best-<=60s Highlight Selector for Music Video Studio.

Given a real full-length song (e.g. 2:31 or 3:00+), automatically identifies the
highest-energy, most catchy contiguous window <= 60 seconds (chorus/hook lines)
and returns top alternatives for mandatory user approval BEFORE any video clip
generation starts.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

from app.music_video.schemas import (
    HighlightCandidate,
    HighlightPlan,
    MusicAnalysis,
    SectionType,
    Storyboard,
    utc_now_iso,
)

MAX_HIGHLIGHT_SECONDS = 60.0


def _score_lyric_catchiness(lines: list[str]) -> float:
    """Reward repeated hook words (like 'Sorry Sorry') and concise catchy phrasing."""
    if not lines:
        return 0.0
    words = [
        w.lower()
        for ln in lines
        for w in re.findall(r"[\w\u0900-\u097F]+", ln)
        if len(w) >= 2
    ]
    if not words:
        return 0.0
    counts = Counter(words)
    repeats = sum(c - 1 for c in counts.values() if c > 1)
    repeat_score = min(1.0, repeats / max(3.0, len(words) * 0.25))
    hook_bonus = 0.25 if any(k in " ".join(words) for k in ("sorry", "सॉरी", "जान", "दिल", "sweet", "स्वीटी")) else 0.0
    return min(1.0, 0.75 * repeat_score + hook_bonus)


def suggest_highlight_windows(
    *,
    project_slug: str,
    analysis: MusicAnalysis,
    storyboard: Storyboard,
    max_seconds: float = MAX_HIGHLIGHT_SECONDS,
    top_k: int = 3,
) -> HighlightPlan:
    """
    Score all contiguous scene windows <= max_seconds and pick the best highlight
    plus up to (top_k - 1) non-overlapping alternatives.
    """
    scenes = sorted(storyboard.scenes, key=lambda s: s.start_seconds)
    if not scenes:
        return HighlightPlan(
            project_slug=project_slug,
            song_duration_seconds=analysis.duration_seconds,
            max_highlight_seconds=max_seconds,
            approved=False,
        )

    candidates: list[HighlightCandidate] = []
    n = len(scenes)
    for i in range(n):
        start_s = scenes[i].start_seconds
        j = i
        best_j = -1
        while j < n and (scenes[j].end_seconds - start_s) <= max_seconds + 0.01:
            dur = scenes[j].end_seconds - start_s
            if dur >= min(20.0, analysis.duration_seconds):
                best_j = j
            j += 1
        if best_j < i:
            continue

        window_scenes = scenes[i : best_j + 1]
        end_s = window_scenes[-1].end_seconds
        dur_s = round(end_s - start_s, 2)
        avg_e = sum(sc.energy for sc in window_scenes) / len(window_scenes)
        chorus_ratio = sum(
            1 for sc in window_scenes if sc.section_type == SectionType.CHORUS
        ) / len(window_scenes)
        lines = [ln for sc in window_scenes for ln in sc.lyric_lines]
        lyric_score = _score_lyric_catchiness(lines)

        total_score = round(
            0.45 * avg_e + 0.30 * chorus_ratio + 0.25 * lyric_score,
            3,
        )
        reasons: list[str] = []
        if chorus_ratio >= 0.4:
            reasons.append("Strong chorus hook coverage")
        if avg_e >= 0.72:
            reasons.append(f"High dance energy ({int(avg_e * 100)}%)")
        if lyric_score >= 0.35:
            reasons.append("Catchy repeated hook lyrics")
        if not reasons:
            reasons.append("Balanced continuous musical phrase")

        candidates.append(
            HighlightCandidate(
                candidate_id=f"hl_{scenes[i].scene_number:02d}_{window_scenes[-1].scene_number:02d}",
                start_seconds=round(start_s, 2),
                end_seconds=round(end_s, 2),
                duration_seconds=dur_s,
                score=total_score,
                avg_energy=round(avg_e, 3),
                chorus_ratio=round(chorus_ratio, 3),
                scene_numbers=[sc.scene_number for sc in window_scenes],
                lyric_lines=lines,
                reason=" • ".join(reasons),
            )
        )

    if not candidates:
        # Short song or tiny window fallback: take full song capped at max_seconds
        end_s = min(analysis.duration_seconds, max_seconds)
        w_scenes = [sc for sc in scenes if sc.start_seconds < end_s]
        candidates.append(
            HighlightCandidate(
                candidate_id="hl_full",
                start_seconds=0.0,
                end_seconds=round(end_s, 2),
                duration_seconds=round(end_s, 2),
                score=0.8,
                avg_energy=0.7,
                chorus_ratio=0.5,
                scene_numbers=[sc.scene_number for sc in w_scenes],
                lyric_lines=[ln for sc in w_scenes for ln in sc.lyric_lines],
                reason="Full available audio within 60s cap",
            )
        )

    candidates.sort(key=lambda c: (-c.score, -c.duration_seconds))

    # Pick diverse top_k alternatives (avoid nearly identical overlapping windows)
    picked: list[HighlightCandidate] = []
    for cand in candidates:
        if any(abs(cand.start_seconds - p.start_seconds) < 15.0 for p in picked):
            continue
        picked.append(cand)
        if len(picked) >= top_k:
            break

    return HighlightPlan(
        project_slug=project_slug,
        song_duration_seconds=analysis.duration_seconds,
        max_highlight_seconds=max_seconds,
        recommended=picked[0],
        alternatives=picked[1:],
        approved=False,
        approved_start_seconds=picked[0].start_seconds,
        approved_end_seconds=picked[0].end_seconds,
        approved_scene_numbers=picked[0].scene_numbers,
        approved_lyrics=picked[0].lyric_lines,
        updated_at=utc_now_iso(),
    )


def trim_highlight_audio(
    *,
    source_audio: Path,
    dest_audio: Path,
    start_seconds: float,
    end_seconds: float,
) -> Path:
    """Cut the approved <=60s highlight audio segment using ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg binary not found on PATH.")
    dest_audio.parent.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, end_seconds - start_seconds)
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-v",
            "error",
            "-ss",
            f"{start_seconds:.2f}",
            "-t",
            f"{dur:.2f}",
            "-i",
            str(source_audio),
            "-c:a",
            "pcm_s16le" if dest_audio.suffix.lower() == ".wav" else "copy",
            str(dest_audio),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not dest_audio.is_file():
        raise RuntimeError(f"FFmpeg highlight trim failed: {proc.stderr.strip()[:300]}")
    return dest_audio
