"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Clock,
  Boxes,
  CheckCircle2,
  AlertOctagon,
  Search,
  ChevronDown,
  RefreshCw,
  ArrowRight,
  Download,
  MoreHorizontal,
  ChevronLeft,
  ChevronRight,
  Check,
  Info,
  Mail,
  Play,
  RotateCw,
  Trash2,
  Columns2,
  PackageCheck,
  Cpu,
  Flame,
  Zap,
  Loader2,
} from "lucide-react";
import { api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { downloadFile } from "@/lib/download";
import { toast, updateToast } from "@/components/ui/Toast";
import { Card, StatusBadge, ProgressBar } from "@/components/ui/Primitives";
import { UtilizationChart } from "@/components/ui/Charts";
import { SatelliteTile } from "@/components/map/SatelliteTile";
import { LoadingState, ErrorState } from "@/components/ui/PageState";
import type { JobDetail, JobStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const ACTIVE_PIPELINE_STATUSES = new Set<JobStatus>([
  "processing",
  "preprocessing",
  "inference",
  "postprocessing",
  "validation",
]);

function isActiveStatus(status: JobStatus | string): boolean {
  return ACTIVE_PIPELINE_STATUSES.has(status as JobStatus);
}

function isPreviewUrl(val?: string | null): val is string {
  return Boolean(val && (val.startsWith("/api/") || val.startsWith("http://") || val.startsWith("https://") || val.startsWith("data:")));
}

export default function QueuePage() {
  const [status, setStatus] = useState("all");
  const [projectFilter, setProjectFilter] = useState("all");
  const [dateRange, setDateRange] = useState("all");
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [expandedJobId, setExpandedJobId] = useState<string | null>(null);
  const [projectOptions, setProjectOptions] = useState<string[]>([]);

  useEffect(() => {
    api.getProjects()
      .then((res) => {
        if (res?.projects?.length) {
          setProjectOptions(Array.from(new Set(res.projects.map((p) => p.name))));
        }
      })
      .catch(() => {});
  }, []);

  const { data, error, loading, refetch } = useFetch(
    () => api.getQueue({ status, project: projectFilter, date_range: dateRange, page, q }),
    [status, projectFilter, dateRange, page, q]
  );

  const hasActiveOrQueued = (data?.stats?.processing ?? 0) > 0 || (data?.stats?.queued ?? 0) > 0;

  useEffect(() => {
    const timer = setInterval(() => {
      refetch();
    }, hasActiveOrQueued ? 2000 : 6000);
    return () => clearInterval(timer);
  }, [hasActiveOrQueued, refetch]);

  const selectStatusTab = (nextStatus: string) => {
    setStatus(nextStatus);
    setPage(1);
  };

  const activeJobs = useMemo(() => {
    if (!data?.jobs) return [];
    return data.jobs.filter((j) => {
      return projectFilter === "all" || j.project.toLowerCase().includes(projectFilter.toLowerCase());
    });
  }, [data?.jobs, projectFilter]);

  if (loading && !data) return <div className="p-6"><LoadingState /></div>;
  if (error) return <div className="p-6"><ErrorState error={error} /></div>;
  if (!data) return null;

  const { stats, cluster } = data;
  const totalCount = stats.total ?? (stats.queued + stats.processing + stats.completed_today + stats.failed);

  return (
    <div className="p-2.5 sm:p-3 space-y-2.5 sm:space-y-3 min-w-0 w-full">
      {/* 1. Header with Title & Live Host Indicator */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-1">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-[22px] sm:text-[27px] font-bold tracking-tight text-ink">Processing Queue</h1>
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold",
                hasActiveOrQueued
                  ? "bg-teal-50 text-teal-600 border-teal/30"
                  : "bg-success-bg text-success border-success/25"
              )}
            >
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-current opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-current" />
              </span>
              {hasActiveOrQueued ? "Live Pipeline · 2s sync" : "Live Monitor · 6s sync"}
            </span>
          </div>
          <p className="text-[13px] text-muted mt-0.5">
            Live per-account super-resolution pipelines and host PC GPU telemetry
            {cluster.hostname ? ` (${cluster.hostname} · ${cluster.os_label || "Host"})` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2 self-start sm:self-auto">
          <Link
            href="/cluster"
            className="inline-flex items-center gap-1.5 h-10 px-3.5 rounded-lg border border-line bg-surface hover:bg-canvas text-ink text-[12.5px] font-medium transition cursor-pointer"
          >
            <Cpu size={15} className="text-teal" />
            <span>GPUs ({cluster.gpu_count ?? cluster.nodes.length})</span>
          </Link>
          <Link
            href="/new-job"
            className="inline-flex items-center gap-2 h-10 px-4 rounded-lg bg-[#D2691E] hover:bg-[#b85816] text-white text-[13px] font-semibold shadow-xs transition hover:brightness-105 cursor-pointer"
          >
            <Boxes size={16} /> New Enhancement Job
          </Link>
        </div>
      </div>

      {/* 2. Top Metric Cards — Live per logged-in User ID & clickable as upper tabs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
        <Card
          onClick={() => selectStatusTab(status === "queued" ? "all" : "queued")}
          className={cn(
            "p-4 sm:p-5 h-full relative overflow-hidden transition-all duration-200 hover:shadow-md border bg-surface cursor-pointer",
            status === "queued" ? "border-amber-500 ring-2 ring-amber-500/20" : "border-line"
          )}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="text-[11.5px] sm:text-[12.5px] font-semibold text-muted uppercase tracking-wider">Queued</div>
              <div className="text-[26px] sm:text-[34px] font-bold text-ink leading-tight mt-1 tracking-tight">{stats.queued}</div>
              <div className="text-[11.5px] sm:text-[12.5px] text-warning mt-1 font-medium flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-amber-500" />
                <span>{stats.queued === 0 ? "Queue clear" : "Waiting for slot"}</span>
              </div>
            </div>
            <div className="h-11 w-11 sm:h-12 sm:w-12 rounded-xl bg-amber-50 text-amber-600 border border-amber-200/60 grid place-items-center shrink-0 shadow-2xs">
              <Clock size={22} strokeWidth={2.2} />
            </div>
          </div>
        </Card>

        <Card
          onClick={() => selectStatusTab(status === "processing" ? "all" : "processing")}
          className={cn(
            "p-4 sm:p-5 h-full relative overflow-hidden transition-all duration-200 hover:shadow-md border bg-surface cursor-pointer",
            status === "processing" ? "border-teal ring-2 ring-teal/20" : "border-line"
          )}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="text-[11.5px] sm:text-[12.5px] font-semibold text-muted uppercase tracking-wider">Active</div>
              <div className="text-[26px] sm:text-[34px] font-bold text-ink leading-tight mt-1 tracking-tight">{stats.processing}</div>
              <div className="text-[11.5px] sm:text-[12.5px] text-teal mt-1 font-medium flex items-center gap-1.5">
                <span className="relative flex h-2 w-2">
                  {stats.processing > 0 && <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-teal opacity-75" />}
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-teal" />
                </span>
                <span>{stats.processing > 0 ? `Running (${stats.avg_progress_pct}% avg)` : "Idle"}</span>
              </div>
            </div>
            <div className="h-11 w-11 sm:h-12 sm:w-12 rounded-xl bg-teal-50 text-teal border border-teal/20 grid place-items-center shrink-0 shadow-2xs">
              <Boxes size={22} strokeWidth={2.2} />
            </div>
          </div>
        </Card>

        <Card
          onClick={() => selectStatusTab(status === "completed" ? "all" : "completed")}
          className={cn(
            "p-4 sm:p-5 h-full relative overflow-hidden transition-all duration-200 hover:shadow-md border bg-surface cursor-pointer",
            status === "completed" ? "border-emerald-600 ring-2 ring-emerald-500/20" : "border-line"
          )}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="text-[11.5px] sm:text-[12.5px] font-semibold text-muted uppercase tracking-wider">Completed</div>
              <div className="text-[26px] sm:text-[34px] font-bold text-ink leading-tight mt-1 tracking-tight">{stats.completed_today}</div>
              <div className="text-[11.5px] sm:text-[12.5px] text-success mt-1 font-medium flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span>Verified GeoTIFFs</span>
              </div>
            </div>
            <div className="h-11 w-11 sm:h-12 sm:w-12 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200/60 grid place-items-center shrink-0 shadow-2xs">
              <CheckCircle2 size={22} strokeWidth={2.2} />
            </div>
          </div>
        </Card>

        <Card
          onClick={() => selectStatusTab(status === "failed" ? "all" : "failed")}
          className={cn(
            "p-4 sm:p-5 h-full relative overflow-hidden transition-all duration-200 hover:shadow-md border bg-surface cursor-pointer",
            status === "failed" ? "border-red-500 ring-2 ring-red-500/20" : "border-line"
          )}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="text-[11.5px] sm:text-[12.5px] font-semibold text-muted uppercase tracking-wider">Failed</div>
              <div className="text-[26px] sm:text-[34px] font-bold text-ink leading-tight mt-1 tracking-tight">{stats.failed}</div>
              <div className="text-[11.5px] sm:text-[12.5px] text-danger mt-1 font-medium flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-red-500" />
                <span>{stats.failed === 0 ? "Zero errors" : "Needs retry"}</span>
              </div>
            </div>
            <div className="h-11 w-11 sm:h-12 sm:w-12 rounded-xl bg-red-50 text-red-600 border border-red-200 grid place-items-center shrink-0 shadow-2xs">
              <AlertOctagon size={22} strokeWidth={2.2} />
            </div>
          </div>
        </Card>
      </div>

      {/* 3. Upper Live Status Tabs + Search/Filter Bar */}
      <Card className="p-4 sm:p-5 border border-line bg-surface shadow-xs space-y-3.5">
        <div className="flex items-center gap-2 overflow-x-auto pb-2.5 border-b border-line no-scrollbar">
          {[
            ["all", `All (${totalCount})`],
            ["queued", `Queued (${stats.queued})`],
            ["processing", `In Progress (${stats.processing})`],
            ["completed", `Completed (${stats.completed_today})`],
            ["failed", `Failed (${stats.failed})`],
          ].map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => selectStatusTab(key)}
              className={cn(
                "px-3.5 py-1.5 rounded-lg text-[12.5px] font-semibold whitespace-nowrap transition-colors shrink-0 cursor-pointer",
                status === key
                  ? "bg-[#D2691E] text-white shadow-2xs"
                  : "bg-canvas border border-line text-ink-soft hover:text-ink hover:border-line-strong"
              )}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3 sm:gap-4 items-end">
          <div>
            <label className="block text-[12px] font-semibold text-ink-soft uppercase tracking-wider mb-1.5">Search Queue</label>
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
                <input
                  className="w-full h-11 pl-10 pr-9 rounded-lg border border-line bg-surface text-[13.5px] text-ink outline-none transition focus:border-[#D2691E] focus:ring-2 focus:ring-[#D2691E]/15"
                  placeholder="Search by Job ID, Project, or compute node…"
                  value={q}
                  onChange={(e) => {
                    setQ(e.target.value);
                    setPage(1);
                  }}
                />
                {q && (
                  <button
                    type="button"
                    onClick={() => setQ("")}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-muted hover:text-ink text-xs p-1"
                  >
                    ✕
                  </button>
                )}
              </div>
              <button
                type="button"
                onClick={refetch}
                className="h-11 w-11 grid place-items-center rounded-lg border border-line bg-surface hover:bg-canvas text-ink-soft hover:text-ink transition shrink-0 shadow-2xs cursor-pointer"
                title="Refresh queue now"
              >
                <RefreshCw size={16} className={cn("transition-transform duration-500", loading && "animate-spin text-[#D2691E]")} />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:flex sm:items-end gap-2.5 sm:gap-3">
            <div className="hidden sm:block">
              <FilterSelect
                label="Status"
                value={status}
                onChange={selectStatusTab}
                options={[
                  ["all", `All (${totalCount})`],
                  ["processing", `In Progress (${stats.processing})`],
                  ["queued", `Queued (${stats.queued})`],
                  ["completed", `Completed (${stats.completed_today})`],
                  ["failed", `Failed (${stats.failed})`],
                ]}
              />
            </div>
            <div>
              <FilterSelect
                label="Project"
                value={projectFilter}
                onChange={(val) => {
                  setProjectFilter(val);
                  setPage(1);
                }}
                options={[
                  ["all", "All Projects"],
                  ...projectOptions.map((name): [string, string] => [name, name]),
                ]}
              />
            </div>
            <div>
              <FilterSelect
                label="Date Range"
                value={dateRange}
                onChange={(val) => {
                  setDateRange(val);
                  setPage(1);
                }}
                options={[
                  ["all", "All Dates"],
                  ["today", "Last 24 Hours"],
                  ["7d", "Last 7 Days"],
                  ["30d", "Last 30 Days"],
                ]}
              />
            </div>
          </div>
        </div>
      </Card>

      {/* 4. Main Split: Live Jobs Table & Host GPU Cluster Load */}
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_350px] gap-4 sm:gap-5 min-w-0">
        <Card className="p-0 overflow-hidden border border-line bg-surface shadow-xs">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-[13px]">
              <thead>
                <tr className="text-left text-ink-soft border-b border-line bg-canvas/80">
                  <th className="px-4 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Job ID</th>
                  <th className="px-3 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Project</th>
                  <th className="px-3 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Preview (LR → SR)</th>
                  <th className="px-3 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Status</th>
                  <th className="px-3 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Compute Node</th>
                  <th className="px-3 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Started</th>
                  <th className="px-3 py-3.5 font-semibold text-[11.5px] uppercase tracking-wider">Est. Completion</th>
                  <th className="px-4 py-3.5 text-right font-semibold text-[11.5px] uppercase tracking-wider">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {activeJobs.map((j, idx) => {
                  const autoExpand = idx === 0 && (isActiveStatus(j.status) || j.status === "queued");
                  const isExpanded = expandedJobId === j.job_id || (expandedJobId === null && autoExpand);
                  return (
                    <JobRow
                      key={j.job_id}
                      job={j}
                      expanded={isExpanded}
                      onToggleExpand={() => setExpandedJobId(isExpanded ? "" : j.job_id)}
                      onRefresh={refetch}
                    />
                  );
                })}
                {activeJobs.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-4 py-12 text-center text-[13.5px] text-muted">
                      No jobs match the selected filters for your account.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {(() => {
            const perPage = data.rows_per_page || 10;
            const totalPages = Math.max(1, Math.ceil((data.total || 0) / perPage));
            const fromIdx = data.total === 0 ? 0 : (page - 1) * perPage + 1;
            const toIdx = Math.min(data.total || 0, (page - 1) * perPage + activeJobs.length);
            return (
              <div className="flex flex-col sm:flex-row items-center justify-between gap-3 px-5 py-3.5 border-t border-line bg-canvas/50 text-[13px]">
                <span className="text-muted font-medium">
                  Showing {fromIdx} to {toIdx} of {data.total} jobs
                </span>
                <div className="flex items-center gap-1">
                  <PageBtn disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}><ChevronLeft size={15} /></PageBtn>
                  {Array.from({ length: totalPages }, (_, idx) => idx + 1).slice(0, 7).map((n) => (
                    <PageBtn key={n} active={n === page} onClick={() => setPage(n)}>{n}</PageBtn>
                  ))}
                  <PageBtn disabled={page >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))}><ChevronRight size={15} /></PageBtn>
                </div>
                <div className="flex items-center gap-2 text-ink-soft font-medium">
                  <span>Rows per page</span>
                  <span className="inline-flex items-center gap-1.5 border border-line bg-surface rounded-md px-2.5 py-1 text-[12px] font-semibold text-ink shadow-2xs">
                    {perPage}
                  </span>
                </div>
              </div>
            );
          })()}
        </Card>

        {/* 5. Live Host PC GPU Cluster Load Panel */}
        <Card className="p-5 h-fit border border-line bg-surface shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-2">
              <h3 className="text-[15px] font-semibold text-ink">Host GPU Cluster</h3>
              <Info size={14} className="text-muted" />
            </div>
            <span className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-success bg-success-bg border border-success/25 px-2.5 py-0.5 rounded-full">
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-600" />
              </span>
              {cluster.health === "healthy" ? "Live Host" : cluster.health}
            </span>
          </div>

          <div className="mt-3 mb-2">
            <div className="text-[11.5px] font-semibold text-muted uppercase tracking-wider">
              Live Compute Load {cluster.hostname ? `· ${cluster.hostname}` : ""}
            </div>
            <div className="flex items-baseline gap-2 mt-1">
              <span className="text-[34px] font-extrabold text-ink tracking-tight leading-none">
                {cluster.overall_utilization_pct}%
              </span>
              <span className="text-[12px] font-medium text-muted">
                {(cluster.gpu_count ?? 0) > 0
                  ? `${cluster.dedicated_count ?? 0} dGPU · ${cluster.integrated_count ?? 0} iGPU · ${cluster.cpu_cores ?? 4}c CPU`
                  : `${cluster.cpu_cores ?? 2} vCPU · ${cluster.os_label || "CPU Host"}`}
              </span>
            </div>
            {cluster.ram_used_gb != null && cluster.ram_total_gb != null && (
              <div className="text-[11.5px] text-muted mt-1 font-mono">
                RAM {cluster.ram_used_gb} / {cluster.ram_total_gb} GB · CPU {cluster.cpu_pct ?? 0}%
              </div>
            )}
          </div>

          <div className="mt-3 -mx-2">
            <UtilizationChart data={cluster.trend} />
          </div>

          <div className="mt-4 pt-4 border-t border-line">
            <div className="flex items-center justify-between text-[11.5px] font-semibold text-muted uppercase tracking-wider mb-3">
              <span>PC GPUs &amp; Host Nodes</span>
              <span>Live Load</span>
            </div>
            <div className="space-y-3">
              {cluster.nodes.map((n) => (
                <div key={n.id || n.name} className="space-y-1">
                  <div className="flex items-center justify-between gap-2 text-[12px]">
                    <div className="min-w-0 flex items-center gap-1.5">
                      {n.gpu_type && (
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 text-[9.5px] font-bold uppercase shrink-0",
                            n.gpu_type === "dedicated"
                              ? "bg-primary-50 text-primary"
                              : n.gpu_type === "integrated"
                              ? "bg-teal-50 text-teal-600"
                              : "bg-canvas border border-line text-muted"
                          )}
                        >
                          {n.gpu_type === "dedicated" ? "dGPU" : n.gpu_type === "integrated" ? "iGPU" : "CPU"}
                        </span>
                      )}
                      <span className="font-mono text-ink-soft font-medium truncate" title={n.name}>
                        {n.name}
                      </span>
                    </div>
                    <span className="font-mono font-semibold text-ink shrink-0">{n.utilization_pct}%</span>
                  </div>
                  <div className="h-2 w-full rounded-full bg-canvas overflow-hidden border border-line/40">
                    <div
                      className={cn(
                        "h-full rounded-full transition-all duration-500",
                        n.utilization_pct > 80 ? "bg-amber-500" : n.utilization_pct > 60 ? "bg-teal" : "bg-emerald-500"
                      )}
                      style={{ width: `${n.utilization_pct}%` }}
                    />
                  </div>
                  {(n.temperature_c != null || n.power_draw_w != null || n.vram_total_gb != null) && (
                    <div className="flex items-center gap-2.5 text-[10.5px] text-muted font-mono">
                      {n.temperature_c != null && (
                        <span className="inline-flex items-center gap-0.5">
                          <Flame size={10} className="text-orange-500" /> {n.temperature_c}°C
                        </span>
                      )}
                      {n.power_draw_w != null && (
                        <span className="inline-flex items-center gap-0.5">
                          <Zap size={10} className="text-amber-500" /> {n.power_draw_w}W
                        </span>
                      )}
                      {n.vram_used_gb != null && n.vram_total_gb != null && (
                        <span>
                          {n.vram_used_gb}/{n.vram_total_gb} GB
                        </span>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          <Link
            href="/cluster"
            className="mt-5 w-full h-10 inline-flex items-center justify-center gap-2 rounded-lg border border-line bg-canvas hover:bg-primary-50 text-primary font-semibold text-[13px] transition group shadow-2xs"
          >
            <span>View All System GPUs</span>
            <ArrowRight size={15} className="transition-transform group-hover:translate-x-0.5" />
          </Link>
        </Card>
      </div>
    </div>
  );
}

async function downloadJob(id: string) {
  const t = toast("Preparing job manifest…", "loading");
  try {
    await downloadFile(api.reports.job(id), `job-manifest-${id}.pdf`);
    updateToast(t, "Job manifest downloaded (PDF)", "success");
  } catch (e) {
    updateToast(t, e instanceof Error ? e.message : "Download failed", "error");
  }
}

async function emailJob(id: string) {
  const t = toast("Delivering job manifest via SMTP…", "loading");
  try {
    const res = await api.reports.email("job", id);
    updateToast(t, res.message || "Job manifest delivered via SMTP!", "success");
  } catch (e) {
    updateToast(t, e instanceof Error ? e.message : "SMTP delivery failed", "error");
  }
}

async function simulateCompleteJob(id: string, onRefresh?: () => void) {
  const t = toast("Running GeoSRNet ×4 pipeline & dispatching notification…", "loading");
  try {
    await api.jobs.simulateComplete(id);
    window.dispatchEvent(new Event("bhudristi-notifications-updated"));
    updateToast(t, `Job ${id} completed! Real-time notification dispatched.`, "success");
    onRefresh?.();
  } catch (e) {
    updateToast(t, e instanceof Error ? e.message : "Completion failed", "error");
  }
}

async function retryFailedJob(id: string, onRefresh?: () => void) {
  const t = toast(`Re-queueing job ${id} for GeoSRNet inference…`, "loading");
  try {
    const res = await api.jobs.retry(id);
    window.dispatchEvent(new Event("bhudristi-notifications-updated"));
    updateToast(t, res.message || `Job ${id} re-queued!`, "success");
    onRefresh?.();
  } catch (e) {
    updateToast(t, e instanceof Error ? e.message : "Retry failed", "error");
  }
}

async function deleteQueueJob(id: string, onRefresh?: () => void) {
  const t = toast(`Deleting job ${id}…`, "loading");
  try {
    await api.jobs.cancel(id);
    window.dispatchEvent(new Event("bhudristi-notifications-updated"));
    updateToast(t, `Job ${id} deleted from queue`, "success");
    onRefresh?.();
  } catch (e) {
    updateToast(t, e instanceof Error ? e.message : "Delete failed", "error");
  }
}

async function exportJobZip(id: string) {
  const t = toast(`Preparing GeoTIFF ZIP archive for ${id}…`, "loading");
  try {
    await downloadFile(api.jobs.exportZipUrl(id), `${id}-geotiff-bundle.zip`);
    updateToast(t, `Downloaded ${id} GeoTIFF bundle (ZIP)`, "success");
  } catch (e) {
    updateToast(t, e instanceof Error ? e.message : "ZIP export failed", "error");
  }
}

function JobRow({
  job,
  expanded,
  onToggleExpand,
  onRefresh,
}: {
  job: JobDetail;
  expanded?: boolean;
  onToggleExpand?: () => void;
  onRefresh?: () => void;
}) {
  const active = isActiveStatus(job.status);
  const queued = job.status === "queued";
  const done = job.status === "completed" || job.status === "done";
  const hasLrUrl = isPreviewUrl(job.lr_thumb);
  const hasSrUrl = isPreviewUrl(job.sr_thumb);

  return (
    <>
      <tr className={cn("transition-colors hover:bg-canvas/70", expanded && "bg-canvas/50")}>
        <td className="px-4 py-3.5 font-mono font-semibold text-ink whitespace-nowrap">
          <button
            type="button"
            onClick={onToggleExpand}
            className="hover:text-[#D2691E] hover:underline text-left cursor-pointer inline-flex items-center gap-1.5"
            title="Click to toggle live pipeline stages"
          >
            <span>{job.job_id}</span>
            <ChevronDown size={13} className={cn("text-muted transition-transform duration-200", expanded && "rotate-180 text-[#D2691E]")} />
          </button>
        </td>
        <td className="px-3 py-3.5 text-ink font-medium whitespace-nowrap">{job.project}</td>
        <td className="px-3 py-3.5">
          <div className="flex items-center gap-1.5">
            <div className="h-9 w-9 rounded-md border border-line overflow-hidden shadow-2xs relative bg-canvas grid place-items-center" title="Low-Resolution Input">
              {hasLrUrl ? (
                <SatelliteTile seed={job.lr_thumb!} variant="lr" className="h-full w-full object-cover" />
              ) : (
                <span className="text-[9px] font-mono text-muted animate-pulse">LR</span>
              )}
            </div>
            <ArrowRight size={13} className={cn("text-muted shrink-0", active && "text-[#D2691E] animate-pulse")} />
            <div className="h-9 w-9 rounded-md border border-teal/30 overflow-hidden shadow-2xs relative bg-canvas grid place-items-center" title={hasSrUrl ? "Super-Resolution Output" : "Generating SR ×4"}>
              {hasSrUrl ? (
                <SatelliteTile seed={job.sr_thumb!} variant="sr" className="h-full w-full object-cover" />
              ) : (
                <div className="flex flex-col items-center justify-center text-[8.5px] font-mono text-teal-600">
                  {active ? <Loader2 size={12} className="animate-spin" /> : <span>×4</span>}
                </div>
              )}
            </div>
          </div>
        </td>
        <td className="px-3 py-3.5">
          <div className="flex items-center gap-2">
            <StatusBadge status={job.status} />
            {job.status === "failed" && (
              <button
                type="button"
                onClick={() => retryFailedJob(job.job_id, onRefresh)}
                className="text-[11.5px] px-2 py-0.5 rounded-md border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 font-semibold transition cursor-pointer flex items-center gap-1"
              >
                <RotateCw size={11} /> Retry
              </button>
            )}
          </div>
          {(active || queued) && (
            <div className="mt-1.5 space-y-1">
              <div className="flex items-center gap-2 w-[140px]">
                <ProgressBar value={job.progress ?? 0} tone={active ? "teal" : "warning"} />
                <span className="text-[11px] font-semibold font-mono text-ink-soft">{job.progress ?? 0}%</span>
              </div>
              {job.stage && (
                <div className="text-[10.5px] text-muted truncate max-w-[165px]">{job.stage}</div>
              )}
            </div>
          )}
        </td>
        <td className="px-3 py-3.5 text-ink whitespace-nowrap">
          <div className="font-semibold text-ink text-[12.5px]">{job.compute_node || "LocalHost"}</div>
          <div className="text-[11px] text-muted font-mono max-w-[210px] truncate" title={job.gpu || ""}>{job.gpu || "GeoSRNet ×4"}</div>
        </td>
        <td className="px-3 py-3.5 text-ink-soft whitespace-nowrap text-[12px] font-medium font-mono">{job.started || "—"}</td>
        <td className="px-3 py-3.5 text-ink-soft whitespace-nowrap text-[12px] font-medium font-mono">{job.eta || "—"}</td>
        <td className="px-4 py-3.5 text-right">
          <div className="flex items-center gap-1.5 justify-end">
            {done && (
              <>
                <Link
                  href={`/comparison?job=${encodeURIComponent(job.job_id)}`}
                  title="Open in Comparison Viewer"
                  className="h-8 w-8 grid place-items-center rounded-lg border border-line bg-surface hover:bg-canvas text-ink-soft hover:text-primary hover:border-primary/50 transition shadow-2xs"
                >
                  <Columns2 size={14} />
                </Link>
                <button
                  type="button"
                  title="Download GeoTIFF Bundle (ZIP)"
                  onClick={() => exportJobZip(job.job_id)}
                  className="h-8 w-8 grid place-items-center rounded-lg border border-line bg-surface hover:bg-canvas text-ink-soft hover:text-teal hover:border-teal/50 transition shadow-2xs cursor-pointer"
                >
                  <PackageCheck size={14} />
                </button>
                <button
                  type="button"
                  title="Deliver job manifest via SMTP"
                  onClick={() => emailJob(job.job_id)}
                  className="h-8 w-8 grid place-items-center rounded-lg border border-line bg-surface hover:bg-canvas text-ink-soft hover:text-teal hover:border-teal/50 transition shadow-2xs cursor-pointer"
                >
                  <Mail size={14} />
                </button>
                <button
                  type="button"
                  title="Download job manifest (PDF)"
                  onClick={() => downloadJob(job.job_id)}
                  className="h-8 w-8 grid place-items-center rounded-lg border border-line bg-surface hover:bg-canvas text-ink-soft hover:text-[#D2691E] hover:border-[#D2691E]/50 transition shadow-2xs cursor-pointer"
                >
                  <Download size={14} />
                </button>
              </>
            )}
            {(active || queued) && (
              <button
                type="button"
                title={queued ? "Run pipeline immediately" : "Ensure completion & notify"}
                onClick={() => simulateCompleteJob(job.job_id, onRefresh)}
                className="h-8 px-2.5 inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 text-[11.5px] font-semibold hover:bg-emerald-100 transition shadow-2xs whitespace-nowrap cursor-pointer"
              >
                <Play size={12} fill="currentColor" /> {queued ? "Run Now" : "Finalize"}
              </button>
            )}
            {!done && (
              <button
                type="button"
                title="Download job manifest (PDF)"
                onClick={() => downloadJob(job.job_id)}
                className="h-8 w-8 grid place-items-center rounded-lg border border-line bg-surface hover:bg-canvas text-ink-soft hover:text-ink transition shadow-2xs cursor-pointer"
              >
                <Download size={14} />
              </button>
            )}
            <button
              type="button"
              title="Delete job & artifacts"
              onClick={() => deleteQueueJob(job.job_id, onRefresh)}
              className="h-8 w-8 grid place-items-center rounded-lg border border-line bg-surface hover:bg-red-50 text-muted hover:text-red-600 hover:border-red-200 transition shadow-2xs cursor-pointer"
            >
              <Trash2 size={14} />
            </button>
          </div>
        </td>
      </tr>
      {expanded && (
        <tr className="bg-canvas/50">
          <td colSpan={8} className="px-4 pb-4 pt-1">
            <div className="rounded-xl bg-surface border border-line p-5 shadow-xs grid grid-cols-1 lg:grid-cols-[1fr_270px] gap-6">
              <StageTracker job={job} />
              <div className="text-[13px] space-y-3 lg:border-l lg:border-line lg:pl-6 flex flex-col justify-center">
                <div className="flex items-center justify-between pb-2 border-b border-line">
                  <span className="text-muted text-[12.5px]">Tiles Processed</span>
                  <span className="font-mono font-semibold text-ink text-[13px]">
                    {job.tiles_processed.toLocaleString()} / {job.tiles_total.toLocaleString()}
                  </span>
                </div>
                <div className="flex items-center justify-between pb-2 border-b border-line">
                  <span className="text-muted text-[12.5px]">Data Throughput</span>
                  <span className="font-mono font-semibold text-teal text-[13px]">
                    {job.throughput_mbps} MB/s
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted text-[12.5px]">Est. Completion (ETA)</span>
                  <span className="font-semibold text-ink text-[13px] font-mono">
                    {job.eta ?? "—"}
                  </span>
                </div>
              </div>
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

function StageTracker({ job }: { job: JobDetail }) {
  return (
    <div className="flex items-start justify-between w-full relative pt-1">
      {job.stages.map((s, i) => {
        const done = s.state === "completed";
        const active = s.state === "in_progress";
        return (
          <div key={s.name} className="flex-1 flex flex-col items-center relative text-center px-1">
            {i < job.stages.length - 1 && (
              <div
                className={cn(
                  "absolute top-4 left-1/2 w-full h-[3px] -z-0",
                  done
                    ? "bg-emerald-500"
                    : active
                    ? "bg-gradient-to-r from-emerald-500 via-[#D2691E] to-slate-300"
                    : "bg-line"
                )}
              />
            )}
            <div
              className={cn(
                "relative z-10 h-8 w-8 rounded-full grid place-items-center transition-all duration-300 shadow-sm",
                done
                  ? "bg-emerald-600 text-white ring-4 ring-emerald-500/20"
                  : active
                  ? "bg-[#D2691E] text-white ring-4 ring-[#D2691E]/25 animate-pulse"
                  : "bg-surface border-2 border-line-strong text-muted"
              )}
            >
              {done ? (
                <Check size={16} strokeWidth={2.5} />
              ) : active ? (
                <MoreHorizontal size={16} />
              ) : (
                <span className="h-2 w-2 rounded-full bg-muted/50" />
              )}
            </div>
            <div className="mt-2.5">
              <div className={cn("text-[13px] font-semibold", active ? "text-[#D2691E]" : done ? "text-ink" : "text-muted")}>
                {s.name}
              </div>
              <div className="text-[11.5px] text-muted mt-0.5">{s.detail}</div>
              {active && s.progress != null && (
                <span className="mt-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-[#D2691E]/10 text-[#D2691E] inline-flex items-center gap-1">
                  In Progress {s.progress}%
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function FilterSelect({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: [string, string][];
}) {
  return (
    <div>
      <div className="block text-[12px] font-semibold text-ink-soft uppercase tracking-wider mb-1.5">{label}</div>
      <div className="relative">
        <select
          className="w-full sm:w-[175px] h-11 appearance-none rounded-lg border border-line bg-surface px-3 pr-8 text-[13px] font-medium text-ink outline-none transition focus:border-[#D2691E] focus:ring-2 focus:ring-[#D2691E]/15 cursor-pointer"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        >
          {options.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
        <ChevronDown size={15} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
      </div>
    </div>
  );
}

function PageBtn({
  children,
  active,
  disabled,
  onClick,
}: {
  children: React.ReactNode;
  active?: boolean;
  disabled?: boolean;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "h-8 min-w-8 px-2 grid place-items-center rounded-lg text-[13px] font-semibold transition cursor-pointer shadow-2xs disabled:opacity-40 disabled:cursor-not-allowed",
        active
          ? "bg-[#D2691E] text-white"
          : "border border-line bg-surface hover:bg-canvas text-ink-soft"
      )}
    >
      {children}
    </button>
  );
}
