import { useEffect, useState } from "react";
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

function distillQuery(text: string): string {
  const stop = new Set([
    "the","and","for","with","that","this","from","into","your","about","have","will",
    "what","when","where","how","why","are","was","were","can","could","should","would",
    "look","just","right","now","does","almost","every","instead","more","less","give",
    "you","above","below","here","there","really","actually","wouldn","don","doesn",
    "isn","aren","has","had","been","being","than","then","also","only","very","much",
    "many","some","most","like","want","need","know","think","tell","show","its","our",
    "their","they","them","who","which","while","after","before","because","between",
    "one","two","three","four","five","six","seven","eight","part","style","modern",
  ]);
  const firstChunk = text.length > 100 ? text.split(/[\n?!।]/)[0] : text;
  const words = (firstChunk.toLowerCase().match(/[a-z0-9]+/g) || []).filter(
    (w) => w.length >= 3 && !/^\d+$/.test(w) && !stop.has(w)
  );
  const uniq = [...new Set(words)].slice(0, 5);
  return uniq.length > 0 ? uniq.join(" ") : text.trim().slice(0, 48);
}

function guessCategory(text: string): string {
  const low = text.toLowerCase();
  if (/thumbnail|cover|poster|shorts|viral/.test(low)) return "youtube-thumbnail";
  if (/fan|blade|engine|battery|science|physics|how|why|biology|space|tardigrade|diagram|explainer|fact|robot|electric|circuit/.test(low)) {
    return "infographic-edu-visual";
  }
  return "comic-storyboard";
}

export function PromptStylePicker({
  defaultQuery = "",
  onApplyStyle,
}: PromptStylePickerProps) {
  const initialQuery = distillQuery(defaultQuery);
  const initialCat = guessCategory(defaultQuery);
  const [query, setQuery] = useState(initialQuery);
  const [category, setCategory] = useState<string>(initialCat);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [templates, setTemplates] = useState<TemplateItem[]>([]);
  const [styleCues, setStyleCues] = useState("");
  const [attribution, setAttribution] = useState(
    "Prompts curated from the open community by YouMind.com (MIT License)"
  );
  const [copiedId, setCopiedId] = useState<string | null>(null);

  async function runSearch(nextCategory?: string, nextQuery?: string) {
    const activeCat = nextCategory ?? category;
    const rawQuery = nextQuery ?? query;
    const activeQuery = rawQuery.length > 80 ? distillQuery(rawQuery) : rawQuery;
    setLoading(true);
    setError("");
    try {
      const res = await api.searchPromptTemplates(activeQuery, activeCat, 3);
      setTemplates(res.templates);
      setStyleCues(res.style_hint?.style_cues || "");
      if (res.attribution) setAttribution(res.attribution);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load templates");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const cleanQ = distillQuery(defaultQuery);
    const smartCat = guessCategory(defaultQuery);
    setQuery(cleanQ);
    setCategory(smartCat);
    runSearch(smartCat, cleanQ);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [defaultQuery]);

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
    <div className="rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#FEF9C3] text-[#5C4800]">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-[#2C351B]">
              Visual Prompt Style Library
            </h3>
            <p className="text-xs text-[#66734B]">
              1,543 curated templates for Storyboard, Edu/Infographic & Thumbnails
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {CATEGORIES.map((c) => (
            <button
              key={c.slug}
              onClick={() => {
                setCategory(c.slug);
                runSearch(c.slug);
              }}
              className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                category === c.slug
                  ? "bg-[#6B8E23] text-white"
                  : "border border-[#DCE5C8] bg-[#F3F6EC] text-[#4A5E27] hover:bg-[#E6EED4]"
              }`}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 space-y-3">
        <div className="flex gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") runSearch();
            }}
            placeholder="Search visual style (e.g. galaxy macro, 3D cartoon, spotlight)..."
            className="flex-1 rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3 py-2 text-xs text-[#2C351B] placeholder-[#8A9573] focus:border-[#6B8E23] focus:outline-none"
          />
          <button
            onClick={() => runSearch()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#6B8E23] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
          >
            <Search className="h-3.5 w-3.5" />
            {loading ? "Searching..." : "Search"}
          </button>
        </div>

        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}

        {styleCues && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#FACC15] bg-[#FEF9C3] px-3 py-2">
            <div className="min-w-0 flex-1 text-xs text-[#5C4800]">
              <span className="font-bold">Top Style Cue:</span> {styleCues}
            </div>
            <div className="flex shrink-0 gap-1.5">
              {onApplyStyle && (
                <button
                  onClick={() => onApplyStyle(styleCues)}
                  className="rounded-lg bg-[#6B8E23] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#5A781D]"
                >
                  Apply to Style
                </button>
              )}
              <button
                onClick={() => handleCopy("cue", styleCues)}
                className="inline-flex items-center gap-1 rounded-lg border border-[#D4B106] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#5C4800] hover:bg-[#FFFBEB]"
              >
                {copiedId === "cue" ? (
                  <Check className="h-3 w-3 text-[#6B8E23]" />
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
                className="flex flex-col overflow-hidden rounded-xl border border-[#DCE5C8] bg-[#FAFBF7]"
              >
                {t.preview_image_url && (
                  <img
                    src={t.preview_image_url}
                    alt={t.title}
                    loading="lazy"
                    className="h-40 w-full bg-[#E9EFE0] object-cover"
                  />
                )}
                <div className="flex flex-1 flex-col p-3">
                  <div className="line-clamp-1 text-xs font-bold text-[#2C351B]">
                    {t.title}
                  </div>
                  <p className="mt-1 line-clamp-3 flex-1 text-[11px] leading-relaxed text-[#586342]">
                    {t.content_preview}
                  </p>
                  <button
                    onClick={() => handleCopy(`tpl-${t.id}`, t.content)}
                    className="mt-2.5 inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#C6D4A7] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#3B4E1C] transition hover:bg-[#EEF3E3]"
                  >
                    {copiedId === `tpl-${t.id}` ? (
                      <Check className="h-3 w-3 text-[#6B8E23]" />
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
          <div className="py-4 text-center text-xs text-[#66734B]">
            No matching templates found. Try another keyword or switch category.
          </div>
        )}

        <div className="pt-1 text-center text-[10px] text-[#7D8866]">
          {attribution}
        </div>
      </div>
    </div>
  );
}
