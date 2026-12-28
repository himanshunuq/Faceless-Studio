import type { ProjectStatus } from "../types/studio";

const STATUS_META: Record<ProjectStatus, { label: string; classes: string }> = {
  not_started: {
    label: "Not Started",
    classes: "bg-white text-[#5C6646] border-[#D8E2C5]",
  },
  in_progress: {
    label: "In Progress",
    classes: "bg-[#FEF9C3] text-[#715800] border-[#FDE047]",
  },
  awaiting_approval: {
    label: "Awaiting Approval",
    classes: "bg-amber-100 text-amber-900 border-amber-300",
  },
  script_approved: {
    label: "Script Approved",
    classes: "bg-[#DCE9C4] text-[#3B4E1C] border-[#B8CC8E]",
  },
  waiting_for_external_asset: {
    label: "Waiting Asset",
    classes: "bg-[#FEF3C7] text-[#854D0E] border-[#FCD34D]",
  },
  ready_for_review: {
    label: "Ready for Review",
    classes: "bg-[#ECF3DF] text-[#4A5E27] border-[#C5D89D]",
  },
  approved: {
    label: "Approved",
    classes: "bg-[#E2EDD0] text-[#3F5320] border-[#A9C679]",
  },
  exported: {
    label: "Completed",
    classes: "bg-[#6B8E23] text-white border-[#5A781D]",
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
