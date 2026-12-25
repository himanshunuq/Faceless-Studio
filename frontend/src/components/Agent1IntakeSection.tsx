import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Edit3,
  FileText,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { api, type ScriptDraftItem } from "../api/client";
import type { Project } from "../types/studio";

interface Agent1IntakeSectionProps {
  project: Project;
  onApproved: () => void;
}

const STATUS_BADGES: Record<string, string> = {
  draft: "bg-slate-200 text-slate-800",
  awaiting_approval: "bg-amber-100 text-amber-900 border border-amber-300",
  changes_requested: "bg-orange-100 text-orange-900 border border-orange-300",
  approved: "bg-emerald-100 text-emerald-900 border border-emerald-300",
  processing: "bg-sky-100 text-sky-900 border border-sky-300",
};

export function Agent1IntakeSection({
  project,
  onApproved,
}: Agent1IntakeSectionProps) {
  const [mode, setMode] = useState<"topic" | "my_own_script">("my_own_script");
  const [contentType, setContentType] = useState<
    | "moral_story"
    | "comedy_story"
    | "educational_explainer"
    | "science_fact"
    | "process_transformation"
  >("moral_story");
  const [inputText, setInputText] = useState(project.topic || "");
  const [drafts, setDrafts] = useState<ScriptDraftItem[]>([]);
  const [changeNotes, setChangeNotes] = useState("");
  const [editingText, setEditingText] = useState("");
  const [isEditing, setIsEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const latestDraft = drafts[0] || null;

  const loadDrafts = useCallback(async () => {
    try {
      const list = await api.listScriptDrafts(project.id);
      setDrafts(list);
      if (list[0]) {
        setEditingText(list[0].revised_script);
      }
    } catch {
      // Ignore initial load error
    }
  }, [project.id]);

  useEffect(() => {
    loadDrafts();
  }, [loadDrafts]);

  async function handleAnalyze() {
    if (!inputText.trim() || inputText.trim().length < 5) {
      setErr("Please enter at least 5 characters.");
      return;
    }
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const created = await api.analyzeScriptIntake(project.id, {
        original_input: inputText.trim(),
        input_mode: mode,
        content_type: contentType,
        language: project.language || "hindi",
      });
      setDrafts((prev) => [created, ...prev]);
      setEditingText(created.revised_script);
      setIsEditing(false);
      setMsg(`Draft ${created.version_id} ready — awaiting your explicit approval.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to analyze script");
    } finally {
      setBusy(false);
    }
  }

  async function handleRequestChanges() {
    if (!latestDraft || !changeNotes.trim()) return;
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const updated = await api.requestScriptChanges(latestDraft.id, changeNotes.trim());
      setDrafts((prev) => [updated, ...prev]);
      setEditingText(updated.revised_script);
      setChangeNotes("");
      setMsg(`Updated draft ${updated.version_id} created — awaiting approval.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to request changes");
    } finally {
      setBusy(false);
    }
  }

  async function handleRegenerate() {
    if (!latestDraft) return;
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const updated = await api.regenerateScriptDraft(latestDraft.id);
      setDrafts((prev) => [updated, ...prev]);
      setEditingText(updated.revised_script);
      setMsg(`Regenerated ${updated.version_id} — original input preserved.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to regenerate sample");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveManualEdit() {
    if (!latestDraft || editingText.trim().length < 10) return;
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const updated = await api.editScriptDraft(latestDraft.id, editingText.trim());
      setDrafts((prev) => [updated, ...prev.filter((d) => d.id !== updated.id)]);
      setIsEditing(false);
      setMsg(
        `Saved ${updated.version_id}. Approval required before downstream agents can run.`
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save edit");
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove() {
    if (!latestDraft) return;
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const approved = await api.approveScriptDraft(latestDraft.id);
      setDrafts((prev) => [approved, ...prev.filter((d) => d.id !== approved.id)]);
      setMsg(
        `Approved ${approved.version_id} (Project #${project.id}) — Ready to Start Production. Click "Start Production" to run downstream agents.`
      );
      onApproved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to approve script");
    } finally {
      setBusy(false);
    }
  }

  async function handleStartProduction() {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const job = await api.startProductionFromApprovedScript(project.id);
      if (job.status === "failed" || job.status === "qc_failed") {
        setErr(
          `Pipeline job #${job.job_id} finished with status '${job.status}': ${job.error_message || "Check stage errors."}`
        );
      } else {
        setMsg(
          `Production job #${job.job_id} finished (${job.status})! Dashboard pipeline status refreshed.`
        );
      }
      onApproved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to start production pipeline");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-4 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-[#6B8E23]" />
            <h2 className="text-sm font-bold text-[#2C351B]">
              Agent 1 — Two-Mode Script Intake &amp; Approval Gate
            </h2>
          </div>
          <p className="mt-0.5 text-xs text-[#66734B]">
            Project #{project.id} •{" "}
            {latestDraft ? `Version: ${latestDraft.version_id}` : "No draft yet"} •
            Approval is mandatory before downstream generation.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {latestDraft && (
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold uppercase ${
                STATUS_BADGES[latestDraft.approval_status] || STATUS_BADGES.draft
              }`}
            >
              {latestDraft.approval_status.replace(/_/g, " ")}
            </span>
          )}
          <div className="inline-flex rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] p-0.5 text-xs">
            <button
              onClick={() => setMode("topic")}
              className={`rounded-lg px-2.5 py-1 font-semibold transition ${
                mode === "topic"
                  ? "bg-[#6B8E23] text-white"
                  : "text-[#4A572E] hover:bg-[#EEF3E3]"
              }`}
            >
              Research a Topic
            </button>
            <button
              onClick={() => setMode("my_own_script")}
              className={`rounded-lg px-2.5 py-1 font-semibold transition ${
                mode === "my_own_script"
                  ? "bg-[#6B8E23] text-white"
                  : "text-[#4A572E] hover:bg-[#EEF3E3]"
              }`}
            >
              My Own Script
            </button>
          </div>
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-3">
        <div className="md:col-span-2">
          <textarea
            rows={4}
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            placeholder={
              mode === "my_own_script"
                ? "Paste your rough story, draft script, outline, or voiceover notes here. Your original text is preserved separately..."
                : "Enter a topic or niche (e.g., How chocolate is made)..."
            }
            className="w-full rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] p-3 text-xs text-[#2C351B] outline-none focus:border-[#6B8E23]"
          />
        </div>
        <div className="flex flex-col justify-between gap-2">
          <label className="text-[11px] font-semibold text-[#4A572E]">
            Content Format
            <select
              value={contentType}
              onChange={(e) => setContentType(e.target.value as typeof contentType)}
              className="mt-1 w-full rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-2.5 py-2 text-xs text-[#2C351B]"
            >
              <option value="moral_story">Moral Story</option>
              <option value="comedy_story">Comedy Story</option>
              <option value="educational_explainer">Educational Explainer</option>
              <option value="science_fact">Science &amp; Tech Fact</option>
              <option value="process_transformation">Process &amp; Transformation</option>
            </select>
          </label>
          <button
            onClick={handleAnalyze}
            disabled={busy}
            className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-[#6B8E23] px-3 py-2 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {busy
              ? "Analyzing..."
              : mode === "my_own_script"
              ? "Analyze & Improve Script"
              : "Generate Topic Sample"}
          </button>
        </div>
      </div>

      {err && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>{err}</span>
        </div>
      )}
      {msg && (
        <div className="flex items-center gap-2 rounded-xl border border-[#C6D4A7] bg-[#EEF3E3] px-3 py-2 text-xs text-[#3B4E1C]">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{msg}</span>
        </div>
      )}

      {latestDraft && (
        <div className="space-y-3 border-t border-[#EBF0DF] pt-3">
          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-3">
              <p className="text-[11px] font-bold uppercase text-[#66734B]">
                Original Input (Immutable)
              </p>
              <pre className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-xs text-[#2C351B]">
                {latestDraft.original_input}
              </pre>
            </div>

            <div className="rounded-xl border border-[#DCE5C8] bg-[#F6FAEE] p-3">
              <div className="flex items-center justify-between">
                <p className="text-[11px] font-bold uppercase text-[#3B4E1C]">
                  Revised Sample ({latestDraft.version_id})
                </p>
                <button
                  onClick={() => {
                    setEditingText(latestDraft.revised_script);
                    setIsEditing((v) => !v);
                  }}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#6B8E23] hover:underline"
                >
                  <Edit3 className="h-3 w-3" />
                  {isEditing ? "Cancel Edit" : "Edit Manually"}
                </button>
              </div>
              {isEditing ? (
                <div className="mt-1.5 space-y-2">
                  <textarea
                    rows={6}
                    value={editingText}
                    onChange={(e) => setEditingText(e.target.value)}
                    className="w-full rounded-lg border border-[#C6D4A7] bg-white p-2 text-xs text-[#2C351B]"
                  />
                  <button
                    onClick={handleSaveManualEdit}
                    disabled={busy}
                    className="rounded-lg bg-[#6B8E23] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#5A781D] disabled:opacity-50"
                  >
                    Save Edit (Requires Re-Approval)
                  </button>
                </div>
              ) : (
                <pre className="mt-1.5 max-h-40 overflow-y-auto whitespace-pre-wrap text-xs text-[#2C351B]">
                  {latestDraft.revised_script}
                </pre>
              )}
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-3 text-xs text-[#4A572E]">
              <p className="font-bold text-[#2C351B]">Script Analysis</p>
              <p className="mt-1">
                <strong>Hook:</strong> {String(latestDraft.analysis.hook_assessment || "—")}
              </p>
              <p>
                <strong>Pacing:</strong> {String(latestDraft.analysis.pacing_assessment || "—")}
              </p>
              {Array.isArray(latestDraft.analysis.weak_sections) &&
                latestDraft.analysis.weak_sections.length > 0 && (
                  <p className="mt-1 text-amber-800">
                    <strong>Weaknesses:</strong>{" "}
                    {latestDraft.analysis.weak_sections.join(" • ")}
                  </p>
                )}
            </div>
            <div className="rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-3 text-xs text-[#4A572E]">
              <p className="font-bold text-[#2C351B]">Improvement Report</p>
              <p className="mt-1">
                <strong>Why Changed:</strong>{" "}
                {String(latestDraft.improvement_report.why_changed || "—")}
              </p>
              {Array.isArray(latestDraft.improvement_report.unverified_claims) &&
                latestDraft.improvement_report.unverified_claims.length > 0 && (
                  <p className="mt-1 text-rose-700">
                    <strong>Needs Verification:</strong>{" "}
                    {latestDraft.improvement_report.unverified_claims.join(" • ")}
                  </p>
                )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={changeNotes}
              onChange={(e) => setChangeNotes(e.target.value)}
              placeholder="Request specific changes (e.g., make hook punchier, add humor)..."
              className="min-w-[240px] flex-1 rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3 py-1.5 text-xs text-[#2C351B] outline-none focus:border-[#6B8E23]"
            />
            <button
              onClick={handleRequestChanges}
              disabled={busy || !changeNotes.trim()}
              className="rounded-xl border border-[#C6D4A7] bg-white px-3 py-1.5 text-xs font-semibold text-[#3B4E1C] hover:bg-[#EEF3E3] disabled:opacity-50"
            >
              Request Changes
            </button>
            <button
              onClick={handleRegenerate}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-xl border border-[#C6D4A7] bg-white px-3 py-1.5 text-xs font-semibold text-[#3B4E1C] hover:bg-[#EEF3E3] disabled:opacity-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Regenerate Sample
            </button>
            <button
              onClick={handleApprove}
              disabled={busy || latestDraft.approval_status === "approved"}
              className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              {latestDraft.approval_status === "approved"
                ? "Approved"
                : "Approve Script"}
            </button>
            {latestDraft.approval_status === "approved" && (
              <button
                onClick={handleStartProduction}
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#2C351B] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#3B4E1C] disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {busy
                  ? "Starting..."
                  : latestDraft.input_mode === "my_own_script"
                  ? "Start Production (Agents 3–6)"
                  : "Start Production (Agents 1–6)"}
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
