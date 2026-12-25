# Faceless-Studio (TunTunToli)

A production-oriented, **credit-safe 7-agent studio** for creating vertical **9:16** Hindi and English short-form videos for **YouTube Shorts, Instagram Reels, and Facebook Reels**.

It automates topic ideation, 6-phase scripting, continuity-checked storyboarding, pure-visual image generation (**Meta AI**), credit-safe image-to-video animation (**Google Flow / Veo**), real-media quality control, and final cinematic editing with natural Hindi voiceover (**Claude.ai** + local **FFmpeg** fallback).

For deep implementation details, DOM selectors, and troubleshooting notes, see [FACELESS_STUDIO_COMPLETE_GUIDE.txt](FACELESS_STUDIO_COMPLETE_GUIDE.txt).

---

## Architecture

```mermaid
flowchart LR
    A1["Agent 1: Research<br/>(Topics)"] --> A2["Agent 2: Script<br/>(6 Phases + Handoff)"]
    A2 --> A3["Agent 3: Storyboard<br/>(Continuity + Timing)"]
    A3 --> A4["Agent 4: Images<br/>(Meta AI + No-Text Gate)"]
    A4 --> A5["Agent 5: Video<br/>(Google Flow 3-Dots Animate)"]
    A5 --> A6["Agent 6: QC<br/>(Logic + Media Checks)"]
    A6 --> A7["Agent 7: Final Cut<br/>(Claude.ai + FFmpeg Fallback)"]
    A7 --> OUT["Final Exports<br/>(1080×1920 MP4)"]
```

## The 7-Agent Pipeline

| Agent | Module | Responsibility | Key Safeguards |
| :--- | :--- | :--- | :--- |
| **1. Research** | `ResearchAgent` | Generates niche-aligned topic ideas (`title`, `hook_question`, `angle`). | Deterministic fallback if Gemini is offline. |
| **2. Script** | `ContentScriptAgent` | Produces a 6-phase script (`DECLARE` → `ASSESSMENT` → `ISOLATE` → `PROCESS` → `BUILD` → `REVEAL`) and `StoryHandoffPayload`. | Strict phase-order schema validation; requires non-empty `hook_line` and `seekh`. |
| **3. Storyboard** | `ScenePlanningAgent` | Splits the script into timed vertical scenes (e.g., `10 × 6s = 60s`). | Enforces `character_id`/`object_id` validity, consecutive `start/end_object_state` continuity, and `±2s` duration tolerance. |
| **4. Images** | `ImagePromptAgent` + `MetaAiClient` | Builds pure-visual prompts and generates images in Meta AI. | Strips titles & meta-labels (`विज़ुअल गाइड`, `Visual Guide`, `(part 2/2)`), appends no-text suffix, and settles `4.5s` with `src`/`currentSrc` snapshots to prevent stale images. |
| **5. Video** | `AnimationPromptAgent` + `GoogleFlowClient` | Animates scene images in Google Flow / Veo (`360p · 6s · 9:16 · x1`). | SHA-256 + dHash duplicate-image gate, unique prompt gate, `+ Add media → Upload → 3-dots → Animate` workflow, ProseMirror `insert_text`, Start-chip dHash check, **never auto-retries post-submit**. |
| **6. QC** | `QualityControlAgent` | Runs logical and real-media checks on generated assets. | Flags duplicate start frames, resolution/sample-rate mismatches, frozen clips, and silent audio tracks. |
| **7. Final Export** | `ClaudeEditorClient` (+ `FFmpegAssembler` fallback) | Uploads `scene_1.mp4 .. scene_N.mp4` + `manifest.json` to Claude.ai with a production Hindi voiceover prompt, submits with `Enter`, and downloads the master MP4. | Story-slug clip discovery, waits for `"Uploading..."` to clear, validates MP4 magic bytes, runs `ffprobe`, saves to `media_storage/exports/`. |

---

## Key Engineering Highlights

- **Credit-Safe Video Automation:** Pre-submit validation runs with 0 credits spent. Once `Start generation` is clicked, `submission_confirmed` locks the scene so timeouts or interruptions never auto-spend credits again; download-only recovery and explicit UI retry tokens handle recovery safely.
- **Pure-Visual Image Prompts:** Every image prompt strips video titles, subtitles, and meta-labels and always ends with:
  `No text, no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks.`
- **Real Chrome CDP Session Reuse:** Connects directly to your authenticated Chrome window over `--remote-debugging-port=9222` using `os.path.expandvars` + `expanduser` profile resolution (`~/chrome-flow-profile`), avoiding Playwright login blocks.
- **Local FFmpeg Fallback:** Supports Lanczos `1080×1920` upscaling, `H.264` CRF 18, `AAC` 192 kbps, `+faststart`, `loudnorm=I=-16:TP=-1.5:LRA=11`, and 50 ms micro-fades.

---

## Tech Stack

- **Backend:** Python 3.13, FastAPI, SQLAlchemy, SQLite (`backend/studio.db`), Playwright, Pydantic
- **Frontend:** React, TypeScript, Vite, Tailwind CSS, Lucide Icons
- **Media:** FFmpeg / ffprobe, perceptual dHash (`image_hash.py`)
- **External Integrations:** Gemini API, Meta AI, Google Flow / Veo, Claude.ai

## Project Structure

```text
Faceless-Studio/
├── backend/
│   ├── app/
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── routers/
│   │   │   ├── exports.py        # Agent 7 (Claude.ai + FFmpeg fallback)
│   │   │   ├── scenes.py         # Scene CRUD & prompt deduplication
│   │   │   └── ...
│   │   └── services/
│   │       ├── agents/           # Agents 1–6 & QualityControlAgent
│   │       ├── image_generation/ # BrowserManager & MetaAiClient
│   │       ├── video_generation/ # GoogleFlowClient, ClaudeEditorClient, image_hash
│   │       ├── providers/        # Gemini service & text prompt builders
│   │       └── ffmpeg_assembler.py
│   └── tests/                    # 42 automated tests
├── frontend/
│   └── src/
│       ├── api/client.ts
│       ├── components/BulkVideoGeneratorSection.tsx
│       └── pages/DashboardOverview.tsx
├── FACELESS_STUDIO_COMPLETE_GUIDE.txt
└── README.md
```

---

## Quick Start

### Prerequisites
- macOS / Linux with **Python 3.11+**, **Node.js 18+**, **Google Chrome**, and **FFmpeg** (`brew install ffmpeg` on macOS).

### 1. Configure Environment
```bash
cp .env.example .env
# Also configure backend/.env if starting Uvicorn from inside backend/
```
Key variables:
```env
CHROME_CDP_URL=http://127.0.0.1:9222
DATABASE_URL=sqlite:///./studio.db
MEDIA_ROOT=./media_storage
AI_TEXT_PROVIDER=gemini
GEMINI_API_KEY=<your-gemini-api-key>
GEMINI_MODEL=gemini-3.5-flash
```

### 2. Launch Chrome with Remote Debugging (Once per Session)
Sign in once to **Google Flow**, **Meta AI**, and **Claude.ai** in this normal Chrome window:
```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/chrome-flow-profile" \
  "https://flow.google.com/project/c339f1b4-c921-4edc-a7b3-1767c60c288f" &
```

### 3. Start Backend (`http://127.0.0.1:8000`)
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 4. Start Frontend (`http://localhost:5173`)
```bash
cd frontend
npm install
npm run dev -- --port 5173
```

---

## Core API Endpoints

| Area | Endpoint | Purpose |
| :--- | :--- | :--- |
| **Health** | `GET /api/health` | Backend liveness check |
| **AI / Script** | `POST /api/ai/topics`, `POST /api/ai/projects/{id}/generate-script` | Agents 1–2 |
| **Storyboard** | `POST /api/ai/projects/{id}/generate-storyboard`, `POST /api/projects/{id}/scenes/deduplicate-prompts` | Agent 3 & prompt uniqueness |
| **Images** | `POST /api/images/bulk/start` | Agent 4 bulk Meta AI generation |
| **Videos** | `POST /api/videos/bulk/start`, `POST /api/videos/bulk/{job_id}/scenes/{n}/recover-download` | Agent 5 Google Flow generation & download-only recovery |
| **QC** | `GET /api/review/projects/{id}/qa` | Agent 6 QA report |
| **Final Export** | `GET /api/exports/projects/{id}/claude-prompt`, `POST /api/exports/projects/{id}/claude-assemble` | Agent 7 Claude.ai combiner |
| **FFmpeg Fallback** | `POST /api/exports/projects/{id}/render` | Local 1080×1920 assembly |

---

## Verification

```bash
# Backend test suite (42 tests)
backend/.venv/bin/python -m pytest backend/tests/ -q

# Frontend type-check & production build
cd frontend && npm run build
```

## Troubleshooting

- **Agent 5 opens a new logged-out Chrome:** Confirm `curl http://127.0.0.1:9222/json/version` responds before running Agent 5.
- **Google Flow safety block ("minor in an unsafe context"):** Remove trigger adjectives (e.g., `blushing deeply`, `biting lip`, `flushed cheeks`, `shyly`) and use wholesome cartoon actions; Google auto-refunds blocked credits.
- **Generic fallback scenes:** Verify `GEMINI_API_KEY` is valid and the Dashboard shows no fallback warning banner.
- **Clear dev caches safely:** Delete `backend/**/__pycache__`, `.pytest_cache`, `frontend/node_modules/.vite`, and `frontend/dist` (never delete `backend/studio.db` or `backend/media_storage/`).
