import { useState } from "react";
import { CheckCircle2, Clock, RefreshCw, Trash2, Upload } from "lucide-react";
import { api } from "../api/client";
import type { Asset, AssetType, Project, Scene } from "../types/studio";

interface AssetLibraryProps {
  project: Project | null;
  scenes?: Scene[];
  assets: Asset[];
  filterType: AssetType;
  allowAudioSubtypes?: boolean;
  title: string;
  onRefresh: () => void;
}

export function AssetLibrary({
  project,
  scenes = [],
  assets,
  filterType,
  allowAudioSubtypes = false,
  title,
  onRefresh,
}: AssetLibraryProps) {
  const [selectedSubtype, setSelectedSubtype] = useState<AssetType>(filterType);
  const [selectedSceneId, setSelectedSceneId] = useState<string>("");
  const [sourceTool, setSourceTool] = useState(
    filterType === "image"
      ? "Meta AI / Muse AI"
      : filterType === "video_clip"
      ? "Google Flow / Veo"
      : "Manual Audio"
  );
  const [uploading, setUploading] = useState(false);

  const activeType = allowAudioSubtypes ? selectedSubtype : filterType;
  const filtered = assets.filter((a) => a.asset_type === activeType);

  async function handleFileUpload(file: File | undefined) {
    if (!project || !file) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append("project_id", String(project.id));
      formData.append("asset_type", activeType);
      formData.append("source_tool", sourceTool);
      if (selectedSceneId) {
        formData.append("scene_id", selectedSceneId);
      }
      formData.append("file", file);
      await api.uploadAsset(formData);
      onRefresh();
    } finally {
      setUploading(false);
    }
  }

  async function handleReplace(assetId: number, file: File | undefined) {
    if (!file) return;
    const formData = new FormData();
    formData.append("file", file);
    await api.replaceAsset(assetId, formData);
    onRefresh();
  }

  async function handleDelete(assetId: number) {
    await api.deleteAsset(assetId);
    onRefresh();
  }

  const sceneMap = new Map(scenes.map((s) => [s.id, s]));
  const completedSceneCount = scenes.filter((s) =>
    filtered.some((a) => a.scene_id === s.id)
  ).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">{title}</h1>
          <p className="mt-1 text-sm text-slate-400">
            Manually import, preview, and replace assets for{" "}
            <span className="text-slate-200">
              {project?.title ?? "your project"}
            </span>
            .
          </p>
        </div>

        {project && (
          <div className="flex flex-wrap items-center gap-2">
            {allowAudioSubtypes && (
              <select
                value={selectedSubtype}
                onChange={(e) => setSelectedSubtype(e.target.value as AssetType)}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white"
              >
                <option value="voiceover">Voiceover (Hindi/En)</option>
                <option value="music">Background Music</option>
                <option value="sfx">Sound Effects (SFX)</option>
              </select>
            )}

            {scenes.length > 0 && (
              <select
                value={selectedSceneId}
                onChange={(e) => setSelectedSceneId(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white"
              >
                <option value="">Project-level (no scene)</option>
                {scenes.map((s) => (
                  <option key={s.id} value={s.id}>
                    Scene #{s.order_index}: {s.title}
                  </option>
                ))}
              </select>
            )}

            <input
              type="text"
              value={sourceTool}
              onChange={(e) => setSourceTool(e.target.value)}
              placeholder="Source tool"
              className="w-36 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white"
            />
            <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500">
              <Upload className="h-4 w-4" />
              {uploading ? "Uploading..." : "Import File"}
              <input
                type="file"
                className="hidden"
                onChange={(e) => handleFileUpload(e.target.files?.[0])}
              />
            </label>
          </div>
        )}
      </div>

      {scenes.length > 0 &&
        (activeType === "image" ||
          activeType === "video_clip" ||
          activeType === "voiceover") && (
          <div className="rounded-2xl border border-slate-800/80 bg-slate-900/50 p-4">
            <div className="mb-3 flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-300">
                Scene Completion Status ({completedSceneCount}/{scenes.length}{" "}
                scenes)
              </span>
              <span className="text-slate-400">
                Ordered by storyboard sequence
              </span>
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {scenes.map((sc) => {
                const ready = filtered.some((a) => a.scene_id === sc.id);
                return (
                  <div
                    key={sc.id}
                    className={`flex items-center justify-between rounded-xl border px-3 py-2 text-xs ${
                      ready
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                        : "border-slate-800 bg-slate-950/60 text-slate-400"
                    }`}
                  >
                    <span className="truncate">
                      #{sc.order_index} {sc.title} ({sc.duration_seconds}s)
                    </span>
                    {ready ? (
                      <CheckCircle2 className="h-4 w-4 flex-shrink-0 text-emerald-400" />
                    ) : (
                      <Clock className="h-4 w-4 flex-shrink-0 text-amber-400" />
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

      {filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-12 text-center text-sm text-slate-400">
          No {activeType.replace("_", " ")} assets imported yet for this
          project.
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((asset) => {
            const linkedScene = asset.scene_id
              ? sceneMap.get(asset.scene_id)
              : null;
            return (
              <div
                key={asset.id}
                className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/70 p-4"
              >
                <div>
                  {asset.asset_type === "image" && (
                    <img
                      src={asset.file_path}
                      alt={asset.file_name}
                      className="mb-3 h-48 w-full rounded-xl object-cover"
                    />
                  )}
                  {asset.asset_type === "video_clip" && (
                    <video
                      src={asset.file_path}
                      controls
                      className="mb-3 h-48 w-full rounded-xl bg-black"
                    />
                  )}
                  {(asset.asset_type === "voiceover" ||
                    asset.asset_type === "music" ||
                    asset.asset_type === "sfx") && (
                    <audio
                      src={asset.file_path}
                      controls
                      className="mb-3 w-full"
                    />
                  )}
                  <div className="truncate text-sm font-medium text-white">
                    {asset.file_name}
                  </div>
                  <div className="mt-1 text-xs text-slate-400">
                    Source: {asset.source_tool} •{" "}
                    {(asset.file_size_bytes / 1024).toFixed(1)} KB
                  </div>
                  {linkedScene && (
                    <div className="mt-1.5 inline-block rounded bg-indigo-500/15 px-2 py-0.5 text-[11px] text-indigo-300">
                      Scene #{linkedScene.order_index}: {linkedScene.title}
                    </div>
                  )}
                </div>
                <div className="mt-3 flex items-center justify-between border-t border-slate-800/60 pt-3">
                  <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800">
                    <RefreshCw className="h-3.5 w-3.5" />
                    Replace
                    <input
                      type="file"
                      className="hidden"
                      onChange={(e) =>
                        handleReplace(asset.id, e.target.files?.[0])
                      }
                    />
                  </label>
                  <button
                    onClick={() => handleDelete(asset.id)}
                    className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs text-red-400 hover:bg-red-500/10"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Remove
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
