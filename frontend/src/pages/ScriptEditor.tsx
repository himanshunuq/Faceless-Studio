import { useEffect, useState } from "react";
import { Check, CheckCircle2, Copy, Save, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { Project } from "../types/studio";

interface ScriptEditorProps {
  project: Project | null;
  onRefresh: () => void;
}

export function ScriptEditor({ project, onRefresh }: ScriptEditorProps) {
  const [scriptText, setScriptText] = useState("");
  const [seoTitle, setSeoTitle] = useState("");
  const [seoDescription, setSeoDescription] = useState("");
  const [hashtags, setHashtags] = useState("");
  const [tags, setTags] = useState("");
  const [language, setLanguage] = useState("hi");
  const [manualPrompt, setManualPrompt] = useState("");
  const [saving, setSaving] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [copied, setCopied] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (project) {
      setScriptText(project.script_text);
      setSeoTitle(project.seo_title);
      setSeoDescription(project.seo_description);
      setHashtags(project.hashtags);
      setTags(project.tags);
      setLanguage(project.language);
      setManualPrompt("");
      setMessage("");
    }
  }, [project]);

  if (!project) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
        Select a project first to edit or generate its script.
      </div>
    );
  }

  async function handleGenerate() {
    if (!project) return;
    setGenerating(true);
    setMessage("");
    try {
      const res = await api.generateScript(project.id, {
        language,
        target_duration_seconds: 38,
      });
      setManualPrompt(res.manual_prompt);
      const hasHandoff = Boolean(res.project.story_handoff_json);
      setMessage(
        `Generated via ${res.provider_used}.${
          hasHandoff ? " Structured handoff saved for Storyboard." : ""
        }`
      );
      onRefresh();
    } catch (err) {
      setMessage(
        `Error: ${err instanceof Error ? err.message : "Failed to generate script"}`
      );
    } finally {
      setGenerating(false);
    }
  }

  async function handleSave(approve?: boolean) {
    if (!project) return;
    setSaving(true);
    setMessage("");
    try {
      await api.updateProject(project.id, {
        language,
        script_text: scriptText,
        seo_title: seoTitle,
        seo_description: seoDescription,
        hashtags,
        tags,
        script_approved: approve ?? project.script_approved,
      });
      setMessage(approve ? "Script saved & approved!" : "Draft saved.");
      onRefresh();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">6-Phase Script Editor</h1>
          <p className="mt-1 text-sm text-slate-400">
            Structure Hindi or English narration using DECLARE → ASSESSMENT → ISOLATE → PROCESS → BUILD → REVEAL.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white"
          >
            <option value="hi">Hindi (हिन्दी)</option>
            <option value="en">English</option>
            <option value="hi-en">Hinglish</option>
          </select>
          <button
            onClick={handleGenerate}
            disabled={generating}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4" />
            {generating ? "Generating..." : "Generate 6-Phase Script"}
          </button>
        </div>
      </div>

      {message && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-300">
          {message}
        </div>
      )}

      {manualPrompt && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-400">
              Copyable Prompt for External AI Web UI
            </span>
            <button
              onClick={() => {
                navigator.clipboard.writeText(manualPrompt);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
              className="inline-flex items-center gap-1 text-xs text-indigo-400"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="whitespace-pre-wrap text-xs text-slate-300">{manualPrompt}</pre>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 lg:col-span-2">
          <div className="flex items-center justify-between">
            <label className="text-sm font-semibold text-white">
              Narration Script
            </label>
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                project.script_approved
                  ? "bg-emerald-500/15 text-emerald-300"
                  : "bg-amber-500/15 text-amber-300"
              }`}
            >
              {project.script_approved ? "Approved" : "Draft / Needs Approval"}
            </span>
          </div>
          <textarea
            rows={12}
            value={scriptText}
            onChange={(e) => setScriptText(e.target.value)}
            placeholder="Write or generate your Hindi/English script here..."
            className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3.5 text-sm leading-relaxed text-white focus:border-indigo-500 focus:outline-none"
          />
          <div className="flex flex-wrap justify-end gap-2 pt-2">
            <button
              onClick={() => handleSave()}
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-medium text-white hover:bg-slate-700"
            >
              <Save className="h-4 w-4" />
              Save Draft
            </button>
            <button
              onClick={() => handleSave(true)}
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <CheckCircle2 className="h-4 w-4" />
              Approve Script
            </button>
          </div>
        </div>

        <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <h2 className="text-sm font-semibold text-white">
            Metadata, Hashtags & Tags
          </h2>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Video Title</label>
            <input
              value={seoTitle}
              onChange={(e) => setSeoTitle(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Description</label>
            <textarea
              rows={4}
              value={seoDescription}
              onChange={(e) => setSeoDescription(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Hashtags</label>
            <input
              value={hashtags}
              onChange={(e) => setHashtags(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Tags (comma-separated)</label>
            <input
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>
        </div>
      </div>
    </div>
  );
}
