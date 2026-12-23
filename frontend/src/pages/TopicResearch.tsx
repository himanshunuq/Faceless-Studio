import { useEffect, useState } from "react";
import { Check, Copy, Lightbulb, Plus, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { Project, ProviderStatus, TopicIdea } from "../types/studio";

interface TopicResearchProps {
  onProjectCreated: (project: Project) => void;
}

export function TopicResearch({ onProjectCreated }: TopicResearchProps) {
  const [niche, setNiche] = useState("Everyday Tech & Science");
  const [language, setLanguage] = useState("hi");
  const [platformTarget, setPlatformTarget] = useState("youtube_shorts");
  const [ideas, setIdeas] = useState<TopicIdea[]>([]);
  const [manualPrompt, setManualPrompt] = useState("");
  const [providerUsed, setProviderUsed] = useState("");
  const [providerStatus, setProviderStatus] = useState<ProviderStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [copiedPrompt, setCopiedPrompt] = useState(false);

  useEffect(() => {
    api.getProviderStatus().then(setProviderStatus).catch(() => null);
  }, []);

  async function handleGenerate(e: React.FormEvent) {
    e.preventDefault();
    if (!niche.trim()) return;
    setLoading(true);
    try {
      const res = await api.researchTopics({
        niche: niche.trim(),
        language,
        platform_target: platformTarget,
        count: 5,
      });
      setIdeas(res.ideas);
      setManualPrompt(res.manual_prompt);
      setProviderUsed(res.provider_used);
    } finally {
      setLoading(false);
    }
  }

  async function handleCreateProject(idea: TopicIdea) {
    const created = await api.createProject({
      title: idea.title,
      topic: idea.hook_question,
      language,
      platform_target: platformTarget,
      target_resolution: "1080x1920",
      target_fps: 30,
      notes: `Angle: ${idea.angle} | Phases: ${idea.suggested_phases.join(" -> ")}`,
    });
    onProjectCreated(created);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Topic Research Generator</h1>
        <p className="mt-1 text-sm text-slate-400">
          Discover high-retention Hindi or English Short/Reel topics mapped to the 6-phase storytelling framework.
        </p>
      </div>

      {providerStatus && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-xs text-slate-300">
          <span className="font-semibold text-indigo-300">
            AI Provider: {providerStatus.active_text_provider}
          </span>{" "}
          — {providerStatus.free_tier_note}
        </div>
      )}

      <form
        onSubmit={handleGenerate}
        className="grid gap-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 md:grid-cols-4"
      >
        <div className="md:col-span-2">
          <label className="mb-1 block text-xs font-medium text-slate-300">
            Niche or Subject
          </label>
          <input
            value={niche}
            onChange={(e) => setNiche(e.target.value)}
            placeholder="e.g., Mobile Chargers, Space Facts, Personal Finance"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">
            Language
          </label>
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          >
            <option value="hi">Hindi (हिन्दी)</option>
            <option value="en">English</option>
            <option value="hi-en">Hinglish</option>
          </select>
        </div>
        <div className="flex items-end">
          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4" />
            {loading ? "Generating..." : "Generate Ideas"}
          </button>
        </div>
      </form>

      {manualPrompt && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-400">
              Prompt Used ({providerUsed}) — Copy to use in ChatGPT / Gemini Web UI
            </span>
            <button
              onClick={() => {
                navigator.clipboard.writeText(manualPrompt);
                setCopiedPrompt(true);
                setTimeout(() => setCopiedPrompt(false), 1500);
              }}
              className="inline-flex items-center gap-1 text-xs text-indigo-400 hover:text-indigo-300"
            >
              {copiedPrompt ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copiedPrompt ? "Copied" : "Copy Prompt"}
            </button>
          </div>
          <pre className="whitespace-pre-wrap text-xs text-slate-300">{manualPrompt}</pre>
        </div>
      )}

      <div className="space-y-3">
        {ideas.map((idea, idx) => (
          <div
            key={idx}
            className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5"
          >
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="flex items-center gap-2">
                <Lightbulb className="h-4 w-4 text-amber-400" />
                <h3 className="text-sm font-semibold text-white">{idea.title}</h3>
              </div>
              <p className="text-sm text-slate-300">{idea.hook_question}</p>
              <p className="text-xs text-slate-400">
                Angle: {idea.angle} • Phases: {idea.suggested_phases.join(" → ")}
              </p>
            </div>
            <button
              onClick={() => handleCreateProject(idea)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600/20 px-3.5 py-2 text-xs font-medium text-emerald-300 hover:bg-emerald-600/30"
            >
              <Plus className="h-3.5 w-3.5" />
              Create Project
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
