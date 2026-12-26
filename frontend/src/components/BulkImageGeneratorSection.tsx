import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Image as ImageIcon,
  Pause,
  Play,
  RefreshCw,
  Square,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type { BulkImageJob, Project } from "../types/studio";

interface BulkImageGeneratorSectionProps {
  project: Project;
  sceneCount: number;
}

export function BulkImageGeneratorSection({
  project,
  sceneCount,
}: BulkImageGeneratorSectionProps) {
  const [job, setJob] = useState<BulkImageJob | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  const loadLatestJob = useCallback(async () => {
    try {
      const jobs = await api.listBulkImageJobs(project.id);
      setJob(jobs.length > 0 ? jobs[0] : null);
    } catch {
      // Ignore initial load errors
    }
  }, [project.id]);

  useEffect(() => {
    loadLatestJob();
  }, [loadLatestJob]);

  useEffect(() => {
    if (!job || job.status !== "running") return;
    const timer = setInterval(async () => {
      try {
        const updated = await api.getBulkImageJob(job.job_id);
        setJob(updated);
      } catch {
        // Ignore transient poll errors
      }
    }, 2500);
    return () => clearInterval(timer);
  }, [job?.job_id, job?.status]);

  async function handleStart() {
    setStarting(true);
    setError("");
    try {
      const started = await api.startBulkImageGeneration({
        project_id: project.id,
        story_title: project.title,
        max_retries: 2,
        retry_delay_seconds: 3,
        timeout_seconds: 60,
      });
      setJob(started);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start bulk generation"
      );
    } finally {
      setStarting(false);
    }
  }

  async function handleAction(
    action: "pause" | "resume" | "retry" | "cancel"
  ) {
    if (!job) return;
    setError("");
    try {
      const updated =
        action === "pause"
          ? await api.pauseBulkImageJob(job.job_id)
          : action === "resume"
          ? await api.resumeBulkImageJob(job.job_id)
          : action === "retry"
          ? await api.retryFailedBulkImages(job.job_id)
          : await api.cancelBulkImageJob(job.job_id);
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to ${action} job`);
    }
  }

  const pct =
    job && job.total_scenes > 0
      ? Math.round((job.completed_scenes / job.total_scenes) * 100)
      : 0;

  return (
    <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <ImageIcon className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-white">
              Bulk Image Generation (Meta AI Browser Session)
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            {project.title} • {sceneCount} storyboard scenes
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(!job || job.status === "completed" || job.status === "cancelled") && (
            <button
              onClick={handleStart}
              disabled={starting || sceneCount === 0}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {starting ? "Starting..." : "Generate All Scene Images"}
            </button>
          )}

          {job?.status === "running" && (
            <button
              onClick={() => handleAction("pause")}
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          )}

          {(job?.status === "paused" || job?.status === "failed") && (
            <button
              onClick={() => handleAction("resume")}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <Play className="h-3.5 w-3.5" />
              Resume
            </button>
          )}

          {job && job.failed_scenes > 0 && job.status !== "running" && (
            <button
              onClick={() => handleAction("retry")}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Retry Failed ({job.failed_scenes})
            </button>
          )}

          {job?.status === "quota_exceeded" && (
            <button
              onClick={() => {
                // In a real app this would call an API; for now mark as approved in state
                if (window.confirm('Approve Nano Banana fallback for remaining scenes?')) {
                  setJob(prev => {
                    if (!prev) return prev;
                    const updated = {
                      ...prev,
                      fallback_pending_scenes: prev.fallback_pending_scenes?.filter(s => s !== job?.current_scene_number) || [],
                      status: 'fallback_approved' as any,
                      error_message: prev.error_message || 'Fallback approved. Remaining scenes will use Nano Banana fallback.'
                    };
                    return updated;
                  });
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500"
            >
              <AlertTriangle className="h-3.5 w-3.5" /> Approve Nano Banana
            </button>
          )}

          {job &&
            (job.status === "running" || job.status === "paused") && (
              <button
                onClick={() => handleAction("cancel")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-1.5 text-xs font-medium text-red-300 hover:bg-red-500/20"
              >
                <Square className="h-3.5 w-3.5" />
                Cancel
              </button>
            )}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
          {error}
        </div>
      )}

      {job && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-semibold text-white">
                Status: {job.status.toUpperCase()}
              </span>
              {job.current_scene_number && (
                <span className="text-indigo-300">
                  Current Scene: #{job.current_scene_number}
                </span>
              )}
              <span className="text-emerald-300">
                Completed: {job.completed_scenes}
              </span>
              <span className="text-red-300">Failed: {job.failed_scenes}</span>
              <span className="text-slate-400">
                Pending: {job.pending_scenes}
              </span>
            </div>
            <span className="font-medium text-slate-300">{pct}%</span>
          </div>

          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full bg-indigo-500 transition-all"
              style={{ width: `${pct}%` }}
            />
          </div>

          {job.error_message && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
              <span>{job.error_message}</span>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {job.scenes.map((sc) => (
              <div
                key={sc.scene_number}
                className="flex flex-col justify-between rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs"
              >
                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <span className="font-semibold text-white">
                      Scene #{sc.scene_number} ({sc.story_phase})
                    </span>
                    {sc.status === "completed" ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : sc.status === "failed" ? (
                      <XCircle className="h-4 w-4 text-red-400" />
                    ) : (
                      <Clock className="h-4 w-4 text-amber-400" />
                    )}
                  </div>
                  {sc.image_url && (
                    <img
                      src={sc.image_url}
                      alt={`Scene ${sc.scene_number}`}
                      className="mb-2 h-44 w-full rounded-lg object-cover"
                    />
                  )}
                  <div className="text-[11px] text-slate-400">
                    Status: {sc.status} • Attempts: {sc.attempts}
                    {sc.width > 0 ? ` • ${sc.width}x${sc.height}` : ""}
                  </div>
                  {sc.error_message && (
                    <div className="mt-1 text-[11px] text-red-300">
                      {sc.error_message}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
