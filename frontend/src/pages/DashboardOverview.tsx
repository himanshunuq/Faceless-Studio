import { FolderKanban, Image, Layers, Plus, Users } from "lucide-react";
import type { DashboardStats, Project } from "../types/studio";
import { StatusBadge } from "../components/StatusBadge";

interface DashboardOverviewProps {
  stats: DashboardStats | null;
  projects: Project[];
  onOpenProject: (id: number) => void;
  onNewProject: () => void;
}

export function DashboardOverview({
  stats,
  projects,
  onOpenProject,
  onNewProject,
}: DashboardOverviewProps) {
  const cards = [
    {
      label: "Total Projects",
      value: stats?.total_projects ?? projects.length,
      icon: FolderKanban,
      color: "text-indigo-400",
    },
    {
      label: "Storyboard Scenes",
      value: stats?.total_scenes ?? 0,
      icon: Layers,
      color: "text-amber-400",
    },
    {
      label: "Imported Assets",
      value: stats?.total_assets ?? 0,
      icon: Image,
      color: "text-emerald-400",
    },
    {
      label: "Character Profiles",
      value: stats?.total_characters ?? 0,
      icon: Users,
      color: "text-cyan-400",
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">
            Studio Overview
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Manage Hindi & English faceless Shorts/Reels from topic to manual
            publish.
          </p>
        </div>
        <button
          onClick={onNewProject}
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
        >
          <Plus className="h-4 w-4" />
          New Video Project
        </button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="rounded-2xl border border-slate-800/80 bg-slate-900/60 p-5"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-400">
                  {card.label}
                </span>
                <Icon className={`h-5 w-5 ${card.color}`} />
              </div>
              <div className="mt-3 text-3xl font-bold text-white">
                {card.value}
              </div>
            </div>
          );
        })}
      </div>

      <div className="rounded-2xl border border-slate-800/80 bg-slate-900/60">
        <div className="border-b border-slate-800/80 px-5 py-4">
          <h2 className="text-base font-semibold text-white">Video Projects</h2>
        </div>
        <div className="divide-y divide-slate-800/60">
          {projects.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-400">
              No projects yet. Click "New Video Project" to start.
            </div>
          ) : (
            projects.map((p) => (
              <div
                key={p.id}
                onClick={() => onOpenProject(p.id)}
                className="flex cursor-pointer flex-wrap items-center justify-between gap-4 px-5 py-4 transition hover:bg-slate-800/40"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-3">
                    <h3 className="truncate text-sm font-semibold text-white">
                      {p.title}
                    </h3>
                    <StatusBadge status={p.status} />
                  </div>
                  <p className="mt-1 truncate text-xs text-slate-400">
                    {p.topic}
                  </p>
                </div>
                <div className="flex items-center gap-4 text-xs text-slate-400">
                  <span className="rounded bg-slate-800 px-2 py-1 uppercase">
                    {p.language}
                  </span>
                  <span>{p.target_resolution}</span>
                  <span>{p.target_fps} fps</span>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
