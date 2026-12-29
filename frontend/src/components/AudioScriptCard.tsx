import { useState } from "react";
import { Check, Copy, Loader2, Mic, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { Project } from "../types/studio";

interface AudioScriptCardProps {
  project: Project;
}

interface DeliveryNotes {
  word_count: number;
  estimated_read_seconds: number;
  estimated_read_display: string;
  wpm: number;
  suggested_tone: string;
  fits_60s_shorts: boolean;
  pacing_note: string;
}

export function AudioScriptCard({ project }: AudioScriptCardProps) {
  const [audioScript, setAudioScript] = useState("");
  const [notes, setNotes] = useState<DeliveryNotes | null>(null);
  const [providerUsed, setProviderUsed] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  async function handleGenerate() {
    setBusy(true);
    setError("");
    try {
      const res = await api.generateAudioScript(project.id, project.language || "hi");
      setAudioScript(res.audio_script);
      setNotes(res.delivery_notes);
      setProviderUsed(res.provider_used);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to generate Hindi audio script"
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCopy() {
    if (!audioScript.trim()) return;
    try {
      await navigator.clipboard.writeText(audioScript);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = audioScript;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2200);
  }

  return (
    <div className="rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#FEF9C3] text-[#5C4800]">
            <Mic className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-[#2C351B]">
              Agent 8 — TTS-Ready Hindi Audio Script
            </h2>
            <p className="text-xs text-[#66734B]">
              Reads full topic, script, images & video prompts • Plain paragraphs ready for Kokoro / Chatterbox / Qwen3-TTS
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={handleGenerate}
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#6B8E23] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
          >
            {busy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {busy
              ? "Writing Script..."
              : audioScript
              ? "Regenerate Script"
              : "Generate Hindi Audio Script"}
          </button>
          {audioScript && (
            <button
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#C6D4A7] bg-[#F3F6EC] px-3.5 py-2 text-xs font-semibold text-[#3B4E1C] transition hover:bg-[#E6EED4]"
            >
              {copied ? (
                <Check className="h-3.5 w-3.5 text-[#6B8E23]" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              {copied ? "Copied!" : "Copy Script"}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </div>
      )}

      {audioScript ? (
        <div className="mt-4 space-y-3">
          {notes && (
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span className="rounded-full bg-[#F3F6EC] px-2.5 py-1 font-semibold text-[#3B4E1C]">
                {notes.word_count} words
              </span>
              <span className="rounded-full bg-[#FEF9C3] px-2.5 py-1 font-semibold text-[#5C4800]">
                Read time: {notes.estimated_read_display} (~{notes.wpm} WPM)
              </span>
              <span
                className={`rounded-full px-2.5 py-1 font-semibold ${
                  notes.fits_60s_shorts
                    ? "bg-[#DCE9C4] text-[#3B4E1C]"
                    : "bg-amber-100 text-amber-900"
                }`}
              >
                {notes.fits_60s_shorts ? "Fits 60s Short" : "Over 60s Short"}
              </span>
              {providerUsed && (
                <span className="rounded-full border border-[#DCE5C8] bg-white px-2.5 py-1 text-[#66734B]">
                  via {providerUsed}
                </span>
              )}
            </div>
          )}

          <div>
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wide text-[#586342]">
              1. TTS-Ready Audio Script (Copy-Paste Plain Text)
            </label>
            <textarea
              value={audioScript}
              onChange={(e) => setAudioScript(e.target.value)}
              rows={9}
              onFocus={(e) => e.currentTarget.select()}
              className="w-full resize-y rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] p-3.5 text-sm leading-relaxed text-[#2C351B] outline-none focus:border-[#6B8E23]"
            />
          </div>

          {notes && (
            <div className="rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] px-3.5 py-2.5 text-xs text-[#586342]">
              <div className="font-semibold text-[#2C351B]">
                2. Delivery Notes
              </div>
              <p className="mt-1">
                <span className="font-medium">Tone & Pacing:</span>{" "}
                {notes.suggested_tone}
              </p>
              <p className="mt-0.5">{notes.pacing_note}</p>
            </div>
          )}
        </div>
      ) : (
        <div className="mt-3 rounded-xl border border-dashed border-[#DCE5C8] bg-[#FAFBF7] px-4 py-5 text-center text-xs text-[#66734B]">
          Click <span className="font-semibold text-[#3B4E1C]">Generate Hindi Audio Script</span> to synthesize your topic, script, images, and video clips into one clean, TTS-ready paragraph script.
        </div>
      )}
    </div>
  );
}
