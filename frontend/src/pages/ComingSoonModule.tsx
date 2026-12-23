import { Sparkles } from "lucide-react";

interface ComingSoonModuleProps {
  title: string;
  phase: string;
  description: string;
}

export function ComingSoonModule({
  title,
  phase,
  description,
}: ComingSoonModuleProps) {
  return (
    <div className="flex min-h-[360px] flex-col items-center justify-center rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600/15 text-indigo-400">
        <Sparkles className="h-6 w-6" />
      </div>
      <span className="rounded-full bg-slate-800 px-3 py-1 text-xs font-medium text-slate-300">
        Scheduled for {phase}
      </span>
      <h2 className="mt-3 text-xl font-bold text-white">{title}</h2>
      <p className="mt-2 max-w-md text-sm text-slate-400">{description}</p>
    </div>
  );
}
