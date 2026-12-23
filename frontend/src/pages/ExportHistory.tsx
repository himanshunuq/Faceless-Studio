import { useEffect, useState } from "react";
import { Download, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { ExportJob, Project } from "../types/studio";

interface ExportHistoryProps {
  project: Project | null;
}

export function ExportHistory({ project }: ExportHistoryProps) {
  const [jobs, setJobs] = useState<ExportJob[]>([]);

  async function loadJobs() {
    const data = await api.listExports(project?.id);
    setJobs(data);
  }

  useEffect(() => {
    loadJobs();
  }, [project]);

  async function handleDelete(id: number) {
    await api.deleteExport(id);
    loadJobs();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Export History</h1>
        <p className="mt-1 text-sm text-slate-400">
          Rendered MP4 files, SRT subtitles, and FFmpeg assembly logs.
        </p>
      </div>

      {jobs.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-12 text-center text-sm text-slate-400">
          No export jobs recorded yet. Run assembly in Video Assembly first.
        </div>
      ) : (
        <div className="space-y-4">
          {jobs.map((job) => (
            <div
              key={job.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span className="text-sm font-semibold text-white">
                    Export #{job.id}
                  </span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      job.status === "completed"
                        ? "bg-emerald-500/15 text-emerald-300"
                        : "bg-red-500/15 text-red-300"
                    }`}
                  >
                    {job.status}
                  </span>
                  <span className="text-xs text-slate-400">
                    {job.resolution} @ {job.fps}fps
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  {job.output_file_path && (
                    <a
                      href={job.output_file_path}
                      download
                      className="inline-flex items-center gap-1 rounded-lg bg-indigo-600/20 px-3 py-1.5 text-xs text-indigo-300 hover:bg-indigo-600/30"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download MP4
                    </a>
                  )}
                  <button
                    onClick={() => handleDelete(job.id)}
                    className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs text-red-400 hover:bg-red-500/10"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              {job.error_message && (
                <p className="mt-2 text-xs text-red-300">{job.error_message}</p>
              )}
              {job.output_file_path && (
                <video
                  src={job.output_file_path}
                  controls
                  className="mt-3 max-h-72 rounded-xl bg-black"
                />
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
