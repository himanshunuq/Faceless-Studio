from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    """Represents a faceless short-form video project."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(20), default="hindi", nullable=False)  # hindi | hi | en
    platform_target: Mapped[str] = mapped_column(String(50), default="youtube_shorts", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="not_started", nullable=False)
    hook_line: Mapped[str] = mapped_column(Text, default="", nullable=False)
    seekh: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_duration_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    audio_mode: Mapped[str] = mapped_column(String(30), default="narrator", nullable=False)
    input_mode: Mapped[str] = mapped_column(String(30), default="topic", nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), default="moral_story", nullable=False)
    approved_script_version_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    script_draft_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # narrator | character_voice
    script_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    script_approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    input_mode: Mapped[str] = mapped_column(String(30), default="topic", nullable=False)  # topic | my_own_script
    content_type: Mapped[str] = mapped_column(String(40), default="moral_story", nullable=False)
    approved_script_version_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    production_bible_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    script_quality_report_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    audio_plan_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    seo_title: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    seo_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    hashtags: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tags: Mapped[str] = mapped_column(Text, default="", nullable=False)
    story_handoff_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    qc_report_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_resolution: Mapped[str] = mapped_column(String(20), default="1080x1920", nullable=False)
    target_fps: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    scenes: Mapped[list["Scene"]] = relationship(
        "Scene", back_populates="project", cascade="all, delete-orphan", order_by="Scene.order_index"
    )
    assets: Mapped[list["Asset"]] = relationship(
        "Asset", back_populates="project", cascade="all, delete-orphan"
    )


class Scene(Base):
    """Represents a single storyboard scene inside a video project."""

    __tablename__ = "scenes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    story_phase: Mapped[str] = mapped_column(String(30), default="DECLARE", nullable=False)
    phase: Mapped[str] = mapped_column(String(30), default="hook", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    narration_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    dialogue_hindi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    speaker: Mapped[str] = mapped_column(String(120), default="narrator", nullable=False)
    emotion: Mapped[str] = mapped_column(String(80), default="curious", nullable=False)
    sound_effect: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    audio_path: Mapped[str] = mapped_column(Text, default="", nullable=False)
    audio_status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    dialogues_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    visual_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    character_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    character_actions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    camera_angle: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    lighting_environment: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    visual_style: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    image_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    negative_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    video_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="pending", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="scenes")
    assets: Mapped[list["Asset"]] = relationship("Asset", back_populates="scene")


class CharacterProfile(Base):
    """Reusable character reference for visual consistency across scenes."""

    __tablename__ = "character_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    visual_style: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reference_image_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Asset(Base):
    """Tracks manually imported or locally generated media assets (image, video_clip, voiceover, music, sfx)."""

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    scene_id: Mapped[int | None] = mapped_column(ForeignKey("scenes.id", ondelete="SET NULL"), nullable=True, index=True)
    asset_type: Mapped[str] = mapped_column(String(30), nullable=False)  # image | video_clip | voiceover | music | sfx
    source_tool: Mapped[str] = mapped_column(String(80), default="manual_import", nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), default="application/octet-stream", nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="assets")
    scene: Mapped["Scene | None"] = relationship("Scene", back_populates="assets")


class ExportJob(Base):
    """Tracks MP4 video assembly jobs and export history."""

    __tablename__ = "export_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)  # pending | completed | failed
    resolution: Mapped[str] = mapped_column(String(20), default="1080x1920", nullable=False)
    fps: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    include_subtitles: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bgm_volume: Mapped[str] = mapped_column(String(10), default="0.18", nullable=False)
    output_file_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    subtitle_file_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    openshot_project_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    ffmpeg_command: Mapped[str] = mapped_column(Text, default="", nullable=False)
    verified_duration_seconds: Mapped[float] = mapped_column(Integer, default=0, nullable=False)
    verified_resolution: Mapped[str] = mapped_column(String(30), default="", nullable=False)
    has_audio_stream: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OrchestrationJob(Base):
    """Tracks end-to-end 6-agent automated pipeline executions and resume state."""

    __tablename__ = "orchestration_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    topic_input: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(20), default="hi", nullable=False)
    platform_target: Mapped[str] = mapped_column(String(50), default="youtube_shorts", nullable=False)
    visual_style: Mapped[str] = mapped_column(String(200), default="High-quality 3D animated family-friendly cartoon style, vertical 9:16", nullable=False)
    target_duration_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    audio_mode: Mapped[str] = mapped_column(String(30), default="narrator", nullable=False)
    input_mode: Mapped[str] = mapped_column(String(30), default="topic", nullable=False)
    content_type: Mapped[str] = mapped_column(String(40), default="moral_story", nullable=False)
    approved_script_version_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    script_draft_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="running", nullable=False)  # running | completed | failed | qc_failed
    current_stage: Mapped[str] = mapped_column(String(40), default="research", nullable=False)
    stage_statuses_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    selected_idea_json: Mapped[str] = mapped_column(Text, default="", nullable=False)
    scenes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ScriptDraft(Base):
    """Stores versioned Agent 1 script intake, analysis, revisions, and human approval gate state."""

    __tablename__ = "script_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    orchestration_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    version_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    input_mode: Mapped[str] = mapped_column(String(30), default="my_own_script", nullable=False)  # topic | my_own_script
    content_type: Mapped[str] = mapped_column(String(40), default="moral_story", nullable=False)
    original_input: Mapped[str] = mapped_column(Text, default="", nullable=False)
    analysis_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    improvement_report_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    revised_script: Mapped[str] = mapped_column(Text, default="", nullable=False)
    change_request_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    approval_status: Mapped[str] = mapped_column(
        String(30), default="draft", nullable=False
    )  # draft | awaiting_approval | changes_requested | approved | processing
    approved_script: Mapped[str] = mapped_column(Text, default="", nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class BulkImageJob(Base):
    """Persists bulk Meta AI image generation job state across restarts."""

    __tablename__ = "bulk_image_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    story_title: Mapped[str] = mapped_column(String(200), nullable=False)
    story_slug: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)  # pending | running | paused | completed | failed | cancelled
    total_scenes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_scene_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_retries: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    retry_delay_seconds: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    manifest_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    scenes_state_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class BulkVideoJob(Base):
    """Persists bulk Google Flow video generation job state and credit-safety flags across restarts."""

    __tablename__ = "bulk_video_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    story_title: Mapped[str] = mapped_column(String(200), nullable=False)
    story_slug: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    total_scenes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_scene_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    manifest_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    scenes_state_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class VideoRetryApprovalToken(Base):
    """Single-use, short-lived, operation- and scene-bound token for approving credit-consuming retries."""

    __tablename__ = "video_retry_approval_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("bulk_video_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    scene_number: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(40), default="approve_retry", nullable=False)
    approval_source: Mapped[str] = mapped_column(String(40), default="studio_ui", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class BulkAudioJob(Base):
    """Persists bulk Hindi TTS audio generation job state across restarts."""

    __tablename__ = "bulk_audio_jobs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    story_title: Mapped[str] = mapped_column(String(200), nullable=False)
    story_slug: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(40), default="piper", nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)  # pending | running | paused | completed | failed | cancelled
    total_scenes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_scene_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scenes_state_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
