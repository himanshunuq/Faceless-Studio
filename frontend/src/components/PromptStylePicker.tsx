import { useState } from "react";
import { Check, Copy, Search, Sparkles } from "lucide-react";
import { api } from "../api/client";

interface PromptStylePickerProps {
  defaultQuery?: string;
  onApplyStyle?: (styleCues: string) => void;
}

const CATEGORIES = [
  { slug: "comic-storyboard", label: "Storyboard" },
  { slug: "infographic-edu-visual", label: "Edu / Infographic" },
  { slug: "youtube-thumbnail", label: "Thumbnail" },
] as const;

interface TemplateItem {
  id: number | string;
  category: string;
  title: string;
  description: string;
  content: string;
  content_preview: string;
  preview_image_url: string;
  need_reference_images: boolean;
  score: number;
}

export function PromptStylePicker({
  defaultQuery = "",
  onApplyStyle,
}: PromptStylePickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState(defaultQuery);
  const [category, setCategory] = useState<string>("comic-storyboard");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [templates, setTemplates] = useState<TemplateItem[]>([]);
  const [styleCues, setStyleCues] = useState("");
  const [attribution, setAttribution] = useState(
    "Prompts curated from the open community by YouMind.com (MIT License)"
  );
  const [copiedId, setCopiedId] = useState<string | null>(null);

  async function runSearch(nextCategory?: string) {
    const activeCat = nextCategory ?? category;
    setLoading(true);
    setError("");
    try {
      const res = await api.searchPromptTemplates(query, activeCat, 3);
      setTemplates(res.templates);
      setStyleCues(res.style_hint?.style_cues || "");
      if (res.attribution) setAttribution(res.attribution);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load templates");
    } finally {
      setLoading(false);
    }
  }

  async function handleCopy(key: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    setCopiedId(key);
    window.setTimeout(() => setCopiedId(null), 2000);
  }

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-amber-400" />
          <div>
            <h3 className="text-sm font-semibold text-white">
              Visual Prompt Style Library
            </h3>
            <p className="text-[11px] text-slate-400">
              1,543 curated templates for Storyboard, Edu/Infographic & Thumbnails
            </p>
          </div>
        </div>
        <button
          onClick={() => {
            const next = !open;
            setOpen(next);
            if (next && templates.length === 0) {
              runSearch();
            }
          }}
          className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
        >
          {open ? "Hide Library" : "Browse Styles"}
        </button>
      </div>

      {open && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            {CATEGORIES.map((c) => (
              <button
                key={c.slug}
                onClick={() => {
                  setCategory(c.slug);
                  runSearch(c.slug);
                }}
                className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                  category === c.slug
                    ? "bg-amber-500 text-slate-950"
                    : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                {c.label}
              </button>
            ))}
          </div>

          <div className="flex gap-2">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") runSearch();
              }}
              placeholder="Search visual style (e.g. galaxy macro, 3D cartoon, spotlight)..."
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-amber-500 focus:outline-none"
            />
            <button
              onClick={() => runSearch()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-50"
            >
              <Search className="h-3.5 w-3.5" />
              {loading ? "Searching..." : "Search"}
            </button>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-800 bg-rose-950/50 px-3 py-2 text-xs text-rose-300">
              {error}
            </div>
          )}

          {styleCues && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2">
              <div className="min-w-0 flex-1 text-[11px] text-amber-200">
                <span className="font-semibold">Top Style Cue:</span>{" "}
                {styleCues}
              </div>
              <div className="flex shrink-0 gap-1.5">
                {onApplyStyle && (
                  <button
                    onClick={() => onApplyStyle(styleCues)}
                    className="rounded bg-amber-500 px-2 py-1 text-[10px] font-semibold text-slate-950 hover:bg-amber-400"
                  >
                    Apply to Style
                  </button>
                )}
                <button
                  onClick={() => handleCopy("cue", styleCues)}
                  className="inline-flex items-center gap-1 rounded border border-amber-500/40 px-2 py-1 text-[10px] text-amber-200 hover:bg-amber-500/20"
                >
                  {copiedId === "cue" ? (
                    <Check className="h-3 w-3" />
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                  {copiedId === "cue" ? "Copied" : "Copy"}
                </button>
              </div>
            </div>
          )}

          {templates.length > 0 && (
            <div className="grid gap-3 md:grid-cols-3">
              {templates.map((t) => (
                <div
                  key={`${t.category}-${t.id}`}
                  className="flex flex-col overflow-hidden rounded-xl border border-slate-800 bg-slate-950"
                >
                  {t.preview_image_url && (
                    <img
                      src={t.preview_image_url}
                      alt={t.title}
                      loading="lazy"
                      className="h-36 w-full bg-slate-900 object-cover"
                    />
                  )}
                  <div className="flex flex-1 flex-col p-3">
                    <div className="line-clamp-1 text-xs font-semibold text-white">
                      {t.title}
                    </div>
                    <p className="mt-1 line-clamp-3 flex-1 text-[11px] leading-relaxed text-slate-400">
                      {t.content_preview}
                    </p>
                    <button
                      onClick={() => handleCopy(`tpl-${t.id}`, t.content)}
                      className="mt-2.5 inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-[11px] font-medium text-slate-200 transition hover:bg-slate-800"
                    >
                      {copiedId === `tpl-${t.id}` ? (
                        <Check className="h-3 w-3 text-emerald-400" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                      {copiedId === `tpl-${t.id}` ? "Copied Prompt!" : "Copy Full Prompt"}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          {!loading && templates.length === 0 && !error && (
            <div className="py-4 text-center text-xs text-slate-500">
              No matching templates found. Try another keyword or switch category.
            </div>
          )}

          <div className="pt-1 text-center text-[10px] text-slate-500">
            {attribution}
          </div>
        </div>
      )}
    </div>
  );
}
