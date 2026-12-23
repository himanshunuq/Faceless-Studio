# AI-Powered Faceless Video Creation Studio

A practical, modular studio for creating **YouTube Shorts, Instagram Reels, and Facebook Reels** (9:16 vertical) in Hindi and English using free-tier / manual-first AI workflows.

## Project Architecture

- **Frontend (`frontend/`)**: React + TypeScript + Vite + Tailwind CSS + Lucide icons.
- **Backend (`backend/`)**: Python + FastAPI + SQLAlchemy + SQLite (`studio.db`) + local media storage (`media_storage/`).
- **Video Processing (Phase 4)**: FFmpeg (install via `brew install ffmpeg` on macOS).
- **Provider Abstraction (`backend/app/services/providers/base.py`)**: Clean interfaces for future Text AI, TTS, and Official Publishing integrations.

## External AI Service Notes (No Fake Automation)

| Service | Official Public API? | Free Tier / Auth Notes | Studio Workflow |
| :--- | :--- | :--- | :--- |
| **Meta AI** | No public consumer image-gen API | Web UI only | Copy scene image prompt -> generate in Meta AI -> manual **Import Image** |
| **Muse AI** | No public consumer image-gen API | Web UI only | Copy scene image prompt -> generate in Muse AI -> manual **Import Image** |
| **Google Flow / Veo** | Limited Vertex AI / Gemini API (paid/quota) | Web UI free-tier / credits | Copy video prompt + upload image -> generate clip -> manual **Import Video Clip** |
| **Hindi Voiceover (TTS)** | Optional (e.g., Google Cloud TTS free tier, ElevenLabs limited free tier) | API key via `.env` | Manual audio import supported immediately; provider adapter ready for Phase 4 |

## Setup Instructions

### 1. Environment Variables
```bash
cp .env.example .env
```

### 2. Backend (FastAPI + SQLite)
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
Run backend tests:
```bash
cd backend
.venv/bin/pytest -v
```

### 3. Frontend (React + Vite + Tailwind)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.
