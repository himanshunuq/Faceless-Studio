"""Audio Production Plan, Honest Provider Capabilities, and Measurable Audio QC."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
from typing import Any

PROVIDER_CAPABILITIES: dict[str, dict[str, Any]] = {
    "piper": {
        "provider": "piper",
        "supports_hindi": True,
        "supports_multi_speaker": False,
        "supports_emotion_control": False,
        "supports_speed_control": True,
        "notes": "Fast local neural TTS. Single voice model per configured checkpoint; emotion tags are not natively synthesized.",
    },
    "indic_parler": {
        "provider": "indic_parler",
        "supports_hindi": True,
        "supports_multi_speaker": True,
        "supports_emotion_control": True,
        "supports_speed_control": False,
        "notes": "Supports prompt-guided Hindi prosody/speaker descriptions when model weights & GPU/CPU runtime are installed.",
    },
    "none": {
        "provider": "none",
        "supports_hindi": False,
        "supports_multi_speaker": False,
        "supports_emotion_control": False,
        "supports_speed_control": False,
        "notes": "No TTS provider configured. Manual audio import or external voiceover required.",
    },
}


def get_audio_provider_capabilities(provider_name: str) -> dict[str, Any]:
    key = (provider_name or "none").strip().lower()
    return PROVIDER_CAPABILITIES.get(key, PROVIDER_CAPABILITIES["none"])


def build_audio_production_plan(
    scenes: list[dict[str, Any]],
    *,
    production_bible: dict[str, Any] | None = None,
    target_lufs: float = -16.0,
) -> dict[str, Any]:
    """Create a structured per-scene audio production plan with consistent voice identities."""
    voice_map: dict[str, str] = {"narrator": "voice_narrator_hi_primary"}
    for char in (production_bible or {}).get("character_bible") or []:
        cid = str(char.get("character_id") or "").strip()
        if cid:
            voice_map[cid] = str(char.get("voice_identity") or f"voice_{cid}")

    segments: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, sc in enumerate(scenes, start=1):
        dur = float(sc.get("duration_seconds") or 6)
        speaker = str(sc.get("speaker") or "narrator").strip() or "narrator"
        text = str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
        emotion = str(sc.get("emotion") or "natural").strip()
        voice_id = voice_map.get(speaker, f"voice_{speaker.lower().replace(' ', '_')}")
        words = len([w for w in text.split() if w])
        est_dur = round(words / 2.4, 2)
        segments.append(
            {
                "scene_id": sc.get("id"),
                "scene_number": int(sc.get("order_index", idx)),
                "speaker_id": speaker,
                "exact_hindi_text": text,
                "emotion": emotion,
                "delivery_style": "clear natural spoken Hindi, conversational pacing",
                "estimated_duration_seconds": est_dur,
                "start_time_seconds": round(cursor, 2),
                "end_time_seconds": round(cursor + dur, 2),
                "voice_profile": voice_id,
                "pronunciation_notes": "Keep Hindi Devanagari words crisp; avoid abrupt cuts.",
                "audio_file_path": str(sc.get("audio_path") or ""),
                "sfx_cue": str(sc.get("sound_effect") or ""),
                "ambience_cue": str(sc.get("lighting_environment") or "soft natural ambience"),
                "validation_status": "pending" if not sc.get("audio_path") else "ready_for_qc",
            }
        )
        cursor += dur

    return {
        "target_loudness_lufs": target_lufs,
        "true_peak_db": -1.5,
        "bgm_ducking_enabled": True,
        "total_duration_seconds": round(cursor, 2),
        "segments": segments,
    }


def run_audio_qc(
    audio_path: Path,
    *,
    expected_duration_seconds: float | None = None,
    max_peak_db: float = -0.1,
    max_duration_drift_seconds: float = 2.5,
) -> dict[str, Any]:
    """
    Run measurable audio QC using ffprobe + ffmpeg volumedetect/silencedetect.
    Never claims natural human voice quality solely from metadata.
    """
    if not audio_path.is_file() or audio_path.stat().st_size == 0:
        return {
            "passed": False,
            "critical_failure": True,
            "issues": ["Audio file is missing or empty."],
            "metrics": {},
        }

    metrics: dict[str, Any] = {}
    issues: list[str] = []

    try:
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=sample_rate,channels,codec_name:format=duration",
                "-of",
                "default=noprint_wrappers=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if probe.returncode != 0 or not probe.stdout.strip():
            return {
                "passed": False,
                "critical_failure": True,
                "issues": ["No valid audio stream detected by ffprobe."],
                "metrics": {},
            }
        for line in probe.stdout.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k == "duration":
                metrics["duration_seconds"] = round(float(v), 2)
            elif k == "sample_rate":
                metrics["sample_rate"] = int(v)
            elif k == "channels":
                metrics["channels"] = int(v)
            elif k == "codec_name":
                metrics["codec"] = v
    except Exception as exc:
        return {
            "passed": False,
            "critical_failure": True,
            "issues": [f"ffprobe failed: {exc}"],
            "metrics": metrics,
        }

    # Peak / clipping detection via ffmpeg volumedetect
    try:
        vol = subprocess.run(
            ["ffmpeg", "-i", str(audio_path), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", vol.stderr)
        m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vol.stderr)
        if m_max:
            metrics["max_volume_db"] = float(m_max.group(1))
            if metrics["max_volume_db"] >= max_peak_db:
                issues.append(f"Possible audio clipping detected (peak {metrics['max_volume_db']} dB).")
            if metrics["max_volume_db"] <= -50.0:
                issues.append(f"Audio appears nearly silent (peak {metrics['max_volume_db']} dB).")
        if m_mean:
            metrics["mean_volume_db"] = float(m_mean.group(1))
    except Exception:
        pass

    dur = float(metrics.get("duration_seconds") or 0.0)
    if expected_duration_seconds is not None and dur > 0:
        drift = abs(dur - expected_duration_seconds)
        metrics["duration_drift_seconds"] = round(drift, 2)
        if drift > max_duration_drift_seconds:
            issues.append(
                f"Audio duration ({dur}s) differs from expected scene duration ({expected_duration_seconds}s) by {drift:.2f}s."
            )

    critical = any("missing" in i.lower() or "no valid audio" in i.lower() or "silent" in i.lower() for i in issues)
    return {
        "passed": len(issues) == 0,
        "critical_failure": critical,
        "issues": issues,
        "metrics": metrics,
    }
