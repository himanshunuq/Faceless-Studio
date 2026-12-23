import {
  CheckCircle2,
  Clapperboard,
  FileText,
  Film,
  History,
  Image as ImageIcon,
  Layers,
  LayoutDashboard,
  Lightbulb,
  Mic,
  Plus,
  Sparkles,
  Wand2,
} from "lucide-react";
import type { Project } from "../types/studio";

export type NavSection =
  | "overview"
  | "auto_pipeline"
  | "project"
  | "topic_research"
  | "script_editor"
  | "storyboard"
  | "images"
  | "clips"
  | "voiceover"
  | "timeline"
  | "review"
  | "exports";

interface LayoutProps {
  activeNav: NavSection;
  onSelectNav: (nav: NavSection) => void;
  projects: Project[];
  selectedProjectId: number | null;
  onSelectProject: (id: number) => void;
  onNewProject: () => void;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: NavSection; label: string; icon: React.ComponentType<{ className?: string }>; badge?: string }[] = [
  { id: "overview", label: "Dashboard Overview", icon: LayoutDashboard },
  { id: "auto_pipeline", label: "Auto Studio Pipeline", icon: Wand2 },
  { id: "project", label: "Project & Storyboard", icon: Layers },
  { id: "topic_research", label: "Topic Research", icon: Lightbulb },
  { id: "script_editor", label: "Script Editor", icon: FileText },
  { id: "storyboard", label: "Storyboard & Prompts", icon: Sparkles },
  { id: "images", label: "Image Library", icon: ImageIcon },
  { id: "clips", label: "Video Clips Library", icon: Film },
  { id: "voiceover", label: "Voiceover & Audio", icon: Mic },
  { id: "timeline", label: "Video Assembly", icon: Clapperboard },
  { id: "review", label: "Final Review", icon: CheckCircle2 },
  { id: "exports", label: "Export History", icon: History },
];

export function Layout({
  activeNav,
  onSelectNav,
  projects,
  selectedProjectId,
  onSelectProject,
  onNewProject,
  children,
}: LayoutProps) {
  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      <aside className="hidden w-64 flex-shrink-0 flex-col border-r border-slate-800/80 bg-slate-900/60 md:flex">
        <div className="flex items-center gap-2.5 border-b border-slate-800/80 px-5 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-lg shadow-indigo-600/30">
            <Clapperboard className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-white">
              Faceless Studio
            </div>
            <div className="text-[11px] text-slate-400">Shorts & Reels MVP</div>
          </div>
        </div>

        <div className="p-3">
          <button
            onClick={onNewProject}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-3 py-2.5 text-sm font-medium text-white shadow-md shadow-indigo-600/20 hover:bg-indigo-500"
          >
            <Plus className="h-4 w-4" />
            New Video Project
          </button>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-2">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeNav === item.id;
            return (
              <button
                key={item.id}
                onClick={() => onSelectNav(item.id)}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-left text-sm transition ${
                  isActive
                    ? "bg-indigo-600/15 font-medium text-indigo-300"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.badge && (
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="border-t border-slate-800/80 p-4 text-xs text-slate-500">
          Phase 1 Foundation • Local SQLite + FastAPI
        </div>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 bg-slate-900/40 px-6 py-3.5">
          <div className="flex items-center gap-3">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Active Project:
            </span>
            <select
              value={selectedProjectId ?? ""}
              onChange={(e) => onSelectProject(Number(e.target.value))}
              className="max-w-xs rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white focus:border-indigo-500 focus:outline-none"
            >
              {projects.length === 0 && <option value="">No projects yet</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
            Manual-First External AI Workflow
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-6">{children}</main>
      </div>
    </div>
  );
}
