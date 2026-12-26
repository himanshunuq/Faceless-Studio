import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import BulkImageJob, Project, Scene
from app.schemas import (
    BulkImageJobRead,
    BulkImageStartRequest,
    BulkSceneInput,
    BulkSceneStatusRead,
)
from app.services.image_generation.browser_manager import BrowserConnectionError, BrowserManager
from app.services.image_generation.meta_ai_client import MetaAiClient, validate_image_bytes


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_story_slug(title: str, project_id: int | None = None) -> str:
    """Create a filesystem-safe story slug without exposing unsafe characters."""
    ascii_part = re.sub(r"[^a-zA-Z0-9]+", "_", title.lower()).strip("_")
    if ascii_part:
        return ascii_part[:60]
    if project_id is not None:
        return f"project_{project_id}"
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:10]
    return f"story_{digest}"


def atomic_write_json(target_path: Path, payload: dict | list) -> None:
    """Write JSON atomically using a temporary file and os.replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target_path.parent), prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _is_non_retryable_error(error_msg: str) -> bool:
    low = (error_msg or "").lower()
    return any(
        tok in low
        for tok in ("captcha", "verify you are human", "login required", "sign in", "rate limit", "too many requests", "access denied")
    )


def _is_quota_error(error_msg: str) -> bool:
    low = (error_msg or "").lower()
    return any(
        tok in low
        for tok in ("rate limit", "too many requests", "quota", "429", "resource_exhausted", "daily limit")
    )


def _format_meta_ai_prompt(image_prompt: str) -> str:
    stripped = image_prompt.strip()
    low = stripped.lower()
    if low.startswith(("generate ", "imagine ", "create ")):
        return stripped
    return f"Generate an image of {stripped}"


def extract_agent4_tasks(
    story_title: str,
    project: Project | None,
    db_scenes: list[Scene],
    request_scenes: list[BulkSceneInput],
) -> list[dict]:
    """Agent 4 adapter: extract normalized scene prompt tasks without modifying Agent 4 logic."""
    handoff_aspect = "9:16"
    handoff_scenes_by_idx: dict[int, dict] = {}
    if project and project.story_handoff_json:
        try:
            ho = json.loads(project.story_handoff_json)
            handoff_aspect = str(ho.get("aspect_ratio") or "9:16")
            for idx, p in enumerate(ho.get("phases") or [], start=1):
                handoff_scenes_by_idx[idx] = p
        except Exception:
            pass

    tasks: list[dict] = []
    if request_scenes:
        for sc in sorted(request_scenes, key=lambda x: x.order_index):
            env_parts = [p for p in (sc.lighting_environment, sc.foreground_background) if p]
            tasks.append(
                {
                    "scene_id": sc.scene_id,
                    "scene_number": sc.order_index,
                    "story_phase": sc.story_phase,
                    "title": sc.title or f"Scene {sc.order_index}",
                    "image_prompt": sc.image_prompt,
                    "negative_prompt": sc.negative_prompt,
                    "character_ids": list(sc.character_ids),
                    "object_ids": list(sc.object_ids),
                    "character_description": sc.character_description,
                    "environment_description": " | ".join(env_parts),
                    "aspect_ratio": sc.aspect_ratio or handoff_aspect,
                    "status": "pending",
                    "attempts": 0,
                    "image_url": "",
                    "metadata_url": "",
                    "image_format": "",
                    "width": 0,
                    "height": 0,
                    "file_size_bytes": 0,
                    "error_message": "",
                    "updated_at": _utcnow_iso(),
                }
            )
        return tasks

    for sc in sorted(db_scenes, key=lambda x: x.order_index):
        env_parts = [p for p in (sc.lighting_environment, sc.visual_description) if p]
        tasks.append(
            {
                "scene_id": sc.id,
                "scene_number": sc.order_index,
                "story_phase": sc.story_phase,
                "title": sc.title or f"Scene {sc.order_index}",
                "image_prompt": sc.image_prompt,
                "negative_prompt": sc.negative_prompt,
                "character_ids": [],
                "object_ids": [],
                "character_description": sc.character_description,
                "environment_description": " | ".join(env_parts),
                "aspect_ratio": handoff_aspect,
                "status": "pending",
                "attempts": 0,
                "image_url": "",
                "metadata_url": "",
                "image_format": "",
                "width": 0,
                "height": 0,
                "file_size_bytes": 0,
                "error_message": "",
                "updated_at": _utcnow_iso(),
            }
        )
    return tasks


from app.services.agents.visual_supervisor import sync_bulk_job_completion_status


def _to_job_read(job: BulkImageJob) -> BulkImageJobRead:
    raw_scenes = json.loads(job.scenes_state_json or "[]")
    scenes = [BulkSceneStatusRead(**s) for s in raw_scenes]
    synced_status, _ = sync_bulk_job_completion_status(job.status, raw_scenes)
    completed = sum(1 for s in scenes if s.status == "completed")
    failed = sum(1 for s in scenes if s.status == "failed")
    pending = sum(1 for s in scenes if s.status in ("pending", "running"))
    fallback_pending = [int(s.scene_number) for s in scenes if s.status == "pending"] if job.status == "quota_exceeded" else []
    return BulkImageJobRead(
        job_id=job.id,
        project_id=job.project_id,
        story_title=job.story_title,
        story_slug=job.story_slug,
        status=synced_status,
        total_scenes=job.total_scenes,
        completed_scenes=completed,
        failed_scenes=failed,
        pending_scenes=pending,
        current_scene_number=job.current_scene_number,
        manifest_url=job.manifest_url,
        error_message=job.error_message,
        fallback_pending_scenes=fallback_pending,
        scenes=scenes,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


class ImageGenerationManager:
    """Sequential, resumable bulk image generation manager using MetaAiClient."""

    def __init__(self, client: MetaAiClient | None = None) -> None:
        self._client = client
        self._running_tasks: dict[str, asyncio.Task] = {}
        self._control_flags: dict[str, str] = {}  # job_id -> "pause" | "cancel"

    def _get_client(self) -> MetaAiClient:
        return self._client or MetaAiClient(BrowserManager())

    def _write_manifest(self, job: BulkImageJob, scenes: list[dict]) -> None:
        story_dir = settings.media_root_path / "output" / job.story_slug
        manifest_path = story_dir / "project_manifest.json"
        manifest = {
            "job_id": job.id,
            "project_id": job.project_id,
            "story_title": job.story_title,
            "story_slug": job.story_slug,
            "language": "hindi",
            "total_scenes": job.total_scenes,
            "target_duration_seconds": sum(int(s.get("duration_seconds", 7)) for s in scenes),
            "hook_line": scenes[0].get("dialogue_hindi", "") if scenes else "",
            "seekh": scenes[-1].get("dialogue_hindi", "") if scenes else "",
            "status": job.status,
            "completed_scenes": sum(1 for s in scenes if s["status"] == "completed"),
            "failed_scenes": sum(1 for s in scenes if s["status"] == "failed"),
            "updated_at": _utcnow_iso(),
            "scenes": [
                {
                    "scene_number": s["scene_number"],
                    "scene_id": s.get("scene_id"),
                    "story_phase": s["story_phase"],
                    "dialogue_hindi": s.get("dialogue_hindi", ""),
                    "speaker": s.get("speaker", "narrator"),
                    "status": s["status"],
                    "image_path": s.get("image_url", ""),
                    "image_url": s.get("image_url", ""),
                    "audio_path": s.get("audio_path", ""),
                    "qc": s.get("qc", "pending"),
                    "metadata_url": s.get("metadata_url", ""),
                    "width": s.get("width", 0),
                    "height": s.get("height", 0),
                    "file_size_bytes": s.get("file_size_bytes", 0),
                    "error_message": s.get("error_message", ""),
                }
                for s in scenes
            ],
        }
        atomic_write_json(manifest_path, manifest)

    def _verify_existing_scene_image(self, scene: dict) -> bool:
        img_url = scene.get("image_url", "")
        if scene.get("status") != "completed" or not img_url.startswith("/media/"):
            return False
        rel = img_url.removeprefix("/media/")
        disk_path = (settings.media_root_path / rel).resolve()
        if not disk_path.is_file():
            return False
        try:
            validate_image_bytes(disk_path.read_bytes())
            return True
        except Exception:
            return False

    def start_job(
        self,
        payload: BulkImageStartRequest,
        db: Session,
        session_factory: sessionmaker,
        run_in_background: bool = True,
    ) -> BulkImageJobRead:
        project: Project | None = None
        db_scenes: list[Scene] = []
        if payload.project_id is not None:
            project = db.get(Project, payload.project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            db_scenes = list(
                db.scalars(
                    select(Scene).where(Scene.project_id == project.id).order_by(Scene.order_index.asc())
                ).all()
            )

        story_title = (payload.story_title or (project.title if project else "")).strip()
        if not story_title:
            raise HTTPException(status_code=400, detail="story_title or project_id is required")

        story_slug = sanitize_story_slug(story_title, payload.project_id)

        # Duplicate job prevention
        active_dup = db.scalar(
            select(BulkImageJob).where(
                BulkImageJob.story_slug == story_slug,
                BulkImageJob.status.in_(["pending", "running", "paused"]),
            )
        )
        if active_dup:
            raise HTTPException(
                status_code=409,
                detail=f"A bulk image generation job ({active_dup.id}) is already {active_dup.status} for '{story_slug}'.",
            )

        tasks = extract_agent4_tasks(story_title, project, db_scenes, payload.scenes)
        if not tasks:
            raise HTTPException(status_code=400, detail="No scenes with image_prompt found to generate.")

        for t in tasks:
            if not str(t.get("image_prompt", "")).strip():
                raise HTTPException(status_code=400, detail=f"Scene {t['scene_number']} has an empty image_prompt.")

        job_id = f"bulk_{uuid.uuid4().hex[:10]}"
        manifest_url = f"/media/output/{story_slug}/project_manifest.json"
        job = BulkImageJob(
            id=job_id,
            project_id=payload.project_id,
            story_title=story_title,
            story_slug=story_slug,
            status="running",
            total_scenes=len(tasks),
            current_scene_number=tasks[0]["scene_number"],
            max_retries=payload.max_retries,
            retry_delay_seconds=payload.retry_delay_seconds,
            manifest_url=manifest_url,
            scenes_state_json=json.dumps(tasks, ensure_ascii=False),
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        self._write_manifest(job, tasks)

        if run_in_background:
            task = asyncio.create_task(self.process_job(job_id, session_factory, payload.timeout_seconds))
            self._running_tasks[job_id] = task

        return _to_job_read(job)

    async def process_job(
        self,
        job_id: str,
        session_factory: sessionmaker,
        timeout_seconds: int = 60,
    ) -> None:
        client = self._get_client()
        browser_session = None

        try:
            with session_factory() as db:
                job = db.get(BulkImageJob, job_id)
                if not job or job.status in ("cancelled", "completed"):
                    return
                scenes = json.loads(job.scenes_state_json or "[]")
                story_slug = job.story_slug
                max_retries = job.max_retries
                retry_delay = job.retry_delay_seconds

            for idx, scene in enumerate(scenes):
                # Check control flags before each scene
                flag = self._control_flags.get(job_id)
                if flag == "cancel":
                    self._finalize_job_status(job_id, session_factory, "cancelled", scenes, "Cancelled by user.")
                    return
                if flag == "pause":
                    self._finalize_job_status(job_id, session_factory, "paused", scenes, "Paused by user.")
                    return

                # Skip already completed valid scenes
                if self._verify_existing_scene_image(scene):
                    continue

                scene_num = int(scene["scene_number"])
                story_dir = settings.media_root_path / "output" / story_slug
                scene_dir_name = f"scene_{scene_num:02d}"
                scene_dir = story_dir / scene_dir_name
                url_prefix = f"/media/output/{story_slug}/{scene_dir_name}"
                file_prefix = f"scene_{scene_num:02d}"
                prompt_text = _format_meta_ai_prompt(scene["image_prompt"])

                scene["status"] = "running"
                scene["updated_at"] = _utcnow_iso()
                self._persist_progress(job_id, session_factory, "running", scene_num, scenes)

                succeeded = False
                last_err = ""

                for attempt in range(max_retries + 1):
                    scene["attempts"] = int(scene.get("attempts", 0)) + 1
                    try:
                        if browser_session is None:
                            browser_session = await client.browser_manager.connect()
                    except BrowserConnectionError as exc:
                        last_err = str(exc)
                        if _is_non_retryable_error(last_err):
                            break
                        if attempt < max_retries:
                            await asyncio.sleep(retry_delay)
                        continue

                    report = await client.generate_single_image(
                        prompt=prompt_text,
                        timeout_seconds=timeout_seconds,
                        output_dir=scene_dir,
                        public_url_prefix=url_prefix,
                        reuse_session=browser_session,
                        extra_metadata={
                            "scene_id": scene.get("scene_id"),
                            "scene_number": scene_num,
                            "story_phase": scene.get("story_phase"),
                            "character_ids": scene.get("character_ids", []),
                            "object_ids": scene.get("object_ids", []),
                            "negative_prompt": scene.get("negative_prompt", ""),
                        },
                    )

                    if report.status == "completed":
                        if report.image_path.startswith("/media/"):
                            src_disk = (settings.media_root_path / report.image_path.removeprefix("/media/")).resolve()
                            if src_disk.is_file():
                                ext = report.image_format or src_disk.suffix.lstrip(".")
                                flat_target = story_dir / f"{file_prefix}.{ext}"
                                if not flat_target.exists():
                                    shutil.copy2(src_disk, flat_target)
                        scene["status"] = "completed"
                        scene["image_url"] = report.image_path
                        scene["metadata_url"] = report.metadata_path
                        scene["image_format"] = report.image_format
                        scene["width"] = report.width
                        scene["height"] = report.height
                        scene["file_size_bytes"] = report.file_size_bytes
                        scene["error_message"] = ""
                        scene["updated_at"] = _utcnow_iso()
                        succeeded = True
                        break

                    last_err = report.error_message or "Unknown image generation error"
                    if _is_non_retryable_error(last_err):
                        # Pause immediately on CAPTCHA, login expiration, or rate limit
                        scene["status"] = "failed"
                        scene["error_message"] = last_err
                        scene["updated_at"] = _utcnow_iso()
                        if _is_quota_error(last_err):
                            for s in scenes:
                                if s.get("status") not in ("completed",):
                                    s["status"] = "pending"
                            self._finalize_job_status(
                                job_id,
                                session_factory,
                                "quota_exceeded",
                                scenes,
                                f"Meta AI daily quota exceeded at Scene {scene_num}. Approve fallback (Nano Banana) in dashboard to continue remaining scenes.",
                            )
                        else:
                            self._finalize_job_status(
                                job_id,
                                session_factory,
                                "paused",
                                scenes,
                                f"Paused at Scene {scene_num}: {last_err}",
                            )
                        return

                    # Reset browser session if disconnected
                    if "browser" in last_err.lower() or "target" in last_err.lower() or "closed" in last_err.lower():
                        await client.browser_manager.close(browser_session)
                        browser_session = None

                    if attempt < max_retries:
                        await asyncio.sleep(retry_delay)

                if not succeeded:
                    scene["status"] = "failed"
                    scene["error_message"] = last_err
                    scene["updated_at"] = _utcnow_iso()
                    # Save failed scene metadata atomically
                    atomic_write_json(
                        story_dir / f"{file_prefix}_failed.json",
                        [
                            {
                                "scene_id": scene.get("scene_id"),
                                "scene_number": scene_num,
                                "prompt": prompt_text,
                                "status": "failed",
                                "error_message": last_err,
                                "timestamp": _utcnow_iso(),
                            }
                        ],
                    )

                self._persist_progress(job_id, session_factory, "running", scene_num, scenes)

            # All scenes processed
            any_failed = any(s["status"] == "failed" for s in scenes)
            final_status = "failed" if any_failed else "completed"
            final_err = "One or more scenes failed image generation." if any_failed else ""
            self._finalize_job_status(job_id, session_factory, final_status, scenes, final_err)
        finally:
            self._running_tasks.pop(job_id, None)
            self._control_flags.pop(job_id, None)
            if browser_session is not None:
                await client.browser_manager.close(browser_session)

    def _persist_progress(
        self,
        job_id: str,
        session_factory: sessionmaker,
        status: str,
        current_scene_number: int | None,
        scenes: list[dict],
    ) -> None:
        with session_factory() as db:
            job = db.get(BulkImageJob, job_id)
            if not job:
                return
            job.status = status
            job.current_scene_number = current_scene_number
            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
            db.commit()
            db.refresh(job)
            self._write_manifest(job, scenes)

    def _finalize_job_status(
        self,
        job_id: str,
        session_factory: sessionmaker,
        status: str,
        scenes: list[dict],
        error_message: str,
    ) -> None:
        with session_factory() as db:
            job = db.get(BulkImageJob, job_id)
            if not job:
                return
            job.status = status
            job.error_message = error_message
            job.current_scene_number = None if status in ("completed", "cancelled") else job.current_scene_number
            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
            db.commit()
            db.refresh(job)
            self._write_manifest(job, scenes)

    def get_job(self, job_id: str, db: Session) -> BulkImageJobRead:
        job = db.get(BulkImageJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk image job not found")
        return _to_job_read(job)

    def list_jobs(self, project_id: int | None, db: Session) -> list[BulkImageJobRead]:
        stmt = select(BulkImageJob).order_by(BulkImageJob.created_at.desc()).limit(20)
        if project_id is not None:
            stmt = stmt.where(BulkImageJob.project_id == project_id)
        jobs = list(db.scalars(stmt).all())
        return [_to_job_read(j) for j in jobs]

    def pause_job(self, job_id: str, db: Session) -> BulkImageJobRead:
        job = db.get(BulkImageJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk image job not found")
        if job.status != "running":
            raise HTTPException(status_code=409, detail=f"Cannot pause job in status '{job.status}'.")
        self._control_flags[job_id] = "pause"
        job.status = "paused"
        db.commit()
        db.refresh(job)
        return _to_job_read(job)

    def cancel_job(self, job_id: str, db: Session) -> BulkImageJobRead:
        job = db.get(BulkImageJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk image job not found")
        if job.status in ("completed", "cancelled"):
            raise HTTPException(status_code=409, detail=f"Job is already '{job.status}'.")
        self._control_flags[job_id] = "cancel"
        job.status = "cancelled"
        db.commit()
        db.refresh(job)
        return _to_job_read(job)

    def approve_fallback(
        self,
        job_id: str,
        db: Session,
        session_factory: sessionmaker,
        run_in_background: bool = True,
    ) -> BulkImageJobRead:
        job = db.get(BulkImageJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk image job not found")
        if job.status != "quota_exceeded":
            raise HTTPException(status_code=409, detail=f"Job is not awaiting fallback approval (status '{job.status}').")
        scenes = json.loads(job.scenes_state_json or "[]")
        for sc in scenes:
            if sc.get("status") == "pending":
                sc["status"] = "fallback_approved"
                sc["error_message"] = "Approved for Nano Banana fallback generation."
        job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
        job.status = "fallback_approved"
        job.error_message = "Fallback approved by user. Remaining scenes will be generated via Nano Banana."
        db.commit()
        db.refresh(job)
        return self.get_job(job_id, db)

    def resume_job(
        self,
        job_id: str,
        db: Session,
        session_factory: sessionmaker,
        run_in_background: bool = True,
    ) -> BulkImageJobRead:
        job = db.get(BulkImageJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk image job not found")
        if job.status == "running" and job_id in self._running_tasks:
            raise HTTPException(status_code=409, detail="Job is already running.")
        if job.status in ("completed", "cancelled"):
            raise HTTPException(status_code=409, detail=f"Cannot resume job in status '{job.status}'.")

        self._control_flags.pop(job_id, None)
        job.status = "running"
        job.error_message = ""
        db.commit()
        db.refresh(job)

        if run_in_background:
            task = asyncio.create_task(self.process_job(job_id, session_factory))
            self._running_tasks[job_id] = task

        return _to_job_read(job)

    def retry_failed(
        self,
        job_id: str,
        db: Session,
        session_factory: sessionmaker,
        run_in_background: bool = True,
    ) -> BulkImageJobRead:
        job = db.get(BulkImageJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk image job not found")
        if job.status == "running" and job_id in self._running_tasks:
            raise HTTPException(status_code=409, detail="Job is currently running.")

        scenes = json.loads(job.scenes_state_json or "[]")
        for sc in scenes:
            if sc.get("status") == "failed":
                sc["status"] = "pending"
                sc["error_message"] = ""
        job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
        job.status = "running"
        job.error_message = ""
        db.commit()
        db.refresh(job)

        if run_in_background:
            task = asyncio.create_task(self.process_job(job_id, session_factory))
            self._running_tasks[job_id] = task

        return _to_job_read(job)


bulk_image_manager = ImageGenerationManager()
