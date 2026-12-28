export type ProjectStatus =
  | "not_started"
  | "in_progress"
  | "awaiting_approval"
  | "script_approved"
  | "waiting_for_external_asset"
  | "ready_for_review"
  | "approved"
  | "exported";

export type StoryPhase =
  | "DECLARE"
  | "ASSESSMENT"
  | "ISOLATE"
  | "PROCESS"
  | "BUILD"
  | "REVEAL";

export type AssetType = "image" | "video_clip" | "voiceover" | "music" | "sfx";

export interface Project {
  id: number;
  title: string;
  topic: string;
  language: string;
  platform_target: string;
  status: ProjectStatus;
  hook_line?: string;
  seekh?: string;
  target_duration_seconds?: number;
  script_text: string;
  script_approved: boolean;
  seo_title: string;
  seo_description: string;
  hashtags: string;
  tags: string;
  story_handoff_json: string;
  qc_report_json: string;
  notes: string;
  target_resolution: string;
  target_fps: number;
  created_at: string;
  updated_at: string;
}

export interface Scene {
  id: number;
  project_id: number;
  order_index: number;
  story_phase: StoryPhase;
  phase?: string;
  title: string;
  narration_text: string;
  dialogue_hindi?: string;
  speaker?: string;
  emotion?: string;
  sound_effect?: string;
  audio_path?: string;
  audio_status?: string;
  dialogues_json: string;
  visual_description: string;
  character_description: string;
  character_actions: string;
  camera_angle: string;
  lighting_environment: string;
  visual_style: string;
  image_prompt: string;
  negative_prompt: string;
  video_prompt: string;
  duration_seconds: number;
  status: string;
  created_at: string;
}

export interface CharacterProfile {
  id: number;
  name: string;
  description: string;
  visual_style: string;
  reference_image_path: string;
  created_at: string;
}

export interface Asset {
  id: number;
  project_id: number;
  scene_id: number | null;
  asset_type: AssetType;
  source_tool: string;
  file_name: string;
  file_path: string;
  mime_type: string;
  file_size_bytes: number;
  notes: string;
  created_at: string;
}

export interface DashboardStats {
  total_projects: number;
  by_status: Record<string, number>;
  total_scenes: number;
  total_assets: number;
  total_characters: number;
}

export interface TopicIdea {
  title: string;
  hook_question: string;
  hook_line?: string;
  seekh?: string;
  title_draft?: string;
  angle: string;
  suggested_phases: StoryPhase[];
}

export interface TopicResearchResponse {
  provider_used: string;
  manual_prompt: string;
  ideas: TopicIdea[];
}

export interface ProviderStatus {
  active_text_provider: string;
  api_configured: boolean;
  free_tier_note: string;
}

export interface ExportJob {
  id: number;
  project_id: number;
  status: string;
  resolution: string;
  fps: number;
  include_subtitles: boolean;
  bgm_volume: string;
  output_file_path: string;
  subtitle_file_path: string;
  openshot_project_path?: string;
  ffmpeg_command: string;
  verified_duration_seconds?: number;
  verified_resolution?: string;
  has_audio_stream?: boolean;
  error_message: string;
  created_at: string;
}

export interface FfmpegStatus {
  installed: boolean;
  binary_path: string;
  install_hint: string;
}

export interface QaCheckItem {
  key: string;
  label: string;
  status: "pass" | "warn" | "fail";
  detail: string;
}

export interface QaReport {
  project_id: number;
  overall_ready: boolean;
  checks: QaCheckItem[];
}

export interface IntegrationCapability {
  id: string;
  name: string;
  category: string;
  official_api_available: boolean;
  auth_method: string;
  configured: boolean;
  notes: string;
}

export interface QcCategoryScore {
  category: string;
  score: number;
  max_score: number;
  notes: string;
}

export interface QcCorrectionRecommendation {
  scene_index: number | null;
  target_agent?: string;
  problem: string;
  reason: string;
  suggested_correction: string;
  regeneration_recommended: boolean;
}

export interface QcChecklistItem {
  key: string;
  label: string;
  passed: boolean;
  reason: string;
  failed_scenes: number[];
  target_agent: string;
}

export interface FinalQcReport {
  qc_status: "PASS" | "FAIL";
  overall_score: number;
  category_scores: QcCategoryScore[];
  checklist?: QcChecklistItem[];
  critical_errors: string[];
  warnings: string[];
  correction_recommendations: QcCorrectionRecommendation[];
  timing_drift_seconds: number;
  source: string;
}

export interface StageStatusInfo {
  status: string;
  source: string;
  attempts: number;
  error: string;
}

export interface OrchestrationJob {
  job_id: number;
  project_id: number;
  topic_input: string;
  status: string;
  current_stage: string;
  stage_statuses: Record<string, StageStatusInfo>;
  qc_report: FinalQcReport | null;
  error_message: string;
  created_at: string;
  updated_at: string;
}

export interface BulkSceneStatus {
  scene_id: number | null;
  scene_number: number;
  story_phase: string;
  title: string;
  image_prompt: string;
  negative_prompt: string;
  character_ids: string[];
  object_ids: string[];
  character_description: string;
  environment_description: string;
  aspect_ratio: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  attempts: number;
  image_url: string;
  metadata_url: string;
  image_format: string;
  width: number;
  height: number;
  file_size_bytes: number;
  error_message: string;
  updated_at: string;
}

export interface BulkImageJob {
  job_id: string;
  project_id: number | null;
  story_title: string;
  story_slug: string;
  status: string;
  total_scenes: number;
  completed_scenes: number;
  failed_scenes: number;
  pending_scenes: number;
  current_scene_number: number | null;
  manifest_url: string;
  error_message: string;
  fallback_pending_scenes?: number[];
  scenes: BulkSceneStatus[];
  created_at: string;
  updated_at: string;
}

export interface BulkVideoSceneStatus {
  scene_id: number | null;
  scene_number: number;
  title: string;
  video_prompt: string;
  image_path: string;
  duration_seconds: number;
  status:
    | "pending"
    | "submitting"
    | "generating"
    | "generated"
    | "downloading"
    | "completed"
    | "recovery_required"
    | "failed_pre_submit";
  submission_confirmed: boolean;
  attempts: number;
  generated_video_url: string;
  video_url_type: string;
  flow_project_url: string;
  local_video_path: string;
  video_url: string;
  video_format: string;
  file_size_bytes: number;
  error_message: string;
  note: string;
  updated_at: string;
}

export interface BulkVideoJob {
  job_id: string;
  project_id: number | null;
  story_title: string;
  story_slug: string;
  status: string;
  total_scenes: number;
  completed_scenes: number;
  failed_scenes: number;
  uncertain_scenes: number;
  pending_scenes: number;
  current_scene_number: number | null;
  manifest_url: string;
  error_message: string;
  regenerated_scenes: number[];
  scenes: BulkVideoSceneStatus[];
  created_at: string;
  updated_at: string;
}

export interface VideoRetryApprovalChallenge {
  approval_token: string;
  job_id: string;
  scene_number: number;
  operation: string;
  expires_at: string;
}

export interface BulkAudioSceneStatus {
  scene_id: number | null;
  scene_number: number;
  title: string;
  dialogue_hindi: string;
  speaker: string;
  scene_duration_seconds: number;
  audio_duration_seconds: number;
  status: "pending" | "generating" | "completed" | "failed" | "qc_failed";
  audio_path: string;
  error_message: string;
  updated_at: string;
}

export interface BulkAudioJob {
  job_id: string;
  project_id: number | null;
  story_title: string;
  story_slug: string;
  provider: string;
  status: string;
  total_scenes: number;
  completed_scenes: number;
  failed_scenes: number;
  pending_scenes: number;
  current_scene_number: number | null;
  error_message: string;
  scenes: BulkAudioSceneStatus[];
  created_at: string;
  updated_at: string;
}






