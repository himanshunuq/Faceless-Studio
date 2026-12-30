import { useCallback, useEffect, useState } from "react";
import { Pause, Play, RefreshCw, RotateCcw, Square, Volume2 } from "lucide-react";
import { api } from "../api/client";
import { AudioScriptCard } from "../components/AudioScriptCard";
import type { BulkAudioJob, Project, Scene } from "../types/studio";

interface VoiceoverAudioPageProps {
  project: Project | null;
  scenes: Scene[];
  onRefresh: () => void;
}

export function VoiceoverAudioPage({
  project,
  scenes,
  onRefresh,
}: VoiceoverAudioPageProps) {
  const [audioJob, setAudioJob] = useState<BulkAudioJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const loadJob = useCallback(async () => {
    if (!project) {
      setAudioJob(null);
      return;
    }
    try {
      const job = await api.getLatestProjectAudio(project.id);
      setAudioJob(job);
    } catch {
      setAudioJob(null);
    }
  }, [project]);

  useEffect(() => {
    loadJob();
  }, [loadJob]);

  useEffect(() => {
    if (audioJob?.status !== "running") return;
    const t = setInterval(() => {
      loadJob();
      onRefresh();
    }, 2500);
    return () => clearInterval(t);
  }, [audioJob?.status, loadJob, onRefresh]);

  if (!project) {
    return (
      <div className="rounded-2xl border border-[#DCE5C8] bg-white p-10 text-center text-sm text-[#66734B]">
        Hindi audio generate karne ke liye pehle ek project select karein.
      </div>
    );
  }

  async function handleStart() {
    if (!project) return;
    setBusy(true);
    setError("");
    try {
      const job = await api.startBulkAudioGeneration({
        project_id: project.id,
        story_title: project.title,
      });
      setAudioJob(job);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start audio generation");
    } finally {
      setBusy(false);
    }
  }

  async function handleAction(fn: (id: string) => Promise<BulkAudioJob>) {
    if (!audioJob) return;
    setBusy(true);
    setError("");
    try {
      const job = await fn(audioJob.job_id);
      setAudioJob(job);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Audio action failed");
    } finally {
      setBusy(false);
    }
  }

  const jobScenes = audioJob?.scenes ?? [];

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <AudioScriptCard project={project} />

      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-bold text-[#2C351B]">
            <Volume2 className="h-5 w-5 text-[#6B8E23]" />
            Voiceover &amp; Hindi Audio Pipeline
          </h1>
          <p className="mt-0.5 text-xs text-[#66734B]">
            Project: {project.title} • {scenes.length} scenes • Provider:{" "}
            {audioJob?.provider || "piper"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleStart}
            disabled={busy || scenes.length === 0 || audioJob?.status === "running"}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#6B8E23] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            Generate Hindi Audio
          </button>

          {audioJob?.status === "running" && (
            <button
              onClick={() => handleAction(api.pauseBulkAudioJob)}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-xl border border-[#FACC15] bg-[#FEF9C3] px-3 py-2 text-xs font-semibold text-[#5C4800]"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          )}

          {audioJob?.status === "paused" && (
            <button
              onClick={() => handleAction(api.resumeBulkAudioJob)}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-xl bg-[#6B8E23] px-3 py-2 text-xs font-semibold text-white"
            >
              <Play className="h-3.5 w-3.5" />
              Resume
            </button>
          )}

          {audioJob && audioJob.failed_scenes > 0 && (
            <button
              onClick={() => handleAction(api.retryFailedBulkAudio)}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-xl border border-amber-400 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Retry Failed
            </button>
          )}

          {audioJob?.status === "running" && (
            <button
              onClick={() => handleAction(api.cancelBulkAudioJob)}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700"
            >
              <Square className="h-3.5 w-3.5" />
              Cancel
            </button>
          )}

          <button
            onClick={loadJob}
            className="inline-flex items-center gap-1 rounded-xl border border-[#DCE5C8] bg-[#F7FAEF] px-3 py-2 text-xs font-medium text-[#4A5E27]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}

      {audioJob?.error_message && (
        <div className="rounded-xl border border-amber-300 bg-[#FEF9C3] px-4 py-3 text-xs font-medium text-[#5C4800]">
          {audioJob.error_message}
        </div>
      )}

      <div className="space-y-3">
        {scenes.map((sc) => {
          const js = jobScenes.find((s) => s.scene_number === sc.order_index);
          const status = js?.status || sc.audio_status || "pending";
          const audioUrl = js?.audio_path || sc.audio_path || "";
          const dialogue =
            js?.dialogue_hindi || sc.dialogue_hindi || sc.narration_text || "";
          const speaker = js?.speaker || sc.speaker || "narrator";

          const isDone = status === "completed";
          const isError = status === "failed" || status === "qc_failed";

          return (
            <div
              key={sc.id}
              className="rounded-2xl border border-[#DCE5C8] bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="rounded-md bg-[#EDF4DF] px-2 py-0.5 font-semibold text-[#3B4E1C]">
                      Scene {sc.order_index}
                    </span>
                    <span className="font-semibold text-[#2C351B]">
                      {sc.title}
                    </span>
                    <span className="rounded-md bg-[#FEF9C3] px-2 py-0.5 font-medium text-[#5C4800]">
                      Speaker: {speaker}
                    </span>
                    <span className="text-[#66734B]">
                      Target: {sc.duration_seconds}s
                      {js?.audio_duration_seconds
                        ? ` • Audio: ${js.audio_duration_seconds}s`
                        : ""}
                    </span>
                  </div>

                  <p className="text-sm font-medium text-[#2C351B]">
                    {dialogue || "No dialogue_hindi set"}
                  </p>

                  {js?.error_message && (
                    <p className="text-xs font-medium text-rose-700">
                      {js.error_message}
                    </p>
                  )}
                </div>

                <span
                  className={`shrink-0 rounded-full px-3 py-1 text-xs font-semibold ${
                    isDone
                      ? "bg-[#DCE9C4] text-[#3B4E1C]"
                      : isError
                      ? "bg-rose-200 text-rose-800"
                      : "bg-[#FDE047] text-[#5C4800]"
                  }`}
                >
                  {isDone
                    ? "Completed"
                    : isError
                    ? "Action Needed"
                    : status === "generating"
                    ? "Generating..."
                    : "Pending"}
                </span>
              </div>

              {audioUrl && (
                <div className="mt-3">
                  <audio controls src={audioUrl} className="h-9 w-full" />
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
