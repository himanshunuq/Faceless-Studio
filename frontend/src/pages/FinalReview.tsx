import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type {
  ExportJob,
  IntegrationCapability,
  Project,
  QaReport,
} from "../types/studio";

interface FinalReviewProps {
  project: Project | null;
  onRefresh: () => void;
}

export function FinalReview({ project, onRefresh }: FinalReviewProps) {
  const [qa, setQa] = useState<QaReport | null>(null);
  const [latestExport, setLatestExport] = useState<ExportJob | null>(null);
  const [integrations, setIntegrations] = useState<IntegrationCapability[]>([]);
  const [approving, setApproving] = useState(false);
  const [copiedField, setCopiedField] = useState<string | null>(null);

  async function loadReviewData() {
    if (!project) return;
    const [qaRes, exportsRes, intRes] = await Promise.all([
      api.getQaReport(project.id),
      api.listExports(project.id),
      api.listIntegrations(),
    ]);
    setQa(qaRes);
    const completed = exportsRes.find((e) => e.status === "completed") ?? null;
    setLatestExport(completed);
    setIntegrations(intRes);
  }

  useEffect(() => {
    loadReviewData();
  }, [project]);

  if (!project) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
        Select a project to run Final Quality Review.
      </div>
    );
  }

  async function handleApprove() {
    if (!project) return;
    setApproving(true);
    try {
      await api.approveProject(project.id);
      onRefresh();
    } finally {
      setApproving(false);
    }
  }

  function copyMeta(key: string, text: string) {
    navigator.clipboard.writeText(text);
    setCopiedField(key);
    setTimeout(() => setCopiedField(null), 1500);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">
            Final Quality Review & Publishing
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Verify all automated checks before manual approval and publishing to Shorts / Reels.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={loadReviewData}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Re-run QA Checks
          </button>
          <button
            onClick={handleApprove}
            disabled={approving || project.status === "approved"}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            <ShieldCheck className="h-4 w-4" />
            {project.status === "approved"
              ? "Approved for Publishing"
              : approving
              ? "Approving..."
              : "Approve Final Video"}
          </button>
        </div>
      </div>

      {qa && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Automated QA Checklist
            </h2>
            <span
              className={`rounded-full px-3 py-0.5 text-xs font-medium ${
                qa.overall_ready
                  ? "bg-emerald-500/15 text-emerald-300"
                  : "bg-red-500/15 text-red-300"
              }`}
            >
              {qa.overall_ready
                ? "No Blocking Failures"
                : "Action Required (Blocking Items)"}
            </span>
          </div>

          <div className="space-y-2.5">
            {qa.checks.map((item) => (
              <div
                key={item.key}
                className="flex items-start gap-3 rounded-xl border border-slate-800/80 bg-slate-950/60 px-4 py-3"
              >
                {item.status === "pass" && (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 flex-shrink-0 text-emerald-400" />
                )}
                {item.status === "warn" && (
                  <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-400" />
                )}
                {item.status === "fail" && (
                  <XCircle className="mt-0.5 h-4 w-4 flex-shrink-0 text-red-400" />
                )}
                <div>
                  <div className="text-xs font-semibold text-white">
                    {item.label}
                  </div>
                  <div className="mt-0.5 text-xs text-slate-400">
                    {item.detail}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {latestExport?.output_file_path && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <h2 className="mb-3 text-sm font-semibold text-white">
            Final Export Preview
          </h2>
          <video
            src={latestExport.output_file_path}
            controls
            className="max-h-96 rounded-xl bg-black"
          />
        </div>
      )}

      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="mb-3 text-sm font-semibold text-white">
          Manual Publishing Metadata (YouTube Shorts / Instagram Reels / Facebook Reels)
        </h2>
        <div className="grid gap-3 md:grid-cols-2">
          {[
            { key: "title", label: "Title", value: project.seo_title || project.title },
            { key: "hashtags", label: "Hashtags", value: project.hashtags },
            { key: "desc", label: "Description", value: project.seo_description },
            { key: "tags", label: "Tags", value: project.tags },
          ].map((field) => (
            <div
              key={field.key}
              className="rounded-xl border border-slate-800 bg-slate-950/60 p-3"
            >
              <div className="mb-1 flex items-center justify-between">
                <span className="text-[11px] font-semibold text-slate-400">
                  {field.label}
                </span>
                <button
                  onClick={() => copyMeta(field.key, field.value)}
                  className="inline-flex items-center gap-1 text-[11px] text-indigo-400"
                >
                  {copiedField === field.key ? (
                    <Check className="h-3 w-3" />
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                  Copy
                </button>
              </div>
              <p className="text-xs text-slate-200">{field.value || "—"}</p>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="mb-1 text-sm font-semibold text-white">
          Phase 6: External Integrations & Multi-Agent Readiness
        </h2>
        <p className="mb-4 text-xs text-slate-400">
          Official API availability and authorization status (no fake automation).
        </p>
        <div className="grid gap-3 md:grid-cols-2">
          {integrations.map((intg) => (
            <div
              key={intg.id}
              className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5 text-xs"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-white">{intg.name}</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    intg.configured
                      ? "bg-emerald-500/15 text-emerald-300"
                      : intg.official_api_available
                      ? "bg-amber-500/15 text-amber-300"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {intg.configured
                    ? "Configured"
                    : intg.official_api_available
                    ? "Official API (Not Configured)"
                    : "Manual Workflow Only"}
                </span>
              </div>
              <div className="mt-1 text-[11px] text-slate-400">
                Auth: {intg.auth_method}
              </div>
              <p className="mt-1 text-slate-300">{intg.notes}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
