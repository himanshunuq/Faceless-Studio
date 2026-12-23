import type { ProjectStatus } from "../types/studio";

const STATUS_META: Record<ProjectStatus, { label: string; classes: string }> = {
  not_started: {
    label: "Not Started",
    classes: "bg-slate-800 text-slate-300 border-slate-700",
  },
  in_progress: {
    label: "In Progress",
    classes: "bg-blue-500/15 text-blue-300 border-blue-500/30",
  },
  waiting_for_external_asset: {
    label: "Waiting for External Asset",
    classes: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  },
  ready_for_review: {
    label: "Ready for Review",
    classes: "bg-purple-500/15 text-purple-300 border-purple-500/30",
  },
  approved: {
    label: "Approved",
    classes: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  },
  exported: {
    label: "Exported",
    classes: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30",
  },
};

export function StatusBadge({ status }: { status: ProjectStatus }) {
  const meta = STATUS_META[status] ?? STATUS_META.not_started;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}
