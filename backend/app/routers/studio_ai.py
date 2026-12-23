from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CharacterProfile, Project, Scene
from app.schemas import (
    ProviderStatusResponse,
    SceneRead,
    ScriptGenerationRequest,
    ScriptGenerationResponse,
    StoryboardGenerationRequest,
    StoryboardGenerationResponse,
    StoryPhase,
    TopicIdea,
    TopicResearchRequest,
    TopicResearchResponse,
)
from app.services.providers.gemini_service import shared_gemini_service
from app.services.providers.text_providers import (
    _extract_json_block,
    build_script_prompt,
    build_storyboard_prompt,
    build_topic_prompt,
    fallback_script_payload,
    fallback_storyboard_scenes,
    fallback_topic_ideas,
    get_active_text_provider,
)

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
    provider, configured, _ = get_active_text_provider()
    manual_prompt = build_topic_prompt(
        payload.niche, payload.language, payload.platform_target, payload.count
    )
    ideas: list[TopicIdea] = []
    used = provider.capability().name

    if configured:
        try:
            raw = await provider.generate_text(manual_prompt)
            parsed = _extract_json_block(raw)
            if isinstance(parsed, list):
                for item in parsed[: payload.count]:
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
        except Exception:
            used = "manual_template_fallback"

    if not ideas:
        ideas = fallback_topic_ideas(payload.niche, payload.language, payload.count)

    return TopicResearchResponse(provider_used=used, manual_prompt=manual_prompt, ideas=ideas)


@router.post("/projects/{project_id}/generate-script", response_model=ScriptGenerationResponse)
async def generate_project_script(
    project_id: int, payload: ScriptGenerationRequest, db: Session = Depends(get_db)
) -> ScriptGenerationResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    lang = payload.language or project.language
    provider, configured, _ = get_active_text_provider()
    manual_prompt = build_script_prompt(
        project.topic, lang, payload.tone, payload.target_duration_seconds, payload.custom_instructions
    )
    used = provider.capability().name
    generated: dict[str, str] | None = None

    if configured:
        try:
            raw = await provider.generate_text(manual_prompt)
            parsed = _extract_json_block(raw)
            if isinstance(parsed, dict) and parsed.get("script_text"):
                generated = {
                    "script_text": str(parsed.get("script_text", "")),
                    "seo_title": str(parsed.get("seo_title", project.seo_title)),
                    "seo_description": str(parsed.get("seo_description", project.seo_description)),
                    "hashtags": str(parsed.get("hashtags", project.hashtags)),
                    "tags": str(parsed.get("tags", project.tags)),
                }
        except Exception:
            used = "manual_template_fallback"

    if generated is None:
        generated = fallback_script_payload(project.topic, lang)

    project.language = lang
    project.script_text = generated["script_text"]
    project.seo_title = generated["seo_title"]
    project.seo_description = generated["seo_description"]
    project.hashtags = generated["hashtags"]
    project.tags = generated["tags"]
    project.script_approved = False
    if project.status == "not_started":
        project.status = "in_progress"

    db.commit()
    db.refresh(project)
    return ScriptGenerationResponse(provider_used=used, manual_prompt=manual_prompt, project=project)


@router.post("/projects/{project_id}/generate-storyboard", response_model=StoryboardGenerationResponse)
async def generate_project_storyboard(
    project_id: int, payload: StoryboardGenerationRequest, db: Session = Depends(get_db)
) -> StoryboardGenerationResponse:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    character_desc = ""
    if payload.character_id is not None:
        char = db.get(CharacterProfile, payload.character_id)
        if not char:
            raise HTTPException(status_code=404, detail="Character profile not found")
        character_desc = f"{char.name}: {char.description}"

    provider, configured, _ = get_active_text_provider()
    manual_prompt = build_storyboard_prompt(
        project.topic, project.script_text, character_desc, payload.visual_style, payload.scene_count
    )
    used = provider.capability().name
    scene_dicts: list[dict] = []

    if configured:
        try:
            raw = await provider.generate_text(manual_prompt)
            parsed = _extract_json_block(raw)
            if isinstance(parsed, list) and parsed:
                scene_dicts = parsed[: payload.scene_count]
        except Exception:
            used = "manual_template_fallback"

    if not scene_dicts:
        scene_dicts = fallback_storyboard_scenes(
            project.topic, project.script_text, character_desc, payload.visual_style, payload.scene_count
        )

    if payload.replace_existing:
        db.execute(delete(Scene).where(Scene.project_id == project_id))

    created_scenes: list[Scene] = []
    for idx, item in enumerate(scene_dicts, start=1):
        phase_val = str(item.get("story_phase", "DECLARE")).upper()
        if phase_val not in StoryPhase._value2member_map_:
            phase_val = StoryPhase.DECLARE.value

        scene = Scene(
            project_id=project_id,
            order_index=int(item.get("order_index", idx)),
            story_phase=phase_val,
            title=str(item.get("title", f"Scene {idx}"))[:200],
            narration_text=str(item.get("narration_text", "")),
            visual_description=str(item.get("visual_description", "")),
            character_description=str(item.get("character_description", character_desc)),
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

    return StoryboardGenerationResponse(
        provider_used=used,
        manual_prompt=manual_prompt,
        scenes=[SceneRead.model_validate(s) for s in created_scenes],
    )
