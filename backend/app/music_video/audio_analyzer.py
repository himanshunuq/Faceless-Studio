"""Agent 1 — MusicAnalyzerAgent.

Analyzes a real uploaded MP3/WAV/M4A file without assuming a 60s duration:
  - Probes true duration, sample rate, and channels via `ffprobe`.
  - Uses `librosa` automatically when installed (`analysis_engine="librosa"`).
  - Falls back transparently to pure-Python + FFmpeg PCM DSP
    (`analysis_engine="ffmpeg_dsp"`) so Milestone 1 works out of the box.
  - Supports manual correction of detected section timings.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import wave

from app.music_video.schemas import (
    EnergyPoint,
    MusicAnalysis,
    MusicSection,
    SectionCorrectionItem,
    SectionType,
)


class AudioAnalysisError(RuntimeError):
    """Raised when an audio file cannot be decoded or probed."""


def probe_audio_metadata(audio_path: Path) -> dict[str, float | int]:
    """Read real duration, sample_rate, and channels via ffprobe."""
    if not audio_path.is_file():
        raise AudioAnalysisError(f"Audio file not found: {audio_path}")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        raise AudioAnalysisError("ffprobe binary not found on PATH. Install with: brew install ffmpeg")

    proc = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,sample_rate,channels",
            "-of",
            "json",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise AudioAnalysisError(f"ffprobe failed for {audio_path.name}: {proc.stderr.strip()[:300]}")

    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise AudioAnalysisError(f"Invalid ffprobe JSON output for {audio_path.name}") from exc

    duration = float((info.get("format") or {}).get("duration") or 0.0)
    if duration <= 0.1:
        raise AudioAnalysisError(f"Audio file has invalid or empty duration: {duration}s")

    sample_rate = 22050
    channels = 2
    for st in info.get("streams") or []:
        if st.get("codec_type") == "audio":
            if st.get("sample_rate"):
                sample_rate = int(st["sample_rate"])
            if st.get("channels"):
                channels = int(st["channels"])
            break

    return {
        "duration_seconds": round(duration, 3),
        "sample_rate": sample_rate,
        "channels": channels,
    }


def _decode_to_mono_wav(audio_path: Path, target_sr: int = 8000) -> tuple[list[float], int]:
    """Decode audio to normalized mono float samples [-1, 1] using ffmpeg + stdlib wave."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise AudioAnalysisError("ffmpeg binary not found on PATH. Install with: brew install ffmpeg")

    with tempfile.TemporaryDirectory() as tmpdir:
        wav_path = Path(tmpdir) / "decoded.wav"
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-i",
                str(audio_path),
                "-ac",
                "1",
                "-ar",
                str(target_sr),
                "-sample_fmt",
                "s16",
                str(wav_path),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0 or not wav_path.is_file():
            raise AudioAnalysisError(f"ffmpeg decode failed: {proc.stderr.strip()[:300]}")

        with wave.open(str(wav_path), "rb") as wf:
            n_frames = wf.getnframes()
            sr = wf.getframerate()
            raw = wf.readframes(n_frames)

    if not raw:
        raise AudioAnalysisError("Decoded audio contains no PCM samples.")
    count = len(raw) // 2
    ints = struct.unpack(f"<{count}h", raw[: count * 2])
    samples = [v / 32768.0 for v in ints]
    return samples, sr


def _estimate_bpm_and_beats_from_samples(
    samples: list[float],
    sr: int,
    duration_seconds: float,
) -> tuple[float, list[float]]:
    """Estimate BPM (60..180) and beat timestamps via frame-energy onset autocorrelation."""
    hop = max(1, int(sr * 0.05))  # 50ms hop -> 20 fps envelope
    env: list[float] = []
    for i in range(0, len(samples) - hop, hop):
        chunk = samples[i : i + hop]
        rms = math.sqrt(sum(s * s for s in chunk) / hop)
        env.append(rms)

    if len(env) < 16:
        bpm = 120.0
        beat_step = 60.0 / bpm
        beats = [round(t * beat_step, 3) for t in range(int(duration_seconds / beat_step))]
        return bpm, beats

    # Onset flux (positive energy delta), zero-mean normalized for unbiased autocorrelation
    onset = [0.0] + [max(0.0, env[i] - env[i - 1]) for i in range(1, len(env))]
    mean_o = sum(onset) / len(onset)
    onset_c = [v - mean_o for v in onset]
    env_rate = sr / hop  # ~20 Hz

    min_lag = max(1, int(round(env_rate * 60.0 / 175.0)))  # 175 BPM
    max_lag = min(len(onset_c) // 2, int(round(env_rate * 60.0 / 80.0)))  # 80 BPM

    best_lag = int(round(env_rate * 60.0 / 120.0))
    best_score = -1e18
    if max_lag > min_lag:
        for lag in range(min_lag, max_lag + 1):
            n_overlap = max(1, len(onset_c) - lag)
            ac = sum(onset_c[i] * onset_c[i - lag] for i in range(lag, len(onset_c))) / n_overlap
            cand_bpm = 60.0 * env_rate / lag
            # Mild perceptual tempo prior around 120 BPM (same principle as librosa start_bpm=120)
            log_dist = math.log2(cand_bpm / 120.0)
            prior = math.exp(-0.5 * (log_dist / 0.5) ** 2)
            score = ac * prior
            if score > best_score:
                best_score = score
                best_lag = lag

    bpm = round(60.0 * env_rate / max(1, best_lag), 1)
    bpm = max(80.0, min(175.0, bpm))
    beat_step = 60.0 / bpm

    # Align phase to strongest onset within the first beat period
    first_period = max(1, min(len(onset), int(round(beat_step * env_rate))))
    phase_idx = max(range(first_period), key=lambda idx: onset[idx])
    phase_s = phase_idx / env_rate

    beats: list[float] = []
    t = phase_s
    while t < duration_seconds:
        beats.append(round(t, 3))
        t += beat_step
    return bpm, beats


def _build_energy_curve_and_sections(
    samples: list[float],
    sr: int,
    duration_seconds: float,
) -> tuple[list[EnergyPoint], list[MusicSection]]:
    """Compute ~1s resolution energy curve + heuristic vocal/instrumental sections."""
    win_sec = 1.0 if duration_seconds <= 300 else 2.0
    win = max(1, int(sr * win_sec))
    raw_rms: list[float] = []
    zcr_list: list[float] = []
    times: list[float] = []

    for start in range(0, len(samples), win):
        chunk = samples[start : start + win]
        if not chunk:
            continue
        rms = math.sqrt(sum(s * s for s in chunk) / len(chunk))
        crossings = sum(
            1 for i in range(1, len(chunk)) if (chunk[i - 1] >= 0) != (chunk[i] >= 0)
        )
        zcr = crossings / max(1, len(chunk))
        raw_rms.append(rms)
        zcr_list.append(zcr)
        times.append(round(start / sr, 2))

    max_rms = max(raw_rms) if raw_rms else 1.0
    max_rms = max(max_rms, 1e-6)
    max_zcr = max(zcr_list) if zcr_list else 1.0
    max_zcr = max(max_zcr, 1e-6)

    energy_curve: list[EnergyPoint] = []
    for t, rms, zcr in zip(times, raw_rms, zcr_list):
        norm_e = min(1.0, max(0.0, rms / max_rms))
        # Mid-range ZCR + energy heuristic proxy (real vocal separation comes with Whisper/Demucs in Milestone 4)
        zcr_norm = zcr / max_zcr
        vocal_proxy = min(1.0, max(0.0, 0.55 * norm_e + 0.45 * (1.0 - abs(zcr_norm - 0.5) * 1.4)))
        energy_curve.append(
            EnergyPoint(
                time_seconds=t,
                energy=round(norm_e, 3),
                vocal_likelihood=round(vocal_proxy, 3),
            )
        )

    sections = _segment_sections(energy_curve, duration_seconds)
    return energy_curve, sections


def _segment_sections(
    energy_curve: list[EnergyPoint],
    duration_seconds: float,
) -> list[MusicSection]:
    """Segment any song duration into balanced musical sections based on real energy profile."""
    if not energy_curve or duration_seconds <= 12.0:
        avg_e = round(sum(p.energy for p in energy_curve) / max(1, len(energy_curve)), 3) if energy_curve else 0.5
        return [
            MusicSection(
                section_id="sec_01",
                label="Full Track",
                section_type=SectionType.CHORUS if avg_e >= 0.6 else SectionType.VERSE,
                start_seconds=0.0,
                end_seconds=round(duration_seconds, 2),
                duration_seconds=round(duration_seconds, 2),
                avg_energy=avg_e,
                has_vocals=avg_e >= 0.28,
            )
        ]

    # Target ~15-24s musical phrases proportionally to real song duration (never assumes 60s)
    num_sections = max(3, min(14, round(duration_seconds / 18.0)))
    step = duration_seconds / num_sections
    overall_avg = sum(p.energy for p in energy_curve) / len(energy_curve)

    sections: list[MusicSection] = []
    for idx in range(num_sections):
        start_s = round(idx * step, 2)
        end_s = round(duration_seconds if idx == num_sections - 1 else (idx + 1) * step, 2)
        pts = [p for p in energy_curve if start_s <= p.time_seconds < end_s]
        avg_e = round(sum(p.energy for p in pts) / len(pts), 3) if pts else round(overall_avg, 3)
        avg_v = round(sum(p.vocal_likelihood for p in pts) / len(pts), 3) if pts else 0.5

        if idx == 0:
            sec_type = SectionType.INTRO
            label = "Intro"
        elif idx == num_sections - 1:
            sec_type = SectionType.OUTRO
            label = "Outro"
        elif avg_e < overall_avg * 0.65:
            sec_type = SectionType.INSTRUMENTAL
            label = f"Instrumental {idx + 1}"
        elif avg_e >= overall_avg * 1.1:
            sec_type = SectionType.CHORUS
            label = f"Chorus {idx + 1}"
        elif idx == num_sections - 2 and avg_e < overall_avg:
            sec_type = SectionType.BRIDGE
            label = "Bridge"
        else:
            sec_type = SectionType.VERSE
            label = f"Verse {idx + 1}"

        sections.append(
            MusicSection(
                section_id=f"sec_{idx + 1:02d}",
                label=label,
                section_type=sec_type,
                start_seconds=start_s,
                end_seconds=end_s,
                duration_seconds=round(end_s - start_s, 2),
                avg_energy=avg_e,
                has_vocals=sec_type != SectionType.INSTRUMENTAL and avg_v >= 0.3,
            )
        )
    return sections


def _analyze_with_librosa(
    audio_path: Path,
    project_slug: str,
    song_name: str,
    meta: dict[str, float | int],
) -> MusicAnalysis:
    import librosa  # type: ignore
    import numpy as np  # type: ignore

    y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
    duration = float(meta["duration_seconds"])
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    bpm_val = float(np.atleast_1d(tempo)[0]) if np.size(tempo) > 0 else 120.0
    beat_times = [round(float(t), 3) for t in librosa.frames_to_time(beat_frames, sr=sr)]

    # 1s RMS energy + harmonic ratio proxy
    hop = max(1, int(sr))
    rms = librosa.feature.rms(y=y, frame_length=min(len(y), hop * 2), hop_length=hop)[0]
    max_r = float(np.max(rms)) if len(rms) > 0 else 1.0
    max_r = max(max_r, 1e-6)
    y_harm, _ = librosa.effects.hpss(y)
    h_rms = librosa.feature.rms(y=y_harm, frame_length=min(len(y_harm), hop * 2), hop_length=hop)[0]

    curve: list[EnergyPoint] = []
    for i, val in enumerate(rms):
        e_norm = min(1.0, max(0.0, float(val) / max_r))
        h_ratio = min(1.0, max(0.0, float(h_rms[i]) / max(float(val), 1e-6))) if i < len(h_rms) else 0.5
        curve.append(
            EnergyPoint(
                time_seconds=round(float(i), 2),
                energy=round(e_norm, 3),
                vocal_likelihood=round(min(1.0, 0.5 * e_norm + 0.5 * h_ratio), 3),
            )
        )

    sections = _segment_sections(curve, duration)
    return MusicAnalysis(
        project_slug=project_slug,
        song_name=song_name,
        source_audio_file=audio_path.name,
        analysis_engine="librosa",
        duration_seconds=duration,
        sample_rate=int(meta["sample_rate"]),
        channels=int(meta["channels"]),
        bpm=round(max(40.0, min(220.0, bpm_val)), 1),
        beat_times_seconds=beat_times,
        energy_curve=curve,
        sections=sections,
        warnings=[
            "Vocal/instrumental labels are heuristic estimates; manual timing correction is supported."
        ],
    )


class MusicAnalyzerAgent:
    """Independent Agent 1 for Gyaankegolu AI Cartoon Music Video Studio."""

    name = "music_analyzer_agent"

    def analyze(
        self,
        *,
        audio_path: Path,
        project_slug: str,
        song_name: str,
    ) -> MusicAnalysis:
        meta = probe_audio_metadata(audio_path)
        duration = float(meta["duration_seconds"])

        # Prefer librosa when installed; otherwise use pure-Python + FFmpeg PCM DSP
        try:
            import librosa  # noqa: F401
            import numpy  # noqa: F401

            return _analyze_with_librosa(audio_path, project_slug, song_name, meta)
        except ImportError:
            pass

        samples, sr = _decode_to_mono_wav(audio_path, target_sr=8000)
        bpm, beats = _estimate_bpm_and_beats_from_samples(samples, sr, duration)
        curve, sections = _build_energy_curve_and_sections(samples, sr, duration)
        return MusicAnalysis(
            project_slug=project_slug,
            song_name=song_name,
            source_audio_file=audio_path.name,
            analysis_engine="ffmpeg_dsp",
            duration_seconds=duration,
            sample_rate=int(meta["sample_rate"]),
            channels=int(meta["channels"]),
            bpm=bpm,
            beat_times_seconds=beats,
            energy_curve=curve,
            sections=sections,
            warnings=[
                "librosa is not installed; using FFmpeg + pure-Python DSP fallback for BPM, beats, and energy.",
                "Vocal/instrumental labels are heuristic estimates; use manual section correction if needed.",
            ],
        )


def apply_manual_section_corrections(
    analysis: MusicAnalysis,
    corrections: list[SectionCorrectionItem],
) -> MusicAnalysis:
    """Validate and apply user-edited section timings onto an existing MusicAnalysis."""
    duration = analysis.duration_seconds
    updated: list[MusicSection] = []
    for item in corrections:
        start = round(max(0.0, float(item.start_seconds)), 2)
        end = round(min(duration, float(item.end_seconds)), 2)
        if end <= start:
            raise ValueError(
                f"Section '{item.section_id}' has end_seconds ({end}) <= start_seconds ({start})."
            )
        pts = [p for p in analysis.energy_curve if start <= p.time_seconds < end]
        avg_e = round(sum(p.energy for p in pts) / len(pts), 3) if pts else 0.5
        updated.append(
            MusicSection(
                section_id=item.section_id,
                label=item.label.strip(),
                section_type=item.section_type,
                start_seconds=start,
                end_seconds=end,
                duration_seconds=round(end - start, 2),
                avg_energy=avg_e,
                has_vocals=item.has_vocals,
                manually_edited=True,
                notes=item.notes.strip(),
            )
        )
    updated.sort(key=lambda s: s.start_seconds)
    analysis.sections = updated
    return analysis
