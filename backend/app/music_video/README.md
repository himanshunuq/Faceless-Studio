# Gyaankegolu AI Cartoon Music Video Studio

Isolated, milestone-driven module inside Faceless-Studio (`backend/app/music_video/`).
Nothing in the original 7/8-agent storytelling studio is modified or broken.

## Project Output Structure

Every song creates its own isolated folder under `backend/projects/{project_slug}/`:

```text
projects/{project_name}/
├── input/       # Uploaded song file + verbatim lyrics.txt
├── characters/  # (Milestone 2) character_manifest.json + reference assets
├── storyboard/  # (Milestone 2/4) storyboard.json + timeline.json
├── prompts/     # (Milestone 2) scene_prompts.json
├── clips/       # (Milestone 3) generated video clips per scene
├── audio/       # Working master audio copy
├── renders/     # (Milestone 4) final.mp4 (1080x1920 & 1920x1080)
└── reports/     # music_analysis.json + (Milestone 5) qc_report.json
```

## Milestone Status

- **Milestone 1 (Implemented):** Backend foundation, Pydantic v2 schemas, project folder manager, FastAPI router (`/api/music-video`), `MusicAnalyzerAgent` (real duration, BPM, beats, energy curve, section segmentation, manual timing corrections), dedicated React page, and unit tests.
- **Milestone 2 (Implemented):** `CharacterDesignerAgent` (`characters/character_manifest.json` — original characters with locked clothing/colors/proportions), `CreativeDirectorAgent` (`storyboard/storyboard.json` — dynamic scene windows matched to real audio sections & verbatim lyrics), and `ScenePromptAgent` (`prompts/scene_prompts.json` — character-locked image & video prompts with negative prompts & style library cues).
- **Milestone 3 (Pending):** `AIVideoGeneratorAgent` replaceable provider adapters (retry, timeout, quota handling, real failure reporting) & character reference image rendering.
- **Milestone 4 (Pending):** `LyricsSyncAgent` (Whisper/alignment + karaoke subtitles) & `VideoEditorAgent` (FFmpeg H.264/AAC vertical + horizontal export).
- **Milestone 5 (Pending):** `QualityControllerAgent` (corrupt/black frame checks via OpenCV/FFmpeg, lyric spelling audit, selective scene regeneration) & full dashboard controls.

## API Endpoints (Milestone 1)

- `GET /api/music-video/health`
- `GET /api/music-video/projects`
- `POST /api/music-video/projects`
- `GET /api/music-video/projects/{slug}`
- `PUT /api/music-video/projects/{slug}/lyrics`
- `POST /api/music-video/projects/{slug}/audio` (multipart upload + auto analysis)
- `POST /api/music-video/projects/{slug}/analyze`
- `PUT /api/music-video/projects/{slug}/sections` (manual timing corrections)

## Remaining Limitations (Milestone 1)

- `librosa`, `numpy`, `whisper`, and `opencv-python` are not yet installed in `backend/.venv`. `MusicAnalyzerAgent` automatically uses **FFmpeg + pure-Python PCM DSP** (`analysis_engine: "ffmpeg_dsp"`) out of the box and upgrades to `librosa` automatically if installed.
- Vocal vs. instrumental labels in Milestone 1 are heuristic estimates based on energy and zero-crossing rate. Use the manual section editor until Whisper/Demucs alignment is added in Milestone 4.
- Image/video generation, lyrics alignment, FFmpeg assembly, and automated QC are **not implemented yet** (scheduled for Milestones 2–5).
