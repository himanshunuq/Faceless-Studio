import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CharacterProfile, Project, Scene
from app.schemas import (
    FinalQcReport,
    ProviderStatusResponse,
    SceneRead,
    ScriptGenerationRequest,
    ScriptGenerationResponse,
    StoryboardGenerationRequest,
    StoryboardGenerationResponse,
    StoryHandoffPayload,
    StoryPhase,
    TopicIdea,
    TopicResearchRequest,
    TopicResearchResponse,
)
from app.services.agents import (
    AnimationPromptAgent,
    ContentScriptAgent,
    FinalQualityControlAgent,
    ImagePromptAgent,
    ResearchAgent,
    ScenePlanningAgent,
)
from app.services.agents.audio_script_agent import AudioScriptAgent
from app.services.agents.image_prompt_skill import (
    CHANNEL_BLOCKS,
    build_character_sheet_prompt,
    build_poster_prompt,
    build_scene_image_prompt,
)
from app.services.agents.prompt_library_skill import (
    ATTRIBUTION_FOOTER,
    build_agent4_style_hint,
    list_categories,
    recommend_prompts,
)
from app.services.providers.gemini_service import shared_gemini_service
from app.services.providers.text_providers import get_active_text_provider

router = APIRouter(prefix="/api/ai", tags=["phase2-ai"])


@router.get("/provider-status", response_model=ProviderStatusResponse)
def provider_status() -> ProviderStatusResponse:
    provider, configured, note = get_active_text_provider()
    return ProviderStatusResponse(
        active_text_provider=provider.capability().name,
        api_configured=configured,
        free_tier_note=note,
    )


@router.get("/usage")
def get_agent_usage() -> dict[str, dict]:
    """Return per-agent Gemini API usage, latency, and error tracking."""
    return shared_gemini_service.get_usage_report()


@router.post("/topics", response_model=TopicResearchResponse)
async def generate_topics(payload: TopicResearchRequest) -> TopicResearchResponse:
    raw_ideas, used, manual_prompt = await ResearchAgent().run(
        payload.niche, payload.language, payload.platform_target, payload.count
    )
    ideas: list[TopicIdea] = []
    for item in raw_ideas[: payload.count]:
        phases = [
            StoryPhase(p)
            for p in item.get("suggested_phases", ["DECLARE", "PROCESS", "REVEAL"])
            if p in StoryPhase._value2member_map_
        ]
        ideas.append(
            TopicIdea(
                title=str(item.get("title", "Untitled Topic")),
                hook_question=str(item.get("hook_question", "")),
                angle=str(item.get("angle", "")),
                suggested_phases=phases or [StoryPhase.DECLARE, StoryPhase.PROCESS, StoryPhase.REVEAL],
            )
        )
    return TopicResearchResponse(provider_used=used, manual_prompt=manual_prompt, ideas=ideas)


@router.post("/projects/{project_id}/generate-script", response_model=ScriptGenerationResponse)
async def generate_project_script(
    project_id: int, payload: ScriptGenerationRequest, db: Session = Depends(get_db)
) -> ScriptGenerationResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    lang = payload.language or project.language
    topic_input: dict | str = {
        "title": project.title,
        "hook_question": project.topic,
        "angle": project.notes or "",
        "suggested_phases": ["DECLARE", "ASSESSMENT", "ISOLATE", "PROCESS", "BUILD", "REVEAL"],
    }

    generated, used, manual_prompt = await ContentScriptAgent().run(
        topic=topic_input,
        language=lang,
        tone=payload.tone,
        duration_seconds=payload.target_duration_seconds,
        custom_instructions=payload.custom_instructions,
    )

    project.language = lang
    project.script_text = generated["script_text"]
    if generated.get("seo_title"):
        project.seo_title = generated["seo_title"]
    if generated.get("seo_description"):
        project.seo_description = generated["seo_description"]
    if generated.get("hashtags"):
        project.hashtags = generated["hashtags"]
    if generated.get("tags"):
        project.tags = generated["tags"]

    if generated.get("handoff"):
        try:
            handoff_model = StoryHandoffPayload.model_validate(generated["handoff"])
            project.story_handoff_json = handoff_model.model_dump_json()
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Generated script handoff failed validation: {exc.errors()[0]['msg']}",
            ) from exc

    project.script_approved = False
    if project.status == "not_started":
        project.status = "in_progress"

    try:
        db.commit()
        db.refresh(project)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to persist generated script: {exc}") from exc

    return ScriptGenerationResponse(provider_used=used, manual_prompt=manual_prompt, project=project)


@router.post("/projects/{project_id}/generate-storyboard", response_model=StoryboardGenerationResponse)
async def generate_project_storyboard(
    project_id: int, payload: StoryboardGenerationRequest, db: Session = Depends(get_db)
) -> StoryboardGenerationResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    character_desc = ""
    selected_char_profile: CharacterProfile | None = None
    if payload.character_id is not None:
        selected_char_profile = db.get(CharacterProfile, payload.character_id)
        if not selected_char_profile:
            raise HTTPException(status_code=404, detail="Character profile not found")
        character_desc = f"{selected_char_profile.name}: {selected_char_profile.description}"

    has_saved_handoff = bool(project.story_handoff_json and project.story_handoff_json.strip())

    if has_saved_handoff:
        # Never silently switch to legacy when a structured handoff exists but is invalid
        try:
            raw_handoff = json.loads(project.story_handoff_json)
            handoff_model = StoryHandoffPayload.model_validate(raw_handoff)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Saved StoryHandoffPayload is invalid or corrupted: {exc}",
            ) from exc

        if selected_char_profile is not None:
            from app.schemas import StoryCharacter

            handoff_model.characters.append(
                StoryCharacter(
                    character_id=f"profile_{selected_char_profile.id}",
                    name=selected_char_profile.name,
                    visual_appearance=selected_char_profile.description,
                    personality="Reference character",
                    distinguishing_features=selected_char_profile.visual_style or selected_char_profile.description,
                )
            )

        scene_dicts, used, manual_prompt = await ScenePlanningAgent().run(
            visual_style=payload.visual_style,
            handoff=handoff_model,
        )
        scene_dicts, img_used = await ImagePromptAgent().enrich_storyboard(
            scene_dicts, handoff_model, payload.visual_style
        )
        scene_dicts, anim_used = await AnimationPromptAgent().enrich_storyboard(
            scene_dicts, handoff_model
        )
        qc_report = FinalQualityControlAgent().evaluate(scene_dicts, handoff_model)
        project.qc_report_json = qc_report.model_dump_json()
        if used == "gemini" and img_used == "gemini" and anim_used == "gemini":
            used = "gemini (Agent 3 + Agent 4 + Agent 5 + Agent 6 QC)"
    else:
        qc_report = None
        if not payload.use_legacy_if_no_handoff:
            raise HTTPException(
                status_code=400,
                detail="No structured StoryHandoffPayload saved for this project. Generate a script first.",
            )
        scene_dicts, used, manual_prompt = await ScenePlanningAgent().run(
            topic=project.topic,
            script_text=project.script_text,
            character_desc=character_desc,
            visual_style=payload.visual_style,
            scene_count=payload.scene_count,
        )

    try:
        if payload.replace_existing:
            db.execute(delete(Scene).where(Scene.project_id == project_id))

        created_scenes: list[Scene] = []
        for idx, item in enumerate(scene_dicts, start=1):
            phase_val = str(item.get("story_phase", "DECLARE")).upper()
            if phase_val not in StoryPhase._value2member_map_:
                phase_val = StoryPhase.DECLARE.value

            dlgs_json = json.dumps(item.get("dialogues") or [], ensure_ascii=False)
            scene = Scene(
                project_id=project_id,
                order_index=int(item.get("order_index", idx)),
                story_phase=phase_val,
                title=str(item.get("title", f"Scene {idx}"))[:200],
                narration_text=str(item.get("narration_text", "")),
                dialogues_json=dlgs_json,
                visual_description=str(item.get("visual_description", "")),
                character_description=str(item.get("character_description", character_desc)),
                character_actions=str(item.get("character_actions", "")),
                camera_angle=str(item.get("camera_angle", ""))[:120],
                lighting_environment=str(item.get("lighting_environment", ""))[:200],
                visual_style=str(item.get("visual_style", payload.visual_style))[:200],
                image_prompt=str(item.get("image_prompt", "")),
                negative_prompt=str(item.get("negative_prompt", "")),
                video_prompt=str(item.get("video_prompt", "")),
                duration_seconds=max(1, min(60, int(item.get("duration_seconds", 5)))),
                status="waiting_for_external_asset",
            )
            db.add(scene)
            created_scenes.append(scene)

        db.commit()
        for sc in created_scenes:
            db.refresh(sc)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to persist storyboard scenes: {exc}") from exc

    return StoryboardGenerationResponse(
        provider_used=used,
        manual_prompt=manual_prompt,
        scenes=[SceneRead.model_validate(s) for s in created_scenes],
        qc_report=qc_report,
    )


@router.get("/projects/{project_id}/qc-report", response_model=FinalQcReport | None)
def get_project_qc_report(project_id: int, db: Session = Depends(get_db)) -> FinalQcReport | None:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.qc_report_json:
        return None
    return FinalQcReport.model_validate_json(project.qc_report_json)


@router.get("/prompt-templates/categories")
def get_prompt_template_categories() -> dict:
    """List curated Gyaankegolu-relevant prompt library categories (MIT, YouMind)."""
    return {
        "categories": list_categories(),
        "attribution": ATTRIBUTION_FOOTER,
    }


@router.get("/prompt-templates")
def search_prompt_templates(
    query: str = "",
    category: str | None = None,
    limit: int = 3,
) -> dict:
    """Recommend up to 5 curated visual prompt templates (with preview images)."""
    matches = recommend_prompts(query, category=category, limit=limit, require_preview_image=True)
    return {
        "query": query,
        "category": category or (matches[0].category if matches else ""),
        "count": len(matches),
        "templates": [m.to_dict(preview_chars=140) for m in matches],
        "style_hint": build_agent4_style_hint(query, category=category) if query.strip() else None,
        "attribution": ATTRIBUTION_FOOTER,
    }


@router.post("/projects/{project_id}/generate-audio-script")
async def generate_project_audio_script(
    project_id: int,
    language: str | None = None,
    channel_format: str = "gyaankegolu",
    db: Session = Depends(get_db),
) -> dict:
    """
    Agent 8 (Wick Production Edition): Deeply read the complete project (topic,
    script, storyboard scenes, image & video prompts) and return:
      1. per_scene_lines (timed table with word budget status)
      2. audio_script (ONE clean copy-paste TTS-ready paragraph)
      3. delivery_notes (~130 WPM, scene math, license guardrails, QC checklist)
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scenes = db.query(Scene).filter(Scene.project_id == project_id).order_by(Scene.order_index.asc()).all()
    scene_dicts = [
        {
            "order_index": s.order_index,
            "story_phase": s.story_phase,
            "title": s.title,
            "speaker": s.speaker,
            "duration_seconds": s.duration_seconds,
            "dialogue_hindi": s.dialogue_hindi,
            "narration_text": s.narration_text,
            "visual_description": s.visual_description,
            "image_prompt": s.image_prompt,
            "video_prompt": s.video_prompt,
        }
        for s in scenes
    ]
    total_dur = sum(max(1, int(s.duration_seconds or 6)) for s in scenes) or (
        int(project.target_duration_seconds or 60)
    )
    res = await AudioScriptAgent().generate(
        project_title=project.title,
        topic=project.topic or project.title,
        script_text=project.script_text or "",
        scenes=scene_dicts,
        language=language or project.language or "hi",
        target_duration_seconds=total_dur,
        channel_format=channel_format,
    )
    return {
        "project_id": project_id,
        "project_title": project.title,
        **res.to_dict(),
    }


@router.get("/image-prompt/channels")
def list_image_prompt_channels() -> dict:
    """Return locked Wick Production Edition channel blocks (Gyaankegolu & TunTunToli)."""
    return {"channels": [b.to_dict() for b in CHANNEL_BLOCKS.values()]}


@router.post("/image-prompt/build")
def build_locked_image_prompt(payload: dict) -> dict:
    """
    Build a locked-formula poster, thumbnail, banner, profile, scene, or character
    reference sheet prompt using Gyaankegolu/TunTunToli channel blocks.
    """
    surface = str(payload.get("surface") or "poster_9x16").strip()
    channel = str(payload.get("channel") or "gyaankegolu").strip()
    if surface == "character_sheet":
        return build_character_sheet_prompt(
            channel=channel,
            character_description=str(payload.get("character_description") or ""),
            background_color=str(payload.get("background_color") or ""),
            multiple_characters=bool(payload.get("multiple_characters", channel == "tuntuntoli")),
        )
    if surface == "scene_9x16":
        return build_scene_image_prompt(
            channel=channel,
            pose_and_expression=str(payload.get("pose_and_expression") or ""),
            topic_object=str(payload.get("topic_object") or ""),
            visual_effect=str(payload.get("visual_effect") or ""),
            scene_action=str(payload.get("scene_action") or payload.get("poster_point") or ""),
            costume_state=str(payload.get("costume_state") or ""),
        )
    return build_poster_prompt(
        channel=channel,
        surface=surface,  # type: ignore[arg-type]
        pose_and_expression=str(payload.get("pose_and_expression") or ""),
        topic_object=str(payload.get("topic_object") or ""),
        visual_effect=str(payload.get("visual_effect") or ""),
        poster_point=str(payload.get("poster_point") or ""),
        allow_text=str(payload.get("allow_text") or ""),
        extra_accessories=str(payload.get("extra_accessories") or ""),
    )
