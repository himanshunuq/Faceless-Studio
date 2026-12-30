import { useEffect, useState } from "react";
import { Check, Copy, Plus, Save, Sparkles, Upload, UserCheck } from "lucide-react";
import { api } from "../api/client";
import { BulkImageGeneratorSection } from "../components/BulkImageGeneratorSection";
import { BulkVideoGeneratorSection } from "../components/BulkVideoGeneratorSection";
import { PromptStylePicker } from "../components/PromptStylePicker";
import type { CharacterProfile, FinalQcReport, Project, Scene } from "../types/studio";

interface StoryboardStudioProps {
  project: Project | null;
  scenes: Scene[];
  onRefresh: () => void;
}

export function StoryboardStudio({
  project,
  scenes,
  onRefresh,
}: StoryboardStudioProps) {
  const [characters, setCharacters] = useState<CharacterProfile[]>([]);
  const [selectedCharId, setSelectedCharId] = useState<string>("");
  const [visualStyle, setVisualStyle] = useState(
    "Pixar-inspired 3D scientific animation, vertical 9:16"
  );
  const [sceneCount, setSceneCount] = useState(8);
  const [generating, setGenerating] = useState(false);
  const [newCharOpen, setNewCharOpen] = useState(false);
  const [charName, setCharName] = useState("");
  const [charDesc, setCharDesc] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [editingScene, setEditingScene] = useState<Record<number, Partial<Scene>>>({});
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    api.listCharacters().then((list) => {
      setCharacters(list);
      if (list.length > 0 && !selectedCharId) {
        setSelectedCharId(String(list[0].id));
      }
    });
  }, [selectedCharId]);

  if (!project) {
    return (
      <div className="space-y-5">
        <div className="rounded-2xl border border-[#DCE5C8] bg-white p-8 text-center text-sm text-[#586342] shadow-sm">
          Select or create a project to build its storyboard and image/video prompts.
        </div>
        <PromptStylePicker defaultQuery="3D cartoon story" />
      </div>
    );
  }

  async function handleGenerateStoryboard() {
    if (!project) return;
    setGenerating(true);
    setStatusMessage("");
    setErrorMessage("");
    try {
      const res = await api.generateStoryboard(project.id, {
        character_id: selectedCharId ? Number(selectedCharId) : null,
        scene_count: sceneCount,
        visual_style: visualStyle,
        replace_existing: true,
      });
      setStatusMessage(
        `Generated ${res.scenes.length} scenes via ${res.provider_used}.`
      );
      onRefresh();
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to generate storyboard"
      );
    } finally {
      setGenerating(false);
    }
  }

  async function handleCreateCharacter(e: React.FormEvent) {
    e.preventDefault();
    if (!charName.trim() || !charDesc.trim()) return;
    const created = await api.createCharacter({
      name: charName.trim(),
      description: charDesc.trim(),
      visual_style: visualStyle,
    });
    setCharacters((prev) => [...prev, created]);
    setSelectedCharId(String(created.id));
    setCharName("");
    setCharDesc("");
    setNewCharOpen(false);
  }

  async function handleUploadCharRef(file: File | undefined) {
    if (!selectedCharId || !file) return;
    const formData = new FormData();
    formData.append("file", file);
    const updated = await api.uploadCharacterReference(
      Number(selectedCharId),
      formData
    );
    setCharacters((prev) =>
      prev.map((c) => (c.id === updated.id ? updated : c))
    );
  }

  const selectedCharacter = characters.find(
    (c) => String(c.id) === selectedCharId
  );

  async function handleSaveScene(scene: Scene) {
    if (!project) return;
    const patch = editingScene[scene.id];
    if (!patch) return;
    await api.updateScene(project.id, scene.id, patch);
    setEditingScene((prev) => {
      const next = { ...prev };
      delete next[scene.id];
      return next;
    });
    onRefresh();
  }

  function copyText(key: string, text: string) {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1500);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">
            Storyboard & Prompt Studio
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Generate scene-by-scene Meta AI / Muse AI image prompts & Google Flow video prompts with character consistency.
          </p>
        </div>
        <span
          className={`rounded-full px-3 py-1 text-xs font-medium ${
            project.story_handoff_json
              ? "bg-emerald-500/15 text-emerald-300"
              : "bg-slate-800 text-slate-300"
          }`}
        >
          {project.story_handoff_json
            ? "Structured Handoff Active"
            : "Legacy Script Mode"}
        </span>
      </div>

      {statusMessage && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-300">
          {statusMessage}
        </div>
      )}
      {errorMessage && (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-xs text-red-300">
          {errorMessage}
        </div>
      )}

      <BulkImageGeneratorSection project={project} sceneCount={scenes.length} />

      <BulkVideoGeneratorSection project={project} sceneCount={scenes.length} />

      <PromptStylePicker
        defaultQuery={project.topic || project.title}
        onApplyStyle={(cues) => {
          setVisualStyle((prev) => (prev.includes(cues) ? prev : `${prev}, ${cues}`));
          setStatusMessage("Applied curated style cues to Visual Style.");
        }}
      />

      {(() => {
        if (!project.qc_report_json) return null;
        try {
          const qc = JSON.parse(project.qc_report_json) as FinalQcReport;
          return (
            <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-3">
                  <h2 className="text-sm font-semibold text-white">
                    Agent 6 — Final Quality Gate
                  </h2>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                      qc.qc_status === "PASS"
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-red-500/15 text-red-300"
                    }`}
                  >
                    {qc.qc_status} • {qc.overall_score}/100
                  </span>
                </div>
                <span className="text-xs text-slate-400">
                  Timing drift: {qc.timing_drift_seconds >= 0 ? `+${qc.timing_drift_seconds}` : qc.timing_drift_seconds}s
                </span>
              </div>

              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {qc.category_scores.map((cat) => (
                  <div
                    key={cat.category}
                    className="rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between font-medium text-slate-200">
                      <span>{cat.category}</span>
                      <span className="text-indigo-300">
                        {cat.score}/{cat.max_score}
                      </span>
                    </div>
                  </div>
                ))}
              </div>

              {qc.checklist && qc.checklist.length > 0 && (
                <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs">
                  <div className="font-semibold text-slate-200">
                    10-Point Production QC Checklist
                  </div>
                  <div className="grid gap-1.5 sm:grid-cols-2">
                    {qc.checklist.map((item) => (
                      <div
                        key={item.key}
                        className={`flex items-start justify-between gap-2 rounded-lg border px-2.5 py-1.5 ${
                          item.passed
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                            : "border-red-500/30 bg-red-500/10 text-red-200"
                        }`}
                      >
                        <div>
                          <div className="font-medium">
                            {item.passed ? "PASS" : "FAIL"} — {item.label}
                          </div>
                          {!item.passed && item.reason && (
                            <div className="mt-0.5 text-[11px] opacity-90">
                              {item.reason}
                              {item.target_agent ? ` (Route: ${item.target_agent})` : ""}
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {qc.critical_errors.length > 0 && (
                <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-200">
                  <div className="font-semibold">Critical Errors:</div>
                  <ul className="mt-1 list-disc pl-4">
                    {qc.critical_errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </div>
              )}

              {qc.correction_recommendations.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  <div className="font-semibold">Recommended Corrections:</div>
                  <ul className="mt-1 space-y-1">
                    {qc.correction_recommendations.map((rec, i) => (
                      <li key={i}>
                        {rec.scene_index ? `Scene #${rec.scene_index}: ` : ""}
                        <span className="font-medium">{rec.problem}</span> — {rec.suggested_correction}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          );
        } catch {
          return null;
        }
      })()}

      <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
        <div className="grid gap-4 md:grid-cols-4">
          <div>
            <label className="mb-1 flex items-center justify-between text-xs text-slate-300">
              <span>Character Reference</span>
              <button
                type="button"
                onClick={() => setNewCharOpen((v) => !v)}
                className="inline-flex items-center gap-0.5 text-indigo-400 hover:text-indigo-300"
              >
                <Plus className="h-3 w-3" /> New
              </button>
            </label>
            <select
              value={selectedCharId}
              onChange={(e) => setSelectedCharId(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            >
              <option value="">No fixed character</option>
              {characters.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="mb-1 block text-xs text-slate-300">
              Visual Style
            </label>
            <input
              value={visualStyle}
              onChange={(e) => setVisualStyle(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white"
            />
          </div>

          <div className="flex items-end gap-2">
            <div className="w-20">
              <label className="mb-1 block text-xs text-slate-300">Scenes</label>
              <input
                type="number"
                min={3}
                max={10}
                value={sceneCount}
                onChange={(e) => setSceneCount(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-white"
              />
            </div>
            <button
              onClick={handleGenerateStoryboard}
              disabled={generating}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <Sparkles className="h-4 w-4" />
              {generating ? "Building..." : "Build Storyboard"}
            </button>
          </div>
        </div>

        {selectedCharacter && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-3 text-xs">
            <div className="flex items-center gap-3">
              {selectedCharacter.reference_image_path && (
                <img
                  src={selectedCharacter.reference_image_path}
                  alt={selectedCharacter.name}
                  className="h-10 w-10 rounded-lg object-cover"
                />
              )}
              <div>
                <div className="font-semibold text-white">
                  {selectedCharacter.name}
                </div>
                <div className="text-slate-400">
                  {selectedCharacter.description}
                </div>
              </div>
            </div>
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800">
              <Upload className="h-3.5 w-3.5" />
              {selectedCharacter.reference_image_path
                ? "Replace Reference Image"
                : "Upload Reference Image"}
              <input
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => handleUploadCharRef(e.target.files?.[0])}
              />
            </label>
          </div>
        )}

        {newCharOpen && (
          <form
            onSubmit={handleCreateCharacter}
            className="grid gap-3 rounded-xl border border-slate-700 bg-slate-950/70 p-4 md:grid-cols-3"
          >
            <input
              value={charName}
              onChange={(e) => setCharName(e.target.value)}
              placeholder="Character Name"
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
            />
            <input
              value={charDesc}
              onChange={(e) => setCharDesc(e.target.value)}
              placeholder="Reusable appearance description..."
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-white"
            />
            <button
              type="submit"
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white"
            >
              <UserCheck className="h-3.5 w-3.5" />
              Save Character Profile
            </button>
          </form>
        )}
      </div>

      <div className="space-y-4">
        {scenes.map((scene) => {
          const draft = editingScene[scene.id] ?? {};
          const imagePrompt = draft.image_prompt ?? scene.image_prompt;
          const negativePrompt = draft.negative_prompt ?? scene.negative_prompt;
          const videoPrompt = draft.video_prompt ?? scene.video_prompt;
          const cameraAngle = draft.camera_angle ?? scene.camera_angle;
          const lighting = draft.lighting_environment ?? scene.lighting_environment;
          const isDirty = Boolean(editingScene[scene.id]);

          return (
            <div
              key={scene.id}
              className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="rounded-full bg-indigo-600/20 px-2.5 py-0.5 text-xs font-bold text-indigo-300">
                    #{scene.order_index}
                  </span>
                  <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] font-semibold text-cyan-300">
                    {scene.story_phase}
                  </span>
                  <span className="rounded bg-slate-800/80 px-2 py-0.5 text-[11px] text-slate-300">
                    {scene.duration_seconds}s
                  </span>
                  <h3 className="text-sm font-semibold text-white">{scene.title}</h3>
                </div>
                {isDirty && (
                  <button
                    onClick={() => handleSaveScene(scene)}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1 text-xs font-medium text-white"
                  >
                    <Save className="h-3.5 w-3.5" />
                    Save Changes
                  </button>
                )}
              </div>

              {(scene.dialogue_hindi || scene.narration_text || scene.visual_description) && (
                <div className="space-y-1.5 rounded-xl bg-slate-950/70 p-3 text-xs">
                  {scene.dialogue_hindi && (
                    <p className="text-emerald-200">
                      <span className="font-semibold text-emerald-400">
                        Hindi Line ({scene.speaker || "narrator"}):{" "}
                      </span>
                      {scene.dialogue_hindi}
                    </p>
                  )}
                  {scene.narration_text && scene.narration_text !== scene.dialogue_hindi && (
                    <p className="text-slate-200">
                      <span className="font-semibold text-slate-400">Narration: </span>
                      {scene.narration_text}
                    </p>
                  )}
                  {(() => {
                    try {
                      const dlgs = JSON.parse(scene.dialogues_json || "[]") as {
                        speaker: string;
                        line: string;
                      }[];
                      if (dlgs.length > 0) {
                        return (
                          <div className="text-amber-200">
                            <span className="font-semibold text-amber-400">Dialogue: </span>
                            {dlgs.map((d, i) => (
                              <span key={i} className="mr-3">
                                {d.speaker}: &ldquo;{d.line}&rdquo;
                              </span>
                            ))}
                          </div>
                        );
                      }
                    } catch {
                      return null;
                    }
                    return null;
                  })()}
                  {scene.visual_description && (
                    <p className="text-slate-400">
                      <span className="font-semibold text-slate-500">Visual: </span>
                      {scene.visual_description}
                    </p>
                  )}
                </div>
              )}

              <div className="grid gap-3 md:grid-cols-2">
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">
                    Camera Angle
                  </label>
                  <input
                    value={cameraAngle}
                    onChange={(e) =>
                      setEditingScene((prev) => ({
                        ...prev,
                        [scene.id]: { ...prev[scene.id], camera_angle: e.target.value },
                      }))
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">
                    Lighting & Environment
                  </label>
                  <input
                    value={lighting}
                    onChange={(e) =>
                      setEditingScene((prev) => ({
                        ...prev,
                        [scene.id]: {
                          ...prev[scene.id],
                          lighting_environment: e.target.value,
                        },
                      }))
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
                  />
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label className="text-[11px] font-semibold text-slate-400">
                      Image Prompt (Meta AI / Muse AI)
                    </label>
                    <button
                      onClick={() => copyText(`img-${scene.id}`, imagePrompt)}
                      className="inline-flex items-center gap-1 text-[11px] text-indigo-400"
                    >
                      {copiedKey === `img-${scene.id}` ? (
                        <Check className="h-3 w-3" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                      Copy
                    </button>
                  </div>
                  <textarea
                    rows={3}
                    value={imagePrompt}
                    onChange={(e) =>
                      setEditingScene((prev) => ({
                        ...prev,
                        [scene.id]: { ...prev[scene.id], image_prompt: e.target.value },
                      }))
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-white"
                  />
                </div>

                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label className="text-[11px] font-semibold text-slate-400">
                      Image-to-Video Prompt (Google Flow / Veo)
                    </label>
                    <button
                      onClick={() => copyText(`vid-${scene.id}`, videoPrompt)}
                      className="inline-flex items-center gap-1 text-[11px] text-indigo-400"
                    >
                      {copiedKey === `vid-${scene.id}` ? (
                        <Check className="h-3 w-3" />
                      ) : (
                        <Copy className="h-3 w-3" />
                      )}
                      Copy
                    </button>
                  </div>
                  <textarea
                    rows={3}
                    value={videoPrompt}
                    onChange={(e) =>
                      setEditingScene((prev) => ({
                        ...prev,
                        [scene.id]: { ...prev[scene.id], video_prompt: e.target.value },
                      }))
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs text-white"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  Negative Prompt
                </label>
                <input
                  value={negativePrompt}
                  onChange={(e) =>
                    setEditingScene((prev) => ({
                      ...prev,
                      [scene.id]: { ...prev[scene.id], negative_prompt: e.target.value },
                    }))
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300"
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
