"""Visual Intelligence evaluation layer (credit-safe, honest status reporting).

Explicitly distinguishes real vision-model evaluation from deterministic file/text checks.
When no vision provider is configured, always returns status='not_evaluated' with score=None.
Never fabricates a visual quality score.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

VisualStatus = Literal["not_evaluated", "passed", "warning", "failed"]


@dataclass
class VisualEvaluationResult:
    scene_id: int | str
    media_type: Literal["image", "video"]
    status: VisualStatus = "not_evaluated"
    score: int | None = None
    detected_issues: list[str] = field(default_factory=list)
    severity: Literal["none", "warning", "critical"] = "none"
    evidence_frame_ref: str = ""
    recommended_correction: str = ""
    provider: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_image_visual_quality(
    *,
    scene_id: int | str,
    image_path: str | Path,
    expected_prompt: str = "",
    reference_image_path: str | Path | None = None,
    vision_evaluator: Callable[..., dict[str, Any]] | None = None,
) -> VisualEvaluationResult:
    """
    Evaluate an image using an optional vision-capable provider.
    If no vision_evaluator is configured, returns status='not_evaluated' (score=None).
    """
    p = Path(str(image_path or ""))
    if vision_evaluator is None:
        return VisualEvaluationResult(
            scene_id=scene_id,
            media_type="image",
            status="not_evaluated",
            score=None,
            evidence_frame_ref=str(p) if p.name else "",
            recommended_correction="Configure a vision-capable provider to run aesthetic/consistency inspection.",
            provider="none",
        )

    if not p.is_file():
        return VisualEvaluationResult(
            scene_id=scene_id,
            media_type="image",
            status="failed",
            score=0,
            detected_issues=[f"Image file not found: {p}"],
            severity="critical",
            evidence_frame_ref=str(p),
            recommended_correction="Regenerate or re-import the missing scene image.",
            provider="configured",
        )

    raw = vision_evaluator(
        media_type="image",
        scene_id=scene_id,
        file_path=str(p),
        expected_prompt=expected_prompt,
        reference_image_path=str(reference_image_path) if reference_image_path else "",
    )
    score = int(raw.get("score", 0))
    issues = [str(i) for i in raw.get("detected_issues") or []]
    severity = str(raw.get("severity") or ("critical" if score < 50 else ("warning" if score < 75 else "none")))
    status: VisualStatus = "failed" if (severity == "critical" or score < 50) else ("warning" if (issues or score < 75) else "passed")
    return VisualEvaluationResult(
        scene_id=scene_id,
        media_type="image",
        status=status,
        score=score,
        detected_issues=issues,
        severity=severity if severity in ("none", "warning", "critical") else "warning",
        evidence_frame_ref=str(raw.get("evidence_frame_ref") or p),
        recommended_correction=str(raw.get("recommended_correction") or ""),
        provider=str(raw.get("provider") or "vision_provider"),
    )


def evaluate_video_visual_quality(
    *,
    scene_id: int | str,
    video_path: str | Path,
    expected_prompt: str = "",
    reference_image_path: str | Path | None = None,
    vision_evaluator: Callable[..., dict[str, Any]] | None = None,
) -> VisualEvaluationResult:
    """
    Evaluate start/mid/end frames of a generated video clip using an optional vision provider.
    If no vision_evaluator is configured, returns status='not_evaluated' (score=None).
    """
    p = Path(str(video_path or ""))
    if vision_evaluator is None:
        return VisualEvaluationResult(
            scene_id=scene_id,
            media_type="video",
            status="not_evaluated",
            score=None,
            evidence_frame_ref=str(p) if p.name else "",
            recommended_correction="Configure a vision-capable provider to inspect start/mid/end video frames.",
            provider="none",
        )

    if not p.is_file():
        return VisualEvaluationResult(
            scene_id=scene_id,
            media_type="video",
            status="failed",
            score=0,
            detected_issues=[f"Video file not found: {p}"],
            severity="critical",
            evidence_frame_ref=str(p),
            recommended_correction="Regenerate or re-download the missing scene clip.",
            provider="configured",
        )

    raw = vision_evaluator(
        media_type="video",
        scene_id=scene_id,
        file_path=str(p),
        expected_prompt=expected_prompt,
        reference_image_path=str(reference_image_path) if reference_image_path else "",
    )
    score = int(raw.get("score", 0))
    issues = [str(i) for i in raw.get("detected_issues") or []]
    severity = str(raw.get("severity") or ("critical" if score < 50 else ("warning" if score < 75 else "none")))
    status: VisualStatus = "failed" if (severity == "critical" or score < 50) else ("warning" if (issues or score < 75) else "passed")
    return VisualEvaluationResult(
        scene_id=scene_id,
        media_type="video",
        status=status,
        score=score,
        detected_issues=issues,
        severity=severity if severity in ("none", "warning", "critical") else "warning",
        evidence_frame_ref=str(raw.get("evidence_frame_ref") or p),
        recommended_correction=str(raw.get("recommended_correction") or ""),
        provider=str(raw.get("provider") or "vision_provider"),
    )
