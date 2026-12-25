"""Hindi TTS service supporting Piper (MIT) and Indic Parler-TTS (Apache-2.0).

Commercial License Notes:
- Piper TTS & Hindi voice models (MIT / Apache-2.0): Commercial use permitted.
- AI4Bharat Indic Parler-TTS (Apache-2.0): Commercial use permitted.
- Coqui XTTS is explicitly forbidden (non-commercial CPML license).
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import wave

from app.config import settings


def probe_audio_duration(audio_path: Path) -> float:
    """Return exact audio duration in seconds using ffprobe (or wave fallback)."""
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin and audio_path.is_file():
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            try:
                return float(proc.stdout.strip())
            except ValueError:
                pass
    if audio_path.suffix.lower() == ".wav" and audio_path.is_file():
        with wave.open(str(audio_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate > 0:
                return frames / float(rate)
    return 0.0


class HindiTTSService:
    """Generates Hindi voiceover MP3 files from scene dialogue_hindi."""

    def __init__(
        self,
        provider: str | None = None,
        voice: str | None = None,
        model_path: str | None = None,
    ) -> None:
        self.provider = (provider or settings.tts_provider or "piper").strip().lower()
        self.voice = (voice or settings.tts_voice or "hi_IN-rohan-medium").strip()
        self.model_path = (model_path or settings.tts_model_path or "").strip()

        if "coqui" in self.provider or "xtts" in self.provider:
            raise ValueError("Coqui XTTS is strictly forbidden due to non-commercial CPML license.")

    def synthesize_to_mp3(self, text: str, output_mp3_path: Path, speaker: str = "narrator") -> float:
        """Synthesize Hindi text to output_mp3_path and return exact duration in seconds."""
        cleaned = (text or "").strip()
        if not cleaned:
            raise ValueError("Cannot synthesize empty dialogue_hindi text.")

        resolved_out = output_mp3_path.resolve()
        media_root = settings.media_root_path.resolve()
        if not resolved_out.is_relative_to(media_root):
            raise ValueError(f"Unsafe audio output path outside media_root: {resolved_out}")

        resolved_out.parent.mkdir(parents=True, exist_ok=True)

        if self.provider == "piper":
            return self._synthesize_piper(cleaned, resolved_out)
        if self.provider == "indic_parler":
            return self._synthesize_indic_parler(cleaned, resolved_out, speaker=speaker)
        raise ValueError(
            f"Unsupported TTS_PROVIDER '{self.provider}'. Use 'piper' or 'indic_parler'."
        )

    def _synthesize_piper(self, text: str, output_mp3_path: Path) -> float:
        piper_bin = shutil.which("piper")
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("FFmpeg is required to encode Piper WAV output to MP3.")

        model_arg = self.model_path or self.voice
        if not model_arg:
            raise RuntimeError("TTS_MODEL_PATH or TTS_VOICE must be configured for Piper TTS.")

        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "tts_out.wav"
            if piper_bin:
                cmd = [piper_bin, "--model", model_arg, "--output_file", str(wav_path)]
            else:
                # Try python -m piper if piper CLI is not directly on PATH
                cmd = ["python3", "-m", "piper", "--model", model_arg, "--output_file", str(wav_path)]

            proc = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False)
            if proc.returncode != 0 or not wav_path.is_file():
                raise RuntimeError(
                    f"Piper TTS failed ({proc.returncode}). Install piper-tts and configure TTS_MODEL_PATH "
                    f"(e.g. hi_IN-rohan-medium.onnx). Detail: {proc.stderr[-300:]}"
                )

            enc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(wav_path),
                    "-codec:a",
                    "libmp3lame",
                    "-qscale:a",
                    "2",
                    str(output_mp3_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if enc.returncode != 0 or not output_mp3_path.is_file():
                raise RuntimeError(f"FFmpeg MP3 encoding failed: {enc.stderr[-300:]}")

        return probe_audio_duration(output_mp3_path)

    def _synthesize_indic_parler(self, text: str, output_mp3_path: Path, speaker: str = "narrator") -> float:
        try:
            import torch  # type: ignore
            import soundfile as sf  # type: ignore
            from parler_tts import ParlerTTSForConditionalGeneration  # type: ignore
            from transformers import AutoTokenizer  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "Indic Parler-TTS dependencies missing. Install parler-tts, transformers, torch, and soundfile."
            ) from exc

        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("FFmpeg is required to encode Indic Parler-TTS WAV output to MP3.")

        model_id = self.model_path or "ai4bharat/indic-parler-tts"
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        model = ParlerTTSForConditionalGeneration.from_pretrained(model_id).to(device)
        tokenizer = AutoTokenizer.from_pretrained(model_id)
        desc_tokenizer = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)

        voice_desc = (
            f"A warm, clear Hindi cartoon voice ({speaker}) speaking expressively at a natural pace, studio quality."
        )
        input_ids = desc_tokenizer(voice_desc, return_tensors="pt").input_ids.to(device)
        prompt_input_ids = tokenizer(text, return_tensors="pt").input_ids.to(device)
        generation = model.generate(input_ids=input_ids, prompt_input_ids=prompt_input_ids)
        audio_arr = generation.cpu().numpy().squeeze()

        with tempfile.TemporaryDirectory() as tmpdir:
            wav_path = Path(tmpdir) / "parler_out.wav"
            sf.write(str(wav_path), audio_arr, model.config.sampling_rate)
            enc = subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(wav_path), "-codec:a", "libmp3lame", "-qscale:a", "2", str(output_mp3_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            if enc.returncode != 0 or not output_mp3_path.is_file():
                raise RuntimeError(f"FFmpeg MP3 encoding failed: {enc.stderr[-300:]}")

        return probe_audio_duration(output_mp3_path)
