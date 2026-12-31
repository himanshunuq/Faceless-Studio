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
  Music,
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
  | "music_video"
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
  { id: "music_video", label: "Music Video Studio", icon: Music, badge: "NEW" },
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
    <div className="flex min-h-screen bg-[#FAFBF7] text-[#2C351B]">
      <aside className="hidden w-64 flex-shrink-0 flex-col border-r border-[#DCE5C8] bg-[#F3F6EC] md:flex">
        <div className="flex items-center gap-2.5 border-b border-[#DCE5C8] px-5 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#6B8E23] text-white shadow-sm">
            <Clapperboard className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-[#2C351B]">
              Gyaankegolu Studio
            </div>
            <div className="text-[11px] text-[#66734B]">Simple 7-Agent Workflow</div>
          </div>
        </div>

        <div className="p-3">
          <button
            onClick={onNewProject}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#6B8E23] px-3 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-[#5A781D]"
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
                    ? "bg-[#DCE7C5] font-semibold text-[#3B4E1C] ring-1 ring-[#B8CC8E]"
                    : "text-[#586342] hover:bg-[#E9EFE0] hover:text-[#2C351B]"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.badge && (
                  <span className="rounded bg-[#FEF08A] px-1.5 py-0.5 text-[10px] font-medium text-[#6B5200]">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="border-t border-[#DCE5C8] p-4 text-xs text-[#6B7654]">
          Olive & Yellow Studio • Local SQLite
        </div>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[#DCE5C8] bg-white px-6 py-3.5">
          <div className="flex items-center gap-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-[#66734B]">
              Active Project:
            </span>
            <select
              value={selectedProjectId ?? ""}
              onChange={(e) => onSelectProject(Number(e.target.value))}
              className="max-w-xs rounded-lg border border-[#CED9B8] bg-[#FAFBF7] px-3 py-1.5 text-sm font-medium text-[#2C351B] focus:border-[#6B8E23] focus:outline-none"
            >
              {projects.length === 0 && <option value="">No projects yet</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2 text-xs text-[#66734B]">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-[#6B8E23]" />
            Local Studio Ready (9:16)
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-6">{children}</main>
      </div>
    </div>
  );
}
