import asyncio
from collections.abc import Awaitable, Callable
import json
from typing import TypeVar
from fastapi import HTTPException
import httpx
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import OrchestrationJob, Project, Scene
from app.schemas import (
    FinalQcReport,
    OrchestrateRequest,
    OrchestrationJobRead,
    StageStatusInfo,
    StoryHandoffPayload,
    StoryPhase,
)
from app.services.agents import (
    AnimationPromptAgent,
    ContentScriptAgent,
    FinalQualityControlAgent,
    ImagePromptAgent,
    ResearchAgent,
    ScenePlanningAgent,
)

T = TypeVar("T")

PIPELINE_STAGES: tuple[str, ...] = (
    "research",
    "script",
    "storyboard",
    "image_prompts",
    "animation_prompts",
    "quality_control",
)


def _init_stage_statuses() -> dict[str, dict]:
    return {
        stage: {"status": "pending", "source": "", "attempts": 0, "error": ""}
        for stage in PIPELINE_STAGES
    }


def _to_job_read(job: OrchestrationJob, project: Project | None) -> OrchestrationJobRead:
    raw_statuses = json.loads(job.stage_statuses_json or "{}")
    stage_statuses = {
        s: StageStatusInfo(**raw_statuses[s]) if s in raw_statuses else StageStatusInfo(status="pending")
        for s in PIPELINE_STAGES
    }
    qc_report = None
    if project and project.qc_report_json:
        try:
            qc_report = FinalQcReport.model_validate_json(project.qc_report_json)
        except ValidationError:
            qc_report = None
    return OrchestrationJobRead(
        job_id=job.id,
        project_id=job.project_id,
        topic_input=job.topic_input,
        status=job.status,
        current_stage=job.current_stage,
        stage_statuses=stage_statuses,
        qc_report=qc_report,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


async def _run_with_transient_retry(
    fn: Callable[[], Awaitable[T]],
    max_retries: int = 2,
) -> tuple[T, int]:
    """Retry only on transient transport/timeout errors; fail fast on validation/value errors."""
    attempts = 0
    while True:
        attempts += 1
        try:
            result = await fn()
            return result, attempts
        except (httpx.HTTPError, TimeoutError, ConnectionError) as exc:
            if attempts > max_retries:
                raise RuntimeError(f"Transient provider failure after {attempts} attempts: {exc}") from exc
            await asyncio.sleep(0.5 * attempts)


class MasterOrchestrator:
    """Centralized 6-agent pipeline orchestrator with persistence, retry, and resume."""

    async def start_from_approved_script(
        self,
        project: Project,
        draft: object,
        db: Session,
        auto_start_images: bool = False,
    ) -> OrchestrationJobRead:
        """
        Mode B ('my_own_script') routing:
        Uses the exact frozen approved ScriptDraft as source of truth.
        Marks 'research' as bypassed and 'script' as completed from the approved draft,
        then executes Agents 3 -> 4 -> 5 -> 6 directly without rewriting the story.
        """
        from app.services.agents.script_intake import build_handoff_from_approved_script

        version_id = str(getattr(draft, "version_id", ""))
        approved_script = str(getattr(draft, "approved_script", "") or getattr(draft, "revised_script", ""))
        draft_id = getattr(draft, "id", None)
        content_type = str(getattr(draft, "content_type", "moral_story"))

        if not approved_script.strip():
            raise HTTPException(status_code=400, detail="Approved script content is empty.")

        handoff_dict = build_handoff_from_approved_script(
            approved_script,
            title=project.title,
            language=project.language or "hindi",
            target_duration_seconds=project.target_duration_seconds or 60,
        )
        handoff_model = StoryHandoffPayload.model_validate(handoff_dict)

        project.script_text = approved_script
        project.hook_line = handoff_model.hook_line
        project.seekh = handoff_model.seekh
        project.story_handoff_json = handoff_model.model_dump_json()

        statuses = _init_stage_statuses()
        statuses["research"] = {
            "status": "completed",
            "source": "bypassed_my_own_script",
            "attempts": 0,
            "error": "",
        }
        statuses["script"] = {
            "status": "completed",
            "source": f"approved_draft:{version_id}",
            "attempts": 1,
            "error": "",
        }

        job = OrchestrationJob(
            project_id=project.id,
            topic_input=project.topic or project.title,
            language=project.language or "hindi",
            platform_target=project.platform_target or "youtube_shorts",
            target_duration_seconds=handoff_model.target_duration_seconds,
            audio_mode=project.audio_mode or "narrator",
            input_mode="my_own_script",
            content_type=content_type,
            approved_script_version_id=version_id,
            script_draft_id=draft_id,
            status="running",
            current_stage="storyboard",
            stage_statuses_json=json.dumps(statuses),
            selected_idea_json=json.dumps({"title": project.title, "source": f"approved_draft:{version_id}"}, ensure_ascii=False),
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return await self._execute_from_current_state(job, project, db, "", auto_start_images=auto_start_images)

    async def start_pipeline(
        self,
        payload: OrchestrateRequest,
        db: Session,
    ) -> OrchestrationJobRead:
        if payload.project_id is not None:
            project = db.get(Project, payload.project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            active = db.scalar(
                select(OrchestrationJob).where(
                    OrchestrationJob.project_id == project.id,
                    OrchestrationJob.status == "running",
                )
            )
            if active:
                raise HTTPException(
                    status_code=409,
                    detail=f"An orchestration job (#{active.id}) is already running for project #{project.id}.",
                )
        else:
            project = Project(
                title=payload.title.strip() or payload.topic.strip()[:120],
                topic=payload.topic.strip(),
                language=payload.language,
                platform_target=payload.platform_target,
                target_resolution="1080x1920",
                target_fps=30,
                audio_mode=payload.audio_mode,
                status="in_progress",
            )
            db.add(project)
            db.flush()

        job = OrchestrationJob(
            project_id=project.id,
            topic_input=payload.topic.strip(),
            language=payload.language,
            platform_target=payload.platform_target,
            visual_style=payload.visual_style,
            target_duration_seconds=payload.target_duration_seconds,
            audio_mode=payload.audio_mode,
            status="running",
            current_stage="research",
            stage_statuses_json=json.dumps(_init_stage_statuses()),
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        return await self._execute_from_current_state(
            job, project, db, payload.custom_instructions, auto_start_images=payload.auto_start_images
        )

    async def resume_job(self, job_id: int, db: Session) -> OrchestrationJobRead:
        job = db.get(OrchestrationJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Orchestration job not found")
        if job.status == "running":
            raise HTTPException(status_code=409, detail=f"Job #{job_id} is already running.")
        project = db.get(Project, job.project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Associated project not found")

        job.status = "running"
        job.error_message = ""
        db.commit()
        db.refresh(job)
        return await self._execute_from_current_state(job, project, db, "")

    async def _execute_from_current_state(
        self,
        job: OrchestrationJob,
        project: Project,
        db: Session,
        custom_instructions: str,
        auto_start_images: bool = False,
    ) -> OrchestrationJobRead:
        statuses = json.loads(job.stage_statuses_json or "{}")
        for s in PIPELINE_STAGES:
            statuses.setdefault(s, {"status": "pending", "source": "", "attempts": 0, "error": ""})

        def _save_progress() -> None:
            job.stage_statuses_json = json.dumps(statuses)
            try:
                db.commit()
                db.refresh(job)
                db.refresh(project)
            except SQLAlchemyError as exc:
                db.rollback()
                raise RuntimeError(f"Database persistence failed: {exc}") from exc

        try:
            # --- Stage 1: ResearchAgent ---
            if statuses["research"]["status"] != "completed":
                job.current_stage = "research"
                statuses["research"]["status"] = "running"
                _save_progress()

                (ideas, r_src, _), attempts = await _run_with_transient_retry(
                    lambda: ResearchAgent().run(job.topic_input, job.language, job.platform_target, 3)
                )
                if not ideas:
                    raise ValueError("ResearchAgent returned 0 topic ideas.")
                selected = dict(ideas[0])
                # Preserve user's explicit topic if ResearchAgent returned a generic title
                if job.topic_input not in selected.get("hook_question", "") and not selected.get("title"):
                    selected["title"] = project.title
                job.selected_idea_json = json.dumps(selected, ensure_ascii=False)
                statuses["research"] = {"status": "completed", "source": r_src, "attempts": attempts, "error": ""}
                _save_progress()

            selected_idea = json.loads(job.selected_idea_json)

            # --- Stage 2: ContentScriptAgent ---
            if statuses["script"]["status"] != "completed":
                job.current_stage = "script"
                statuses["script"]["status"] = "running"
                _save_progress()

                (a2_data, c_src, _), attempts = await _run_with_transient_retry(
                    lambda: ContentScriptAgent().run(
                        topic=selected_idea,
                        language=job.language,
                        tone="warm_cartoon_storytelling",
                        duration_seconds=job.target_duration_seconds,
                        custom_instructions=custom_instructions,
                    )
                )
                if not a2_data.get("handoff"):
                    raise ValueError("ContentScriptAgent did not produce a structured StoryHandoffPayload.")
                handoff_model = StoryHandoffPayload.model_validate(a2_data["handoff"])

                project.script_text = a2_data["script_text"]
                project.hook_line = handoff_model.hook_line
                project.seekh = handoff_model.seekh
                project.target_duration_seconds = handoff_model.target_duration_seconds
                project.seo_title = a2_data.get("seo_title") or project.seo_title
                project.seo_description = a2_data.get("seo_description") or project.seo_description
                project.hashtags = a2_data.get("hashtags") or project.hashtags
                project.tags = a2_data.get("tags") or project.tags
                project.story_handoff_json = handoff_model.model_dump_json()
                statuses["script"] = {"status": "completed", "source": c_src, "attempts": attempts, "error": ""}
                _save_progress()

            handoff_model = StoryHandoffPayload.model_validate_json(project.story_handoff_json)

            # --- Stage 3: ScenePlanningAgent ---
            if statuses["storyboard"]["status"] != "completed":
                job.current_stage = "storyboard"
                statuses["storyboard"]["status"] = "running"
                _save_progress()

                (scenes, s_src, _), attempts = await _run_with_transient_retry(
                    lambda: ScenePlanningAgent().run(
                        visual_style=job.visual_style,
                        handoff=handoff_model,
                    )
                )
                if not scenes:
                    raise ValueError("ScenePlanningAgent returned 0 scenes.")
                job.scenes_json = json.dumps(scenes, default=str, ensure_ascii=False)
                statuses["storyboard"] = {"status": "completed", "source": s_src, "attempts": attempts, "error": ""}
                _save_progress()

            scenes = json.loads(job.scenes_json or "[]")

            # --- Stage 4: ImagePromptAgent ---
            if statuses["image_prompts"]["status"] != "completed":
                job.current_stage = "image_prompts"
                statuses["image_prompts"]["status"] = "running"
                _save_progress()

                (scenes, i_src), attempts = await _run_with_transient_retry(
                    lambda: ImagePromptAgent().enrich_storyboard(scenes, handoff_model, job.visual_style)
                )
                job.scenes_json = json.dumps(scenes, default=str, ensure_ascii=False)
                statuses["image_prompts"] = {"status": "completed", "source": i_src, "attempts": attempts, "error": ""}
                _save_progress()

            scenes = json.loads(job.scenes_json or "[]")

            # --- Stage 5: AnimationPromptAgent ---
            if statuses["animation_prompts"]["status"] != "completed":
                job.current_stage = "animation_prompts"
                statuses["animation_prompts"]["status"] = "running"
                _save_progress()

                (scenes, a_src), attempts = await _run_with_transient_retry(
                    lambda: AnimationPromptAgent().enrich_storyboard(
                        scenes,
                        handoff_model,
                        audio_mode=getattr(job, "audio_mode", "narrator"),
                    )
                )
                job.scenes_json = json.dumps(scenes, default=str, ensure_ascii=False)
                statuses["animation_prompts"] = {"status": "completed", "source": a_src, "attempts": attempts, "error": ""}
                _save_progress()

            scenes = json.loads(job.scenes_json or "[]")

            # --- Stage 6: FinalQualityControlAgent ---
            if statuses["quality_control"]["status"] != "completed":
                job.current_stage = "quality_control"
                statuses["quality_control"]["status"] = "running"
                _save_progress()

                qc_report = FinalQualityControlAgent().evaluate(scenes, handoff_model)
                project.qc_report_json = qc_report.model_dump_json()

                # Persist final Scene records into DB
                db.execute(delete(Scene).where(Scene.project_id == project.id))
                for idx, item in enumerate(scenes, start=1):
                    ph = item.get("story_phase", "DECLARE")
                    ph_str = ph.value if hasattr(ph, "value") else str(ph)
                    if ph_str not in StoryPhase._value2member_map_:
                        ph_str = StoryPhase.DECLARE.value
                    db.add(
                        Scene(
                            project_id=project.id,
                            order_index=int(item.get("order_index", idx)),
                            story_phase=ph_str,
                            phase=str(item.get("phase", "hook"))[:30],
                            title=str(item.get("title", f"Scene {idx}"))[:200],
                            narration_text=str(item.get("narration_text", "")),
                            dialogue_hindi=str(item.get("dialogue_hindi") or item.get("narration_text") or ""),
                            speaker=str(item.get("speaker") or "narrator")[:120],
                            emotion=str(item.get("emotion") or "curious")[:80],
                            sound_effect=str(item.get("sound_effect") or "")[:120],
                            audio_status="pending",
                            dialogues_json=json.dumps(item.get("dialogues") or [], ensure_ascii=False),
                            visual_description=str(item.get("visual_description", "")),
                            character_description=str(item.get("character_description", "")),
                            character_actions=str(item.get("character_actions", "")),
                            camera_angle=str(item.get("camera_angle", ""))[:120],
                            lighting_environment=str(item.get("lighting_environment", ""))[:200],
                            visual_style=str(item.get("visual_style", job.visual_style))[:200],
                            image_prompt=str(item.get("image_prompt", "")),
                            negative_prompt=str(item.get("negative_prompt", "")),
                            video_prompt=str(item.get("video_prompt", "")),
                            duration_seconds=max(1, min(60, int(item.get("duration_seconds", 5)))),
                            status="waiting_for_external_asset",
                        )
                    )

                statuses["quality_control"] = {
                    "status": "completed",
                    "source": qc_report.source,
                    "attempts": 1,
                    "error": "",
                }
                fallback_stages = [
                    f"{name}: {statuses[name].get('source', 'fallback')}"
                    for name in ("research", "script", "storyboard", "image_prompts", "animation_prompts")
                    if str(statuses.get(name, {}).get("source", "")).lower().startswith("fallback")
                ]

                if qc_report.qc_status == "PASS" and not (auto_start_images and fallback_stages):
                    job.status = "completed"
                    job.current_stage = "done"
                    project.status = "waiting_for_external_asset"
                    if fallback_stages:
                        job.error_message = (
                            "Warning — LLM fallback used in: " + "; ".join(s[:140] for s in fallback_stages)
                        )
                elif auto_start_images and fallback_stages:
                    job.status = "failed"
                    job.current_stage = "quality_control"
                    job.error_message = (
                        "Blocked auto Meta AI image generation because AI stages fell back to templates: "
                        + "; ".join(s[:160] for s in fallback_stages)
                    )
                    project.status = "in_progress"
                else:
                    job.status = "qc_failed"
                    job.current_stage = "quality_control"
                    job.error_message = "; ".join(qc_report.critical_errors) or "QC score below threshold"
                    project.status = "in_progress"  # Never mark complete when QC fails

                _save_progress()

                if job.status == "completed" and auto_start_images and not fallback_stages:
                    from sqlalchemy.orm import sessionmaker
                    from app.schemas import BulkImageStartRequest
                    from app.services.image_generation.image_generation_manager import bulk_image_manager

                    sf = sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)
                    bulk_image_manager.start_job(
                        BulkImageStartRequest(
                            project_id=project.id,
                            story_title=project.title,
                            max_retries=2,
                            retry_delay_seconds=3,
                            timeout_seconds=60,
                        ),
                        db,
                        sf,
                    )

        except Exception as exc:
            failing_stage = job.current_stage if job.current_stage in statuses else "research"
            statuses[failing_stage]["status"] = "failed"
            statuses[failing_stage]["attempts"] = max(1, int(statuses[failing_stage].get("attempts", 0)))
            statuses[failing_stage]["error"] = str(exc)
            job.status = "failed"
            job.error_message = str(exc)
            try:
                job.stage_statuses_json = json.dumps(statuses)
                db.commit()
                db.refresh(job)
            except SQLAlchemyError:
                db.rollback()

        return _to_job_read(job, project)


master_orchestrator = MasterOrchestrator()
