import { useState } from "react";
import { Check, CheckCircle2, Copy, Loader2, Mic, Sparkles, XCircle } from "lucide-react";
import { api } from "../api/client";
import type { Project } from "../types/studio";

interface AudioScriptCardProps {
  project: Project;
}

interface SceneLine {
  scene_number: number;
  time_window: string;
  duration_seconds: number;
  speaker: string;
  spoken_line: string;
  word_count: number;
  budget_min: number;
  budget_max: number;
  budget_status: "ok" | "short" | "over";
}

interface DeliveryNotes {
  channel_format: string;
  word_count: number;
  estimated_read_seconds: number;
  estimated_read_display: string;
  wpm: number;
  scene_count: number;
  scene_math: string;
  target_runtime_seconds: number;
  target_word_range: string;
  suggested_tone: string;
  fits_60s_shorts: boolean;
  pacing_note: string;
  script_choice: string;
  voice_license_note: string;
  qc_checklist: { label: string; passed: boolean }[];
}

export function AudioScriptCard({ project }: AudioScriptCardProps) {
  const [channelFormat, setChannelFormat] = useState<"gyaankegolu" | "tuntuntoli">("gyaankegolu");
  const [sceneLines, setSceneLines] = useState<SceneLine[]>([]);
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
      const res = await api.generateAudioScript(
        project.id,
        project.language || "hi",
        channelFormat
      );
      setSceneLines(res.per_scene_lines || []);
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
              Agent 8 — Video-to-Audio Script Rewriter (Wick Production Edition)
            </h2>
            <p className="text-xs text-[#66734B]">
              Scene-timed (~130 WPM / 2.2 words/sec) • Per-scene table + ONE copy-paste TTS paragraph + license check
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-xl border border-[#DCE5C8] bg-[#F3F6EC] p-0.5 text-[11px] font-semibold">
            <button
              onClick={() => setChannelFormat("gyaankegolu")}
              className={`rounded-lg px-2.5 py-1 transition ${
                channelFormat === "gyaankegolu"
                  ? "bg-[#6B8E23] text-white"
                  : "text-[#4A5E27] hover:bg-[#E6EED4]"
              }`}
            >
              Gyaankegolu (60s)
            </button>
            <button
              onClick={() => setChannelFormat("tuntuntoli")}
              className={`rounded-lg px-2.5 py-1 transition ${
                channelFormat === "tuntuntoli"
                  ? "bg-[#6B8E23] text-white"
                  : "text-[#4A5E27] hover:bg-[#E6EED4]"
              }`}
            >
              TunTunToli (Dialogue)
            </button>
          </div>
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
            {busy ? "Writing..." : audioScript ? "Regenerate" : "Generate Audio Script"}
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
              {copied ? "Copied!" : "Copy Paragraph"}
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
        <div className="mt-4 space-y-4">
          {/* Summary Pills */}
          {notes && (
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span className="rounded-full bg-[#F3F6EC] px-2.5 py-1 font-semibold text-[#3B4E1C]">
                {notes.word_count} words ({notes.target_word_range})
              </span>
              <span className="rounded-full bg-[#FEF9C3] px-2.5 py-1 font-semibold text-[#5C4800]">
                {notes.estimated_read_display} @ ~{notes.wpm} WPM
              </span>
              <span className="rounded-full border border-[#DCE5C8] bg-white px-2.5 py-1 font-medium text-[#4A5E27]">
                {notes.scene_math}
              </span>
              <span
                className={`rounded-full px-2.5 py-1 font-semibold ${
                  notes.fits_60s_shorts
                    ? "bg-[#DCE9C4] text-[#3B4E1C]"
                    : "bg-amber-100 text-amber-900"
                }`}
              >
                {notes.fits_60s_shorts ? "Fits 60s Short" : "Over 60s Cap"}
              </span>
              {providerUsed && (
                <span className="rounded-full border border-[#DCE5C8] bg-white px-2.5 py-1 text-[#66734B]">
                  via {providerUsed}
                </span>
              )}
            </div>
          )}

          {/* 1. Per-scene sync table */}
          {sceneLines.length > 0 && (
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#586342]">
                1. Per-Scene Sync Lines
              </div>
              <div className="overflow-x-auto rounded-xl border border-[#DCE5C8]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#F3F6EC] text-[10px] uppercase text-[#586342]">
                    <tr>
                      <th className="px-2.5 py-2">#</th>
                      <th className="px-2.5 py-2">Time</th>
                      {channelFormat === "tuntuntoli" && (
                        <th className="px-2.5 py-2">Speaker</th>
                      )}
                      <th className="px-2.5 py-2">Spoken Line</th>
                      <th className="px-2.5 py-2 text-right">Words</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#EBF0DF] bg-white">
                    {sceneLines.map((s) => (
                      <tr key={s.scene_number}>
                        <td className="px-2.5 py-2 font-semibold text-[#2C351B]">
                          {s.scene_number}
                        </td>
                        <td className="whitespace-nowrap px-2.5 py-2 font-mono text-[11px] text-[#66734B]">
                          {s.time_window}
                        </td>
                        {channelFormat === "tuntuntoli" && (
                          <td className="whitespace-nowrap px-2.5 py-2 font-medium text-[#3B4E1C]">
                            {s.speaker || "—"}
                          </td>
                        )}
                        <td className="px-2.5 py-2 text-[#2C351B]">
                          {s.spoken_line}
                        </td>
                        <td className="whitespace-nowrap px-2.5 py-2 text-right">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              s.budget_status === "ok"
                                ? "bg-[#DCE9C4] text-[#3B4E1C]"
                                : s.budget_status === "over"
                                ? "bg-rose-100 text-rose-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {s.word_count}/{s.budget_min}-{s.budget_max}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* 2. One copy-paste plain paragraph */}
          <div>
            <label className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wide text-[#586342]">
              2. Copy-Paste Paragraph (TTS-Ready Plain Text)
            </label>
            <textarea
              value={audioScript}
              onChange={(e) => setAudioScript(e.target.value)}
              rows={6}
              onFocus={(e) => e.currentTarget.select()}
              className="w-full resize-y rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] p-3.5 text-sm leading-relaxed text-[#2C351B] outline-none focus:border-[#6B8E23]"
            />
          </div>

          {/* 3. Delivery notes, license guardrails & QC checklist */}
          {notes && (
            <div className="space-y-2.5 rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-3.5 text-xs text-[#586342]">
              <div className="font-semibold text-[#2C351B]">
                3. Delivery Notes &amp; License Guardrails
              </div>
              <p>
                <span className="font-medium">Tone:</span> {notes.suggested_tone} ·{" "}
                <span className="font-medium">Script:</span> {notes.script_choice}
              </p>
              <p>{notes.pacing_note}</p>
              <p className="rounded-lg border border-[#DCE5C8] bg-white px-2.5 py-1.5 text-[11px] text-[#4A5E27]">
                <span className="font-semibold">Voice License:</span>{" "}
                {notes.voice_license_note}
              </p>
              {notes.qc_checklist && notes.qc_checklist.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {notes.qc_checklist.map((item) => (
                    <span
                      key={item.label}
                      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                        item.passed
                          ? "bg-[#DCE9C4] text-[#3B4E1C]"
                          : "bg-amber-100 text-amber-900"
                      }`}
                    >
                      {item.passed ? (
                        <CheckCircle2 className="h-3 w-3" />
                      ) : (
                        <XCircle className="h-3 w-3" />
                      )}
                      {item.label}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="mt-3 rounded-xl border border-dashed border-[#DCE5C8] bg-[#FAFBF7] px-4 py-5 text-center text-xs text-[#66734B]">
          Select <span className="font-semibold text-[#3B4E1C]">Gyaankegolu (60s)</span> or{" "}
          <span className="font-semibold text-[#3B4E1C]">TunTunToli (Dialogue)</span> and click{" "}
          <span className="font-semibold text-[#3B4E1C]">Generate Audio Script</span> for timed per-scene lines, one copy-paste Hindi paragraph, and license-checked delivery notes.
        </div>
      )}
    </div>
  );
}
