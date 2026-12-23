import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
import uuid
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.models import BulkVideoJob, Project, Scene, VideoRetryApprovalToken
from app.schemas import (
    BulkVideoJobRead,
    BulkVideoSceneInput,
    BulkVideoSceneStatusRead,
    BulkVideoStartRequest,
    VideoApproveRetryRequest,
    VideoRetryApprovalChallengeResponse,
)
from app.services.image_generation.browser_manager import BrowserConnectionError, BrowserManager
from app.services.image_generation.image_generation_manager import atomic_write_json, sanitize_story_slug
from app.services.video_generation.google_flow_client import (
    FlowPostSubmitUncertainError,
    FlowPreSubmitError,
    GoogleFlowClient,
)


APPROVAL_SOURCE_EXPECTED = "studio_ui"
APPROVAL_TOKEN_TTL_SECONDS = 120


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _utcnow_iso() -> str:
    return _utcnow().isoformat()


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target_path.parent), prefix=".tmp_", suffix=target_path.suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, target_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _to_job_read(job: BulkVideoJob) -> BulkVideoJobRead:
    raw_scenes = json.loads(job.scenes_state_json or "[]")
    scenes = [BulkVideoSceneStatusRead(**s) for s in raw_scenes]
    completed = sum(1 for s in scenes if s.status == "completed")
    failed = sum(1 for s in scenes if s.status in ("failed_pre_submit", "failed_download"))
    uncertain = sum(1 for s in scenes if s.status == "uncertain_post_submit")
    pending = sum(1 for s in scenes if s.status in ("pending", "submitting", "submitted_waiting", "downloading"))
    return BulkVideoJobRead(
        job_id=job.id,
        project_id=job.project_id,
        story_title=job.story_title,
        story_slug=job.story_slug,
        status=job.status,
        total_scenes=job.total_scenes,
        completed_scenes=completed,
        failed_scenes=failed,
        uncertain_scenes=uncertain,
        pending_scenes=pending,
        current_scene_number=job.current_scene_number,
        manifest_url=job.manifest_url,
        error_message=job.error_message,
        scenes=scenes,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


class BulkVideoGenerationManager:
    """Manages Google Flow video generation with strict credit-safety and approval gating."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._pause_flags: set[str] = set()
        self._cancel_flags: set[str] = set()

    def _story_dir(self, story_slug: str) -> Path:
        return settings.media_root_path / "videos" / story_slug

    def _save_manifest(self, job: BulkVideoJob, scenes: list[dict]) -> None:
        story_dir = self._story_dir(job.story_slug)
        manifest_path = story_dir / "manifest.json"
        payload = {
            "job_id": job.id,
            "project_id": job.project_id,
            "story_title": job.story_title,
            "story_slug": job.story_slug,
            "status": job.status,
            "total_scenes": job.total_scenes,
            "updated_at": _utcnow_iso(),
            "scenes": scenes,
        }
        atomic_write_json(manifest_path, payload)
        job.manifest_url = f"/media/videos/{job.story_slug}/manifest.json"

    def _build_scene_tasks(self, db_scenes: list[Scene], request_scenes: list[BulkVideoSceneInput]) -> list[dict]:
        tasks: list[dict] = []
        if request_scenes:
            for sc in sorted(request_scenes, key=lambda x: x.order_index):
                tasks.append(
                    {
                        "scene_id": sc.scene_id,
                        "scene_number": sc.order_index,
                        "title": sc.title or f"Scene {sc.order_index}",
                        "video_prompt": sc.video_prompt,
                        "image_path": sc.image_path,
                        "duration_seconds": sc.duration_seconds,
                        "status": "pending",
                        "submission_confirmed": False,
                        "attempts": 0,
                        "generated_video_url": "",
                        "video_url_type": "",
                        "flow_project_url": "",
                        "local_video_path": "",
                        "video_url": "",
                        "video_format": "",
                        "file_size_bytes": 0,
                        "error_message": "",
                        "updated_at": _utcnow_iso(),
                    }
                )
            return tasks

        for sc in sorted(db_scenes, key=lambda x: x.order_index):
            prompt = (sc.video_prompt or sc.visual_description or sc.title).strip()
            tasks.append(
                {
                    "scene_id": sc.id,
                    "scene_number": sc.order_index,
                    "title": sc.title or f"Scene {sc.order_index}",
                    "video_prompt": prompt,
                    "image_path": "",
                    "duration_seconds": sc.duration_seconds or 5,
                    "status": "pending",
                    "submission_confirmed": False,
                    "attempts": 0,
                    "generated_video_url": "",
                    "video_url_type": "",
                    "flow_project_url": "",
                    "local_video_path": "",
                    "video_url": "",
                    "video_format": "",
                    "file_size_bytes": 0,
                    "error_message": "",
                    "updated_at": _utcnow_iso(),
                }
            )
        return tasks

    def start_job(self, payload: BulkVideoStartRequest, db: Session, session_factory: sessionmaker) -> BulkVideoJobRead:
        project: Project | None = None
        db_scenes: list[Scene] = []
        if payload.project_id is not None:
            project = db.get(Project, payload.project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            db_scenes = list(
                db.scalars(select(Scene).where(Scene.project_id == project.id).order_by(Scene.order_index)).all()
            )

        story_title = (payload.story_title or (project.title if project else "") or "Untitled Story").strip()
        story_slug = sanitize_story_slug(story_title, payload.project_id)
        tasks = self._build_scene_tasks(db_scenes, payload.scenes)
        if not tasks:
            raise HTTPException(status_code=400, detail="No storyboard scenes available for video generation")

        job_id = f"vid_{uuid.uuid4().hex[:12]}"
        job = BulkVideoJob(
            id=job_id,
            project_id=payload.project_id,
            story_title=story_title,
            story_slug=story_slug,
            status="running",
            total_scenes=len(tasks),
            current_scene_number=tasks[0]["scene_number"],
            scenes_state_json=json.dumps(tasks, ensure_ascii=False),
        )
        self._save_manifest(job, tasks)
        db.add(job)
        db.commit()
        db.refresh(job)

        self._launch_worker(job_id, payload.timeout_seconds, session_factory)
        return _to_job_read(job)

    def _launch_worker(self, job_id: str, timeout_seconds: int, session_factory: sessionmaker) -> None:
        self._pause_flags.discard(job_id)
        self._cancel_flags.discard(job_id)
        existing = self._tasks.get(job_id)
        if existing and not existing.done():
            return
        self._tasks[job_id] = asyncio.create_task(self._run_job(job_id, timeout_seconds, session_factory))

    async def _run_job(self, job_id: str, timeout_seconds: int, session_factory: sessionmaker) -> None:
        browser_mgr = BrowserManager()
        client = GoogleFlowClient()
        session = None

        try:
            session = await browser_mgr.connect()
        except BrowserConnectionError as exc:
            with session_factory() as db:
                job = db.get(BulkVideoJob, job_id)
                if job:
                    job.status = "failed"
                    job.error_message = str(exc)
                    db.commit()
            return

        try:
            while True:
                if job_id in self._cancel_flags:
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            job.status = "cancelled"
                            job.current_scene_number = None
                            db.commit()
                    break

                if job_id in self._pause_flags:
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            job.status = "paused"
                            db.commit()
                    break

                with session_factory() as db:
                    job = db.get(BulkVideoJob, job_id)
                    if not job:
                        break
                    scenes = json.loads(job.scenes_state_json or "[]")
                    next_idx = next((i for i, s in enumerate(scenes) if s["status"] == "pending"), None)
                    if next_idx is None:
                        has_uncertain = any(s["status"] == "uncertain_post_submit" for s in scenes)
                        has_failed = any(s["status"] in ("failed_pre_submit", "failed_download") for s in scenes)
                        job.status = "paused" if has_uncertain else ("failed" if has_failed else "completed")
                        job.current_scene_number = None
                        self._save_manifest(job, scenes)
                        db.commit()
                        break

                    sc = scenes[next_idx]
                    # HARD CREDIT-SAFETY GUARD: Never auto-generate if submission was already confirmed.
                    if sc.get("submission_confirmed"):
                        sc["status"] = "uncertain_post_submit"
                        sc["error_message"] = "Credit-safety guard: submission already confirmed; requires manual approval or download-only recovery."
                        sc["updated_at"] = _utcnow_iso()
                        job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
                        self._save_manifest(job, scenes)
                        db.commit()
                        continue

                    sc["status"] = "submitting"
                    sc["attempts"] = int(sc.get("attempts", 0)) + 1
                    sc["updated_at"] = _utcnow_iso()
                    job.current_scene_number = sc["scene_number"]
                    job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
                    db.commit()
                    prompt = sc["video_prompt"]
                    image_path = sc.get("image_path", "")
                    scene_number = sc["scene_number"]
                    story_slug = job.story_slug

                try:
                    result = await client.generate_scene_video(
                        session.page,
                        prompt=prompt,
                        image_path=image_path,
                        timeout_seconds=timeout_seconds,
                    )
                    filename = f"scene_{scene_number}.{result.video_format}"
                    local_path = self._story_dir(story_slug) / filename
                    _atomic_write_bytes(local_path, result.video_bytes)

                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            scenes = json.loads(job.scenes_state_json or "[]")
                            sc = scenes[next_idx]
                            sc["status"] = "completed"
                            sc["submission_confirmed"] = True
                            sc["generated_video_url"] = result.generated_video_url
                            sc["video_url_type"] = result.video_url_type
                            sc["flow_project_url"] = result.flow_project_url
                            sc["local_video_path"] = str(local_path)
                            sc["video_url"] = f"/media/videos/{story_slug}/{filename}"
                            sc["video_format"] = result.video_format
                            sc["file_size_bytes"] = len(result.video_bytes)
                            sc["error_message"] = ""
                            sc["updated_at"] = _utcnow_iso()
                            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
                            self._save_manifest(job, scenes)
                            db.commit()
                except FlowPostSubmitUncertainError as exc:
                    # CREDIT-SAFETY: Do NOT auto-retry after clicking Generate.
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            scenes = json.loads(job.scenes_state_json or "[]")
                            sc = scenes[next_idx]
                            sc["status"] = "uncertain_post_submit"
                            sc["submission_confirmed"] = True
                            sc["flow_project_url"] = exc.flow_project_url or sc.get("flow_project_url", "")
                            sc["generated_video_url"] = exc.generated_video_url or sc.get("generated_video_url", "")
                            sc["video_url_type"] = exc.video_url_type or sc.get("video_url_type", "")
                            sc["error_message"] = str(exc)
                            sc["updated_at"] = _utcnow_iso()
                            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
                            self._save_manifest(job, scenes)
                            db.commit()
                except FlowPreSubmitError as exc:
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            scenes = json.loads(job.scenes_state_json or "[]")
                            sc = scenes[next_idx]
                            sc["status"] = "failed_pre_submit"
                            sc["submission_confirmed"] = False
                            sc["error_message"] = str(exc)
                            sc["updated_at"] = _utcnow_iso()
                            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
                            self._save_manifest(job, scenes)
                            db.commit()
        finally:
            await browser_mgr.close(session)

    def _validate_approval_source(self, approval_source: str | None) -> str:
        """
        Validate X-Studio-Approval-Source header.

        NOTE ON SECURITY BOUNDARY: This header is an anti-CSRF / anti-accidental-script
        guard for Studio UI requests, NOT genuine cryptographic human authentication,
        because any local API client can set custom HTTP headers.
        """
        if (approval_source or "").strip() != APPROVAL_SOURCE_EXPECTED:
            raise HTTPException(
                status_code=403,
                detail="Missing or invalid X-Studio-Approval-Source header (expected 'studio_ui').",
            )
        return APPROVAL_SOURCE_EXPECTED

    def request_retry_approval(
        self,
        job_id: str,
        scene_number: int,
        operation: str,
        approval_source: str | None,
        db: Session,
    ) -> VideoRetryApprovalChallengeResponse:
        source = self._validate_approval_source(approval_source)
        job = db.get(BulkVideoJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk video job not found")

        scenes = json.loads(job.scenes_state_json or "[]")
        target = next((s for s in scenes if s["scene_number"] == scene_number), None)
        if not target:
            raise HTTPException(status_code=404, detail=f"Scene {scene_number} not found in job {job_id}")
        if target["status"] not in ("uncertain_post_submit", "failed_pre_submit", "failed_download"):
            raise HTTPException(
                status_code=409,
                detail=f"Scene {scene_number} is in status '{target['status']}' and does not need retry approval.",
            )

        raw_token = secrets.token_urlsafe(32)
        expires_at = _utcnow() + timedelta(seconds=APPROVAL_TOKEN_TTL_SECONDS)
        record = VideoRetryApprovalToken(
            token_hash=_hash_token(raw_token),
            job_id=job_id,
            scene_number=scene_number,
            operation=operation,
            approval_source=source,
            expires_at=expires_at,
            consumed_at=None,
        )
        db.add(record)
        db.commit()

        return VideoRetryApprovalChallengeResponse(
            approval_token=raw_token,
            job_id=job_id,
            scene_number=scene_number,
            operation=operation,
            expires_at=expires_at,
        )

    def approve_retry(
        self,
        job_id: str,
        payload: VideoApproveRetryRequest,
        approval_source: str | None,
        db: Session,
        session_factory: sessionmaker,
    ) -> BulkVideoJobRead:
        """
        Atomically consume a single-use, scene- and operation-bound approval token
        before resetting a single scene for re-generation.
        """
        self._validate_approval_source(approval_source)
        now = _utcnow()
        token_hash = _hash_token(payload.approval_token)

        stmt = (
            update(VideoRetryApprovalToken)
            .where(
                VideoRetryApprovalToken.token_hash == token_hash,
                VideoRetryApprovalToken.job_id == job_id,
                VideoRetryApprovalToken.scene_number == payload.scene_number,
                VideoRetryApprovalToken.operation == payload.operation,
                VideoRetryApprovalToken.consumed_at.is_(None),
                VideoRetryApprovalToken.expires_at > now,
            )
            .values(consumed_at=now)
        )
        res = db.execute(stmt)
        if res.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=403,
                detail="Invalid, expired, mismatched, or already-consumed approval token.",
            )

        job = db.get(BulkVideoJob, job_id)
        if not job:
            db.rollback()
            raise HTTPException(status_code=404, detail="Bulk video job not found")

        scenes = json.loads(job.scenes_state_json or "[]")
        target = next((s for s in scenes if s["scene_number"] == payload.scene_number), None)
        if not target:
            db.rollback()
            raise HTTPException(status_code=404, detail=f"Scene {payload.scene_number} not found")

        target["status"] = "pending"
        target["submission_confirmed"] = False
        target["error_message"] = ""
        target["updated_at"] = _utcnow_iso()
        job.status = "running"
        job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
        self._save_manifest(job, scenes)
        db.commit()
        db.refresh(job)

        self._launch_worker(job_id, timeout_seconds=180, session_factory=session_factory)
        return _to_job_read(job)

    async def recover_scene_download(
        self,
        job_id: str,
        scene_number: int,
        db: Session,
    ) -> BulkVideoJobRead:
        """Download-only recovery for a scene whose video was already submitted/generated (never clicks Generate)."""
        job = db.get(BulkVideoJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk video job not found")

        scenes = json.loads(job.scenes_state_json or "[]")
        target_idx = next((i for i, s in enumerate(scenes) if s["scene_number"] == scene_number), None)
        if target_idx is None:
            raise HTTPException(status_code=404, detail=f"Scene {scene_number} not found")

        target = scenes[target_idx]
        browser_mgr = BrowserManager()
        client = GoogleFlowClient()
        session = None
        try:
            session = await browser_mgr.connect()
            result = await client.recover_existing_video_only(
                session.page,
                flow_project_url=target.get("flow_project_url", ""),
                generated_video_url=target.get("generated_video_url", ""),
            )
            filename = f"scene_{scene_number}.{result.video_format}"
            local_path = self._story_dir(job.story_slug) / filename
            _atomic_write_bytes(local_path, result.video_bytes)

            target["status"] = "completed"
            target["submission_confirmed"] = True
            target["generated_video_url"] = result.generated_video_url
            target["video_url_type"] = result.video_url_type
            target["flow_project_url"] = result.flow_project_url
            target["local_video_path"] = str(local_path)
            target["video_url"] = f"/media/videos/{job.story_slug}/{filename}"
            target["video_format"] = result.video_format
            target["file_size_bytes"] = len(result.video_bytes)
            target["error_message"] = ""
            target["updated_at"] = _utcnow_iso()
            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
            self._save_manifest(job, scenes)
            db.commit()
            db.refresh(job)
            return _to_job_read(job)
        except Exception as exc:
            target["status"] = "failed_download"
            target["error_message"] = f"Download-only recovery failed: {exc}"
            target["updated_at"] = _utcnow_iso()
            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
            self._save_manifest(job, scenes)
            db.commit()
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            await browser_mgr.close(session)

    def get_job(self, job_id: str, db: Session) -> BulkVideoJobRead:
        job = db.get(BulkVideoJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk video job not found")
        return _to_job_read(job)

    def list_jobs(self, project_id: int | None, db: Session) -> list[BulkVideoJobRead]:
        stmt = select(BulkVideoJob).order_by(BulkVideoJob.created_at.desc())
        if project_id is not None:
            stmt = stmt.where(BulkVideoJob.project_id == project_id)
        return [_to_job_read(j) for j in db.scalars(stmt).all()]

    def pause_job(self, job_id: str, db: Session) -> BulkVideoJobRead:
        job = db.get(BulkVideoJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk video job not found")
        self._pause_flags.add(job_id)
        if job.status == "running":
            job.status = "paused"
            db.commit()
            db.refresh(job)
        return _to_job_read(job)

    def cancel_job(self, job_id: str, db: Session) -> BulkVideoJobRead:
        job = db.get(BulkVideoJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk video job not found")
        self._cancel_flags.add(job_id)
        job.status = "cancelled"
        job.current_scene_number = None
        db.commit()
        db.refresh(job)
        return _to_job_read(job)


bulk_video_manager = BulkVideoGenerationManager()
