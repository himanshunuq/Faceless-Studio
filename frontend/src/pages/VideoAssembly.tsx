import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Clapperboard, FileText, Play } from "lucide-react";
import { api } from "../api/client";
import type { Asset, ExportJob, FfmpegStatus, Project, Scene } from "../types/studio";

interface VideoAssemblyProps {
  project: Project | null;
  scenes: Scene[];
  assets: Asset[];
  onExported: () => void;
}

export function VideoAssembly({
  project,
  scenes,
  assets,
  onExported,
}: VideoAssemblyProps) {
  const [ffmpegStatus, setFfmpegStatus] = useState<FfmpegStatus | null>(null);
  const [resolution, setResolution] = useState("1080x1920");
  const [fps, setFps] = useState(30);
  const [includeSubtitles, setIncludeSubtitles] = useState(true);
  const [bgmVolume, setBgmVolume] = useState(0.18);
  const [useImagesFallback, setUseImagesFallback] = useState(true);
  const [srtPreview, setSrtPreview] = useState("");
  const [rendering, setRendering] = useState(false);
  const [lastJob, setLastJob] = useState<ExportJob | null>(null);

  useEffect(() => {
    api.getFfmpegStatus().then(setFfmpegStatus).catch(() => null);
  }, []);

  useEffect(() => {
    if (project) {
      setResolution(project.target_resolution || "1080x1920");
      setFps(project.target_fps || 30);
      api.previewSubtitles(project.id).then(setSrtPreview).catch(() => setSrtPreview(""));
    }
  }, [project, scenes]);

  if (!project) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
        Select a project to assemble its 9:16 video timeline.
      </div>
    );
  }

  async function handleRender() {
    if (!project) return;
    setRendering(true);
    try {
      const job = await api.renderVideo(project.id, {
        resolution,
        fps,
        include_subtitles: includeSubtitles,
        bgm_volume: bgmVolume,
        use_images_as_fallback: useImagesFallback,
      });
      setLastJob(job);
      onExported();
    } finally {
      setRendering(false);
    }
  }

  const totalDuration = scenes.reduce((acc, s) => acc + s.duration_seconds, 0);
  const hasVoiceover = assets.some((a) => a.asset_type === "voiceover");
  const hasMusic = assets.some((a) => a.asset_type === "music");

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">
          Video Timeline & FFmpeg Assembly
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          Combine ordered clips, Hindi voiceover, background music, and captions into a vertical 9:16 MP4.
        </p>
      </div>

      {ffmpegStatus && !ffmpegStatus.installed && (
        <div className="flex items-start gap-3 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-400" />
          <div>
            <div className="font-semibold">FFmpeg is not installed on this machine</div>
            <p className="mt-0.5 text-amber-200/80">
              {ffmpegStatus.install_hint}. You can still preview your timeline, generate SRT subtitles, and inspect the exact FFmpeg command.
            </p>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 lg:col-span-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Scene Timeline ({scenes.length} scenes • {totalDuration}s total)
            </h2>
            <div className="flex gap-2 text-xs">
              <span
                className={`rounded-full px-2.5 py-0.5 ${
                  hasVoiceover
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-slate-800 text-slate-400"
                }`}
              >
                {hasVoiceover ? "Voiceover Ready" : "No Voiceover"}
              </span>
              <span
                className={`rounded-full px-2.5 py-0.5 ${
                  hasMusic
                    ? "bg-emerald-500/15 text-emerald-300"
                    : "bg-slate-800 text-slate-400"
                }`}
              >
                {hasMusic ? "BGM Ready" : "No BGM"}
              </span>
            </div>
          </div>

          <div className="space-y-2">
            {scenes.map((sc) => {
              const clip = assets.find(
                (a) => a.scene_id === sc.id && a.asset_type === "video_clip"
              );
              const img = assets.find(
                (a) => a.scene_id === sc.id && a.asset_type === "image"
              );
              return (
                <div
                  key={sc.id}
                  className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-2.5 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="font-bold text-indigo-300">#{sc.order_index}</span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-cyan-300">
                      {sc.story_phase}
                    </span>
                    <span className="text-white">{sc.title}</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-slate-400">{sc.duration_seconds}s</span>
                    {clip ? (
                      <span className="text-emerald-400">Clip: {clip.file_name}</span>
                    ) : img && useImagesFallback ? (
                      <span className="text-amber-300">Image Fallback: {img.file_name}</span>
                    ) : (
                      <span className="text-red-400">Missing Clip</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="flex items-center gap-2">
            <Clapperboard className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-white">Export Settings</h2>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">Resolution (9:16)</label>
            <select
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            >
              <option value="1080x1920">1080x1920 (Full HD Shorts/Reels)</option>
              <option value="720x1280">720x1280 (HD Fast Render)</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">Frame Rate</label>
            <select
              value={fps}
              onChange={(e) => setFps(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            >
              <option value={30}>30 FPS</option>
              <option value={60}>60 FPS</option>
              <option value={24}>24 FPS</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs text-slate-400">
              BGM Volume ({Math.round(bgmVolume * 100)}%)
            </label>
            <input
              type="range"
              min={0}
              max={0.6}
              step={0.02}
              value={bgmVolume}
              onChange={(e) => setBgmVolume(Number(e.target.value))}
              className="w-full"
            />
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={includeSubtitles}
              onChange={(e) => setIncludeSubtitles(e.target.checked)}
            />
            Burn in SRT captions
          </label>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={useImagesFallback}
              onChange={(e) => setUseImagesFallback(e.target.checked)}
            />
            Use scene image if video clip missing
          </label>

          <button
            onClick={handleRender}
            disabled={rendering}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {rendering ? "Assembling..." : "Assemble & Export MP4"}
          </button>
        </div>
      </div>

      {lastJob && (
        <div
          className={`rounded-2xl border p-4 text-xs ${
            lastJob.status === "completed"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-red-500/30 bg-red-500/10 text-red-200"
          }`}
        >
          <div className="flex items-center gap-2 font-semibold">
            {lastJob.status === "completed" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            ) : (
              <AlertTriangle className="h-4 w-4 text-red-400" />
            )}
            Export Job #{lastJob.id}: {lastJob.status.toUpperCase()}
          </div>
          {lastJob.error_message && <p className="mt-1">{lastJob.error_message}</p>}
          {lastJob.openshot_project_path && (
            <div className="mt-2">
              <a
                href={lastJob.openshot_project_path}
                download
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#6B8E23] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#5A781D]"
              >
                Download OpenShot Project (.osp)
              </a>
            </div>
          )}
          {lastJob.output_file_path && (
            <video src={lastJob.output_file_path} controls className="mt-3 max-h-80 rounded-xl" />
          )}
          {lastJob.ffmpeg_command && (
            <pre className="mt-2 overflow-x-auto rounded-lg bg-black/40 p-2 text-[11px] text-slate-300">
              {lastJob.ffmpeg_command}
            </pre>
          )}
        </div>
      )}

      {srtPreview && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-300">
            <FileText className="h-4 w-4 text-cyan-400" />
            Generated SRT Subtitles Preview
          </div>
          <pre className="max-h-56 overflow-y-auto whitespace-pre-wrap rounded-xl bg-slate-950 p-3 text-xs text-slate-300">
            {srtPreview}
          </pre>
        </div>
      )}
    </div>
  );
}
