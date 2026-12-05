"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Layers,
  Briefcase,
  CheckCircle2,
  Database,
  RefreshCw,
  Plus,
  UploadCloud,
  FolderPlus,
  ArrowRight,
  ChevronRight,
  MapPin,
  CalendarDays,
  Box,
  Maximize2,
  TrendingUp,
} from "lucide-react";
import { api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { Card, Donut, ProgressBar, StatusBadge, Button, SectionTitle } from "@/components/ui/Primitives";
import { Sparkline } from "@/components/ui/Charts";
import { SatelliteTile, HeatmapTile } from "@/components/map/SatelliteTile";
import { MapCanvas } from "@/components/map/MapCanvas";
import { LoadingState, ErrorState } from "@/components/ui/PageState";
import { cn } from "@/lib/utils";

export default function DashboardPage() {
  const [selectedProject, setSelectedProject] = useState<string>("All Projects");
  const [selectedMapJobId, setSelectedMapJobId] = useState<string | null>(null);
  const [mapLayer, setMapLayer] = useState<"sr" | "lr" | "unc">("sr");
  const [visibleStatuses, setVisibleStatuses] = useState<Record<string, boolean>>({
    completed: true,
    processing: true,
    failed: true,
    queued: true,
  });

  useEffect(() => {
    const saved = localStorage.getItem("bhudristi_selected_project");
    if (saved) setSelectedProject(saved);
    const onProjectChange = (e: Event) => {
      const detail = (e as CustomEvent<string>).detail;
      setSelectedProject(detail || "All Projects");
    };
    window.addEventListener("bhudristi-project-changed", onProjectChange);
    return () => window.removeEventListener("bhudristi-project-changed", onProjectChange);
  }, []);

  const { data, error, loading, refetch } = useFetch(
    () => api.getDashboard(selectedProject),
    [selectedProject]
  );

  useEffect(() => {
    const onRefreshNeeded = () => {
      refetch();
    };
    window.addEventListener("bhudristi-user-updated", onRefreshNeeded);
    window.addEventListener("bhudristi-projects-updated", onRefreshNeeded);
    return () => {
      window.removeEventListener("bhudristi-user-updated", onRefreshNeeded);
      window.removeEventListener("bhudristi-projects-updated", onRefreshNeeded);
    };
  }, [refetch]);

  useEffect(() => {
    const isProcessing = (data?.stats?.processing_jobs ?? 0) > 0;
    const intervalMs = isProcessing ? 3500 : 6000;
    const timer = setInterval(() => {
      refetch();
    }, intervalMs);
    return () => clearInterval(timer);
  }, [data?.stats?.processing_jobs, refetch]);

  useEffect(() => {
    if (!data?.recent_jobs?.length) {
      setSelectedMapJobId(null);
      return;
    }
    if (!selectedMapJobId || !data.recent_jobs.some((j) => j.job_id === selectedMapJobId)) {
      setSelectedMapJobId(data.recent_jobs[0].job_id);
    }
  }, [data?.recent_jobs, selectedMapJobId]);

  if (loading && !data) return <div className="p-6"><LoadingState /></div>;
  if (error) return <div className="p-6"><ErrorState error={error} /></div>;
  if (!data) return null;

  const { stats, system_status: sys, recent_job: rj, recent_jobs, last_updated, aoi_features = [] } = data;
  const hasRealJob = rj.job_id !== "NONE";
  const selectedMapJob = recent_jobs.find((j) => j.job_id === selectedMapJobId) || recent_jobs[0] || null;
  const selectedMapFeature = aoi_features.find((f) => f.job_id === selectedMapJob?.job_id);
  const resolvedMapSeed = selectedMapJob
    ? (mapLayer === "lr"
        ? selectedMapJob.lr_thumb || selectedMapFeature?.lr_image
        : mapLayer === "unc"
        ? selectedMapJob.uncertainty_thumb || selectedMapFeature?.uncertainty_image
        : selectedMapJob.sr_thumb || selectedMapFeature?.sr_image) || selectedMapJob.job_id
    : "ladakh-mtn-activity";
  const statusCounts = {
    completed: recent_jobs.filter((j) => j.status === "completed" || j.status === "done").length,
    processing: recent_jobs.filter((j) => ["processing", "preprocessing", "inference", "postprocessing", "validation"].includes(j.status)).length,
    failed: recent_jobs.filter((j) => j.status === "failed").length,
    queued: recent_jobs.filter((j) => j.status === "queued" || j.status === "created").length,
  };
  const toggleStatusLayer = (key: string) => {
    setVisibleStatuses((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div className="p-2.5 sm:p-3 space-y-2.5 sm:space-y-3 min-w-0 w-full">
      <div className="flex items-center justify-between text-[11px] sm:text-[13px] text-muted">
        <span className="font-medium text-ink-soft">Dashboard Overview</span>
        <div className="flex items-center gap-1.5">
          <span>Updated: {last_updated}</span>
          <button onClick={refetch} className="h-6 w-6 sm:h-7 sm:w-7 grid place-items-center rounded-md hover:bg-canvas transition" title="Refresh data">
            <RefreshCw size={13} className="sm:hidden" />
            <RefreshCw size={15} className="hidden sm:block" />
          </button>
        </div>
      </div>

      {/* KPI row: sideways swipeable on mobile, multi-column on desktop */}
      <div className="flex overflow-x-auto gap-2 pb-1 snap-x snap-mandatory no-scrollbar sm:grid sm:grid-cols-3 lg:grid-cols-5 sm:gap-4 -mx-2.5 px-2.5 sm:mx-0 sm:px-0">
        <Link href="/projects" className="block w-[130px] sm:w-auto shrink-0 snap-start transition hover:scale-[1.01]">
          <Kpi title="Total Projects" value={stats.total_projects} sub={`${stats.active_projects} active`} icon={<Layers size={17} className="text-primary" />} iconBg="bg-primary-50" />
        </Link>
        <Link href="/queue" className="block w-[130px] sm:w-auto shrink-0 snap-start transition hover:scale-[1.01]">
          <Kpi title="Total Jobs" value={stats.total_jobs} sub={`${stats.completed_jobs} done`} icon={<Briefcase size={17} className="text-teal" />} iconBg="bg-teal-50" />
        </Link>
        <Link href="/queue" className="block w-[135px] sm:w-auto shrink-0 snap-start transition hover:scale-[1.01]">
          <Kpi
            title="Processing"
            value={stats.processing_jobs}
            sub="In queue / run"
            right={<Donut value={62} size={36} color="#0F8C7F" showLabel={false} />}
          />
        </Link>
        <Link href="/projects" className="block w-[130px] sm:w-auto shrink-0 snap-start transition hover:scale-[1.01]">
          <Kpi title="Completed" value={stats.completed_this_month} sub="This month" icon={<CheckCircle2 size={17} className="text-success" />} iconBg="bg-success-bg" />
        </Link>
        <Link href="/settings?tab=billing" className="block w-[145px] sm:w-auto shrink-0 snap-start transition hover:scale-[1.01]">
          <StorageKpi stats={stats} />
        </Link>
      </div>

      {/* Middle: Recent Job + System Status & Actions */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 sm:gap-5 min-w-0">
        <Card className="xl:col-span-2 p-2.5 sm:p-5">
          <div className="flex items-center justify-between gap-2 mb-2.5 sm:mb-4">
            <div className="flex items-center gap-1.5 min-w-0">
              <span className={cn("h-2 w-2 rounded-full shrink-0", hasRealJob ? "bg-teal" : "bg-muted")} />
              <h3 className="text-[14px] sm:text-[17px] font-semibold text-ink truncate">
                {hasRealJob ? `Recent Job: ${rj.job_id}` : "Recent Enhancement Job"}
              </h3>
            </div>
            {hasRealJob && <StatusBadge status={rj.status} />}
          </div>

          {!hasRealJob ? (
            <div className="rounded-xl border border-dashed border-line-strong bg-canvas/40 p-6 sm:p-10 text-center space-y-3">
              <div className="text-[15px] font-semibold text-ink">No enhancement jobs recorded for your account yet</div>
              <p className="text-[12.5px] text-muted max-w-md mx-auto">
                Submit a Sentinel-2 AOI job or upload a 4-band GeoTIFF to run real-time 4× super-resolution using{" "}
                <span className="font-mono text-ink-soft">{rj.model}</span>.
              </p>
              <div className="flex items-center justify-center gap-3 pt-1">
                <Link href="/new-job">
                  <Button className="h-9 px-4 text-[13px] gap-1.5">
                    <Plus size={15} /> Launch First Job
                  </Button>
                </Link>
                <Link href="/upload">
                  <Button variant="secondary" className="h-9 px-4 text-[13px] gap-1.5">
                    <UploadCloud size={15} /> Upload GeoTIFF
                  </Button>
                </Link>
              </div>
            </div>
          ) : (
            <>
              {/* 3 Satellite Images SIDE-BY-SIDE */}
              <div className="grid grid-cols-3 gap-1.5 sm:gap-3 items-stretch">
                <ImagePanel label="Sentinel-2 (LR)" chip={rj.lr_resolution}>
                  <SatelliteTile seed={rj.lr_image} variant="lr" className="h-full w-full" />
                </ImagePanel>
                <div className="flex items-center justify-center relative w-full">
                  <ArrowBubble className="hidden md:grid -left-3" />
                  <ImagePanelInner label="भू DRISTI (SR)" chip={rj.sr_resolution}>
                    <SatelliteTile seed={rj.sr_image} variant="sr" className="h-full w-full" />
                  </ImagePanelInner>
                  <ArrowBubble className="hidden md:grid -right-3" />
                </div>
                <ImagePanel label="Uncertainty" footer="Uncertainty" gradientFooter>
                  <HeatmapTile seed={rj.uncertainty_image} className="h-full w-full" />
                </ImagePanel>
              </div>

              {/* Compact metadata strip */}
              <div className="grid grid-cols-3 sm:grid-cols-5 gap-1.5 sm:gap-3 mt-2.5 sm:mt-5 pt-2 sm:pt-4 border-t border-line">
                <Meta icon={<Maximize2 size={13} />} label="Area" value={`${rj.area_km2} km²`} />
                <Meta icon={<MapPin size={13} />} label="Location" value={rj.location} />
                <Meta icon={<CalendarDays size={13} />} label="Acquired" value={rj.acquisition_date} />
                <Meta icon={<Box size={13} />} label="Model" value={rj.model} />
                <Meta icon={<TrendingUp size={13} />} label="Gain" value={rj.resolution_gain} />
              </div>

              <div className="mt-2.5 sm:mt-4 text-center">
                <Link href={`/comparison?job=${rj.job_id}`} className="inline-flex items-center gap-1 text-primary text-[12px] sm:text-[14px] font-medium hover:gap-2 transition-all">
                  Open in Comparison Viewer <ArrowRight size={14} />
                </Link>
              </div>
            </>
          )}
        </Card>

        {/* Right column: Status & Actions */}
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-1 gap-3 sm:gap-5">
          <Card className="p-2.5 sm:p-5">
            <div className="flex items-center justify-between gap-2 mb-2">
              <SectionTitle>System Status</SectionTitle>
              <Link
                href="/cluster"
                className="text-[10.5px] font-mono text-primary hover:underline truncate"
                title={sys.host?.hostname || "View all GPUs & Host Telemetry"}
              >
                {sys.host?.os_label || "Live Host"} · Cluster →
              </Link>
            </div>
            <div className="grid grid-cols-2 gap-1.5 sm:gap-3">
              <StatusTile
                title={sys.gpu_cluster.label || "Host CPU"}
                status={sys.gpu_cluster.detail || `${sys.gpu_cluster.utilization_pct}% · ${sys.gpu_cluster.health}`}
                statusColor="text-teal"
              >
                <Sparkline data={sys.gpu_cluster.trend} width={75} height={20} />
              </StatusTile>
              <StatusTile
                title="PC RAM"
                status={sys.storage.detail || `${sys.host?.ram_used_gb ?? 0} / ${sys.host?.ram_total_gb ?? 0} GB`}
                statusColor="text-ink-soft"
              >
                <Sparkline data={sys.storage.trend} width={75} height={20} color="#0F8C7F" />
              </StatusTile>
              <StatusTile
                title="PC Disk"
                status={`${stats.storage_used_pct ?? sys.storage.used_pct}% · ${Math.round(stats.storage_used_gb ?? 0)}/${Math.round(stats.storage_total_gb ?? 0)} GB`}
                statusColor={(stats.storage_used_pct ?? sys.storage.used_pct) > 90 ? "text-amber-600" : "text-ink-soft"}
                check={(stats.storage_used_pct ?? sys.storage.used_pct) <= 92}
              />
              <StatusTile
                title="API & Engine"
                status={`Nominal · ${sys.api_services?.latency_ms ?? 1}ms`}
                statusColor="text-teal"
                check
              />
            </div>
          </Card>

          <Card className="p-2.5 sm:p-5">
            <SectionTitle>Quick Actions</SectionTitle>
            <Link href="/new-job" className="block mb-1.5 sm:mb-3">
              <Button className="w-full h-9 sm:h-11 text-[12.5px] sm:text-[14px] gap-1.5">
                <Plus size={16} /> New Enhancement Job
              </Button>
            </Link>
            <div className="grid grid-cols-2 gap-1.5 sm:gap-3">
              <Link href="/upload" className="w-full">
                <Button variant="secondary" className="w-full h-8 sm:h-10 justify-center text-[11px] sm:text-[13px] px-1 gap-1">
                  <UploadCloud size={14} /> Upload AOI
                </Button>
              </Link>
              <Link href="/projects" className="w-full">
                <Button variant="secondary" className="w-full h-8 sm:h-10 justify-center text-[11px] sm:text-[13px] px-1 gap-1">
                  <FolderPlus size={14} /> New Project
                </Button>
              </Link>
            </div>
          </Card>
        </div>
      </div>

      {/* Bottom: Recent Job Mapping & Recent Jobs */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 sm:gap-5 min-w-0">
        <Card className="p-2.5 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2 sm:mb-4">
            <div className="flex items-center gap-2 min-w-0">
              <h3 className="text-[14px] sm:text-[17px] font-semibold text-ink">Recent Job Mapping</h3>
              {selectedMapJob && (
                <span className="rounded-md bg-primary-50 px-2 py-0.5 text-[11px] font-mono font-semibold text-primary truncate max-w-[170px]">
                  {selectedMapJob.job_id}
                </span>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {selectedMapJob && (
                <div className="inline-flex rounded-md border border-line bg-canvas/60 p-0.5 text-[10.5px] font-medium">
                  {(["sr", "lr", "unc"] as const).map((layerKey) => (
                    <button
                      key={layerKey}
                      type="button"
                      onClick={() => setMapLayer(layerKey)}
                      className={cn(
                        "px-2 py-0.5 rounded transition",
                        mapLayer === layerKey ? "bg-surface text-primary shadow-2xs font-semibold" : "text-muted hover:text-ink"
                      )}
                    >
                      {layerKey.toUpperCase()}
                    </button>
                  ))}
                </div>
              )}
              <span className="text-[11px] sm:text-[12px] text-muted truncate max-w-[130px]">
                {selectedMapJob ? selectedMapJob.project : selectedProject}
              </span>
            </div>
          </div>
          <MapCanvas
            seed={resolvedMapSeed}
            coordinate={selectedMapJob?.location || rj.location}
            className="h-[220px] sm:h-[340px]"
            scale={selectedMapJob?.area_km2 ? `${selectedMapJob.area_km2} km² AOI` : "20 km"}
            controls
            legend={
              <div className="rounded-md sm:rounded-lg bg-white/95 shadow-sm px-2 py-1.5 sm:px-3 sm:py-2 text-[10.5px] sm:text-[12px] space-y-1">
                {[
                  { key: "completed", label: "Completed", color: "#0F8C7F", count: statusCounts.completed },
                  { key: "processing", label: "Processing", color: "#0284C7", count: statusCounts.processing },
                  { key: "failed", label: "Failed", color: "#C64545", count: statusCounts.failed },
                  { key: "queued", label: "Queued", color: "#E0902B", count: statusCounts.queued },
                ].map((item) => {
                  const enabled = visibleStatuses[item.key];
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => toggleStatusLayer(item.key)}
                      className={cn(
                        "w-full flex items-center justify-between gap-2.5 text-left transition",
                        enabled ? "opacity-100" : "opacity-45 line-through"
                      )}
                      title={`Toggle ${item.label} overlay on map`}
                    >
                      <span className="flex items-center gap-1.5">
                        <span className="h-2.5 w-2.5 rounded-full shrink-0" style={{ background: item.color }} />
                        <span className="text-ink-soft font-medium">{item.label}</span>
                      </span>
                      <span className="text-[10px] font-mono text-muted">{item.count}</span>
                    </button>
                  );
                })}
              </div>
            }
            overlay={
              <ActivityPolygons
                features={aoi_features}
                selectedJobId={selectedMapJob?.job_id}
                visibleStatuses={visibleStatuses}
                onSelectJob={setSelectedMapJobId}
              />
            }
          />
        </Card>

        <Card className="p-2.5 sm:p-5">
          <div className="flex items-center justify-between mb-2.5 sm:mb-4">
            <div>
              <h3 className="text-[14px] sm:text-[17px] font-semibold">Recent Jobs</h3>
              {recent_jobs.length > 0 && (
                <p className="text-[11px] text-muted">Click any row to map its satellite image &amp; AOI overlay</p>
              )}
            </div>
            <Link href="/queue" className="inline-flex items-center gap-1 text-primary text-[12px] sm:text-[13.5px] font-medium">
              View All <ArrowRight size={13} />
            </Link>
          </div>
          <div className="overflow-x-auto no-scrollbar">
            <table className="w-full text-[12px] sm:text-[13.5px]">
              <thead>
                <tr className="text-left text-muted border-b border-line">
                  <th className="pb-2 font-medium">Job ID</th>
                  <th className="pb-2 font-medium">Project</th>
                  <th className="pb-2 font-medium">Status</th>
                  <th className="pb-2 font-medium text-right">Gain</th>
                </tr>
              </thead>
              <tbody>
                {recent_jobs.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-8 text-center text-muted text-[12.5px]">
                      No jobs in your workspace yet.
                    </td>
                  </tr>
                ) : (
                  recent_jobs.map((j) => {
                    const isSelected = selectedMapJob?.job_id === j.job_id;
                    return (
                      <tr
                        key={j.job_id}
                        onClick={() => setSelectedMapJobId(j.job_id)}
                        className={cn(
                          "border-b border-line last:border-0 cursor-pointer transition",
                          isSelected ? "bg-primary-50/70" : "hover:bg-canvas/50"
                        )}
                      >
                        <td className="py-2.5 px-1.5 font-medium text-ink whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={cn(
                                "h-2 w-2 rounded-full shrink-0",
                                isSelected ? "bg-primary" : "bg-transparent"
                              )}
                            />
                            <span className="font-mono text-[11.5px] sm:text-[13px] text-ink">{j.job_id}</span>
                          </div>
                        </td>
                        <td className="py-2.5 text-ink-soft truncate max-w-[130px]">{j.project}</td>
                        <td className="py-2.5"><StatusBadge status={j.status} plain /></td>
                        <td className="py-2.5 px-1 text-right whitespace-nowrap">
                          <span className="text-ink-soft mr-2">{j.resolution_gain}</span>
                          <Link
                            href={`/comparison?job=${encodeURIComponent(j.job_id)}`}
                            onClick={(e) => e.stopPropagation()}
                            className="inline-flex items-center text-primary hover:underline text-[11.5px] font-medium"
                            title="Open in Comparison Viewer"
                          >
                            Compare
                          </Link>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}

/* --------------------------------------------------------------- sub-parts */

function Kpi({
  title, value, sub, icon, iconBg, right,
}: {
  title: string; value: number | string; sub: string; icon?: React.ReactNode; iconBg?: string; right?: React.ReactNode;
}) {
  return (
    <Card className="p-2 sm:p-4 h-full">
      <div className="flex items-start justify-between gap-1">
        <div className="min-w-0 flex-1">
          <div className="text-[11px] sm:text-[13px] text-muted truncate">{title}</div>
          <div className="text-[18px] sm:text-[30px] font-semibold text-ink leading-tight mt-0.5 sm:mt-1">{value}</div>
          <div className="text-[10px] sm:text-[12.5px] text-primary mt-0.5 truncate">{sub}</div>
        </div>
        {right ?? (icon && <div className={cn("h-7 w-7 sm:h-11 sm:w-11 rounded-md sm:rounded-xl grid place-items-center shrink-0", iconBg)}>{icon}</div>)}
      </div>
    </Card>
  );
}

function StorageKpi({ stats }: { stats: any }) {
  const usedGb = stats.storage_used_gb ?? Math.round((stats.storage_used_tb || 0) * 1024);
  const totalGb = stats.storage_total_gb ?? Math.round((stats.storage_total_tb || 0.2) * 1024);
  const usedPct = stats.storage_used_pct ?? Math.min(100, Math.round((usedGb / Math.max(1, totalGb)) * 100));
  const usedDisplay = usedGb >= 1000 ? `${(usedGb / 1024).toFixed(2)} TB` : `${usedGb.toFixed(1)} GB`;
  const totalDisplay = totalGb >= 1000 ? `${(totalGb / 1024).toFixed(2)} TB` : `${totalGb.toFixed(0)} GB`;
  const drivesHint = Array.isArray(stats.drives)
    ? stats.drives.map((d: any) => `${d.drive} ${d.used_gb}/${d.total_gb} GB`).join(" · ")
    : "Live PC Storage";

  return (
    <Card className="p-2 sm:p-4 h-full">
      <div className="flex items-start justify-between gap-1" title={drivesHint}>
        <div className="min-w-0 flex-1">
          <div className="text-[11px] sm:text-[13px] text-muted truncate">PC Storage</div>
          <div className="text-[18px] sm:text-[26px] font-semibold text-ink leading-tight mt-0.5 sm:mt-1">{usedDisplay}</div>
          <div className="text-[10px] sm:text-[12px] text-muted mt-0.5 truncate">of {totalDisplay} ({usedPct}%)</div>
        </div>
        <div className="h-7 w-7 sm:h-11 sm:w-11 rounded-md sm:rounded-xl bg-canvas grid place-items-center shrink-0">
          <Database size={15} className="text-ink-soft sm:hidden" />
          <Database size={22} className="text-ink-soft hidden sm:block" />
        </div>
      </div>
      <ProgressBar value={usedPct} tone={usedPct > 90 ? "primary" : "teal"} className="mt-1.5 sm:mt-3" />
    </Card>
  );
}

function ImagePanel({ label, chip, footer, gradientFooter, children }: { label: string; chip?: string; footer?: string; gradientFooter?: boolean; children: React.ReactNode }) {
  return (
    <div>
      <div className="text-[10px] sm:text-[12.5px] text-ink-soft mb-1 text-center truncate font-medium">{label}</div>
      <div className="relative rounded-md sm:rounded-lg overflow-hidden aspect-square bg-[#3a3a2c]">
        {children}
        {chip && <span className="absolute left-1 bottom-1 sm:left-2 sm:bottom-2 rounded bg-black/70 px-1 sm:px-2 py-0.5 sm:py-1 text-[9px] sm:text-[11px] font-medium text-white">{chip}</span>}
        {footer && (
          <div className="absolute inset-x-0 bottom-0">
            {gradientFooter && <div className="h-1.5 sm:h-2 bg-gradient-to-r from-[#000004] via-[#cf4446] to-[#fcffa4]" />}
            <div className="px-1.5 py-0.5 sm:px-2 sm:py-1 text-[9px] sm:text-[11px] text-white/90 bg-black/50 truncate">{footer}</div>
          </div>
        )}
      </div>
    </div>
  );
}

function ImagePanelInner({ label, chip, children }: { label: string; chip?: string; children: React.ReactNode }) {
  return (
    <div className="w-full">
      <div className="text-[10px] sm:text-[12.5px] text-ink-soft mb-1 text-center truncate font-medium">{label}</div>
      <div className="relative rounded-md sm:rounded-lg overflow-hidden aspect-square bg-[#3a3a2c]">
        {children}
        {chip && <span className="absolute left-1 bottom-1 sm:left-2 sm:bottom-2 rounded bg-black/70 px-1 sm:px-2 py-0.5 sm:py-1 text-[9px] sm:text-[11px] font-medium text-white">{chip}</span>}
      </div>
    </div>
  );
}

function ArrowBubble({ className }: { className?: string }) {
  return (
    <div className={cn("absolute z-10 top-1/2 -translate-y-1/2 h-8 w-8 rounded-full bg-primary text-white grid place-items-center shadow-md", className)}>
      <ChevronRight size={18} />
    </div>
  );
}

function Meta({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="flex items-center sm:items-start gap-1 sm:gap-2">
      <span className="text-muted shrink-0 mt-0 sm:mt-0.5">{icon}</span>
      <div className="min-w-0">
        <div className="text-[10px] sm:text-[11.5px] text-muted truncate">{label}</div>
        <div className="text-[11.5px] sm:text-[13px] font-medium text-ink truncate">{value}</div>
      </div>
    </div>
  );
}

function StatusTile({ title, status, statusColor, check, children }: { title: string; status: string; statusColor: string; check?: boolean; children?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-line p-2 sm:p-3">
      <div className="flex items-center justify-between gap-1">
        <div className="text-[11.5px] sm:text-[13px] font-medium text-ink truncate">{title}</div>
        {check && <CheckCircle2 size={14} className="text-teal shrink-0" />}
      </div>
      <div className={cn("text-[11px] sm:text-[12.5px] mt-0.5 truncate", statusColor)}>{status}</div>
      {children && <div className="mt-1">{children}</div>}
    </div>
  );
}

function normalizeMapStatus(status: string): "completed" | "processing" | "failed" | "queued" {
  const s = (status || "").toLowerCase();
  if (s === "completed" || s === "done") return "completed";
  if (s === "failed") return "failed";
  if (["processing", "preprocessing", "inference", "postprocessing", "validation"].includes(s)) return "processing";
  return "queued";
}

function ActivityPolygons({
  features = [],
  selectedJobId,
  visibleStatuses = { completed: true, processing: true, failed: true, queued: true },
  onSelectJob,
}: {
  features?: Array<{ job_id: string; project?: string; status: string; aoi_coordinates: number[][] }>;
  selectedJobId?: string;
  visibleStatuses?: Record<string, boolean>;
  onSelectJob?: (jobId: string) => void;
}) {
  if (!features.length) return null;

  const visibleFeatures = features.filter((f) => visibleStatuses[normalizeMapStatus(f.status)] !== false);
  const colorMap: Record<string, string> = {
    completed: "#0F8C7F",
    processing: "#0284C7",
    failed: "#C64545",
    queued: "#E0902B",
  };

  // Compute bounding box around selected job (or all visible jobs) for clean spatial alignment
  const selectedFeat = visibleFeatures.find((f) => f.job_id === selectedJobId);
  const allPts = visibleFeatures.flatMap((f) => f.aoi_coordinates || []);
  const lats = allPts.map((c) => c[0]).filter((v) => Number.isFinite(v));
  const lngs = allPts.map((c) => c[1]).filter((v) => Number.isFinite(v));
  const globalMinLat = lats.length ? Math.min(...lats) : 34.0;
  const globalMaxLat = lats.length ? Math.max(...lats) : 34.5;
  const globalMinLng = lngs.length ? Math.min(...lngs) : 77.0;
  const globalMaxLng = lngs.length ? Math.max(...lngs) : 78.0;
  const latSpan = Math.max(0.05, globalMaxLat - globalMinLat);
  const lngSpan = Math.max(0.05, globalMaxLng - globalMinLng);

  const polys = visibleFeatures.map((f, idx) => {
    const normStatus = normalizeMapStatus(f.status);
    const color = colorMap[normStatus] || "#E0902B";
    const isSelected = f.job_id === selectedJobId;
    const coords = f.aoi_coordinates || [];

    if (coords.length >= 3) {
      // If a single job is selected & only 1 span or identical AOI, spread cleanly without losing selected focus
      const centerShiftX = latSpan <= 0.06 && lngSpan <= 0.06 && !isSelected ? ((idx % 4) - 1.5) * 14 : 0;
      const centerShiftY = latSpan <= 0.06 && lngSpan <= 0.06 && !isSelected ? (Math.floor(idx / 4) - 0.5) * 16 : 0;

      const projected = coords.map(([lat, lng]) => {
        const x = 18 + ((lng - globalMinLng) / lngSpan) * 64 + centerShiftX;
        const y = 20 + (1 - (lat - globalMinLat) / latSpan) * 60 + centerShiftY;
        return [Math.max(4, Math.min(96, x)), Math.max(6, Math.min(94, y))];
      });
      const cx = projected.reduce((a, p) => a + p[0], 0) / projected.length;
      const cy = projected.reduce((a, p) => a + p[1], 0) / projected.length;
      return {
        job_id: f.job_id,
        statusLabel: normStatus,
        pts: projected.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" "),
        cx,
        cy,
        c: color,
        isSelected,
      };
    }

    const cx = 25 + (idx % 4) * 16;
    const cy = 32 + Math.floor(idx / 4) * 20;
    return {
      job_id: f.job_id,
      statusLabel: normStatus,
      pts: `${cx - 5},${cy - 5} ${cx + 5},${cy - 5} ${cx + 5},${cy + 5} ${cx - 5},${cy + 5}`,
      cx,
      cy,
      c: color,
      isSelected,
    };
  });

  // Render unselected overlays first, selected overlay cleanly on top
  polys.sort((a, b) => Number(a.isSelected) - Number(b.isSelected));

  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 z-10 h-full w-full">
      {polys.map((p) => (
        <g
          key={p.job_id}
          onClick={(e) => {
            e.stopPropagation();
            onSelectJob?.(p.job_id);
          }}
          className="cursor-pointer"
        >
          <polygon
            points={p.pts}
            fill={p.c}
            fillOpacity={p.isSelected ? 0.34 : 0.2}
            stroke={p.isSelected ? "#FFFFFF" : p.c}
            strokeWidth={p.isSelected ? 1.2 : 0.7}
          />
          {p.isSelected && (
            <polygon
              points={p.pts}
              fill="none"
              stroke={p.c}
              strokeWidth={0.75}
              strokeDasharray="2 1"
            />
          )}
          <circle cx={p.cx} cy={p.cy} r={p.isSelected ? 1.8 : 1.2} fill={p.c} stroke="#FFFFFF" strokeWidth={0.5} />
          <text
            x={p.cx}
            y={Math.max(8, p.cy - 2.6)}
            textAnchor="middle"
            fill="#FFFFFF"
            fontSize={p.isSelected ? "3.2" : "2.4"}
            fontWeight={p.isSelected ? "700" : "500"}
            style={{ paintOrder: "stroke", stroke: "rgba(0,0,0,0.75)", strokeWidth: "0.7px" }}
          >
            {selectedFeat && p.isSelected ? `${p.job_id.slice(0, 16)} (${p.statusLabel})` : p.job_id.slice(-4)}
          </text>
        </g>
      ))}
    </svg>
  );
}
