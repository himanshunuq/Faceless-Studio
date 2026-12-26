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
from app.models import Asset, BulkImageJob, BulkVideoJob, Project, Scene, VideoRetryApprovalToken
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
from app.services.image_generation.meta_ai_client import validate_image_bytes
from app.services.video_generation.image_hash import (
    compute_dhash_from_file,
    compute_sha256,
    hamming_distance,
)
from app.services.video_generation.google_flow_client import (
    FlowDownloadError,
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


def _unique_video_path(story_dir: Path, scene_number: int, ext: str) -> tuple[Path, str]:
    """Return a non-overwriting (disk_path, filename) for a scene video."""
    base_name = f"scene_{scene_number}.{ext}"
    candidate = story_dir / base_name
    if not candidate.exists():
        return candidate, base_name
    version = 2
    while True:
        v_name = f"scene_{scene_number}_v{version}.{ext}"
        v_path = story_dir / v_name
        if not v_path.exists():
            return v_path, v_name
        version += 1


def recover_interrupted_video_jobs(db: Session) -> int:
    """
    Idempotent startup recovery for interrupted Google Flow video jobs:
    - submitting / generating -> recovery_required (submission_confirmed=True)
    - downloading -> generated (preserves download-only recovery state)
    - generated / completed / recovery_required / failed_pre_submit -> preserved
    Never automatically regenerates interrupted scenes.
    """
    jobs = list(db.scalars(select(BulkVideoJob)).all())
    changed_jobs = 0
    for job in jobs:
        scenes = json.loads(job.scenes_state_json or "[]")
        job_modified = False
        for sc in scenes:
            st = sc.get("status")
            if st in ("submitting", "generating"):
                sc["status"] = "recovery_required"
                sc["submission_confirmed"] = True
                sc["error_message"] = (
                    "Interrupted by backend restart during submission/generation; "
                    "use Download Only or Approve Retry."
                )
                sc["updated_at"] = _utcnow_iso()
                job_modified = True
            elif st == "downloading":
                sc["status"] = "generated"
                sc["submission_confirmed"] = True
                sc["error_message"] = (
                    "Interrupted by backend restart during download; "
                    "use Download Only recovery."
                )
                sc["updated_at"] = _utcnow_iso()
                job_modified = True

        if job.status == "running" or job_modified:
            if job.status == "running":
                job.status = "paused"
                job.current_scene_number = None
                job.error_message = (
                    "Interrupted by backend restart; use Download Only or Approve Retry."
                )
            if job_modified:
                job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
            changed_jobs += 1

    if changed_jobs:
        db.commit()
    return changed_jobs


from app.services.agents.visual_supervisor import sync_bulk_job_completion_status


def _to_job_read(job: BulkVideoJob) -> BulkVideoJobRead:
    raw_scenes = json.loads(job.scenes_state_json or "[]")
    scenes = [BulkVideoSceneStatusRead(**s) for s in raw_scenes]
    synced_status, _ = sync_bulk_job_completion_status(job.status, raw_scenes)
    completed = sum(1 for s in scenes if s.status == "completed")
    failed = sum(1 for s in scenes if s.status == "failed_pre_submit")
    uncertain = sum(1 for s in scenes if s.status in ("recovery_required", "generated"))
    pending = sum(1 for s in scenes if s.status in ("pending", "submitting", "generating", "downloading"))
    regenerated = [
        int(s["scene_number"])
        for s in raw_scenes
        if "regenerated" in str(s.get("note") or "").lower()
    ]
    return BulkVideoJobRead(
        job_id=job.id,
        project_id=job.project_id,
        story_title=job.story_title,
        story_slug=job.story_slug,
        status=synced_status,
        total_scenes=job.total_scenes,
        completed_scenes=completed,
        failed_scenes=failed,
        uncertain_scenes=uncertain,
        pending_scenes=pending,
        current_scene_number=job.current_scene_number,
        manifest_url=job.manifest_url,
        error_message=job.error_message,
        scenes=scenes,
        regenerated_scenes=regenerated,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


class BulkVideoGenerationManager:
    """Manages Google Flow video generation with strict credit-safety and approval gating."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._pause_flags: set[str] = set()
        self._cancel_flags: set[str] = set()
        self._project_meta: dict[str, dict] = {}

    def _story_dir(self, story_slug: str) -> Path:
        return settings.media_root_path / "videos" / story_slug

    def _save_manifest(self, job: BulkVideoJob, scenes: list[dict]) -> None:
        story_dir = self._story_dir(job.story_slug)
        manifest_path = story_dir / "manifest.json"
        meta = self._project_meta.get(job.id, {})
        hook_line = meta.get("hook_line") or (scenes[0].get("dialogue_hindi", "") if scenes else "")
        seekh = meta.get("seekh") or (scenes[-1].get("dialogue_hindi", "") if scenes else "")
        payload = {
            "job_id": job.id,
            "project_id": job.project_id,
            "story_title": job.story_title,
            "story_slug": job.story_slug,
            "language": meta.get("language", "hindi"),
            "status": job.status,
            "total_scenes": job.total_scenes,
            "target_duration_seconds": meta.get("target_duration_seconds") or sum(int(s.get("duration_seconds", 6)) for s in scenes),
            "hook_line": hook_line,
            "seekh": seekh,
            "updated_at": _utcnow_iso(),
            "scenes": [
                {
                    **s,
                    "video_path": s.get("local_video_path") or s.get("video_url", ""),
                }
                for s in scenes
            ],
        }
        atomic_write_json(manifest_path, payload)
        job.manifest_url = f"/media/videos/{job.story_slug}/manifest.json"

    def _disk_path_from_ref(self, ref: str, scene_number: int | None = None) -> Path:
        cleaned = (ref or "").strip()
        media_root = settings.media_root_path
        if cleaned.startswith("/media/"):
            rel = cleaned.removeprefix("/media/")
            candidate = (media_root / rel).resolve()
        else:
            p = Path(cleaned)
            candidate = p.resolve() if p.is_absolute() else (media_root / p).resolve()

        if not candidate.is_relative_to(media_root):
            prefix = f"Scene {scene_number}: " if scene_number is not None else ""
            raise HTTPException(
                status_code=400,
                detail=f"{prefix}image path '{cleaned}' escapes configured media_root and is not permitted.",
            )
        return candidate

    def _validate_image_path(self, raw_ref: str, scene_number: int) -> str:
        if not (raw_ref or "").strip():
            raise HTTPException(
                status_code=400,
                detail=f"Scene {scene_number}: missing Meta AI generated image. Generate or import an image for this scene first.",
            )
        disk_path = self._disk_path_from_ref(raw_ref, scene_number=scene_number)
        if not disk_path.is_file():
            raise HTTPException(
                status_code=400,
                detail=f"Scene {scene_number}: image file not found at '{disk_path}'.",
            )
        try:
            validate_image_bytes(disk_path.read_bytes())
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Scene {scene_number}: invalid or unsupported image file '{disk_path.name}' ({exc}).",
            ) from exc
        # Persist portable path relative to media_root so it survives MEDIA_ROOT relocation.
        return disk_path.relative_to(settings.media_root_path).as_posix()

    def _resolve_scene_image_ref(
        self,
        db: Session,
        project_id: int | None,
        scene_id: int | None,
        scene_number: int,
        explicit_image_path: str = "",
    ) -> str:
        """
        Deterministically resolve a scene's Meta AI image using stable scene identifiers
        (scene_id first, then scene_number within the project's BulkImageJob / Asset records).
        Rejects duplicate or ambiguous matches.
        """
        if (explicit_image_path or "").strip():
            return self._validate_image_path(explicit_image_path, scene_number)

        if project_id is not None:
            # 1. Check BulkImageJob records for this project (newest first)
            bulk_jobs = list(
                db.scalars(
                    select(BulkImageJob)
                    .where(BulkImageJob.project_id == project_id)
                    .order_by(BulkImageJob.updated_at.desc(), BulkImageJob.created_at.desc())
                ).all()
            )
            for bj in bulk_jobs:
                try:
                    entries = json.loads(bj.scenes_state_json or "[]")
                except Exception:
                    continue
                # Match by exact scene_id first
                if scene_id is not None:
                    id_matches = [
                        e
                        for e in entries
                        if e.get("scene_id") == scene_id
                        and e.get("status") == "completed"
                        and (e.get("image_url") or "").strip()
                    ]
                    if len(id_matches) > 1:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Scene {scene_number}: ambiguous BulkImageJob mapping — multiple completed images match scene_id={scene_id}.",
                        )
                    if len(id_matches) == 1:
                        return self._validate_image_path(id_matches[0]["image_url"], scene_number)
                # Fallback only to entries without a conflicting scene_id, matched by scene_number
                num_matches = [
                    e
                    for e in entries
                    if (e.get("scene_id") is None or e.get("scene_id") == scene_id)
                    and e.get("scene_number") == scene_number
                    and e.get("status") == "completed"
                    and (e.get("image_url") or "").strip()
                ]
                if len(num_matches) > 1:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Scene {scene_number}: ambiguous BulkImageJob mapping — multiple completed images match scene_number={scene_number}.",
                    )
                if len(num_matches) == 1:
                    return self._validate_image_path(num_matches[0]["image_url"], scene_number)

            # 2. Check Asset table for this project & scene_id
            if scene_id is not None:
                asset = db.scalars(
                    select(Asset)
                    .where(
                        Asset.project_id == project_id,
                        Asset.scene_id == scene_id,
                        Asset.asset_type == "image",
                    )
                    .order_by(Asset.created_at.desc())
                ).first()
                if asset and (asset.file_path or "").strip():
                    return self._validate_image_path(asset.file_path, scene_number)

        raise HTTPException(
            status_code=400,
            detail=f"Scene {scene_number}: no generated or imported image found for this scene.",
        )

    def _build_scene_tasks(
        self,
        db: Session,
        project_id: int | None,
        db_scenes: list[Scene],
        request_scenes: list[BulkVideoSceneInput],
    ) -> list[dict]:
        tasks: list[dict] = []
        seen_images: dict[str, int] = {}

        def _check_unique_image(rel_path: str, scene_num: int) -> None:
            if rel_path in seen_images:
                raise HTTPException(
                    status_code=400,
                    detail=f"Scene {scene_num}: duplicate image assignment — '{rel_path}' is already assigned to Scene {seen_images[rel_path]}.",
                )
            seen_images[rel_path] = scene_num

        if request_scenes:
            for sc in sorted(request_scenes, key=lambda x: x.order_index):
                resolved_img = self._resolve_scene_image_ref(
                    db=db,
                    project_id=project_id,
                    scene_id=sc.scene_id,
                    scene_number=sc.order_index,
                    explicit_image_path=sc.image_path,
                )
                _check_unique_image(resolved_img, sc.order_index)
                tasks.append(
                    {
                        "scene_id": sc.scene_id,
                        "scene_number": sc.order_index,
                        "title": sc.title or f"Scene {sc.order_index}",
                        "video_prompt": sc.video_prompt,
                        "image_path": resolved_img,
                        "duration_seconds": sc.duration_seconds,
                        "status": "pending",
                        "pre_submit_verified": False,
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
            resolved_img = self._resolve_scene_image_ref(
                db=db,
                project_id=project_id,
                scene_id=sc.id,
                scene_number=sc.order_index,
            )
            _check_unique_image(resolved_img, sc.order_index)
            tasks.append(
                {
                    "scene_id": sc.id,
                    "scene_number": sc.order_index,
                    "title": sc.title or f"Scene {sc.order_index}",
                    "video_prompt": prompt,
                    "image_path": resolved_img,
                    "duration_seconds": sc.duration_seconds or 5,
                    "status": "pending",
                    "pre_submit_verified": False,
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

    def verify_scene_batch_before_submit(
        self,
        db: Session,
        project_id: int | None,
        db_scenes: list[Scene],
        tasks: list[dict],
    ) -> None:
        """
        Pre-Generation Verification Gate (between Agent 4 and Agent 5):
        Verifies scene-by-scene that every task's scene_number, scene_id, video_prompt,
        and resolved image_path match the authoritative storyboard/script before any
        browser upload or Google Flow Generate click occurs.
        """
        scenes_by_id = {s.id: s for s in db_scenes}
        scenes_by_num = {s.order_index: s for s in db_scenes}
        seen_prompts: dict[str, int] = {}
        seen_sha256: dict[str, int] = {}
        seen_dhashes: list[tuple[int, int]] = []

        for t in tasks:
            s_num = int(t["scene_number"])
            s_id = t.get("scene_id")
            v_prompt = (t.get("video_prompt") or "").strip()
            img_ref = (t.get("image_path") or "").strip()

            if not v_prompt or len(v_prompt) < 3:
                raise HTTPException(
                    status_code=400,
                    detail=f"Pre-flight verification failed at Scene {s_num}: empty video_prompt.",
                )
            if not img_ref:
                raise HTTPException(
                    status_code=400,
                    detail=f"Pre-flight verification failed at Scene {s_num}: missing image_path.",
                )
            rel_img_path = self._validate_image_path(img_ref, s_num)
            resolved_img_path = (settings.media_root_path / rel_img_path).resolve()
            if resolved_img_path.is_file() and resolved_img_path.stat().st_size > 256:
                sha = compute_sha256(resolved_img_path)
                if sha in seen_sha256:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Pre-flight verification failed at Scene {s_num}: duplicate image file (identical SHA-256 to Scene {seen_sha256[sha]}).",
                    )
                seen_sha256[sha] = s_num
                dh = compute_dhash_from_file(resolved_img_path)
                if dh is not None:
                    for prev_num, prev_dh in seen_dhashes:
                        if hamming_distance(dh, prev_dh) <= 4:
                            raise HTTPException(
                                status_code=400,
                                detail=f"Pre-flight verification failed at Scene {s_num}: near-duplicate image to Scene {prev_num} (dHash distance <= 4).",
                            )
                    seen_dhashes.append((s_num, dh))

            if project_id is not None and db_scenes:
                db_sc = scenes_by_id.get(s_id) if s_id is not None else scenes_by_num.get(s_num)
                if db_sc is None:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Pre-flight verification failed: Scene {s_num} (id={s_id}) not found in project {project_id}.",
                    )
                if db_sc.order_index != s_num:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Pre-flight verification failed: Scene id={s_id} order_index={db_sc.order_index} != scene_number={s_num}.",
                    )
                expected_prompt = (db_sc.video_prompt or db_sc.visual_description or db_sc.title).strip()
                if v_prompt != expected_prompt:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Pre-flight verification failed at Scene {s_num}: video_prompt does not match Scene's Agent 5 prompt.",
                    )

            if v_prompt in seen_prompts:
                raise HTTPException(
                    status_code=400,
                    detail=f"Pre-flight verification failed at Scene {s_num}: duplicate video_prompt already used by Scene {seen_prompts[v_prompt]}.",
                )
            seen_prompts[v_prompt] = s_num
            t["pre_submit_verified"] = True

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
        tasks = self._build_scene_tasks(db, payload.project_id, db_scenes, payload.scenes)
        if not tasks:
            raise HTTPException(status_code=400, detail="No storyboard scenes available for video generation")
        self.verify_scene_batch_before_submit(db, payload.project_id, db_scenes, tasks)
        if payload.flow_project_url.strip():
            for t in tasks:
                t["flow_project_url"] = payload.flow_project_url.strip()

        job_id = f"vid_{uuid.uuid4().hex[:12]}"
        if project is not None:
            self._project_meta[job_id] = {
                "hook_line": project.hook_line or "",
                "seekh": project.seekh or "",
                "language": project.language or "hindi",
                "target_duration_seconds": project.target_duration_seconds or 60,
            }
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
                        has_recovery = any(s["status"] in ("recovery_required", "generated") for s in scenes)
                        has_failed = any(s["status"] == "failed_pre_submit" for s in scenes)
                        job.status = "paused" if has_recovery else ("failed" if has_failed else "completed")
                        job.current_scene_number = None
                        self._save_manifest(job, scenes)
                        db.commit()
                        break

                    sc = scenes[next_idx]
                    if not sc.get("pre_submit_verified", True):
                        raise FlowPreSubmitError(f"Scene {sc['scene_number']} failed pre-submit verification gate.")
                    # HARD CREDIT-SAFETY GUARD: Never auto-generate if submission was already confirmed.
                    if sc.get("submission_confirmed"):
                        sc["status"] = "recovery_required"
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
                    scene_number = sc["scene_number"]
                    story_slug = job.story_slug
                    raw_img_ref = sc.get("image_path", "")
                    target_flow_url = sc.get("flow_project_url", "")
                    current_attempts = sc["attempts"]
                    known_video_urls = {
                        s.get("generated_video_url", "")
                        for s in scenes
                        if (s.get("generated_video_url") or "").strip()
                    }
                    if job.project_id is not None:
                        for prev_job in db.scalars(
                            select(BulkVideoJob).where(BulkVideoJob.project_id == job.project_id)
                        ).all():
                            for ps in json.loads(prev_job.scenes_state_json or "[]"):
                                u = (ps.get("generated_video_url") or "").strip()
                                if u:
                                    known_video_urls.add(u)

                async def _on_stage(stage: str, flow_url: str, gen_url: str, url_type: str) -> None:
                    with session_factory() as db:
                        j = db.get(BulkVideoJob, job_id)
                        if not j:
                            return
                        scs = json.loads(j.scenes_state_json or "[]")
                        s = scs[next_idx]
                        s["status"] = stage
                        s["submission_confirmed"] = True
                        if flow_url:
                            s["flow_project_url"] = flow_url
                        if gen_url:
                            s["generated_video_url"] = gen_url
                        if url_type:
                            s["video_url_type"] = url_type
                        s["updated_at"] = _utcnow_iso()
                        j.scenes_state_json = json.dumps(scs, ensure_ascii=False)
                        self._save_manifest(j, scs)
                        db.commit()

                try:
                    resolved_disk_image = ""
                    if raw_img_ref:
                        try:
                            resolved_disk_image = str(self._disk_path_from_ref(raw_img_ref, scene_number=scene_number))
                        except HTTPException as exc:
                            raise FlowPreSubmitError(exc.detail) from exc
                    result = await client.generate_scene_video(
                        session.page,
                        prompt=prompt,
                        image_path=resolved_disk_image,
                        timeout_seconds=timeout_seconds,
                        on_stage=_on_stage,
                        project_url=target_flow_url,
                        exclude_urls=known_video_urls,
                    )
                    local_path, filename = _unique_video_path(
                        self._story_dir(story_slug), scene_number, result.video_format
                    )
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
                except FlowDownloadError as exc:
                    # CREDIT-SAFETY: Video WAS generated; preserve 'generated' state for download-only recovery.
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            scenes = json.loads(job.scenes_state_json or "[]")
                            sc = scenes[next_idx]
                            sc["status"] = "generated"
                            sc["submission_confirmed"] = True
                            sc["flow_project_url"] = exc.flow_project_url or sc.get("flow_project_url", "")
                            sc["generated_video_url"] = exc.generated_video_url or sc.get("generated_video_url", "")
                            sc["video_url_type"] = exc.video_url_type or sc.get("video_url_type", "")
                            sc["error_message"] = str(exc)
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
                            sc["status"] = "recovery_required"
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
                    # Confirmed pre-submit error (submission_confirmed=False): allow 1 safe auto-retry.
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            scenes = json.loads(job.scenes_state_json or "[]")
                            sc = scenes[next_idx]
                            if not sc.get("submission_confirmed") and current_attempts < 2:
                                sc["status"] = "pending"
                                sc["error_message"] = f"Pre-submit retry scheduled after: {exc}"
                            else:
                                sc["status"] = "failed_pre_submit"
                                sc["error_message"] = str(exc)
                            sc["submission_confirmed"] = False
                            sc["updated_at"] = _utcnow_iso()
                            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
                            self._save_manifest(job, scenes)
                            db.commit()
                except Exception as exc:
                    with session_factory() as db:
                        job = db.get(BulkVideoJob, job_id)
                        if job:
                            scenes = json.loads(job.scenes_state_json or "[]")
                            sc = scenes[next_idx]
                            sc["status"] = "recovery_required" if sc.get("submission_confirmed") else "failed_pre_submit"
                            sc["error_message"] = f"Unexpected worker error: {exc}"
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
        if target["status"] not in ("recovery_required", "failed_pre_submit", "generated"):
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
            local_path, filename = _unique_video_path(
                self._story_dir(job.story_slug), scene_number, result.video_format
            )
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
            # Preserve 'generated' if already generated, otherwise keep 'recovery_required'.
            if target.get("status") != "generated":
                target["status"] = "recovery_required"
            target["error_message"] = f"Download-only recovery failed: {exc}"
            target["updated_at"] = _utcnow_iso()
            job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
            self._save_manifest(job, scenes)
            db.commit()
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            await browser_mgr.close(session)

    def delete_scene_video(
        self,
        job_id: str,
        scene_number: int,
        db: Session,
        *,
        retry_now: bool = False,
        session_factory: sessionmaker | None = None,
    ) -> BulkVideoJobRead:
        """Delete a single scene's generated clip and reset ONLY that scene to pending (optionally regenerating it)."""
        job = db.get(BulkVideoJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Bulk video job not found")

        scenes = json.loads(job.scenes_state_json or "[]")
        target = next((s for s in scenes if int(s.get("scene_number", 0)) == scene_number), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Scene {scene_number} not found")

        # Safely remove old video file on disk if it lives inside media_storage/videos
        local_ref = (target.get("local_video_path") or "").strip()
        if local_ref:
            try:
                videos_root = (settings.media_root_path / "videos").resolve()
                p = Path(local_ref).resolve()
                if p.is_file() and p.is_relative_to(videos_root):
                    p.unlink()
            except Exception:
                pass

        target["status"] = "pending"
        target["submission_confirmed"] = False
        target["generated_video_url"] = ""
        target["video_url_type"] = ""
        target["local_video_path"] = ""
        target["video_url"] = ""
        target["video_format"] = ""
        target["file_size_bytes"] = 0
        target["error_message"] = ""
        target["updated_at"] = _utcnow_iso()

        job.scenes_state_json = json.dumps(scenes, ensure_ascii=False)
        if retry_now:
            job.status = "running"
            job.error_message = ""
        elif job.status == "completed":
            job.status = "paused"

        self._save_manifest(job, scenes)
        db.commit()
        db.refresh(job)

        if retry_now and session_factory is not None:
            self._launch_worker(job_id, timeout_seconds=180, session_factory=session_factory)
        return _to_job_read(job)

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
