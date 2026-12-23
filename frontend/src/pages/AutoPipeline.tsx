import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FolderOpen,
  Play,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type { OrchestrationJob } from "../types/studio";

interface AutoPipelineProps {
  onOpenProject: (projectId: number) => void;
  onRefresh: () => void;
}

const STAGE_LABELS: { key: string; label: string }[] = [
  { key: "research", label: "Agent 1 — ResearchAgent" },
  { key: "script", label: "Agent 2 — ContentScriptAgent" },
  { key: "storyboard", label: "Agent 3 — ScenePlanningAgent" },
  { key: "image_prompts", label: "Agent 4 — ImagePromptAgent" },
  { key: "animation_prompts", label: "Agent 5 — AnimationPromptAgent" },
  { key: "quality_control", label: "Agent 6 — FinalQualityControlAgent" },
];

export function AutoPipeline({ onOpenProject, onRefresh }: AutoPipelineProps) {
  const [topic, setTopic] = useState(
    "क्या टुनटुन चिड़िया को सच में सोने का अंडा मिला?"
  );
  const [title, setTitle] = useState("लालची कौवा और सुनहरे अंडे का सच");
  const [language, setLanguage] = useState("hi");
  const [duration, setDuration] = useState(38);
  const [running, setRunning] = useState(false);
  const [job, setJob] = useState<OrchestrationJob | null>(null);
  const [error, setError] = useState("");

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    if (!topic.trim()) return;
    setRunning(true);
    setError("");
    try {
      const result = await api.runOrchestration({
        topic: topic.trim(),
        title: title.trim(),
        language,
        platform_target: "youtube_shorts",
        target_duration_seconds: duration,
      });
      setJob(result);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Orchestration failed");
    } finally {
      setRunning(false);
    }
  }

  async function handleResume() {
    if (!job) return;
    setRunning(true);
    setError("");
    try {
      const result = await api.resumeOrchestration(job.job_id);
      setJob(result);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Resume failed");
    } finally {
      setRunning(false);
    }
  }

  const completedCount = job
    ? STAGE_LABELS.filter(
        (s) => job.stage_statuses[s.key]?.status === "completed"
      ).length
    : 0;
  const progressPct = Math.round((completedCount / STAGE_LABELS.length) * 100);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">
          Master Orchestrator — 6-Agent Auto Pipeline
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          Submit one topic to automatically execute Agents 1 → 6 with
          persistence, retry, resume, and final QC gating.
        </p>
      </div>

      <form
        onSubmit={handleRun}
        className="grid gap-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 md:grid-cols-4"
      >
        <div className="md:col-span-2">
          <label className="mb-1 block text-xs font-medium text-slate-300">
            Video Topic / Hook
          </label>
          <input
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="Enter topic or story hook..."
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">
            Title (Optional)
          </label>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Project title"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
        </div>
        <div className="flex items-end gap-2">
          <div className="w-20">
            <label className="mb-1 block text-xs text-slate-300">Sec</label>
            <input
              type="number"
              min={15}
              max={90}
              value={duration}
              onChange={(e) => setDuration(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-sm text-white"
            />
          </div>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-sm text-white"
          >
            <option value="hi">HI</option>
            <option value="en">EN</option>
          </select>
          <button
            type="submit"
            disabled={running}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {running ? "Running..." : "Generate"}
          </button>
        </div>
      </form>

      {error && (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-300">
          {error}
        </div>
      )}

      {job && (
        <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2.5">
                <span className="text-sm font-semibold text-white">
                  Job #{job.job_id} (Project #{job.project_id})
                </span>
                <span
                  className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                    job.status === "completed"
                      ? "bg-emerald-500/15 text-emerald-300"
                      : job.status === "running"
                      ? "bg-blue-500/15 text-blue-300"
                      : "bg-red-500/15 text-red-300"
                  }`}
                >
                  {job.status.toUpperCase()}
                </span>
              </div>
              <div className="mt-1 text-xs text-slate-400">
                Current stage: {job.current_stage} • Progress: {progressPct}%
              </div>
            </div>

            <div className="flex items-center gap-2">
              {job.status === "failed" && (
                <button
                  onClick={handleResume}
                  disabled={running}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-amber-500"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Resume Failed Job
                </button>
              )}
              <button
                onClick={() => onOpenProject(job.project_id)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-700"
              >
                <FolderOpen className="h-3.5 w-3.5" />
                Open Project Storyboard
              </button>
            </div>
          </div>

          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full bg-indigo-500 transition-all"
              style={{ width: `${progressPct}%` }}
            />
          </div>

          <div className="grid gap-2.5 md:grid-cols-2">
            {STAGE_LABELS.map((stage) => {
              const info = job.stage_statuses[stage.key];
              return (
                <div
                  key={stage.key}
                  className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-2.5 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    {info?.status === "completed" ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                    ) : info?.status === "failed" ? (
                      <XCircle className="h-4 w-4 text-red-400" />
                    ) : (
                      <Clock className="h-4 w-4 text-slate-400" />
                    )}
                    <div>
                      <div className="font-medium text-white">
                        {stage.label}
                      </div>
                      {info?.error && (
                        <div className="text-[11px] text-red-300">
                          {info.error}
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="text-right text-[11px] text-slate-400">
                    <div>{info?.source || info?.status || "pending"}</div>
                    {info?.attempts ? <div>attempts: {info.attempts}</div> : null}
                  </div>
                </div>
              );
            })}
          </div>

          {job.qc_report && (
            <div
              className={`rounded-xl border p-4 text-xs ${
                job.qc_report.qc_status === "PASS"
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                  : "border-red-500/30 bg-red-500/10 text-red-200"
              }`}
            >
              <div className="flex items-center gap-2 font-semibold">
                {job.qc_report.qc_status === "PASS" ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                ) : (
                  <AlertTriangle className="h-4 w-4 text-red-400" />
                )}
                Final QC: {job.qc_report.qc_status} ({job.qc_report.overall_score}/100)
              </div>
              {job.qc_report.critical_errors.length > 0 && (
                <ul className="mt-1 list-disc pl-4">
                  {job.qc_report.critical_errors.map((e, i) => (
                    <li key={i}>{e}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
