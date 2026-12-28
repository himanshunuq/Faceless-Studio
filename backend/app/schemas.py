from datetime import datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


class ProjectStatus(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    AWAITING_APPROVAL = "awaiting_approval"
    SCRIPT_APPROVED = "script_approved"
    WAITING_FOR_EXTERNAL_ASSET = "waiting_for_external_asset"
    READY_FOR_REVIEW = "ready_for_review"
    APPROVED = "approved"
    EXPORTED = "exported"


class StoryPhase(str, Enum):
    DECLARE = "DECLARE"
    ASSESSMENT = "ASSESSMENT"
    ISOLATE = "ISOLATE"
    PROCESS = "PROCESS"
    BUILD = "BUILD"
    REVEAL = "REVEAL"


class AssetType(str, Enum):
    IMAGE = "image"
    VIDEO_CLIP = "video_clip"
    VOICEOVER = "voiceover"
    MUSIC = "music"
    SFX = "sfx"


class ProjectCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    topic: str = Field(..., min_length=1)
    language: str = "hindi"
    platform_target: str = "youtube_shorts"
    target_resolution: str = "1080x1920"
    target_fps: int = 30
    hook_line: str = ""
    seekh: str = ""
    target_duration_seconds: int = Field(default=60, ge=15, le=90)
    audio_mode: str = Field(default="narrator", pattern="^(narrator|character_voice)$")
    notes: str = ""


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    topic: str | None = Field(default=None, min_length=1)
    language: str | None = None
    platform_target: str | None = None
    status: ProjectStatus | None = None
    hook_line: str | None = None
    seekh: str | None = None
    target_duration_seconds: int | None = Field(default=None, ge=15, le=90)
    audio_mode: str | None = Field(default=None, pattern="^(narrator|character_voice)$")
    script_text: str | None = None
    script_approved: bool | None = None
    seo_title: str | None = None
    seo_description: str | None = None
    hashtags: str | None = None
    tags: str | None = None
    story_handoff_json: str | None = None
    notes: str | None = None
    target_resolution: str | None = None
    target_fps: int | None = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    topic: str
    language: str
    platform_target: str
    status: ProjectStatus
    hook_line: str = ""
    seekh: str = ""
    target_duration_seconds: int = 60
    audio_mode: str = "narrator"
    script_text: str
    script_approved: bool
    seo_title: str
    seo_description: str
    hashtags: str
    tags: str
    story_handoff_json: str = ""
    qc_report_json: str = ""
    notes: str
    target_resolution: str
    target_fps: int
    created_at: datetime
    updated_at: datetime


class SceneCreate(BaseModel):
    order_index: int = Field(default=1, ge=1)
    story_phase: StoryPhase = StoryPhase.DECLARE
    phase: str = "hook"
    title: str = Field(..., min_length=1, max_length=200)
    narration_text: str = ""
    dialogue_hindi: str = ""
    speaker: str = "narrator"
    emotion: str = "curious"
    sound_effect: str = ""
    audio_path: str = ""
    audio_status: str = "pending"
    visual_description: str = ""
    character_description: str = ""
    camera_angle: str = ""
    lighting_environment: str = ""
    visual_style: str = ""
    image_prompt: str = ""
    negative_prompt: str = ""
    video_prompt: str = ""
    duration_seconds: int = Field(default=5, ge=1, le=60)
    status: str = "pending"


class SceneUpdate(BaseModel):
    order_index: int | None = Field(default=None, ge=1)
    story_phase: StoryPhase | None = None
    phase: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    narration_text: str | None = None
    dialogue_hindi: str | None = None
    speaker: str | None = None
    emotion: str | None = None
    sound_effect: str | None = None
    audio_path: str | None = None
    audio_status: str | None = None
    visual_description: str | None = None
    character_description: str | None = None
    camera_angle: str | None = None
    lighting_environment: str | None = None
    visual_style: str | None = None
    image_prompt: str | None = None
    negative_prompt: str | None = None
    video_prompt: str | None = None
    duration_seconds: int | None = Field(default=None, ge=1, le=60)
    status: str | None = None


class SceneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    order_index: int
    story_phase: StoryPhase
    phase: str = "hook"
    title: str
    narration_text: str
    dialogue_hindi: str = ""
    speaker: str = "narrator"
    emotion: str = "curious"
    sound_effect: str = ""
    audio_path: str = ""
    audio_status: str = "pending"
    dialogues_json: str = "[]"
    visual_description: str
    character_description: str
    character_actions: str = ""
    camera_angle: str
    lighting_environment: str
    visual_style: str
    image_prompt: str
    negative_prompt: str
    video_prompt: str
    duration_seconds: int
    status: str
    created_at: datetime


class CharacterCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(..., min_length=1)
    visual_style: str = ""


class CharacterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    visual_style: str
    reference_image_path: str
    created_at: datetime


class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    scene_id: int | None
    asset_type: AssetType
    source_tool: str
    file_name: str
    file_path: str
    mime_type: str
    file_size_bytes: int
    notes: str
    created_at: datetime


class DashboardStats(BaseModel):
    total_projects: int
    by_status: dict[str, int]
    total_scenes: int
    total_assets: int
    total_characters: int


class TopicResearchRequest(BaseModel):
    niche: str = Field(..., min_length=1)
    language: str = "hi"
    platform_target: str = "youtube_shorts"
    count: int = Field(default=5, ge=1, le=10)


class TopicIdea(BaseModel):
    title: str
    hook_question: str
    hook_line: str = ""
    seekh: str = ""
    title_draft: str = ""
    angle: str
    suggested_phases: list[StoryPhase]


class TopicResearchResponse(BaseModel):
    provider_used: str
    manual_prompt: str
    ideas: list[TopicIdea]


class ScriptGenerationRequest(BaseModel):
    language: str | None = None
    tone: str = "curious_educational"
    target_duration_seconds: int = Field(default=35, ge=15, le=90)
    custom_instructions: str = ""


class ScriptGenerationResponse(BaseModel):
    provider_used: str
    manual_prompt: str
    project: ProjectRead


class StoryboardGenerationRequest(BaseModel):
    character_id: int | None = None
    scene_count: int = Field(default=6, ge=3, le=10)
    visual_style: str = "Pixar-inspired 3D scientific animation, vertical 9:16"
    replace_existing: bool = True
    use_legacy_if_no_handoff: bool = True


class QcCategoryScore(BaseModel):
    category: str
    score: int
    max_score: int
    notes: str


class QcCorrectionRecommendation(BaseModel):
    scene_index: int | None = None
    target_agent: str = ""  # agent4 | agent5 | audio | storyboard
    problem: str
    reason: str
    suggested_correction: str
    regeneration_recommended: bool = True


class QcChecklistItem(BaseModel):
    key: str
    label: str
    passed: bool
    reason: str = ""
    failed_scenes: list[int] = Field(default_factory=list)
    target_agent: str = ""


class FinalQcReport(BaseModel):
    qc_status: str  # PASS | FAIL
    overall_score: int
    category_scores: list[QcCategoryScore]
    checklist: list[QcChecklistItem] = Field(default_factory=list)
    critical_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    correction_recommendations: list[QcCorrectionRecommendation] = Field(default_factory=list)
    timing_drift_seconds: int = 0
    source: str = "deterministic"


class StoryboardGenerationResponse(BaseModel):
    provider_used: str
    manual_prompt: str
    scenes: list[SceneRead]
    qc_report: FinalQcReport | None = None


class OrchestrateRequest(BaseModel):
    topic: str = Field(..., min_length=1)
    title: str = ""
    language: str = "hindi"
    platform_target: str = "youtube_shorts"
    visual_style: str = "High-quality 3D animated family-friendly cartoon style, vertical 9:16"
    target_duration_seconds: int = Field(default=60, ge=15, le=90)
    audio_mode: str = Field(default="narrator", pattern="^(narrator|character_voice)$")
    project_id: int | None = None
    custom_instructions: str = ""
    auto_start_images: bool = False


class StageStatusInfo(BaseModel):
    status: str  # pending | running | completed | failed
    source: str = ""
    attempts: int = 0
    error: str = ""


class OrchestrationJobRead(BaseModel):
    job_id: int
    project_id: int
    topic_input: str
    status: str  # running | completed | failed | qc_failed
    current_stage: str
    stage_statuses: dict[str, StageStatusInfo]
    qc_report: FinalQcReport | None = None
    error_message: str = ""
    created_at: datetime
    updated_at: datetime


class BulkSceneInput(BaseModel):
    scene_id: int | None = None
    order_index: int = Field(..., ge=1)
    story_phase: str = "DECLARE"
    title: str = ""
    image_prompt: str = Field(..., min_length=3)
    negative_prompt: str = ""
    character_ids: list[str] = Field(default_factory=list)
    object_ids: list[str] = Field(default_factory=list)
    character_description: str = ""
    lighting_environment: str = ""
    foreground_background: str = ""
    aspect_ratio: str = "9:16"


class BulkImageStartRequest(BaseModel):
    project_id: int | None = None
    story_title: str = ""
    scenes: list[BulkSceneInput] = Field(default_factory=list)
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_delay_seconds: int = Field(default=3, ge=0, le=30)
    timeout_seconds: int = Field(default=60, ge=15, le=180)


class BulkSceneStatusRead(BaseModel):
    scene_id: int | None = None
    scene_number: int
    story_phase: str
    title: str
    image_prompt: str
    negative_prompt: str = ""
    character_ids: list[str] = Field(default_factory=list)
    object_ids: list[str] = Field(default_factory=list)
    character_description: str = ""
    environment_description: str = ""
    aspect_ratio: str = "9:16"
    status: str  # pending | running | completed | failed | skipped
    attempts: int = 0
    image_url: str = ""
    metadata_url: str = ""
    image_format: str = ""
    width: int = 0
    height: int = 0
    file_size_bytes: int = 0
    error_message: str = ""
    updated_at: str = ""


class BulkImageJobRead(BaseModel):
    job_id: str
    project_id: int | None = None
    story_title: str
    story_slug: str
    status: str
    total_scenes: int
    completed_scenes: int
    failed_scenes: int
    pending_scenes: int
    current_scene_number: int | None = None
    manifest_url: str = ""
    error_message: str = ""
    fallback_pending_scenes: list[int] = Field(default_factory=list)
    scenes: list[BulkSceneStatusRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime




class ProviderStatusResponse(BaseModel):
    active_text_provider: str
    api_configured: bool
    free_tier_note: str


class BulkVideoSceneInput(BaseModel):
    scene_id: int | None = None
    order_index: int = Field(..., ge=1)
    title: str = ""
    video_prompt: str = Field(..., min_length=3)
    image_path: str = ""
    duration_seconds: int = Field(default=5, ge=2, le=15)


class BulkVideoStartRequest(BaseModel):
    project_id: int | None = None
    story_title: str = ""
    flow_project_url: str = ""
    scenes: list[BulkVideoSceneInput] = Field(default_factory=list)
    timeout_seconds: int = Field(default=180, ge=30, le=600)


class BulkVideoSceneStatusRead(BaseModel):
    scene_id: int | None = None
    scene_number: int
    title: str
    video_prompt: str
    image_path: str = ""
    duration_seconds: int = 5
    status: str  # pending | submitting | generating | generated | downloading | completed | recovery_required | failed_pre_submit
    pre_submit_verified: bool = False
    submission_confirmed: bool = False
    attempts: int = 0
    generated_video_url: str = ""
    video_url_type: str = ""  # https | blob | data | unknown
    flow_project_url: str = ""
    local_video_path: str = ""
    video_url: str = ""
    video_format: str = ""
    file_size_bytes: int = 0
    error_message: str = ""
    note: str = ""
    updated_at: str = ""


class BulkVideoJobRead(BaseModel):
    job_id: str
    project_id: int | None = None
    story_title: str
    story_slug: str
    status: str
    total_scenes: int
    completed_scenes: int
    failed_scenes: int
    uncertain_scenes: int
    pending_scenes: int
    current_scene_number: int | None = None
    manifest_url: str = ""
    error_message: str = ""
    regenerated_scenes: list[int] = Field(default_factory=list)
    scenes: list[BulkVideoSceneStatusRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class VideoRetryApprovalChallengeRequest(BaseModel):
    scene_number: int = Field(..., ge=1)
    operation: str = Field(default="approve_retry", pattern="^approve_retry$")


class VideoRetryApprovalChallengeResponse(BaseModel):
    approval_token: str
    job_id: str
    scene_number: int
    operation: str
    expires_at: datetime


class VideoApproveRetryRequest(BaseModel):
    approval_token: str = Field(..., min_length=16)
    scene_number: int = Field(..., ge=1)
    operation: str = Field(default="approve_retry", pattern="^approve_retry$")


class BulkAudioSceneInput(BaseModel):
    scene_id: int | None = None
    order_index: int = Field(..., ge=1)
    title: str = ""
    dialogue_hindi: str = ""
    speaker: str = "narrator"
    duration_seconds: int = Field(default=7, ge=1, le=30)


class BulkAudioStartRequest(BaseModel):
    project_id: int | None = None
    story_title: str = ""
    scenes: list[BulkAudioSceneInput] = Field(default_factory=list)


class BulkAudioSceneStatusRead(BaseModel):
    scene_id: int | None = None
    scene_number: int
    title: str
    dialogue_hindi: str = ""
    speaker: str = "narrator"
    scene_duration_seconds: int = 7
    audio_duration_seconds: float = 0.0
    status: str  # pending | generating | completed | failed | qc_failed
    audio_path: str = ""
    error_message: str = ""
    updated_at: str = ""


class BulkAudioJobRead(BaseModel):
    job_id: str
    project_id: int | None = None
    story_title: str
    story_slug: str
    provider: str
    status: str
    total_scenes: int
    completed_scenes: int
    failed_scenes: int
    pending_scenes: int
    current_scene_number: int | None = None
    error_message: str = ""
    scenes: list[BulkAudioSceneStatusRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ExportRequest(BaseModel):
    resolution: str = "1080x1920"
    fps: int = Field(default=30, ge=15, le=60)
    include_subtitles: bool = True
    bgm_volume: float = Field(default=0.18, ge=0.0, le=1.0)
    use_images_as_fallback: bool = True
    audio_mode: str = Field(default="narrator", pattern="^(narrator|character_voice)$")
    include_subscribe_overlay: bool = True


class ExportJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    status: str
    resolution: str
    fps: int
    include_subtitles: bool
    bgm_volume: str
    output_file_path: str
    subtitle_file_path: str
    openshot_project_path: str = ""
    ffmpeg_command: str
    verified_duration_seconds: float = 0.0
    verified_resolution: str = ""
    has_audio_stream: bool = False
    error_message: str
    created_at: datetime


class FfmpegStatusResponse(BaseModel):
    installed: bool
    binary_path: str
    install_hint: str


class QaCheckItem(BaseModel):
    key: str
    label: str
    status: str  # pass | warn | fail
    detail: str


class QaReportResponse(BaseModel):
    project_id: int
    overall_ready: bool
    checks: list[QaCheckItem]


class IntegrationCapability(BaseModel):
    id: str
    name: str
    category: str  # publishing | ai_provider | scheduler | agent
    official_api_available: bool
    auth_method: str
    configured: bool
    notes: str


class DialogueLine(BaseModel):
    speaker: str = Field(..., min_length=1)
    line: str = Field(..., min_length=1)


class StructuredPhase(BaseModel):
    phase_name: StoryPhase
    narration: str = Field(..., min_length=1)
    dialogues: list[DialogueLine] = Field(default_factory=list)
    duration_seconds: int = Field(..., ge=2, le=30)
    visual_description: str = Field(..., min_length=5)
    story_purpose: str = Field(..., min_length=3)


class StoryCharacter(BaseModel):
    character_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    visual_appearance: str = Field(..., min_length=5)
    personality: str = Field(..., min_length=3)
    distinguishing_features: str = Field(..., min_length=3)


class StoryObject(BaseModel):
    object_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    size: str = Field(..., min_length=2)
    shape: str = Field(..., min_length=2)
    color: str = Field(..., min_length=2)
    texture: str = Field(..., min_length=2)
    visual_appearance: str = Field(..., min_length=5)
    transformation_rules: str = ""


class StoryHandoffPayload(BaseModel):
    story_title: str = Field(..., min_length=1)
    hook_line: str = ""
    seekh: str = ""
    target_duration_seconds: int = Field(..., ge=15, le=90)
    language: str = "hindi"
    aspect_ratio: str = "9:16"
    visual_style: str = ""
    phases: list[StructuredPhase] = Field(..., min_length=6, max_length=6)
    characters: list[StoryCharacter] = Field(..., min_length=1)
    objects: list[StoryObject] = Field(default_factory=list)


class PlannedScene(BaseModel):
    order_index: int = Field(..., ge=1)
    story_phase: StoryPhase
    phase: str = "hook"
    title: str = Field(..., min_length=1)
    narration_text: str = ""
    dialogue_hindi: str = ""
    speaker: str = "narrator"
    emotion: str = "curious"
    sound_effect: str = ""
    dialogues: list[DialogueLine] = Field(default_factory=list)
    visual_description: str = Field(..., min_length=5)
    character_ids: list[str] = Field(default_factory=list)
    object_ids: list[str] = Field(default_factory=list)
    character_description: str = ""
    character_actions: str = ""
    object_position: str = ""
    foreground_background: str = ""
    camera_angle: str = Field(..., min_length=3)
    lighting_environment: str = Field(..., min_length=3)
    visual_style: str = "3D cartoon animation, vertical 9:16"
    image_prompt: str = ""
    negative_prompt: str = ""
    video_prompt: str = ""
    start_pose: str = ""
    end_pose: str = ""
    start_object_state: str = ""
    end_object_state: str = ""
    camera_movement: str = ""
    motion_pacing: str = ""
    duration_seconds: int = Field(..., ge=1, le=30)




