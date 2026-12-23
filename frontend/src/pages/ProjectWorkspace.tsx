import { useState } from "react";
import { Copy, Check, Plus, Upload } from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import type { Asset, Project, ProjectStatus, Scene, StoryPhase } from "../types/studio";

interface ProjectWorkspaceProps {
  project: Project | null;
  scenes: Scene[];
  assets: Asset[];
  onRefresh: () => void;
}

const STATUS_OPTIONS: ProjectStatus[] = [
  "not_started",
  "in_progress",
  "waiting_for_external_asset",
  "ready_for_review",
  "approved",
  "exported",
];

const PHASES: StoryPhase[] = [
  "DECLARE",
  "ASSESSMENT",
  "ISOLATE",
  "PROCESS",
  "BUILD",
  "REVEAL",
];

export function ProjectWorkspace({
  project,
  scenes,
  assets,
  onRefresh,
}: ProjectWorkspaceProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [addingScene, setAddingScene] = useState(false);
  const [sceneTitle, setSceneTitle] = useState("");
  const [scenePhase, setScenePhase] = useState<StoryPhase>("DECLARE");
  const [uploadingForScene, setUploadingForScene] = useState<number | null>(null);

  if (!project) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
        Select or create a project to view its workspace.
      </div>
    );
  }

  function copyPrompt(key: string, text: string) {
    navigator.clipboard.writeText(text);
    setCopiedId(key);
    setTimeout(() => setCopiedId(null), 1500);
  }

  async function handleStatusChange(newStatus: ProjectStatus) {
    if (!project) return;
    await api.updateProject(project.id, { status: newStatus });
    onRefresh();
  }

  async function handleAddScene(e: React.FormEvent) {
    e.preventDefault();
    if (!project || !sceneTitle.trim()) return;
    await api.createScene(project.id, {
      order_index: scenes.length + 1,
      story_phase: scenePhase,
      title: sceneTitle.trim(),
      duration_seconds: 5,
    });
    setSceneTitle("");
    setAddingScene(false);
    onRefresh();
  }

  async function handleQuickUpload(
    sceneId: number,
    assetType: "image" | "video_clip" | "voiceover",
    file: File | undefined
  ) {
    if (!project || !file) return;
    setUploadingForScene(sceneId);
    try {
      const formData = new FormData();
      formData.append("project_id", String(project.id));
      formData.append("scene_id", String(sceneId));
      formData.append("asset_type", assetType);
      formData.append(
        "source_tool",
        assetType === "image"
          ? "Meta AI / Muse AI"
          : assetType === "video_clip"
          ? "Google Flow / Veo"
          : "Manual Voiceover"
      );
      formData.append("file", file);
      await api.uploadAsset(formData);
      onRefresh();
    } finally {
      setUploadingForScene(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-800/80 bg-slate-900/60 p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-xl font-bold text-white">{project.title}</h1>
              <StatusBadge status={project.status} />
            </div>
            <p className="text-sm text-slate-300">{project.topic}</p>
            <p className="text-xs text-slate-400">
              Format: {project.target_resolution} @ {project.target_fps}fps •{" "}
              {project.platform_target}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <label className="text-xs text-slate-400">Status:</label>
            <select
              value={project.status}
              onChange={(e) => handleStatusChange(e.target.value as ProjectStatus)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-indigo-500 focus:outline-none"
            >
              {STATUS_OPTIONS.map((s) => (
                <option key={s} value={s}>
                  {s.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </div>
        </div>

        {project.notes && (
          <div className="mt-4 rounded-xl border border-amber-500/20 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
            {project.notes}
          </div>
        )}
      </div>

      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">
          Storyboard Scenes ({scenes.length})
        </h2>
        <button
          onClick={() => setAddingScene((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
        >
          <Plus className="h-3.5 w-3.5" />
          Add Scene
        </button>
      </div>

      {addingScene && (
        <form
          onSubmit={handleAddScene}
          className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4"
        >
          <div className="flex-1">
            <label className="mb-1 block text-xs text-slate-400">
              Scene Title
            </label>
            <input
              value={sceneTitle}
              onChange={(e) => setSceneTitle(e.target.value)}
              placeholder="e.g., Rectifier converts AC to DC"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              Story Phase
            </label>
            <select
              value={scenePhase}
              onChange={(e) => setScenePhase(e.target.value as StoryPhase)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
            >
              {PHASES.map((ph) => (
                <option key={ph} value={ph}>
                  {ph}
                </option>
              ))}
            </select>
          </div>
          <button
            type="submit"
            className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500"
          >
            Save Scene
          </button>
        </form>
      )}

      <div className="space-y-4">
        {scenes.map((scene) => {
          const sceneAssets = assets.filter((a) => a.scene_id === scene.id);
          const hasImage = sceneAssets.some((a) => a.asset_type === "image");
          const hasClip = sceneAssets.some((a) => a.asset_type === "video_clip");

          return (
            <div
              key={scene.id}
              className="rounded-2xl border border-slate-800/80 bg-slate-900/60 p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600/20 text-xs font-bold text-indigo-300">
                    {scene.order_index}
                  </span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] font-semibold text-cyan-300">
                    {scene.story_phase}
                  </span>
                  <h3 className="text-sm font-semibold text-white">
                    {scene.title}
                  </h3>
                </div>
                <span className="text-xs text-slate-400">
                  {scene.duration_seconds}s •{" "}
                  {hasClip
                    ? "Clip Ready"
                    : hasImage
                    ? "Image Imported (Needs Video Clip)"
                    : "Waiting for External Asset"}
                </span>
              </div>

              {scene.narration_text && (
                <p className="mt-3 rounded-lg bg-slate-950/70 px-3 py-2 text-sm text-slate-200">
                  <span className="mr-2 text-xs font-semibold text-slate-400">
                    Voiceover:
                  </span>
                  {scene.narration_text}
                </p>
              )}

              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {scene.image_prompt && (
                  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                    <div className="mb-1 flex items-center justify-between">
                      <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                        Image Prompt (Meta AI / Muse AI)
                      </span>
                      <button
                        onClick={() =>
                          copyPrompt(`img-${scene.id}`, scene.image_prompt)
                        }
                        className="inline-flex items-center gap-1 text-[11px] text-indigo-400 hover:text-indigo-300"
                      >
                        {copiedId === `img-${scene.id}` ? (
                          <>
                            <Check className="h-3 w-3" /> Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" /> Copy
                          </>
                        )}
                      </button>
                    </div>
                    <p className="text-xs text-slate-300">{scene.image_prompt}</p>
                  </div>
                )}

                {scene.video_prompt && (
                  <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                    <div className="mb-1 flex items-center justify-between">
                      <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                        Image-to-Video Prompt (Google Flow / Veo)
                      </span>
                      <button
                        onClick={() =>
                          copyPrompt(`vid-${scene.id}`, scene.video_prompt)
                        }
                        className="inline-flex items-center gap-1 text-[11px] text-indigo-400 hover:text-indigo-300"
                      >
                        {copiedId === `vid-${scene.id}` ? (
                          <>
                            <Check className="h-3 w-3" /> Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" /> Copy
                          </>
                        )}
                      </button>
                    </div>
                    <p className="text-xs text-slate-300">{scene.video_prompt}</p>
                  </div>
                )}
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-slate-800/60 pt-3">
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800">
                  <Upload className="h-3.5 w-3.5" />
                  {uploadingForScene === scene.id ? "Uploading..." : "Import Image"}
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={(e) =>
                      handleQuickUpload(scene.id, "image", e.target.files?.[0])
                    }
                  />
                </label>

                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800">
                  <Upload className="h-3.5 w-3.5" />
                  Import Video Clip
                  <input
                    type="file"
                    accept="video/*"
                    className="hidden"
                    onChange={(e) =>
                      handleQuickUpload(scene.id, "video_clip", e.target.files?.[0])
                    }
                  />
                </label>

                <div className="ml-auto flex flex-wrap gap-2">
                  {sceneAssets.map((a) => (
                    <span
                      key={a.id}
                      className="rounded-md bg-emerald-500/10 px-2 py-1 text-[11px] text-emerald-300"
                    >
                      {a.asset_type}: {a.file_name}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
