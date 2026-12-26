import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  Film,
  Pause,
  Play,
  RefreshCw,
  ShieldAlert,
  Square,
  Trash2,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type { BulkVideoJob, BulkVideoSceneStatus, Project } from "../types/studio";

interface BulkVideoGeneratorSectionProps {
  project: Project;
  sceneCount: number;
}

export function BulkVideoGeneratorSection({
  project,
  sceneCount,
}: BulkVideoGeneratorSectionProps) {
  const [job, setJob] = useState<BulkVideoJob | null>(null);
  const [starting, setStarting] = useState(false);
  const [busyScene, setBusyScene] = useState<number | null>(null);
  const [error, setError] = useState("");

  const loadLatestJob = useCallback(async () => {
    try {
      const jobs = await api.listBulkVideoJobs(project.id);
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
        const updated = await api.getBulkVideoJob(job.job_id);
        setJob(updated);
      } catch {
        // Ignore transient poll errors
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [job?.job_id, job?.status]);

  async function handleStart() {
    setStarting(true);
    setError("");
    try {
      const started = await api.startBulkVideoGeneration({
        project_id: project.id,
        story_title: project.title,
        flow_project_url:
          "https://flow.google.com/project/c339f1b4-c921-4edc-a7b3-1767c60c288f",
        timeout_seconds: 180,
      });
      setJob(started);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to start Google Flow video generation"
      );
    } finally {
      setStarting(false);
    }
  }

  async function handleRecoverDownload(sceneNumber: number) {
    if (!job) return;
    setBusyScene(sceneNumber);
    setError("");
    try {
      const updated = await api.recoverVideoSceneDownload(job.job_id, sceneNumber);
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download-only recovery failed");
    } finally {
      setBusyScene(null);
    }
  }

  async function handleApproveRetry(sc: BulkVideoSceneStatus) {
    if (!job) return;
    const confirmed = window.confirm(
      `Scene ${sc.scene_number} (${sc.status}) may have already spent Google Flow credits. ` +
        `Try "Download Only" first if possible. Proceed with approving a new generation attempt?`
    );
    if (!confirmed) return;

    setBusyScene(sc.scene_number);
    setError("");
    try {
      const challenge = await api.requestVideoRetryApproval(job.job_id, sc.scene_number);
      const updated = await api.approveVideoRetry(job.job_id, {
        approval_token: challenge.approval_token,
        scene_number: sc.scene_number,
      });
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to approve retry");
    } finally {
      setBusyScene(null);
    }
  }

  async function handleDeleteScene(sceneNumber: number) {
    if (!job) return;
    const confirmed = window.confirm(
      `Delete Scene ${sceneNumber}'s generated clip and reset it to pending?`
    );
    if (!confirmed) return;
    setBusyScene(sceneNumber);
    setError("");
    try {
      const updated = await api.deleteVideoScene(job.job_id, sceneNumber);
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete scene clip");
    } finally {
      setBusyScene(null);
    }
  }

  async function handleDeleteAndRetryScene(sceneNumber: number) {
    if (!job) return;
    const confirmed = window.confirm(
      `Delete Scene ${sceneNumber}'s clip and regenerate ONLY Scene ${sceneNumber}? ` +
        `This will use Google Flow credits for this single scene.`
    );
    if (!confirmed) return;
    setBusyScene(sceneNumber);
    setError("");
    try {
      const updated = await api.deleteAndRetryVideoScene(job.job_id, sceneNumber);
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete & retry scene");
    } finally {
      setBusyScene(null);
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
            <Film className="h-4 w-4 text-emerald-400" />
            <h2 className="text-sm font-semibold text-white">
              Bulk Video Generation (Google Flow / Veo — Credit-Safe)
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            {project.title} • {sceneCount} storyboard scenes • Post-submit errors never auto-retry
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(!job ||
            job.status === "completed" ||
            job.status === "cancelled" ||
            (job.status === "failed" && job.uncertain_scenes === 0)) && (
            <button
              onClick={handleStart}
              disabled={starting || sceneCount === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {starting ? "Starting..." : job ? "Retry Generate Videos" : "Generate Videos"}
            </button>
          )}
          {job && job.status === "running" && (
            <button
              onClick={async () => setJob(await api.pauseBulkVideoJob(job.job_id))}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20"
            >
              <Pause className="h-3.5 w-3.5" />
              Pause
            </button>
          )}
          {job && (job.status === "running" || job.status === "paused") && (
            <button
              onClick={async () => setJob(await api.cancelBulkVideoJob(job.job_id))}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
            >
              <Square className="h-3.5 w-3.5" />
              Cancel
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
          <div className="flex items-center gap-2">
            {error.toLowerCase().includes("duplicate video_prompt") && (
              <button
                onClick={async () => {
                  setStarting(true);
                  setError("");
                  try {
                    await api.deduplicateScenePrompts(project.id);
                    await handleStart();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "Failed to fix duplicate prompts");
                    setStarting(false);
                  }
                }}
                disabled={starting}
                className="inline-flex items-center gap-1 rounded-md bg-amber-500 px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
              >
                <RefreshCw className="h-3 w-3" />
                Fix Duplicates &amp; Retry
              </button>
            )}
            <button
              onClick={handleStart}
              disabled={starting}
              className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <RefreshCw className="h-3 w-3" />
              Retry
            </button>
          </div>
        </div>
      )}

      {job && job.regenerated_scenes && job.regenerated_scenes.length > 0 && (
        <div className="rounded-xl border border-sky-500/40 bg-sky-500/10 p-3 text-xs text-sky-200">
          <div className="flex flex-wrap items-start gap-2">
            <Film className="mt-0.5 h-4 w-4 shrink-0 text-sky-300" />
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-sky-100">
                Regenerated scene image + revised Flow prompt: Scene{" "}
                {job.regenerated_scenes.join(", ")}
              </p>
              <p className="mt-1 text-[11px] leading-relaxed">
                The image was re-created for Google Flow constraints (clean focal
                subject, no on-screen text/artifacts) and the animation prompt was
                rewritten to start within the first second with a single camera
                move. v1 assets are preserved as <code>_v1</code> files. Only this
                scene is re-run when you Resume / Retry — other scenes are
                untouched.
              </p>
            </div>
          </div>
        </div>
      )}

      {job && (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs text-slate-300">
            <span>
              Status: <strong className="uppercase text-white">{job.status}</strong> •{" "}
              {job.completed_scenes}/{job.total_scenes} completed
              {job.uncertain_scenes > 0 ? ` • ${job.uncertain_scenes} uncertain (credit-safe hold)` : ""}
            </span>
            <span>{pct}%</span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full bg-emerald-500 transition-all"
              style={{ width: `${pct}%` }}
            />
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {job.scenes.map((sc) => (
              <div
                key={sc.scene_number}
                className="flex flex-col justify-between gap-2 rounded-xl border border-slate-800 bg-slate-950/60 p-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="text-xs font-semibold text-white">
                      Scene {sc.scene_number}: {sc.title}
                    </p>
                    <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-400">
                      {sc.video_prompt}
                    </p>
                  </div>
                  {sc.status === "completed" ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                  ) : sc.status === "recovery_required" ? (
                    <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400" />
                  ) : sc.status === "generated" ? (
                    <Download className="h-4 w-4 shrink-0 text-sky-400" />
                  ) : sc.status === "failed_pre_submit" ? (
                    <XCircle className="h-4 w-4 shrink-0 text-rose-400" />
                  ) : (
                    <Clock className="h-4 w-4 shrink-0 text-slate-400" />
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${
                      sc.status === "completed"
                        ? "bg-emerald-500/15 text-emerald-300"
                        : sc.status === "recovery_required"
                        ? "bg-amber-500/20 text-amber-300"
                        : sc.status === "generated"
                        ? "bg-sky-500/20 text-sky-300"
                        : sc.status === "failed_pre_submit"
                        ? "bg-rose-500/20 text-rose-300"
                        : "bg-slate-800 text-slate-300"
                    }`}
                  >
                    {sc.status.replace(/_/g, " ")}
                  </span>
                  {sc.attempts > 0 && (
                    <span className="text-[10px] text-slate-500">
                      Attempts: {sc.attempts}
                    </span>
                  )}
                </div>

                {sc.video_url && (
                  <video
                    src={sc.video_url}
                    controls
                    className="h-32 w-full rounded-lg bg-black object-contain"
                  />
                )}

                {sc.error_message && (
                  <p className="text-[11px] text-amber-300">{sc.error_message}</p>
                )}

                {(sc.status === "completed" || sc.video_url) && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    <button
                      onClick={() => handleDeleteScene(sc.scene_number)}
                      disabled={busyScene === sc.scene_number || job.status === "running"}
                      className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 bg-rose-500/10 px-2 py-1 text-[11px] font-medium text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" />
                      Delete
                    </button>
                    <button
                      onClick={() => handleDeleteAndRetryScene(sc.scene_number)}
                      disabled={busyScene === sc.scene_number || job.status === "running"}
                      className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Delete &amp; Retry
                    </button>
                  </div>
                )}

                {sc.status === "pending" && job.status !== "running" && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    <button
                      onClick={() => handleDeleteAndRetryScene(sc.scene_number)}
                      disabled={busyScene === sc.scene_number}
                      className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2 py-1 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Retry Scene
                    </button>
                  </div>
                )}

                {(sc.status === "recovery_required" ||
                  sc.status === "generated" ||
                  sc.status === "failed_pre_submit") && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {sc.submission_confirmed && (
                      <button
                        onClick={() => handleRecoverDownload(sc.scene_number)}
                        disabled={busyScene === sc.scene_number}
                        className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-1 text-[11px] font-medium text-sky-300 hover:bg-sky-500/20 disabled:opacity-50"
                      >
                        <Download className="h-3 w-3" />
                        Download Only
                      </button>
                    )}
                    <button
                      onClick={() => handleApproveRetry(sc)}
                      disabled={busyScene === sc.scene_number}
                      className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-[11px] font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Approve Retry (Credits)
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
