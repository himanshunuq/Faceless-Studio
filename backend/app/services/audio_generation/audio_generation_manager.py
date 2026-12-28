"""Bulk Hindi Audio Generation Manager with per-scene status, duration QC check, and startup recovery."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import Asset, BulkAudioJob, Project, Scene
from app.schemas import BulkAudioJobRead, BulkAudioSceneStatusRead, BulkAudioStartRequest
from app.services.audio_generation.hindi_tts_service import HindiTTSService


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (text or "story").strip().lower()).strip("_")
    return cleaned[:80] or "story"


def recover_interrupted_audio_jobs(db: Session) -> int:
    """Mark any running BulkAudioJob as paused on backend startup."""
    interrupted = db.query(BulkAudioJob).filter(BulkAudioJob.status == "running").all()
    for job in interrupted:
        job.status = "paused"
        job.error_message = "Interrupted by backend restart; ready to resume."
    if interrupted:
        db.commit()
    return len(interrupted)


class BulkAudioGenerationManager:
    """Manages background Hindi TTS generation per scene with path security and duration QC."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancel_flags: dict[str, bool] = {}
        self._pause_flags: dict[str, bool] = {}

    def _job_to_read(self, job: BulkAudioJob) -> BulkAudioJobRead:
        scenes_raw = json.loads(job.scenes_state_json or "[]")
        scenes = [BulkAudioSceneStatusRead(**s) for s in scenes_raw]
        completed = sum(1 for s in scenes if s.status == "completed")
        failed = sum(1 for s in scenes if s.status in ("failed", "qc_failed"))
        pending = sum(1 for s in scenes if s.status in ("pending", "generating"))
        return BulkAudioJobRead(
            job_id=job.id,
            project_id=job.project_id,
            story_title=job.story_title,
            story_slug=job.story_slug,
            provider=job.provider,
            status=job.status,
            total_scenes=job.total_scenes,
            completed_scenes=completed,
            failed_scenes=failed,
            pending_scenes=pending,
            current_scene_number=job.current_scene_number,
            error_message=job.error_message,
            scenes=scenes,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def start_job(
        self,
        payload: BulkAudioStartRequest,
        db: Session,
        session_factory: sessionmaker,
        tts_service: HindiTTSService | None = None,
    ) -> BulkAudioJobRead:
        story_title = payload.story_title.strip()
        scene_inputs = list(payload.scenes)

        if payload.project_id is not None:
            project = db.get(Project, payload.project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            if not story_title:
                story_title = project.title
            if not scene_inputs:
                db_scenes = (
                    db.query(Scene)
                    .filter(Scene.project_id == project.id)
                    .order_by(Scene.order_index.asc())
                    .all()
                )
                for sc in db_scenes:
                    line = (sc.dialogue_hindi or sc.narration_text or "").strip()
                    scene_inputs.append(
                        {
                            "scene_id": sc.id,
                            "order_index": sc.order_index,
                            "title": sc.title,
                            "dialogue_hindi": line,
                            "speaker": sc.speaker or "narrator",
                            "duration_seconds": sc.duration_seconds,
                        }
                    )

        if not scene_inputs:
            raise HTTPException(status_code=400, detail="No scenes found for audio generation.")

        story_title = story_title or "Gyaankegolu Story"
        story_slug = _slugify(story_title)
        job_id = f"aud_{uuid.uuid4().hex[:12]}"
        provider = (tts_service.provider if tts_service else settings.tts_provider or "piper").lower()

        scenes_state: list[dict] = []
        for idx, item in enumerate(scene_inputs, start=1):
            d = item if isinstance(item, dict) else item.model_dump()
            scenes_state.append(
                {
                    "scene_id": d.get("scene_id"),
                    "scene_number": int(d.get("order_index", idx)),
                    "title": str(d.get("title") or f"Scene {idx}"),
                    "dialogue_hindi": str(d.get("dialogue_hindi") or "").strip(),
                    "speaker": str(d.get("speaker") or "narrator"),
                    "scene_duration_seconds": int(d.get("duration_seconds") or 7),
                    "audio_duration_seconds": 0.0,
                    "status": "pending",
                    "audio_path": "",
                    "error_message": "",
                    "updated_at": _utcnow_iso(),
                }
            )

        job = BulkAudioJob(
            id=job_id,
            project_id=payload.project_id,
            story_title=story_title[:200],
            story_slug=story_slug,
            provider=provider,
            status="running",
            total_scenes=len(scenes_state),
            current_scene_number=scenes_state[0]["scene_number"],
            scenes_state_json=json.dumps(scenes_state, ensure_ascii=False),
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        with self._lock:
            self._cancel_flags[job_id] = False
            self._pause_flags[job_id] = False

        thread = threading.Thread(
            target=self._run_worker,
            args=(job_id, session_factory, tts_service),
            daemon=True,
        )
        thread.start()
        return self._job_to_read(job)

    def _run_worker(
        self,
        job_id: str,
        session_factory: sessionmaker,
        tts_service: HindiTTSService | None = None,
    ) -> None:
        service = tts_service or HindiTTSService()
        media_root = settings.media_root_path.resolve()

        with session_factory() as db:
            job = db.get(BulkAudioJob, job_id)
            if not job:
                return
            scenes_state = json.loads(job.scenes_state_json or "[]")
            out_dir = (media_root / "audio" / job.story_slug).resolve()
            if not out_dir.is_relative_to(media_root):
                job.status = "failed"
                job.error_message = "Unsafe audio output directory outside media_root"
                db.commit()
                return
            out_dir.mkdir(parents=True, exist_ok=True)

            for sc_state in scenes_state:
                with self._lock:
                    if self._cancel_flags.get(job_id):
                        job.status = "cancelled"
                        db.commit()
                        return
                    if self._pause_flags.get(job_id):
                        job.status = "paused"
                        db.commit()
                        return

                if sc_state["status"] == "completed":
                    continue

                scene_num = sc_state["scene_number"]
                job.current_scene_number = scene_num
                sc_state["status"] = "generating"
                sc_state["updated_at"] = _utcnow_iso()
                job.scenes_state_json = json.dumps(scenes_state, ensure_ascii=False)
                db.commit()

                # Update Scene DB status
                db_scene = db.get(Scene, sc_state["scene_id"]) if sc_state.get("scene_id") else None
                if db_scene:
                    db_scene.audio_status = "generating"
                    db.commit()

                dialogue = (sc_state.get("dialogue_hindi") or "").strip()
                if not dialogue:
                    sc_state["status"] = "failed"
                    sc_state["error_message"] = "Missing dialogue_hindi for scene."
                    sc_state["updated_at"] = _utcnow_iso()
                    if db_scene:
                        db_scene.audio_status = "failed"
                    job.scenes_state_json = json.dumps(scenes_state, ensure_ascii=False)
                    db.commit()
                    continue

                # Non-overwriting target filename
                target_file = out_dir / f"scene_{scene_num}.mp3"
                if target_file.exists():
                    target_file = out_dir / f"scene_{scene_num}_{uuid.uuid4().hex[:6]}.mp3"
                resolved_target = target_file.resolve()
                if not resolved_target.is_relative_to(media_root):
                    sc_state["status"] = "failed"
                    sc_state["error_message"] = "Unsafe audio path outside media_root."
                    if db_scene:
                        db_scene.audio_status = "failed"
                    job.scenes_state_json = json.dumps(scenes_state, ensure_ascii=False)
                    db.commit()
                    continue

                try:
                    actual_dur = service.synthesize_to_mp3(
                        dialogue, resolved_target, speaker=sc_state.get("speaker", "narrator")
                    )
                    rel_url = f"/media/{resolved_target.relative_to(media_root).as_posix()}"
                    sc_state["audio_duration_seconds"] = round(actual_dur, 2)
                    sc_state["audio_path"] = rel_url
                    sc_state["updated_at"] = _utcnow_iso()

                    max_dur = float(sc_state.get("scene_duration_seconds") or 7)
                    if actual_dur > max_dur + 0.25:
                        sc_state["status"] = "qc_failed"
                        sc_state["error_message"] = (
                            f"Audio duration {actual_dur:.2f}s exceeds scene duration {max_dur:.0f}s (QC fail; not trimmed)"
                        )
                        if db_scene:
                            db_scene.audio_path = rel_url
                            db_scene.audio_status = "failed"
                    else:
                        sc_state["status"] = "completed"
                        sc_state["error_message"] = ""
                        if db_scene:
                            db_scene.audio_path = rel_url
                            db_scene.audio_status = "completed"
                        if job.project_id:
                            db.add(
                                Asset(
                                    project_id=job.project_id,
                                    scene_id=sc_state.get("scene_id"),
                                    asset_type="voiceover",
                                    source_tool=service.provider,
                                    file_name=resolved_target.name,
                                    file_path=rel_url,
                                    mime_type="audio/mpeg",
                                    file_size_bytes=resolved_target.stat().st_size if resolved_target.is_file() else 0,
                                    notes=f"Hindi TTS ({sc_state.get('speaker', 'narrator')}, {actual_dur:.2f}s)",
                                )
                            )
                except Exception as exc:
                    sc_state["status"] = "failed"
                    sc_state["error_message"] = str(exc)
                    sc_state["updated_at"] = _utcnow_iso()
                    if db_scene:
                        db_scene.audio_status = "failed"

                job.scenes_state_json = json.dumps(scenes_state, ensure_ascii=False)
                db.commit()

            any_failed = any(s["status"] in ("failed", "qc_failed") for s in scenes_state)
            job.status = "failed" if any_failed else "completed"
            job.current_scene_number = None
            if any_failed:
                job.error_message = "One or more scenes failed audio generation or duration QC."
            db.commit()

    def pause_job(self, job_id: str, db: Session) -> BulkAudioJobRead:
        job = db.get(BulkAudioJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk audio job not found")
        with self._lock:
            self._pause_flags[job_id] = True
        if job.status == "running":
            job.status = "paused"
            db.commit()
            db.refresh(job)
        return self._job_to_read(job)

    def resume_job(self, job_id: str, db: Session, session_factory: sessionmaker, tts_service: HindiTTSService | None = None) -> BulkAudioJobRead:
        job = db.get(BulkAudioJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk audio job not found")
        with self._lock:
            self._pause_flags[job_id] = False
            self._cancel_flags[job_id] = False
        job.status = "running"
        job.error_message = ""
        db.commit()
        db.refresh(job)
        threading.Thread(target=self._run_worker, args=(job_id, session_factory, tts_service), daemon=True).start()
        return self._job_to_read(job)

    def retry_failed(self, job_id: str, db: Session, session_factory: sessionmaker, tts_service: HindiTTSService | None = None) -> BulkAudioJobRead:
        job = db.get(BulkAudioJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk audio job not found")
        scenes_state = json.loads(job.scenes_state_json or "[]")
        for s in scenes_state:
            if s["status"] in ("failed", "qc_failed"):
                s["status"] = "pending"
                s["error_message"] = ""
        job.scenes_state_json = json.dumps(scenes_state, ensure_ascii=False)
        job.status = "running"
        job.error_message = ""
        db.commit()
        db.refresh(job)
        with self._lock:
            self._pause_flags[job_id] = False
            self._cancel_flags[job_id] = False
        threading.Thread(target=self._run_worker, args=(job_id, session_factory, tts_service), daemon=True).start()
        return self._job_to_read(job)

    def cancel_job(self, job_id: str, db: Session) -> BulkAudioJobRead:
        job = db.get(BulkAudioJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk audio job not found")
        with self._lock:
            self._cancel_flags[job_id] = True
        job.status = "cancelled"
        db.commit()
        db.refresh(job)
        return self._job_to_read(job)

    def get_job(self, job_id: str, db: Session) -> BulkAudioJobRead:
        job = db.get(BulkAudioJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk audio job not found")
        return self._job_to_read(job)

    def get_latest_project_job(self, project_id: int, db: Session) -> BulkAudioJobRead | None:
        job = (
            db.query(BulkAudioJob)
            .filter(BulkAudioJob.project_id == project_id)
            .order_by(BulkAudioJob.created_at.desc())
            .first()
        )
        return self._job_to_read(job) if job else None


bulk_audio_manager = BulkAudioGenerationManager()
