import type {
  Asset,
  AssetType,
  BulkAudioJob,
  BulkImageJob,
  BulkVideoJob,
  CharacterProfile,
  DashboardStats,
  ExportJob,
  FfmpegStatus,
  IntegrationCapability,
  OrchestrationJob,
  Project,
  ProjectStatus,
  ProviderStatus,
  QaReport,
  Scene,
  StoryPhase,
  TopicResearchResponse,
  VideoRetryApprovalChallenge,
} from "../types/studio";

export interface ScriptDraftItem {
  id: number;
  project_id: number;
  orchestration_job_id: number | null;
  version: number;
  version_id: string;
  input_mode: "topic" | "my_own_script";
  content_type: string;
  original_input: string;
  analysis: Record<string, unknown>;
  improvement_report: Record<string, unknown>;
  revised_script: string;
  change_request_notes: string;
  approval_status:
    | "draft"
    | "awaiting_approval"
    | "changes_requested"
    | "approved"
    | "processing";
  approved_script: string;
  approved_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  provider_used?: string;
}

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed with ${res.status}`);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

export const api = {
  getStats: () => request<DashboardStats>("/api/projects/stats"),

  listProjects: (statusFilter?: ProjectStatus) =>
    request<Project[]>(
      statusFilter ? `/api/projects?status_filter=${statusFilter}` : "/api/projects"
    ),

  createProject: (payload: {
    title: string;
    topic: string;
    language: string;
    platform_target: string;
    target_resolution: string;
    target_fps: number;
    notes?: string;
  }) =>
    request<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  updateProject: (id: number, payload: Partial<Project>) =>
    request<Project>(`/api/projects/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteProject: (id: number) =>
    request<void>(`/api/projects/${id}`, { method: "DELETE" }),

  deleteProjectMediaFolder: (projectId: number, mediaKind: "images" | "videos") =>
    request<{ status: string; media_kind: string }>(
      `/api/projects/${projectId}/media/${mediaKind}`,
      { method: "DELETE" }
    ),

  clearAllStudioData: () =>
    request<{ status: string }>("/api/projects/clear-all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true }),
    }),

  stopAllAgents: () =>
    request<{
      status: string;
      stopped_image_jobs: number;
      stopped_video_jobs: number;
      stopped_orchestration_jobs: number;
    }>("/api/projects/stop-all-agents", {
      method: "POST",
    }),

  listScenes: (projectId: number) =>
    request<Scene[]>(`/api/projects/${projectId}/scenes`),

  createScene: (
    projectId: number,
    payload: {
      order_index: number;
      story_phase: StoryPhase;
      title: string;
      narration_text?: string;
      visual_description?: string;
      image_prompt?: string;
      negative_prompt?: string;
      video_prompt?: string;
      duration_seconds?: number;
    }
  ) =>
    request<Scene>(`/api/projects/${projectId}/scenes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  listCharacters: () => request<CharacterProfile[]>("/api/characters"),

  createCharacter: (payload: {
    name: string;
    description: string;
    visual_style?: string;
  }) =>
    request<CharacterProfile>("/api/characters", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  listAssets: (projectId?: number, assetType?: AssetType) => {
    const params = new URLSearchParams();
    if (projectId !== undefined) params.set("project_id", String(projectId));
    if (assetType !== undefined) params.set("asset_type", assetType);
    const qs = params.toString();
    return request<Asset[]>(qs ? `/api/assets?${qs}` : "/api/assets");
  },

  uploadAsset: (formData: FormData) =>
    request<Asset>("/api/assets/upload", {
      method: "POST",
      body: formData,
    }),

  deleteAsset: (assetId: number) =>
    request<void>(`/api/assets/${assetId}`, { method: "DELETE" }),

  replaceAsset: (assetId: number, formData: FormData) =>
    request<Asset>(`/api/assets/${assetId}/replace`, {
      method: "POST",
      body: formData,
    }),

  uploadCharacterReference: (characterId: number, formData: FormData) =>
    request<CharacterProfile>(`/api/characters/${characterId}/reference-image`, {
      method: "POST",
      body: formData,
    }),

  reorderScenes: (
    projectId: number,
    items: { id: number; order_index: number }[]
  ) =>
    request<Scene[]>(`/api/projects/${projectId}/scenes/reorder`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(items),
    }),

  getFfmpegStatus: () => request<FfmpegStatus>("/api/exports/ffmpeg-status"),

  listExports: (projectId?: number) =>
    request<ExportJob[]>(
      projectId !== undefined
        ? `/api/exports?project_id=${projectId}`
        : "/api/exports"
    ),

  previewSubtitles: async (projectId: number) => {
    const res = await fetch(`/api/exports/projects/${projectId}/subtitles.srt`);
    if (!res.ok) throw new Error("Failed to load SRT preview");
    return res.text();
  },

  renderVideo: (
    projectId: number,
    payload: {
      resolution: string;
      fps: number;
      include_subtitles: boolean;
      bgm_volume: number;
      use_images_as_fallback: boolean;
    }
  ) =>
    request<ExportJob>(`/api/exports/projects/${projectId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  previewClaudePrompt: (projectId: number) =>
    request<{
      project_id: number;
      claude_chat_url: string;
      clip_files: string[];
      prompt: string;
    }>(`/api/exports/projects/${projectId}/claude-prompt`),

  claudeAssembleVideo: (
    projectId: number,
    payload: {
      claude_chat_url?: string;
      timeout_seconds?: number;
      download_existing_only?: boolean;
    }
  ) =>
    request<ExportJob>(`/api/exports/projects/${projectId}/claude-assemble`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteExport: (exportId: number) =>
    request<void>(`/api/exports/${exportId}`, { method: "DELETE" }),

  getQaReport: (projectId: number) =>
    request<QaReport>(`/api/review/projects/${projectId}/qa`),

  approveProject: (projectId: number) =>
    request<Project>(`/api/review/projects/${projectId}/approve`, {
      method: "POST",
    }),

  listIntegrations: () =>
    request<IntegrationCapability[]>("/api/integrations"),

  runOrchestration: (payload: {
    topic: string;
    title?: string;
    language: string;
    platform_target: string;
    target_duration_seconds: number;
    custom_instructions?: string;
    auto_start_images?: boolean;
  }) =>
    request<OrchestrationJob>("/api/orchestrate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  resumeOrchestration: (jobId: number) =>
    request<OrchestrationJob>(`/api/orchestrate/${jobId}/resume`, {
      method: "POST",
    }),

  pauseOrchestration: (jobId: number) =>
    request<OrchestrationJob>(`/api/orchestrate/${jobId}/pause`, {
      method: "POST",
    }),

  listOrchestrationJobs: () =>
    request<OrchestrationJob[]>("/api/orchestrate"),

  listBulkImageJobs: (projectId?: number) =>
    request<BulkImageJob[]>(
      projectId !== undefined
        ? `/api/images/bulk?project_id=${projectId}`
        : "/api/images/bulk"
    ),

  startBulkImageGeneration: (payload: {
    project_id?: number;
    story_title?: string;
    max_retries?: number;
    retry_delay_seconds?: number;
    timeout_seconds?: number;
  }) =>
    request<BulkImageJob>("/api/images/bulk/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getBulkImageJob: (jobId: string) =>
    request<BulkImageJob>(`/api/images/bulk/${jobId}`),

  pauseBulkImageJob: (jobId: string) =>
    request<BulkImageJob>(`/api/images/bulk/${jobId}/pause`, {
      method: "POST",
    }),

  resumeBulkImageJob: (jobId: string) =>
    request<BulkImageJob>(`/api/images/bulk/${jobId}/resume`, {
      method: "POST",
    }),

  retryFailedBulkImages: (jobId: string) =>
    request<BulkImageJob>(`/api/images/bulk/${jobId}/retry-failed`, {
      method: "POST",
    }),

  cancelBulkImageJob: (jobId: string) =>
    request<BulkImageJob>(`/api/images/bulk/${jobId}/cancel`, {
      method: "POST",
    }),

  listBulkVideoJobs: (projectId?: number) =>
    request<BulkVideoJob[]>(
      projectId !== undefined
        ? `/api/videos/bulk?project_id=${projectId}`
        : "/api/videos/bulk"
    ),

  startBulkVideoGeneration: (payload: {
    project_id?: number;
    story_title?: string;
    flow_project_url?: string;
    timeout_seconds?: number;
  }) =>
    request<BulkVideoJob>("/api/videos/bulk/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getBulkVideoJob: (jobId: string) =>
    request<BulkVideoJob>(`/api/videos/bulk/${jobId}`),

  pauseBulkVideoJob: (jobId: string) =>
    request<BulkVideoJob>(`/api/videos/bulk/${jobId}/pause`, {
      method: "POST",
    }),

  cancelBulkVideoJob: (jobId: string) =>
    request<BulkVideoJob>(`/api/videos/bulk/${jobId}/cancel`, {
      method: "POST",
    }),

  requestVideoRetryApproval: (jobId: string, sceneNumber: number) =>
    request<VideoRetryApprovalChallenge>(
      `/api/videos/bulk/${jobId}/request-retry-approval`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Studio-Approval-Source": "studio_ui",
        },
        body: JSON.stringify({
          scene_number: sceneNumber,
          operation: "approve_retry",
        }),
      }
    ),

  approveVideoRetry: (
    jobId: string,
    payload: { approval_token: string; scene_number: number }
  ) =>
    request<BulkVideoJob>(`/api/videos/bulk/${jobId}/approve-retry`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Studio-Approval-Source": "studio_ui",
      },
      body: JSON.stringify({
        ...payload,
        operation: "approve_retry",
      }),
    }),

  recoverVideoSceneDownload: (jobId: string, sceneNumber: number) =>
    request<BulkVideoJob>(
      `/api/videos/bulk/${jobId}/scenes/${sceneNumber}/recover-download`,
      {
        method: "POST",
      }
    ),

  deleteVideoScene: (jobId: string, sceneNumber: number) =>
    request<BulkVideoJob>(`/api/videos/bulk/${jobId}/scenes/${sceneNumber}`, {
      method: "DELETE",
    }),

  deleteAndRetryVideoScene: (jobId: string, sceneNumber: number) =>
    request<BulkVideoJob>(
      `/api/videos/bulk/${jobId}/scenes/${sceneNumber}/delete-and-retry`,
      {
        method: "POST",
      }
    ),

  getLatestProjectAudio: (projectId: number) =>
    request<BulkAudioJob>(`/api/audio/bulk/project/${projectId}/latest`),

  startBulkAudioGeneration: (payload: {
    project_id?: number;
    story_title?: string;
  }) =>
    request<BulkAudioJob>("/api/audio/bulk/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getBulkAudioJob: (jobId: string) =>
    request<BulkAudioJob>(`/api/audio/bulk/${jobId}`),

  pauseBulkAudioJob: (jobId: string) =>
    request<BulkAudioJob>(`/api/audio/bulk/${jobId}/pause`, {
      method: "POST",
    }),

  resumeBulkAudioJob: (jobId: string) =>
    request<BulkAudioJob>(`/api/audio/bulk/${jobId}/resume`, {
      method: "POST",
    }),

  retryFailedBulkAudio: (jobId: string) =>
    request<BulkAudioJob>(`/api/audio/bulk/${jobId}/retry-failed`, {
      method: "POST",
    }),

  cancelBulkAudioJob: (jobId: string) =>
    request<BulkAudioJob>(`/api/audio/bulk/${jobId}/cancel`, {
      method: "POST",
    }),

  updateScene: (projectId: number, sceneId: number, payload: Partial<Scene>) =>
    request<Scene>(`/api/projects/${projectId}/scenes/${sceneId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deduplicateScenePrompts: (projectId: number) =>
    request<Scene[]>(`/api/projects/${projectId}/scenes/deduplicate-prompts`, {
      method: "POST",
    }),

  getProviderStatus: () => request<ProviderStatus>("/api/ai/provider-status"),

  listScriptDrafts: (projectId: number) =>
    request<ScriptDraftItem[]>(`/api/script-intake/projects/${projectId}/drafts`),

  analyzeScriptIntake: (
    projectId: number,
    payload: {
      original_input: string;
      input_mode: "topic" | "my_own_script";
      content_type: string;
      language?: string;
    }
  ) =>
    request<ScriptDraftItem>(`/api/script-intake/projects/${projectId}/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  requestScriptChanges: (draftId: number, changeNotes: string) =>
    request<ScriptDraftItem>(`/api/script-intake/drafts/${draftId}/request-changes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ change_notes: changeNotes }),
    }),

  regenerateScriptDraft: (draftId: number) =>
    request<ScriptDraftItem>(`/api/script-intake/drafts/${draftId}/regenerate`, {
      method: "POST",
    }),

  editScriptDraft: (draftId: number, revisedScript: string) =>
    request<ScriptDraftItem>(`/api/script-intake/drafts/${draftId}/edit`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ revised_script: revisedScript }),
    }),

  approveScriptDraft: (draftId: number) =>
    request<ScriptDraftItem>(`/api/script-intake/drafts/${draftId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true }),
    }),

  startProductionFromApprovedScript: (projectId: number) =>
    request<OrchestrationJob>(`/api/script-intake/projects/${projectId}/start-production`, {
      method: "POST",
    }),

  researchTopics: (payload: {
    niche: string;
    language: string;
    platform_target: string;
    count: number;
  }) =>
    request<TopicResearchResponse>("/api/ai/topics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  generateScript: (
    projectId: number,
    payload: {
      language?: string;
      tone?: string;
      target_duration_seconds?: number;
      custom_instructions?: string;
    }
  ) =>
    request<{ provider_used: string; manual_prompt: string; project: Project }>(
      `/api/ai/projects/${projectId}/generate-script`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    ),

  generateStoryboard: (
    projectId: number,
    payload: {
      character_id?: number | null;
      scene_count?: number;
      visual_style?: string;
      replace_existing?: boolean;
    }
  ) =>
    request<{ provider_used: string; manual_prompt: string; scenes: Scene[] }>(
      `/api/ai/projects/${projectId}/generate-storyboard`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    ),

  searchPromptTemplates: (query: string, category?: string, limit = 3) => {
    const params = new URLSearchParams();
    if (query.trim()) params.set("query", query.trim());
    if (category) params.set("category", category);
    params.set("limit", String(limit));
    return request<{
      query: string;
      category: string;
      count: number;
      templates: {
        id: number | string;
        category: string;
        title: string;
        description: string;
        content: string;
        content_preview: string;
        preview_image_url: string;
        need_reference_images: boolean;
        score: number;
      }[];
      style_hint: {
        style_cues: string;
        template_id: number | string | null;
        template_title: string;
        category: string;
        preview_image_url: string;
        attribution: string;
      } | null;
      attribution: string;
    }>(`/api/ai/prompt-templates?${params.toString()}`);
  },

  generateAudioScript: (
    projectId: number,
    language?: string,
    channelFormat: "gyaankegolu" | "tuntuntoli" = "gyaankegolu"
  ) => {
    const params = new URLSearchParams();
    if (language) params.set("language", language);
    params.set("channel_format", channelFormat);
    return request<{
      project_id: number;
      project_title: string;
      channel_format: string;
      per_scene_lines: {
        scene_number: number;
        time_window: string;
        duration_seconds: number;
        speaker: string;
        spoken_line: string;
        word_count: number;
        budget_min: number;
        budget_max: number;
        budget_status: "ok" | "short" | "over";
      }[];
      audio_script: string;
      delivery_notes: {
        channel_format: string;
        word_count: number;
        estimated_read_seconds: number;
        estimated_read_display: string;
        wpm: number;
        scene_count: number;
        scene_math: string;
        target_runtime_seconds: number;
        target_word_range: string;
        suggested_tone: string;
        fits_60s_shorts: boolean;
        pacing_note: string;
        script_choice: string;
        voice_license_note: string;
        qc_checklist: { label: string; passed: boolean }[];
      };
      provider_used: string;
      rules_applied: string[];
    }>(`/api/ai/projects/${projectId}/generate-audio-script?${params.toString()}`, {
      method: "POST",
    });
  },
};
