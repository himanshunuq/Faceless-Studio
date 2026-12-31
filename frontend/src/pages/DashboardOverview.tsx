import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Clock, Copy, Download, Eye, Film, FolderOpen, Image as ImageIcon, Loader2, Music, Pause, Plus, RefreshCw, Sparkles, Square, Trash2 } from "lucide-react";
import { api } from "../api/client";
import { Agent1IntakeSection } from "../components/Agent1IntakeSection";
import { VisualSupervisorPanel } from "../components/VisualSupervisorPanel";
import type {
  BulkAudioJob,
  BulkImageJob,
  BulkVideoJob,
  DashboardStats,
  ExportJob,
  OrchestrationJob,
  Project,
  TopicIdea,
} from "../types/studio";
import { StatusBadge } from "../components/StatusBadge";

interface DashboardOverviewProps {
  stats: DashboardStats | null;
  projects: Project[];
  selectedProjectId: number | null;
  onSelectProject: (id: number) => void;
  onRefresh: () => Promise<void>;
  onOpenProject: (id: number) => void;
  onOpenSceneFolder: (id: number) => void;
  onNewProject: () => void;
  onOpenMusicVideo?: () => void;
}

type AgentStepStatus = "completed" | "working" | "pending" | "error";

interface AgentView {
  number: number;
  name: string;
  status: AgentStepStatus;
  detail: string;
}

export function DashboardOverview({
  projects,
  selectedProjectId,
  onSelectProject,
  onRefresh,
  onOpenProject,
  onOpenSceneFolder,
  onNewProject,
  onOpenMusicVideo,
}: DashboardOverviewProps) {
  const [orchJob, setOrchJob] = useState<OrchestrationJob | null>(null);
  const [imageJob, setImageJob] = useState<BulkImageJob | null>(null);
  const [videoJob, setVideoJob] = useState<BulkVideoJob | null>(null);
  const [audioJob, setAudioJob] = useState<BulkAudioJob | null>(null);
  const [exportJobs, setExportJobs] = useState<ExportJob[]>([]);
  const [showAutoPanel, setShowAutoPanel] = useState(false);
  const [autoTopic, setAutoTopic] = useState("Gyaankegolu Stories");
  const [autoFlowUrl, setAutoFlowUrl] = useState(
    "https://flow.google.com/project/c339f1b4-c921-4edc-a7b3-1767c60c288f"
  );
  const [claudeChatUrl, setClaudeChatUrl] = useState(
    "https://claude.ai/chat/48931e01-6102-3a4c-8889-890211f0190c"
  );
  const [claudeBusy, setClaudeBusy] = useState(false);
  const [claudePromptPreview, setClaudePromptPreview] = useState<{
    prompt: string;
    clip_files: string[];
  } | null>(null);
  const [showClaudePrompt, setShowClaudePrompt] = useState(false);
  const [claudePromptCopied, setClaudePromptCopied] = useState(false);
  const [autoRunImages, setAutoRunImages] = useState(true);
  const [autoStarting, setAutoStarting] = useState(false);
  const [findingTopics, setFindingTopics] = useState(false);
  const [topicQueue, setTopicQueue] = useState<TopicIdea[]>([]);
  const [topicIndex, setTopicIndex] = useState(0);
  const [autoMessage, setAutoMessage] = useState("");
  const [pausedAgents, setPausedAgents] = useState<Record<number, boolean>>({});

  const activeProject =
    projects.find((p) => p.id === selectedProjectId) ?? projects[0] ?? null;

  const loadAgentStatus = useCallback(async () => {
    try {
      const [allOrch, imgJobs, vidJobs, audJob, expJobs] = await Promise.all([
        api.listOrchestrationJobs(),
        activeProject ? api.listBulkImageJobs(activeProject.id) : Promise.resolve([]),
        activeProject ? api.listBulkVideoJobs(activeProject.id) : Promise.resolve([]),
        activeProject
          ? api.getLatestProjectAudio(activeProject.id).catch(() => null)
          : Promise.resolve(null),
        activeProject
          ? api.listExports(activeProject.id).catch(() => [])
          : Promise.resolve([]),
      ]);
      const matchingOrch = activeProject
        ? allOrch.find((j) => j.project_id === activeProject.id) ?? allOrch[0] ?? null
        : allOrch[0] ?? null;
      setOrchJob(matchingOrch);
      setImageJob(imgJobs[0] ?? null);
      setVideoJob(vidJobs[0] ?? null);
      setAudioJob(audJob);
      setExportJobs(expJobs);
    } catch {
      // Keep dashboard clean on transient errors
    }
  }, [activeProject?.id]);

  useEffect(() => {
    loadAgentStatus();
  }, [loadAgentStatus]);

  const isAnyRunning =
    orchJob?.status === "running" ||
    imageJob?.status === "running" ||
    videoJob?.status === "running";

  useEffect(() => {
    if (!isAnyRunning) return;
    const timer = setInterval(loadAgentStatus, 3000);
    return () => clearInterval(timer);
  }, [isAnyRunning, loadAgentStatus]);

  const stageMap = orchJob?.stage_statuses ?? {};
  const mapStage = (key: string): AgentStepStatus => {
    const s = stageMap[key]?.status;
    if (s === "completed") return "completed";
    if (s === "running") return "working";
    return "pending";
  };

  const agent4Status: AgentStepStatus =
    imageJob?.status === "completed"
      ? "completed"
      : imageJob?.status === "running"
      ? "working"
      : imageJob && ["failed", "paused", "cancelled"].includes(imageJob.status)
      ? "error"
      : "pending";

  const agent5Status: AgentStepStatus =
    videoJob?.status === "completed"
      ? "completed"
      : videoJob?.status === "running"
      ? "working"
      : videoJob && ["failed", "paused", "cancelled"].includes(videoJob.status)
      ? "error"
      : agent4Status === "completed"
      ? "working"
      : "pending";

  const agent6Status: AgentStepStatus =
    agent5Status === "completed" && mapStage("quality_control") === "completed"
      ? "completed"
      : agent5Status === "error"
      ? "error"
      : "pending";

  const clipsReady =
    videoJob?.status === "completed" || agent6Status === "completed";
  const hasCompletedExport = exportJobs.some((e) => e.status === "completed");

  const agent7Status: AgentStepStatus =
    activeProject?.status === "exported" || hasCompletedExport
      ? "completed"
      : clipsReady
      ? "working"
      : "pending";

  const agents: AgentView[] = [
    {
      number: 1,
      name: "Agent 1 — Topic Research",
      status: mapStage("research"),
      detail:
        mapStage("research") === "completed"
          ? "Topic & hook ready"
          : mapStage("research") === "working"
          ? "Researching story ideas..."
          : "Waiting to start",
    },
    {
      number: 2,
      name: "Agent 2 — Story & Script",
      status: mapStage("script"),
      detail:
        mapStage("script") === "completed"
          ? "Script approved"
          : mapStage("script") === "working"
          ? "Writing script..."
          : "Waiting for Agent 1",
    },
    {
      number: 3,
      name: "Agent 3 — Scene Planning",
      status: mapStage("storyboard"),
      detail:
        mapStage("storyboard") === "completed"
          ? "Scenes planned"
          : mapStage("storyboard") === "working"
          ? "Planning scenes..."
          : "Waiting for Agent 2",
    },
    {
      number: 4,
      name: "Agent 4 — Image Generation",
      status: agent4Status,
      detail: imageJob
        ? `${imageJob.completed_scenes}/${imageJob.total_scenes} images ready`
        : agent4Status === "completed"
        ? "Image prompts ready"
        : "Waiting for Agent 3",
    },
    {
      number: 5,
      name: "Agent 5 — Video Generation",
      status: agent5Status,
      detail: videoJob
        ? `${videoJob.completed_scenes}/${videoJob.total_scenes} videos ready${
            videoJob.status === "paused" || videoJob.status === "failed"
              ? ` (${videoJob.status})`
              : ""
          }`
        : agent4Status === "completed"
        ? "0 videos generated — Ready for Google Flow"
        : "Waiting for Agent 4",
    },
    {
      number: 6,
      name: "Agent 6 — Quality Control",
      status: agent6Status,
      detail:
        agent6Status === "completed"
          ? "QC passed"
          : agent6Status === "error"
          ? "Blocked — fix Agent 5 videos first"
          : "Waiting for Agent 5 videos",
    },
    {
      number: 7,
      name: "Agent 7 — Final Video Export",
      status: agent7Status,
      detail:
        agent7Status === "completed"
          ? "Final video exported"
          : agent7Status === "working"
          ? "Video clips ready — Click Start Export"
          : "Waiting for Agent 5 & 6 clips",
    },
  ];

  const completedCount = agents.filter((a) => a.status === "completed").length;
  const workingAgent = agents.find((a) => a.status === "working") ?? null;
  const remainingAgents = agents.filter((a) => a.status !== "completed");
  const generatedScenes = imageJob?.scenes ?? [];
  const generatedVideos = videoJob?.scenes ?? [];
  const projectDisplayTitle = activeProject?.title || "No Active Project";

  async function handlePauseAgent(agentNumber: number) {
    try {
      if (agentNumber === 4 && imageJob && imageJob.status === "running") {
        await api.pauseBulkImageJob(imageJob.job_id);
        setAutoMessage("Agent 4 (Image Generation) paused.");
      } else if (agentNumber === 5 && videoJob && videoJob.status === "running") {
        await api.pauseBulkVideoJob(videoJob.job_id);
        setAutoMessage("Agent 5 (Video Generation) paused.");
      } else if (agentNumber === 7 && audioJob && audioJob.status === "running") {
        await api.pauseBulkAudioJob(audioJob.job_id);
        setAutoMessage("Agent 7 (Hindi Audio) paused.");
      } else if ([1, 2, 3, 6].includes(agentNumber) && orchJob && orchJob.status === "running") {
        await api.pauseOrchestration(orchJob.job_id);
        setAutoMessage(`Agent ${agentNumber} paused.`);
      } else {
        setPausedAgents((prev) => ({
          ...prev,
          [agentNumber]: !prev[agentNumber],
        }));
        setAutoMessage(
          pausedAgents[agentNumber]
            ? `Agent ${agentNumber} resumed.`
            : `Agent ${agentNumber} paused.`
        );
      }
      await loadAgentStatus();
    } catch (err) {
      setAutoMessage(
        err instanceof Error ? err.message : `Failed to pause Agent ${agentNumber}`
      );
    }
  }

  const currentIdea = topicQueue[topicIndex] ?? null;

  async function handleFindTopic() {
    if (!autoTopic.trim()) return;
    setFindingTopics(true);
    setAutoMessage("Agent 1 researching topics...");
    try {
      const res = await api.researchTopics({
        niche: autoTopic.trim(),
        language: "hi",
        platform_target: "youtube_shorts",
        count: 5,
      });
      setTopicQueue(res.ideas || []);
      setTopicIndex(0);
      setAutoMessage(
        res.ideas?.length
          ? "Agent 1 found a topic! Review below: Approve & Proceed or Reject for Next Topic."
          : "No topics returned. Try a different niche."
      );
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Agent 1 topic research failed");
    } finally {
      setFindingTopics(false);
    }
  }

  async function handleRejectNextTopic() {
    if (topicIndex + 1 < topicQueue.length) {
      setTopicIndex(topicIndex + 1);
      return;
    }
    await handleFindTopic();
  }

  async function handleAutoStart(approvedTopic?: string) {
    const finalTopic = (approvedTopic || currentIdea?.title || autoTopic).trim();
    if (!finalTopic) return;
    setAutoStarting(true);
    setAutoMessage("Running Agents 2–6 (Script, Scenes, Prompts, QC) and auto-starting Agent 4...");
    try {
      const orch = await api.runOrchestration({
        topic: finalTopic,
        language: "hindi",
        platform_target: "youtube_shorts",
        target_duration_seconds: 60,
        auto_start_images: autoRunImages,
      });
      onSelectProject(orch.project_id);
      await onRefresh();
      setOrchJob(orch);

      setAutoMessage("Approved & started! Agents 1–7 are running automatically.");
      setShowAutoPanel(false);
      setTopicQueue([]);
      setTopicIndex(0);
      await loadAgentStatus();
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Failed to start pipeline");
    } finally {
      setAutoStarting(false);
    }
  }

  async function handleDeleteFolder(mediaKind: "images" | "videos") {
    if (!activeProject) return;
    if (!window.confirm(`Delete all ${mediaKind} for "${activeProject.title}"?`)) return;
    try {
      await api.deleteProjectMediaFolder(activeProject.id, mediaKind);
      await loadAgentStatus();
      setAutoMessage(`Deleted ${mediaKind} folder for ${activeProject.title}.`);
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : `Failed to delete ${mediaKind} folder`);
    }
  }

  async function handleDeleteProject(e: React.MouseEvent, proj: Project) {
    e.stopPropagation();
    if (!window.confirm(`Delete project "${proj.title}" and all its folders?`)) return;
    try {
      await api.deleteProject(proj.id);
      await onRefresh();
      await loadAgentStatus();
      setAutoMessage(`Deleted project "${proj.title}".`);
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Failed to delete project");
    }
  }

  async function handleStartOrRetryAgent4() {
    if (!activeProject) return;
    try {
      if (imageJob && ["failed", "paused", "cancelled"].includes(imageJob.status)) {
        const updated = await api.retryFailedBulkImages(imageJob.job_id);
        setImageJob(updated);
        setAutoMessage("Retrying failed Meta AI images (Agent 4)...");
      } else {
        const started = await api.startBulkImageGeneration({
          project_id: activeProject.id,
          story_title: activeProject.title,
          max_retries: 2,
          retry_delay_seconds: 3,
          timeout_seconds: 60,
        });
        setImageJob(started);
        setAutoMessage("Started Meta AI image generation (Agent 4)...");
      }
      await loadAgentStatus();
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Failed to start/retry Agent 4");
    }
  }

  async function handleStartAgent5() {
    if (!activeProject) return;
    try {
      const started = await api.startBulkVideoGeneration({
        project_id: activeProject.id,
        story_title: activeProject.title,
        flow_project_url: autoFlowUrl.trim() || "https://flow.google.com/project/c339f1b4-c921-4edc-a7b3-1767c60c288f",
        timeout_seconds: 180,
      });
      setVideoJob(started);
      setAutoMessage("Started Google Flow video generation (Agent 5)...");
      await loadAgentStatus();
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Failed to start Agent 5");
    }
  }

  async function handleStopAllAgents() {
    try {
      const res = await api.stopAllAgents();
      await loadAgentStatus();
      await onRefresh();
      setAutoMessage(
        `Stopped running agents (orchestration: ${res.stopped_orchestration_jobs}, images: ${res.stopped_image_jobs}, videos: ${res.stopped_video_jobs}).`
      );
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Failed to stop agents");
    }
  }

  async function handleClearAll() {
    if (!window.confirm("Fully clear ALL projects, scenes, images, and videos? This cannot be undone.")) return;
    try {
      await api.clearAllStudioData();
      setOrchJob(null);
      setImageJob(null);
      setVideoJob(null);
      await onRefresh();
      setAutoMessage("All studio projects and media folders have been cleared.");
    } catch (err) {
      setAutoMessage(err instanceof Error ? err.message : "Failed to clear all data");
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
        <div>
          <h1 className="text-xl font-bold text-[#2C351B]">
            Gyaankegolu Studio Dashboard
          </h1>
          <p className="mt-0.5 text-sm text-[#66734B]">
            {activeProject
              ? `Active Project: ${activeProject.title}`
              : "Create a project to start the 7-Agent pipeline"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          {onOpenMusicVideo && (
            <button
              onClick={onOpenMusicVideo}
              className="inline-flex items-center gap-2 rounded-xl border border-[#C6D4A7] bg-[#F3F6EC] px-4 py-2.5 text-sm font-semibold text-[#3B4E1C] shadow-sm transition hover:bg-[#E6EED4]"
            >
              <Music className="h-4 w-4 text-[#6B8E23]" />
              Music Video Studio
            </button>
          )}
          <button
            onClick={() => setShowAutoPanel((v) => !v)}
            className="inline-flex items-center gap-2 rounded-xl border border-[#FACC15] bg-[#FEF9C3] px-4 py-2.5 text-sm font-semibold text-[#5C4800] shadow-sm transition hover:bg-[#FDE047]"
          >
            <Sparkles className="h-4 w-4" />
            Auto Start Full Studio
          </button>
          <button
            onClick={onNewProject}
            className="inline-flex items-center gap-2 rounded-xl bg-[#6B8E23] px-4 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-[#5A781D]"
          >
            <Plus className="h-4 w-4" />
            New Video Project
          </button>
          <button
            onClick={handleStopAllAgents}
            className="inline-flex items-center gap-1.5 rounded-xl border border-amber-400 bg-amber-50 px-3.5 py-2.5 text-sm font-semibold text-amber-800 transition hover:bg-amber-100"
          >
            <Square className="h-3.5 w-3.5 fill-current" />
            Stop All Agents
          </button>
          <button
            onClick={handleClearAll}
            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-sm font-medium text-rose-700 transition hover:bg-rose-100"
          >
            <Trash2 className="h-4 w-4" />
            Clear All
          </button>
        </div>
      </div>

      {autoMessage && (
        <div className="rounded-xl border border-[#B6CE8A] bg-[#EDF4DF] px-4 py-2.5 text-xs font-medium text-[#3B4E1C]">
          {autoMessage}
        </div>
      )}

      {activeProject ? (
        <Agent1IntakeSection
          project={activeProject}
          onApproved={() => {
            onRefresh();
            loadAgentStatus();
          }}
        />
      ) : (
        <section className="rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
          <h2 className="text-sm font-bold text-[#2C351B]">
            Agent 1 — Two-Mode Script Intake &amp; Approval Gate
          </h2>
          <p className="mt-1 text-xs text-[#66734B]">
            Create a project using <strong>New Project</strong> above (or start Auto Pipeline) to paste your own rough script or research a topic.
          </p>
        </section>
      )}

      {orchJob?.stage_statuses?.script?.source?.startsWith("fallback") && (
        <div className="rounded-xl border border-[#FACC15] bg-[#FEF9C3] px-4 py-2.5 text-xs font-semibold text-[#5C4800]">
          Warning: Gemini script failed — Fallback template script used (
          {orchJob.stage_statuses.script.source}). Please review the script before generating videos.
        </div>
      )}

      {showAutoPanel && (
        <section className="space-y-3 rounded-2xl border border-[#FACC15] bg-[#FEFCE8] p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-[#2C351B]">
              Step 1: Agent 1 Topic Review → Step 2: Proceed with Agents 2–6
            </h2>
            <button
              onClick={() => setShowAutoPanel(false)}
              className="text-xs font-medium text-[#66734B] hover:text-[#2C351B]"
            >
              Close
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#4A5E27]">
                Niche / Story Idea for Agent 1
              </label>
              <input
                type="text"
                value={autoTopic}
                onChange={(e) => setAutoTopic(e.target.value)}
                placeholder="Enter niche or story topic..."
                className="w-full rounded-xl border border-[#CED9B8] bg-white px-3 py-2 text-sm text-[#2C351B] focus:border-[#6B8E23] focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#4A5E27]">
                Google Flow Project URL
              </label>
              <input
                type="text"
                value={autoFlowUrl}
                onChange={(e) => setAutoFlowUrl(e.target.value)}
                placeholder="https://flow.google.com/project/..."
                className="w-full rounded-xl border border-[#CED9B8] bg-white px-3 py-2 text-sm text-[#2C351B] focus:border-[#6B8E23] focus:outline-none"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <label className="inline-flex items-center gap-2 text-xs font-medium text-[#3B4E1C]">
              <input
                type="checkbox"
                checked={autoRunImages}
                onChange={(e) => setAutoRunImages(e.target.checked)}
                className="h-4 w-4 rounded border-[#6B8E23] text-[#6B8E23]"
              />
              Automatically start Meta AI Image Generation (Agent 4) after approval
            </label>
            <button
              onClick={handleFindTopic}
              disabled={findingTopics || !autoTopic.trim()}
              className="inline-flex items-center gap-2 rounded-xl border border-[#6B8E23] bg-white px-4 py-2 text-sm font-semibold text-[#3B4E1C] shadow-sm transition hover:bg-[#EDF4DF] disabled:opacity-50"
            >
              {findingTopics ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Finding Topic...
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  Find Topic (Agent 1)
                </>
              )}
            </button>
          </div>

          {currentIdea && (
            <div className="space-y-3 rounded-xl border border-[#B6CE8A] bg-white p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="rounded-full bg-[#FEF08A] px-2 py-0.5 text-[10px] font-bold uppercase text-[#5C4800]">
                    Agent 1 Suggestion {topicIndex + 1}/{topicQueue.length}
                  </span>
                  <h3 className="mt-1.5 text-sm font-bold text-[#2C351B]">
                    {currentIdea.title}
                  </h3>
                  <p className="mt-1 text-xs text-[#586342]">
                    Hook: {currentIdea.hook_question}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={() => handleAutoStart(currentIdea.title)}
                  disabled={autoStarting}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-[#6B8E23] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {autoStarting ? "Starting Agents 2–6..." : "Approve & Proceed (Agents 2–6)"}
                </button>
                <button
                  onClick={handleRejectNextTopic}
                  disabled={findingTopics || autoStarting}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Reject & Suggest Next Topic
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Side-by-Side: Agents 1-7 Progress + Scrollable Generated Scenes Folder */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Agents 1-7 */}
        <section className="space-y-4 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EBF0DF] pb-4">
            <div>
              <h2 className="text-base font-bold text-[#2C351B]">
                Agents 1–7 Progress
              </h2>
              <p className="text-xs text-[#66734B]">
                {completedCount} of 7 completed • {remainingAgents.length} remaining
              </p>
            </div>

            {workingAgent ? (
              <div className="inline-flex items-center gap-2 rounded-xl border border-[#FACC15] bg-[#FEF9C3] px-3.5 py-1.5 text-xs font-semibold text-[#715800]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Working Now: {workingAgent.name}
              </div>
            ) : completedCount === 7 ? (
              <div className="inline-flex items-center gap-2 rounded-xl border border-[#A9C679] bg-[#E9F2D8] px-3.5 py-1.5 text-xs font-semibold text-[#3F5320]">
                <CheckCircle2 className="h-3.5 w-3.5" />
                All 7 Agents Completed
              </div>
            ) : (
              <div className="inline-flex items-center gap-2 rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3.5 py-1.5 text-xs font-medium text-[#586342]">
                <Clock className="h-3.5 w-3.5" />
                Next: {remainingAgents[0]?.name ?? "Ready"}
              </div>
            )}
          </div>

          <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#EEF3E3]">
            <div
              className="h-full rounded-full bg-[#6B8E23] transition-all duration-300"
              style={{ width: `${Math.round((completedCount / 7) * 100)}%` }}
            />
          </div>

          <div className="space-y-2.5">
            {agents.map((agent) => {
              const isDone = agent.status === "completed";
              const isWorking = agent.status === "working";
              const isError = agent.status === "error";
              return (
                <div
                  key={agent.number}
                  className={`flex items-center justify-between gap-3 rounded-xl border p-3 transition ${
                    isDone
                      ? "border-[#B6CE8A] bg-[#EDF4DF]"
                      : isError
                      ? "border-rose-300 bg-rose-50"
                      : isWorking
                      ? "border-[#FACC15] bg-[#FEF9C3]"
                      : "border-[#E3EAD3] bg-white"
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <div
                      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-xs font-bold ${
                        isDone
                          ? "bg-[#6B8E23] text-white"
                          : isError
                          ? "bg-rose-600 text-white"
                          : isWorking
                          ? "bg-[#EAB308] text-white"
                          : "bg-[#F3F6EC] text-[#586342]"
                      }`}
                    >
                      {agent.number}
                    </div>
                    <div className="min-w-0">
                      <div className="truncate text-sm font-semibold text-[#2C351B]">
                        {agent.name}
                      </div>
                      <div className="truncate text-xs text-[#66734B]">
                        {agent.detail}
                      </div>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      onClick={() => handlePauseAgent(agent.number)}
                      title={`Pause Agent ${agent.number}`}
                      className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold transition ${
                        pausedAgents[agent.number] ||
                        (agent.number === 4 && imageJob?.status === "paused") ||
                        (agent.number === 5 && videoJob?.status === "paused") ||
                        (agent.number === 7 && audioJob?.status === "paused") ||
                        ([1, 2, 3, 6].includes(agent.number) && orchJob?.status === "paused")
                          ? "border-[#FACC15] bg-[#FEF9C3] text-[#5C4800]"
                          : "border-[#DCE5C8] bg-white text-[#4A5E27] hover:bg-[#F3F6EC]"
                      }`}
                    >
                      <Pause className="h-3 w-3" />
                      {pausedAgents[agent.number] ||
                      (agent.number === 4 && imageJob?.status === "paused") ||
                      (agent.number === 5 && videoJob?.status === "paused") ||
                      (agent.number === 7 && audioJob?.status === "paused") ||
                      ([1, 2, 3, 6].includes(agent.number) && orchJob?.status === "paused")
                        ? "Paused"
                        : "Pause"}
                    </button>
                    {agent.number === 4 &&
                      orchJob?.status === "completed" &&
                      (!imageJob || ["failed", "paused", "cancelled"].includes(imageJob.status)) && (
                        <button
                          onClick={handleStartOrRetryAgent4}
                          className="rounded-lg bg-[#6B8E23] px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-[#5A781D]"
                        >
                          {imageJob ? "Retry Images" : "Start Images"}
                        </button>
                      )}
                    {agent.number === 5 &&
                      agent4Status === "completed" &&
                      !videoJob && (
                        <button
                          onClick={handleStartAgent5}
                          className="rounded-lg bg-[#EAB308] px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-[#CA8A04]"
                        >
                          Start Videos
                        </button>
                      )}
                    {agent.number === 7 &&
                      clipsReady && (
                        <button
                          onClick={async () => {
                            if (!activeProject) return;
                            try {
                              setAutoMessage("Agent 7 assembling final 9:16 MP4...");
                              await api.renderVideo(activeProject.id, {
                                resolution: "1080x1920",
                                fps: 30,
                                include_subtitles: true,
                                bgm_volume: 0.18,
                                use_images_as_fallback: false,
                              });
                              setAutoMessage("Agent 7 final video export complete!");
                              onRefresh();
                              loadAgentStatus();
                            } catch (err) {
                              setAutoMessage(
                                err instanceof Error ? err.message : "Export failed"
                              );
                            }
                          }}
                          className="rounded-lg bg-[#6B8E23] px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-[#5A781D]"
                        >
                          Start Export
                        </button>
                      )}
                    <span
                      className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                        isDone
                          ? "bg-[#DCE9C4] text-[#3B4E1C]"
                          : isError
                          ? "bg-rose-200 text-rose-800"
                          : isWorking
                          ? "bg-[#FDE047] text-[#5C4800]"
                          : "bg-[#F3F6EC] text-[#66734B]"
                      }`}
                    >
                      {isDone
                        ? "Completed"
                        : isError
                        ? "Action Needed"
                        : isWorking
                        ? "Pending / Next"
                        : "Pending"}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Right: Dynamic Images & Videos Scrollable Folders */}
        <div className="space-y-6 lg:col-span-5">
          {/* Images Folder */}
          <section className="flex flex-col rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between gap-2 border-b border-[#EBF0DF] pb-4">
              <div className="min-w-0">
                <h2 className="truncate text-base font-bold text-[#2C351B]">
                  {projectDisplayTitle} — Images
                </h2>
                <p className="text-xs text-[#66734B]">
                  {generatedScenes.length} scenes • Tap to open folder
                </p>
              </div>
              {activeProject && (
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    onClick={() => onOpenSceneFolder(activeProject.id)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[#EDF4DF] px-3 py-1.5 text-xs font-semibold text-[#3B4E1C] transition hover:bg-[#DCE7C5]"
                  >
                    <FolderOpen className="h-3.5 w-3.5" />
                    Open
                  </button>
                  <button
                    onClick={() => handleDeleteFolder("images")}
                    title="Delete Images Folder"
                    className="inline-flex items-center rounded-xl border border-rose-200 bg-rose-50 p-1.5 text-rose-700 transition hover:bg-rose-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>

            <div className="mt-4 max-h-[240px] flex-1 space-y-2.5 overflow-y-auto pr-1">
              {generatedScenes.length === 0 ? (
                <div className="flex h-32 flex-col items-center justify-center rounded-xl border border-dashed border-[#DCE5C8] bg-[#FAFBF7] p-4 text-center text-xs text-[#66734B]">
                  <ImageIcon className="mb-1.5 h-5 w-5 text-[#99B266]" />
                  No generated images yet.
                </div>
              ) : (
                generatedScenes.map((sc) => (
                  <div
                    key={sc.scene_number}
                    onClick={() => activeProject && onOpenSceneFolder(activeProject.id)}
                    className="flex cursor-pointer items-center gap-3 rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-2.5 transition hover:border-[#6B8E23] hover:bg-[#EDF4DF]"
                  >
                    {sc.image_url ? (
                      <img
                        src={sc.image_url}
                        alt={`Scene ${sc.scene_number}`}
                        className="h-14 w-10 shrink-0 rounded-lg border border-[#DCE5C8] object-cover"
                      />
                    ) : (
                      <div className="flex h-14 w-10 shrink-0 items-center justify-center rounded-lg border border-[#DCE5C8] bg-white text-[10px] text-[#66734B]">
                        #{sc.scene_number}
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-[#2C351B]">
                          Scene {sc.scene_number}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            sc.status === "completed"
                              ? "bg-[#DCE9C4] text-[#3B4E1C]"
                              : sc.status === "running"
                              ? "bg-[#FDE047] text-[#5C4800]"
                              : "bg-white text-[#66734B]"
                          }`}
                        >
                          {sc.status}
                        </span>
                      </div>
                      <p className="mt-0.5 truncate text-xs text-[#586342]">
                        {sc.title}
                      </p>
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>

          {/* Videos Folder */}
          <section className="flex flex-col rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between gap-2 border-b border-[#EBF0DF] pb-4">
              <div className="min-w-0">
                <h2 className="truncate text-base font-bold text-[#2C351B]">
                  {projectDisplayTitle} — Videos
                </h2>
                <p className="text-xs text-[#66734B]">
                  {generatedVideos.length} video clips • Tap to open folder
                </p>
              </div>
              {activeProject && (
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    onClick={() => onOpenSceneFolder(activeProject.id)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[#FEF9C3] px-3 py-1.5 text-xs font-semibold text-[#5C4800] transition hover:bg-[#FDE047]"
                  >
                    <Film className="h-3.5 w-3.5" />
                    Open
                  </button>
                  <button
                    onClick={() => handleDeleteFolder("videos")}
                    title="Delete Videos Folder"
                    className="inline-flex items-center rounded-xl border border-rose-200 bg-rose-50 p-1.5 text-rose-700 transition hover:bg-rose-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>

            <div className="mt-4 max-h-[240px] flex-1 space-y-2.5 overflow-y-auto pr-1">
              {generatedVideos.length === 0 ? (
                <div className="flex h-32 flex-col items-center justify-center rounded-xl border border-dashed border-[#DCE5C8] bg-[#FAFBF7] p-4 text-center text-xs text-[#66734B]">
                  <Film className="mb-1.5 h-5 w-5 text-[#99B266]" />
                  No generated videos yet.
                </div>
              ) : (
                generatedVideos.map((v) => (
                  <div
                    key={v.scene_number}
                    onClick={() => activeProject && onOpenSceneFolder(activeProject.id)}
                    className="flex cursor-pointer items-center gap-3 rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-2.5 transition hover:border-[#6B8E23] hover:bg-[#EDF4DF]"
                  >
                    {v.video_url ? (
                      <video
                        src={v.video_url}
                        muted
                        playsInline
                        className="h-14 w-10 shrink-0 rounded-lg border border-[#DCE5C8] bg-black object-cover"
                      />
                    ) : (
                      <div className="flex h-14 w-10 shrink-0 items-center justify-center rounded-lg border border-[#DCE5C8] bg-white text-[10px] text-[#66734B]">
                        #{v.scene_number}
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-[#2C351B]">
                          Scene {v.scene_number}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                            v.status === "completed"
                              ? "bg-[#DCE9C4] text-[#3B4E1C]"
                              : v.status === "recovery_required"
                              ? "bg-[#FDE047] text-[#5C4800]"
                              : "bg-white text-[#66734B]"
                          }`}
                        >
                          {v.status.replace(/_/g, " ")}
                        </span>
                      </div>
                      <p className="mt-0.5 truncate text-xs text-[#586342]">
                        {v.title}
                      </p>
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>

          {/* Final Exports Folder */}
          <section className="flex flex-col rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between gap-2 border-b border-[#EBF0DF] pb-4">
              <div className="min-w-0">
                <h2 className="truncate text-base font-bold text-[#2C351B]">
                  {projectDisplayTitle} — Final Exports
                </h2>
                <p className="text-xs text-[#66734B]">
                  {exportJobs.filter((e) => e.status === "completed").length} final MP4 ready • Tap Download
                </p>
              </div>
              {activeProject && clipsReady && (
                <button
                  disabled={claudeBusy}
                  onClick={async () => {
                    setClaudeBusy(true);
                    try {
                      setAutoMessage("Agent 7 uploading clips to Claude.ai & generating final video...");
                      const exp = await api.claudeAssembleVideo(activeProject.id, {
                        claude_chat_url:
                          claudeChatUrl.trim() ||
                          "https://claude.ai/chat/48931e01-6102-3a4c-8889-890211f0190c",
                        timeout_seconds: 360,
                        download_existing_only: false,
                      });
                      setAutoMessage(
                        `Final video downloaded via Claude! Saved to: ${exp.output_file_path}`
                      );
                      onRefresh();
                      loadAgentStatus();
                    } catch (err) {
                      setAutoMessage(
                        err instanceof Error ? err.message : "Claude Agent 7 export failed"
                      );
                    } finally {
                      setClaudeBusy(false);
                    }
                  }}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-[#6B8E23] px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
                >
                  <Film className="h-3.5 w-3.5" />
                  {claudeBusy ? "Working..." : "Claude Export"}
                </button>
              )}
            </div>

            {activeProject && (
              <div className="mt-3 space-y-2 rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-2.5">
                <input
                  type="url"
                  value={claudeChatUrl}
                  onChange={(e) => setClaudeChatUrl(e.target.value)}
                  placeholder="https://claude.ai/chat/..."
                  className="w-full rounded-lg border border-[#DCE5C8] bg-white px-2.5 py-1.5 text-[11px] text-[#2C351B] outline-none focus:border-[#6B8E23]"
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    disabled={claudeBusy}
                    onClick={async () => {
                      setClaudeBusy(true);
                      try {
                        setAutoMessage("Downloading latest MP4 from Claude.ai Outputs...");
                        const exp = await api.claudeAssembleVideo(activeProject.id, {
                          claude_chat_url:
                            claudeChatUrl.trim() ||
                            "https://claude.ai/chat/48931e01-6102-3a4c-8889-890211f0190c",
                          download_existing_only: true,
                        });
                        setAutoMessage(
                          `Downloaded Claude final MP4: ${exp.output_file_path}`
                        );
                        onRefresh();
                        loadAgentStatus();
                      } catch (err) {
                        setAutoMessage(
                          err instanceof Error ? err.message : "Download failed"
                        );
                      } finally {
                        setClaudeBusy(false);
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#C6D4A7] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#3B4E1C] transition hover:bg-[#EEF3E3] disabled:opacity-50"
                  >
                    <Download className="h-3 w-3" />
                    Download Latest Output
                  </button>
                  <button
                    onClick={async () => {
                      try {
                        const data = await api.previewClaudePrompt(activeProject.id);
                        setClaudePromptPreview({
                          prompt: data.prompt,
                          clip_files: data.clip_files,
                        });
                        setShowClaudePrompt(true);
                        if (navigator.clipboard && navigator.clipboard.writeText) {
                          await navigator.clipboard.writeText(data.prompt);
                        } else {
                          const ta = document.createElement("textarea");
                          ta.value = data.prompt;
                          document.body.appendChild(ta);
                          ta.select();
                          document.execCommand("copy");
                          document.body.removeChild(ta);
                        }
                        setClaudePromptCopied(true);
                        setAutoMessage(
                          `Copied Agent 7 Claude prompt (${data.clip_files.length} files listed)! Paste it in your Chrome Claude chat.`
                        );
                        window.setTimeout(() => setClaudePromptCopied(false), 2500);
                      } catch (err) {
                        setAutoMessage(
                          err instanceof Error ? err.message : "Failed to load Claude prompt"
                        );
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#C6D4A7] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#3B4E1C] transition hover:bg-[#EEF3E3]"
                  >
                    {claudePromptCopied ? (
                      <CheckCircle2 className="h-3 w-3 text-[#6B8E23]" />
                    ) : (
                      <Copy className="h-3 w-3" />
                    )}
                    {claudePromptCopied ? "Copied!" : "Copy Claude Prompt"}
                  </button>
                  <button
                    onClick={async () => {
                      if (!showClaudePrompt && !claudePromptPreview) {
                        try {
                          const data = await api.previewClaudePrompt(activeProject.id);
                          setClaudePromptPreview({
                            prompt: data.prompt,
                            clip_files: data.clip_files,
                          });
                        } catch (err) {
                          setAutoMessage(
                            err instanceof Error ? err.message : "Failed to load Claude prompt"
                          );
                          return;
                        }
                      }
                      setShowClaudePrompt((prev) => !prev);
                    }}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#C6D4A7] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#3B4E1C] transition hover:bg-[#EEF3E3]"
                  >
                    <Eye className="h-3 w-3" />
                    {showClaudePrompt ? "Hide Prompt" : "View Prompt"}
                  </button>
                </div>
                {showClaudePrompt && claudePromptPreview && (
                  <div className="mt-2 space-y-1.5 rounded-lg border border-[#DCE5C8] bg-white p-2">
                    <div className="text-[10px] font-semibold text-[#586342]">
                      Files to upload ({claudePromptPreview.clip_files.length}):{" "}
                      <span className="font-normal text-[#66734B]">
                        {claudePromptPreview.clip_files.join(", ") || "None found"}
                      </span>
                    </div>
                    <textarea
                      readOnly
                      value={claudePromptPreview.prompt}
                      rows={8}
                      onFocus={(e) => e.currentTarget.select()}
                      className="w-full resize-y rounded-md border border-[#E3EAD3] bg-[#FAFBF7] p-2 font-mono text-[10px] leading-relaxed text-[#2C351B] outline-none"
                    />
                  </div>
                )}
              </div>
            )}

            <div className="mt-4 max-h-[260px] flex-1 space-y-2.5 overflow-y-auto pr-1">
              {exportJobs.length === 0 ? (
                <div className="flex h-28 flex-col items-center justify-center rounded-xl border border-dashed border-[#DCE5C8] bg-[#FAFBF7] p-4 text-center text-xs text-[#66734B]">
                  <Download className="mb-1.5 h-5 w-5 text-[#99B266]" />
                  No final exported videos yet.
                </div>
              ) : (
                exportJobs.map((exp) => (
                  <div
                    key={exp.id}
                    className="space-y-2 rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#2C351B]">
                        Final Export #{exp.id} ({exp.verified_resolution || exp.resolution})
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                          exp.status === "completed"
                            ? "bg-[#DCE9C4] text-[#3B4E1C]"
                            : "bg-rose-200 text-rose-800"
                        }`}
                      >
                        {exp.status}
                      </span>
                    </div>
                    {exp.output_file_path && (
                      <video
                        src={exp.output_file_path}
                        controls
                        className="max-h-40 w-full rounded-lg border border-[#DCE5C8] bg-black"
                      />
                    )}
                    {exp.output_file_path && (
                      <p className="truncate text-[10px] text-[#66734B]" title={exp.output_file_path}>
                        Saved: {exp.output_file_path}
                      </p>
                    )}
                    <div className="flex flex-wrap items-center gap-2">
                      {exp.output_file_path && (
                        <a
                          href={exp.output_file_path}
                          download
                          className="inline-flex items-center gap-1 rounded-lg bg-[#6B8E23] px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-[#5A781D]"
                        >
                          <Download className="h-3 w-3" />
                          Download MP4
                        </a>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        </div>
      </div>

      <section className="rounded-2xl border border-[#DCE5C8] bg-white shadow-sm">
        <div className="border-b border-[#EBF0DF] px-5 py-3.5">
          <h2 className="text-sm font-bold text-[#2C351B]">Your Projects</h2>
        </div>
        <div className="divide-y divide-[#EEF3E3]">
          {projects.length === 0 ? (
            <div className="p-8 text-center text-sm text-[#66734B]">
              No projects yet. Click &quot;New Video Project&quot; to begin.
            </div>
          ) : (
            projects.map((p) => (
              <div
                key={p.id}
                onClick={() => onOpenProject(p.id)}
                className="flex cursor-pointer items-center justify-between gap-4 px-5 py-3.5 transition hover:bg-[#F7F9F2]"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2.5">
                    <h3 className="truncate text-sm font-semibold text-[#2C351B]">
                      {p.title}
                    </h3>
                    <StatusBadge status={p.status} />
                  </div>
                  <p className="mt-0.5 truncate text-xs text-[#66734B]">
                    {p.topic}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="rounded-lg bg-[#F3F6EC] px-2.5 py-1 text-xs font-medium uppercase text-[#586342]">
                    {p.language}
                  </span>
                  <button
                    onClick={(e) => handleDeleteProject(e, p)}
                    title="Delete Project & Folders"
                    className="inline-flex items-center rounded-lg border border-rose-200 bg-rose-50 p-1.5 text-rose-700 transition hover:bg-rose-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </section>

      <VisualSupervisorPanel projectId={activeProject?.id ?? null} />
    </div>
  );
}
