import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, ShieldCheck } from "lucide-react";

interface SupervisorScene {
  scene_number: number;
  video_status: string;
  image_status: string;
  video_prompt_status: string;
  image_issues: string[];
  video_issues: string[];
  revised_image_prompt: string | null;
  revised_video_prompt: string | null;
  diagnosis: {
    failure_class: string;
    repair_strategy: string;
    requires_new_image: boolean;
    explanation: string;
    provider_error: string;
  } | null;
}

interface SupervisorSummary {
  project_id: number;
  project_title: string;
  image_job_status: string | null;
  video_job_status: string | null;
  job_sync_needed: boolean;
  image_prompt_review: {
    reviewed: number;
    passed: number;
    needs_revision: number;
    failed_validation: number;
  };
  video_prompt_review: {
    reviewed: number;
    passed: number;
    needs_revision: number;
    failed_validation: number;
  };
  failure_counts: Record<string, number>;
  attention_scenes: SupervisorScene[];
  credits_consumed: number;
}

const API_BASE =
  (import.meta as unknown as { env?: { VITE_API_BASE_URL?: string } }).env
    ?.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

interface Props {
  projectId: number | null;
}

export function VisualSupervisorPanel({ projectId }: Props) {
  const [summary, setSummary] = useState<SupervisorSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedScene, setExpandedScene] = useState<number | null>(null);
  const [lastScannedAt, setLastScannedAt] = useState<string | null>(null);

  async function loadSummary(pid: number) {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/supervisor/projects/${pid}/summary`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as SupervisorSummary;
      setSummary(data);
      setLastScannedAt(new Date().toLocaleTimeString());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Visual Guard");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!projectId) {
      setSummary(null);
      return;
    }
    loadSummary(projectId);
  }, [projectId]);

  if (!projectId) return null;

  const hasIssues = (summary?.attention_scenes.length ?? 0) > 0;

  return (
    <div className="mt-4 rounded-xl border border-slate-200 bg-white/90 p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {hasIssues ? (
            <AlertTriangle className="h-4 w-4 text-amber-500" />
          ) : (
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
          )}
          <h3 className="text-sm font-semibold text-slate-900">
            Visual Guard &amp; Repair Advisor
          </h3>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
            Credit-Safe (0 credits)
          </span>
        </div>
        <div className="flex items-center gap-2">
          {lastScannedAt && (
            <span className="text-[11px] text-slate-400">
              Scanned {lastScannedAt}
            </span>
          )}
          <button
            type="button"
            onClick={() => loadSummary(projectId)}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            {loading ? "Scanning..." : "Re-scan"}
          </button>
        </div>
      </div>

      {error && (
        <p className="mt-2 text-xs text-rose-600">Scan error: {error}</p>
      )}

      {summary && (
        <div className="mt-3 space-y-3">
          <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-2">
              <div className="text-slate-500">Image Prompts</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {summary.image_prompt_review.passed}/{summary.image_prompt_review.reviewed} passed
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-2">
              <div className="text-slate-500">Video Prompts</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {summary.video_prompt_review.passed}/{summary.video_prompt_review.reviewed} passed
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-2">
              <div className="text-slate-500">Needs Attention</div>
              <div className="mt-0.5 font-semibold text-amber-700">
                {summary.attention_scenes.length} scenes
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-2">
              <div className="text-slate-500">Job Status Sync</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {summary.job_sync_needed ? "Auto-synced" : "OK"}
              </div>
            </div>
          </div>

          {!hasIssues ? (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              All reviewed prompts passed originality &amp; continuity checks.
            </div>
          ) : (
            <div className="space-y-2">
              {summary.attention_scenes.map((scene) => {
                const open = expandedScene === scene.scene_number;
                return (
                  <div
                    key={scene.scene_number}
                    className="rounded-lg border border-amber-200 bg-amber-50/50 p-2.5 text-xs"
                  >
                    <button
                      type="button"
                      onClick={() => setExpandedScene(open ? null : scene.scene_number)}
                      className="flex w-full items-center justify-between gap-2 text-left"
                    >
                      <span className="font-semibold text-slate-900">
                        Scene {String(scene.scene_number).padStart(2, "0")}
                      </span>
                      <span className="flex flex-wrap items-center gap-1.5">
                        {scene.diagnosis && (
                          <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                            {scene.diagnosis.failure_class}
                          </span>
                        )}
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                          {scene.image_status} / {scene.video_prompt_status}
                        </span>
                      </span>
                    </button>

                    {open && (
                      <div className="mt-2 space-y-1.5 border-t border-amber-200/80 pt-2 text-[11px] text-slate-700">
                        {scene.diagnosis && (
                          <p>
                            <span className="font-semibold">Repair advice:</span>{" "}
                            {scene.diagnosis.repair_strategy} — {scene.diagnosis.explanation}
                          </p>
                        )}
                        {scene.image_issues.length > 0 && (
                          <p>
                            <span className="font-semibold">Image prompt notes:</span>{" "}
                            {scene.image_issues.join(" • ")}
                          </p>
                        )}
                        {scene.video_issues.length > 0 && (
                          <p>
                            <span className="font-semibold">Video prompt notes:</span>{" "}
                            {scene.video_issues.join(" • ")}
                          </p>
                        )}
                        {scene.revised_video_prompt && (
                          <div className="rounded border border-slate-200 bg-white p-2">
                            <div className="font-semibold text-slate-800">
                              Suggested Revised Video Prompt (review before approving)
                            </div>
                            <div className="mt-0.5 whitespace-pre-wrap text-slate-600">
                              {scene.revised_video_prompt}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
