import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Clock, Loader2, Music, Plus, Save, Upload } from "lucide-react";

interface MusicSection {
  section_id: string;
  label: string;
  section_type: "intro" | "verse" | "pre_chorus" | "chorus" | "bridge" | "instrumental" | "outro";
  start_seconds: number;
  end_seconds: number;
  duration_seconds: number;
  avg_energy: number;
  has_vocals: boolean;
  manually_edited: boolean;
  notes: string;
}

interface EnergyPoint {
  time_seconds: number;
  energy: number;
  vocal_likelihood: number;
}

interface MusicAnalysis {
  project_slug: string;
  song_name: string;
  source_audio_file: string;
  analysis_engine: string;
  duration_seconds: number;
  sample_rate: number;
  channels: number;
  bpm: number;
  beat_times_seconds: number[];
  energy_curve: EnergyPoint[];
  sections: MusicSection[];
  warnings: string[];
}

interface MusicProjectMeta {
  project_slug: string;
  song_name: string;
  language: string;
  visual_style: string;
  primary_format: string;
  secondary_format: string;
  lyrics_raw: string;
  audio_file: string;
  duration_seconds: number;
  milestone_status: Record<string, string>;
}

const MILESTONES = [
  { key: "milestone_1_mp3_analysis", label: "M1: Backend & MP3 Analysis" },
  { key: "milestone_2_storyboard_characters", label: "M2: Storyboard & Characters" },
  { key: "milestone_3_video_providers", label: "M3: AI Video Providers" },
  { key: "milestone_4_lyrics_ffmpeg", label: "M4: Lyrics Sync & FFmpeg" },
  { key: "milestone_5_qc_full_ui", label: "M5: QC & Full Dashboard" },
];

export function MusicVideoStudio() {
  const [projects, setProjects] = useState<MusicProjectMeta[]>([]);
  const [activeSlug, setActiveSlug] = useState<string>("");
  const [activeProject, setActiveProject] = useState<MusicProjectMeta | null>(null);
  const [analysis, setAnalysis] = useState<MusicAnalysis | null>(null);
  const [outputs, setOutputs] = useState<Record<string, boolean>>({});
  const [editableSections, setEditableSections] = useState<MusicSection[]>([]);
  const [lyricsDraft, setLyricsDraft] = useState("");

  // New project form
  const [songName, setSongName] = useState("Sorry Sorry");
  const [language, setLanguage] = useState("Bhojpuri");
  const [visualStyle, setVisualStyle] = useState("Colorful cinematic 3D cartoon animation");
  const [primaryFormat, setPrimaryFormat] = useState("1080x1920");

  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const loadProjects = useCallback(async () => {
    const res = await fetch("/api/music-video/projects");
    if (!res.ok) return;
    const list = (await res.json()) as MusicProjectMeta[];
    setProjects(list);
    if (list.length > 0 && !activeSlug) {
      setActiveSlug(list[0].project_slug);
    }
  }, [activeSlug]);

  const loadProjectDetail = useCallback(async (slug: string) => {
    if (!slug) return;
    const res = await fetch(`/api/music-video/projects/${slug}`);
    if (!res.ok) return;
    const data = await res.json();
    setActiveProject(data.project);
    setAnalysis(data.analysis);
    setOutputs(data.outputs || {});
    setLyricsDraft(data.project?.lyrics_raw || "");
    setEditableSections(data.analysis?.sections || []);
  }, []);

  useEffect(() => {
    loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    if (activeSlug) loadProjectDetail(activeSlug);
  }, [activeSlug, loadProjectDetail]);

  async function handleCreateProject(e: React.FormEvent) {
    e.preventDefault();
    if (!songName.trim()) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await fetch("/api/music-video/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          song_name: songName.trim(),
          language: language.trim() || "Bhojpuri",
          visual_style: visualStyle.trim() || "Colorful cinematic 3D cartoon animation",
          primary_format: primaryFormat,
          secondary_format: primaryFormat === "1080x1920" ? "1920x1080" : "1080x1920",
          lyrics_raw: "",
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const created = (await res.json()) as MusicProjectMeta;
      await loadProjects();
      setActiveSlug(created.project_slug);
      setStatusMsg(`Created project folder: projects/${created.project_slug}/`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create project");
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadAudio(file: File | null) {
    if (!file || !activeSlug) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("Uploading & analyzing real MP3 duration, BPM, beats, and sections...");
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await fetch(`/api/music-video/projects/${activeSlug}/audio`, {
        method: "POST",
        body: fd,
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      setActiveProject(data.project);
      setAnalysis(data.analysis);
      setOutputs(data.outputs || {});
      setEditableSections(data.analysis?.sections || []);
      setStatusMsg(
        `Analyzed ${data.analysis.duration_seconds.toFixed(1)}s • ${data.analysis.bpm} BPM (${data.analysis.analysis_engine})`
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Audio analysis failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveLyrics() {
    if (!activeSlug) return;
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await fetch(`/api/music-video/projects/${activeSlug}/lyrics`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lyrics_raw: lyricsDraft }),
      });
      if (!res.ok) throw new Error(await res.text());
      setStatusMsg("Saved original lyrics verbatim to input/lyrics.txt");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save lyrics");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveSections() {
    if (!activeSlug || editableSections.length === 0) return;
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await fetch(`/api/music-video/projects/${activeSlug}/sections`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sections: editableSections.map((s) => ({
            section_id: s.section_id,
            label: s.label,
            section_type: s.section_type,
            start_seconds: Number(s.start_seconds),
            end_seconds: Number(s.end_seconds),
            has_vocals: s.has_vocals,
            notes: s.notes || "",
          })),
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const updated = (await res.json()) as MusicAnalysis;
      setAnalysis(updated);
      setEditableSections(updated.sections);
      setStatusMsg("Saved manual section timing corrections to reports/music_analysis.json");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update sections");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#FEF9C3] text-[#5C4800]">
            <Music className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-[#2C351B]">
              Gyaankegolu AI Cartoon Music Video Studio
            </h1>
            <p className="text-xs text-[#66734B]">
              Separate isolated pipeline • Original characters only • Real MP3 duration (never forced to 60s)
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {MILESTONES.map((m) => {
            const done = activeProject?.milestone_status?.[m.key] === "completed";
            const ready = activeProject?.milestone_status?.[m.key] === "ready" || m.key === "milestone_1_mp3_analysis";
            return (
              <span
                key={m.key}
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[10px] font-semibold ${
                  done
                    ? "bg-[#DCE9C4] text-[#3B4E1C]"
                    : ready
                    ? "bg-[#FEF9C3] text-[#5C4800]"
                    : "bg-[#F3F6EC] text-[#7D8866]"
                }`}
              >
                {done ? <CheckCircle2 className="h-3 w-3" /> : <Clock className="h-3 w-3" />}
                {m.label}
              </span>
            );
          })}
        </div>
      </div>

      {(statusMsg || errorMsg) && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs font-medium ${
            errorMsg
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-[#DCE5C8] bg-[#EEF5DF] text-[#3B4E1C]"
          }`}
        >
          {errorMsg || statusMsg}
        </div>
      )}

      {/* Create + Select */}
      <div className="grid gap-5 lg:grid-cols-3">
        <form
          onSubmit={handleCreateProject}
          className="space-y-3 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm lg:col-span-2"
        >
          <h2 className="text-sm font-bold text-[#2C351B]">Create New Song Project</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              value={songName}
              onChange={(e) => setSongName(e.target.value)}
              placeholder="Song Name (e.g. Sorry Sorry)"
              className="rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3 py-2 text-xs text-[#2C351B] outline-none focus:border-[#6B8E23]"
            />
            <input
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              placeholder="Language (e.g. Bhojpuri)"
              className="rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3 py-2 text-xs text-[#2C351B] outline-none focus:border-[#6B8E23]"
            />
            <input
              value={visualStyle}
              onChange={(e) => setVisualStyle(e.target.value)}
              placeholder="Visual Style"
              className="rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3 py-2 text-xs text-[#2C351B] outline-none focus:border-[#6B8E23]"
            />
            <select
              value={primaryFormat}
              onChange={(e) => setPrimaryFormat(e.target.value)}
              className="rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] px-3 py-2 text-xs text-[#2C351B] outline-none focus:border-[#6B8E23]"
            >
              <option value="1080x1920">Primary: Vertical 1080×1920</option>
              <option value="1920x1080">Primary: Horizontal 1920×1080</option>
            </select>
          </div>
          <button
            type="submit"
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#6B8E23] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#5A781D] disabled:opacity-50"
          >
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
            Create Music Video Project
          </button>
        </form>

        <div className="space-y-2 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
          <h2 className="text-sm font-bold text-[#2C351B]">Song Projects ({projects.length})</h2>
          {projects.length === 0 ? (
            <p className="text-xs text-[#66734B]">No music video projects yet.</p>
          ) : (
            <div className="max-h-40 space-y-1.5 overflow-y-auto pr-1">
              {projects.map((p) => (
                <button
                  key={p.project_slug}
                  onClick={() => setActiveSlug(p.project_slug)}
                  className={`w-full rounded-xl border px-3 py-2 text-left text-xs transition ${
                    p.project_slug === activeSlug
                      ? "border-[#6B8E23] bg-[#EEF5DF] font-semibold text-[#2C351B]"
                      : "border-[#E3EAD3] bg-[#FAFBF7] text-[#586342] hover:bg-[#EEF3E3]"
                  }`}
                >
                  <div>{p.song_name}</div>
                  <div className="text-[10px] text-[#66734B]">
                    {p.language} • {p.duration_seconds > 0 ? `${p.duration_seconds.toFixed(1)}s` : "No MP3 yet"}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Active Project Workspace (Milestone 1) */}
      {activeProject && (
        <div className="space-y-5">
          <div className="grid gap-5 lg:grid-cols-2">
            {/* Upload MP3 */}
            <div className="space-y-3 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-[#2C351B]">1. Upload Song (MP3 / WAV / M4A)</h3>
                <span className="text-[11px] font-mono text-[#66734B]">
                  projects/{activeProject.project_slug}/
                </span>
              </div>
              <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-[#C6D4A7] bg-[#FAFBF7] p-6 text-center transition hover:bg-[#EEF5DF]">
                <Upload className="mb-2 h-6 w-6 text-[#6B8E23]" />
                <span className="text-xs font-semibold text-[#2C351B]">
                  Click to upload MP3 for real analysis
                </span>
                <span className="mt-1 text-[11px] text-[#66734B]">
                  Current: {activeProject.audio_file || "None uploaded yet"}
                </span>
                <input
                  type="file"
                  accept=".mp3,.wav,.m4a,.aac,.ogg,.flac"
                  className="hidden"
                  onChange={(e) => handleUploadAudio(e.target.files?.[0] || null)}
                />
              </label>

              {analysis && (
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="rounded-xl bg-[#F3F6EC] p-2.5">
                    <div className="text-base font-bold text-[#2C351B]">
                      {analysis.duration_seconds.toFixed(1)}s
                    </div>
                    <div className="text-[10px] text-[#66734B]">Real Duration</div>
                  </div>
                  <div className="rounded-xl bg-[#FEF9C3] p-2.5">
                    <div className="text-base font-bold text-[#5C4800]">{analysis.bpm}</div>
                    <div className="text-[10px] text-[#715800]">Estimated BPM</div>
                  </div>
                  <div className="rounded-xl bg-[#F3F6EC] p-2.5">
                    <div className="text-base font-bold text-[#2C351B]">
                      {analysis.beat_times_seconds.length}
                    </div>
                    <div className="text-[10px] text-[#66734B]">Detected Beats</div>
                  </div>
                </div>
              )}
            </div>

            {/* Verbatim Lyrics */}
            <div className="space-y-3 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-[#2C351B]">2. Original Lyrics (Preserved Verbatim)</h3>
                <button
                  onClick={handleSaveLyrics}
                  disabled={busy}
                  className="inline-flex items-center gap-1 rounded-lg bg-[#6B8E23] px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-[#5A781D] disabled:opacity-50"
                >
                  <Save className="h-3 w-3" />
                  Save Lyrics
                </button>
              </div>
              <textarea
                rows={7}
                value={lyricsDraft}
                onChange={(e) => setLyricsDraft(e.target.value)}
                placeholder="Paste exact Bhojpuri/Hindi lyrics here (saved verbatim to input/lyrics.txt)..."
                className="w-full rounded-xl border border-[#DCE5C8] bg-[#FAFBF7] p-3 text-xs leading-relaxed text-[#2C351B] outline-none focus:border-[#6B8E23]"
              />
            </div>
          </div>

          {/* Energy Curve & Manual Section Correction */}
          {analysis && (
            <div className="space-y-4 rounded-2xl border border-[#DCE5C8] bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-[#2C351B]">
                    3. Audio Timeline &amp; Section Correction ({analysis.analysis_engine})
                  </h3>
                  {analysis.warnings.map((w) => (
                    <p key={w} className="text-[11px] text-amber-700">
                      • {w}
                    </p>
                  ))}
                </div>
                <button
                  onClick={handleSaveSections}
                  disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-[#6B8E23] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#5A781D] disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Timing Corrections
                </button>
              </div>

              {/* Simple Energy Bar Visualization */}
              <div className="flex h-20 items-end gap-0.5 rounded-xl border border-[#E3EAD3] bg-[#FAFBF7] p-2">
                {analysis.energy_curve.slice(0, 120).map((pt) => (
                  <div
                    key={pt.time_seconds}
                    title={`${pt.time_seconds}s — Energy ${(pt.energy * 100).toFixed(0)}%`}
                    style={{ height: `${Math.max(8, Math.round(pt.energy * 100))}%` }}
                    className="flex-1 rounded-t bg-[#6B8E23]/80 transition hover:bg-[#EAB308]"
                  />
                ))}
              </div>

              <div className="overflow-x-auto rounded-xl border border-[#DCE5C8]">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#F3F6EC] text-[10px] uppercase text-[#586342]">
                    <tr>
                      <th className="px-3 py-2">Label</th>
                      <th className="px-3 py-2">Type</th>
                      <th className="px-3 py-2">Start (s)</th>
                      <th className="px-3 py-2">End (s)</th>
                      <th className="px-3 py-2">Vocals</th>
                      <th className="px-3 py-2">Energy</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#EBF0DF] bg-white">
                    {editableSections.map((s, idx) => (
                      <tr key={s.section_id}>
                        <td className="px-3 py-2">
                          <input
                            value={s.label}
                            onChange={(e) =>
                              setEditableSections((prev) =>
                                prev.map((it, i) => (i === idx ? { ...it, label: e.target.value } : it))
                              )
                            }
                            className="w-full rounded border border-[#DCE5C8] px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={s.section_type}
                            onChange={(e) =>
                              setEditableSections((prev) =>
                                prev.map((it, i) =>
                                  i === idx
                                    ? { ...it, section_type: e.target.value as MusicSection["section_type"] }
                                    : it
                                )
                              )
                            }
                            className="rounded border border-[#DCE5C8] px-2 py-1 text-xs"
                          >
                            {["intro", "verse", "pre_chorus", "chorus", "bridge", "instrumental", "outro"].map(
                              (t) => (
                                <option key={t} value={t}>
                                  {t}
                                </option>
                              )
                            )}
                          </select>
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="number"
                            step="0.5"
                            value={s.start_seconds}
                            onChange={(e) =>
                              setEditableSections((prev) =>
                                prev.map((it, i) =>
                                  i === idx ? { ...it, start_seconds: Number(e.target.value) } : it
                                )
                              )
                            }
                            className="w-20 rounded border border-[#DCE5C8] px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="number"
                            step="0.5"
                            value={s.end_seconds}
                            onChange={(e) =>
                              setEditableSections((prev) =>
                                prev.map((it, i) =>
                                  i === idx ? { ...it, end_seconds: Number(e.target.value) } : it
                                )
                              )
                            }
                            className="w-20 rounded border border-[#DCE5C8] px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            checked={s.has_vocals}
                            onChange={(e) =>
                              setEditableSections((prev) =>
                                prev.map((it, i) =>
                                  i === idx ? { ...it, has_vocals: e.target.checked } : it
                                )
                              )
                            }
                          />
                        </td>
                        <td className="px-3 py-2 font-mono text-[11px] text-[#66734B]">
                          {Math.round(s.avg_energy * 100)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Output Artifacts Checklist */}
          <div className="rounded-2xl border border-[#DCE5C8] bg-white p-4 shadow-sm">
            <div className="mb-2 text-xs font-bold text-[#2C351B]">Required Project Outputs</div>
            <div className="flex flex-wrap gap-2">
              {Object.entries(outputs).map(([fname, exists]) => (
                <span
                  key={fname}
                  className={`rounded-full px-2.5 py-1 font-mono text-[10px] font-semibold ${
                    exists
                      ? "bg-[#DCE9C4] text-[#3B4E1C]"
                      : "bg-[#F3F6EC] text-[#7D8866]"
                  }`}
                >
                  {exists ? "✓ " : "○ "}
                  {fname}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
