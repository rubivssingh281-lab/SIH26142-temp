"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Cpu,
  Zap,
  Activity,
  ArrowLeft,
  RefreshCw,
  Sliders,
  Flame,
  Gauge,
  CheckCircle2,
  HardDrive,
  ShieldCheck,
  Server,
  Terminal,
  RotateCcw,
  Fan,
  CircuitBoard,
} from "lucide-react";
import { api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { LoadingState, ErrorState } from "@/components/ui/PageState";
import { toast } from "@/components/ui/Toast";
import { Card, ProgressBar } from "@/components/ui/Primitives";
import type { PhysicalGpu } from "@/lib/types";
import { cn } from "@/lib/utils";

interface WorkerNode {
  id: string;
  name: string;
  role?: string;
  model: string;
  gpu?: string;
  status: "active" | "standby" | "throttled";
  vramUsed: number;
  vramTotal: number;
  utilization: number;
  temperature: number | null;
  powerWatts: number | null;
  powerMax: number | null;
  fanSpeedPct: number | null;
  fanLabel?: string;
  currentTask: string;
  assignedProject: string;
}

export default function ClusterPage() {
  const { data, error, loading, refetch } = useFetch(() => api.cluster.status(false), []);
  const [gpus, setGpus] = useState<PhysicalGpu[]>([]);
  const [nodes, setNodes] = useState<WorkerNode[]>([]);
  const [summary, setSummary] = useState<Record<string, any>>({});
  const [isRebalancing, setIsRebalancing] = useState(false);
  const [isFlushing, setIsFlushing] = useState(false);
  const [isProbing, setIsProbing] = useState(false);
  const [restartingId, setRestartingId] = useState<string | null>(null);
  const [selectedGpu, setSelectedGpu] = useState<string>("gpu-0");
  const [selectedNode, setSelectedNode] = useState<string>("node-01");

  const handleForceProbe = async () => {
    setIsProbing(true);
    try {
      const res = await api.cluster.status(true);
      if (Array.isArray(res?.gpus)) setGpus(res.gpus);
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as WorkerNode[]);
      if (res?.summary) setSummary(res.summary);
      toast("Hardware telemetry refreshed from host probes.", "success");
    } catch (err: any) {
      toast(err?.message || "Failed to refresh host probes", "error");
    } finally {
      setIsProbing(false);
    }
  };

  useEffect(() => {
    if (Array.isArray(data?.gpus)) setGpus(data.gpus);
    if (Array.isArray(data?.nodes)) setNodes(data.nodes as WorkerNode[]);
    if (data?.summary) setSummary(data.summary);
  }, [data]);

  useEffect(() => {
    const timer = setInterval(() => {
      refetch();
    }, 3000);
    return () => clearInterval(timer);
  }, [refetch]);

  if (loading && gpus.length === 0 && nodes.length === 0) return <div className="p-6"><LoadingState /></div>;
  if (error && gpus.length === 0 && nodes.length === 0) return <div className="p-6"><ErrorState error={error} /></div>;

  const avgUtil = gpus.length
    ? Math.max(...gpus.map((g) => g.utilization_pct), Number(summary.cpu_pct ?? 0))
    : (nodes.length ? Math.round(nodes.reduce((acc, n) => acc + n.utilization, 0) / nodes.length) : 0);

  const handleRebalance = async () => {
    setIsRebalancing(true);
    toast("Rebalancing queued & active jobs across compute devices…", "loading");
    try {
      const res = await api.cluster.rebalance();
      if (Array.isArray(res?.gpus)) setGpus(res.gpus);
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as WorkerNode[]);
      if (res?.summary) setSummary(res.summary);
      window.dispatchEvent(new Event("bhudristi-notifications-updated"));
      toast(res?.message || "Cluster workload rebalanced!", "success");
    } catch (err: any) {
      toast(err?.message || "Failed to rebalance cluster queues", "error");
    } finally {
      setIsRebalancing(false);
    }
  };

  const handleFlushCache = async () => {
    setIsFlushing(true);
    toast("Flushing backend GC & tensor caches…", "loading");
    try {
      const res = await api.cluster.flush();
      if (Array.isArray(res?.gpus)) setGpus(res.gpus);
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as WorkerNode[]);
      if (res?.summary) setSummary(res.summary);
      window.dispatchEvent(new Event("bhudristi-notifications-updated"));
      toast(res?.message || "Worker tensor cache flushed!", "success");
    } catch (err: any) {
      toast(err?.message || "Failed to flush cluster cache", "error");
    } finally {
      setIsFlushing(false);
    }
  };

  const handleRestartNode = async (id: string, name: string) => {
    setRestartingId(id);
    toast(`Re-initializing compute worker ${name}…`, "info");
    try {
      const res = await api.cluster.restartNode(id);
      if (Array.isArray(res?.gpus)) setGpus(res.gpus);
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as WorkerNode[]);
      if (res?.summary) setSummary(res.summary);
      window.dispatchEvent(new Event("bhudristi-notifications-updated"));
      toast(res?.message || `${name} restarted and verified.`, "success");
    } catch (err: any) {
      toast(err?.message || `Failed to restart ${name}`, "error");
    } finally {
      setRestartingId(null);
    }
  };

  return (
    <div className="p-2.5 sm:p-3 space-y-3 sm:space-y-4 min-w-0 w-full">
      {/* Top breadcrumb & action bar */}
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between border-b border-line pb-3 sm:pb-4">
        <div>
          <div className="flex items-center gap-1.5 text-[11px] sm:text-[12px] text-muted mb-0.5 sm:mb-1">
            <Link href="/queue" className="inline-flex items-center gap-1 text-primary hover:underline">
              <ArrowLeft size={12} /> Queue
            </Link>
            <span>/</span>
            <span>Host Hardware &amp; Multi-GPU Cluster</span>
          </div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-[18px] sm:text-[26px] font-semibold text-ink flex items-center gap-2 sm:gap-3">
              <Server className="text-primary shrink-0" size={20} />
              System GPUs &amp; Inference Cluster
            </h1>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-success-bg text-success border border-success/25 px-2.5 py-0.5 text-[11px] font-semibold">
              <span className="relative flex h-2 w-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-600" />
              </span>
              Live · 3s Sensors
            </span>
          </div>
          <p className="text-[11.5px] sm:text-[13px] text-muted mt-0.5">
            Live telemetry across all physical GPUs (Dedicated &amp; Integrated) on {summary.hostname || "Host"} ({summary.environment?.label || summary.os_label || "Runtime"})
          </p>
        </div>

        <div className="grid grid-cols-3 sm:flex sm:items-center gap-2">
          <button
            type="button"
            onClick={handleForceProbe}
            disabled={isProbing}
            className="inline-flex items-center justify-center gap-1 h-8 sm:h-10 px-2 sm:px-3 rounded-lg border border-line bg-surface text-[11px] sm:text-[12.5px] font-medium text-ink hover:bg-canvas transition cursor-pointer disabled:opacity-60"
          >
            <RefreshCw size={13} className={cn((loading || isProbing) && "animate-spin text-primary")} />
            <span>{isProbing ? "Probing…" : "Refresh"}</span>
          </button>
          <button
            type="button"
            onClick={handleFlushCache}
            disabled={isFlushing}
            className="inline-flex items-center justify-center gap-1 h-8 sm:h-10 px-2 sm:px-3.5 rounded-lg border border-line bg-surface text-[11px] sm:text-[12.5px] font-medium text-ink hover:bg-canvas transition disabled:opacity-60 cursor-pointer"
          >
            <RotateCcw size={13} />
            {isFlushing ? "Flushing…" : "Flush VRAM"}
          </button>
          <button
            type="button"
            onClick={handleRebalance}
            disabled={isRebalancing}
            className="inline-flex items-center justify-center gap-1.5 h-8 sm:h-10 px-2.5 sm:px-4 rounded-lg bg-primary text-white text-[11px] sm:text-[12.5px] font-semibold hover:bg-primary-hover shadow-sm transition disabled:opacity-60 cursor-pointer"
          >
            <Sliders size={14} />
            {isRebalancing ? "Rebalancing…" : "Rebalance"}
          </button>
        </div>
      </div>

      {/* Aggregate Overview KPI Banner */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 sm:gap-4">
        <Card className="p-3 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <CircuitBoard size={14} className="text-primary shrink-0" /> System GPUs &amp; Cores
          </div>
          <div className="text-[20px] sm:text-[26px] font-bold text-ink mt-0.5 sm:mt-1">
            {summary.gpu_count ?? gpus.length} GPUs <span className="text-[13px] sm:text-[15px] text-muted font-normal">· {summary.cpu_cores ?? 4}c</span>
          </div>
          <div className="text-[10.5px] sm:text-[11.5px] text-success font-medium mt-0.5 flex items-center gap-1 truncate">
            <CheckCircle2 size={12} /> {summary.dedicated_gpu_count ?? 0} Dedicated · {summary.integrated_gpu_count ?? 0} Integrated
          </div>
        </Card>

        <Card className="p-3 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <Activity size={14} className="text-[#0F8C7F] shrink-0" /> Host Peak Load
          </div>
          <div className="text-[20px] sm:text-[26px] font-bold text-ink mt-0.5 sm:mt-1">
            {avgUtil}% <span className="text-[13px] sm:text-[15px] text-muted font-normal">· CPU {summary.cpu_pct ?? 0}%</span>
          </div>
          <div className="text-[10.5px] sm:text-[11.5px] text-muted mt-0.5 truncate">
            {summary.active_jobs ?? 0} Active Jobs · {String(summary.active_backend || "geosrnet").toUpperCase()}
          </div>
        </Card>

        <Card className="p-3 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <HardDrive size={14} className="text-amber-600 shrink-0" /> Dedicated VRAM &amp; RAM
          </div>
          <div className="text-[20px] sm:text-[26px] font-bold text-ink mt-0.5 sm:mt-1">
            {Number(summary.used_vram_gb ?? 0).toFixed(2)} <span className="text-[13px] sm:text-[15px] text-muted font-normal">/ {Number(summary.total_vram_gb ?? 0).toFixed(1)} GB</span>
          </div>
          <div className="text-[10.5px] sm:text-[11.5px] text-muted mt-0.5 truncate">
            System RAM: {Number(summary.ram_used_gb ?? 0).toFixed(1)} / {Number(summary.ram_total_gb ?? 0).toFixed(0)} GB ({summary.ram_pct ?? 0}%)
          </div>
        </Card>

        <Card className="p-3 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <Flame size={14} className="text-orange-500 shrink-0" /> Thermal &amp; Power Draw
          </div>
          <div className="text-[20px] sm:text-[26px] font-bold text-ink mt-0.5 sm:mt-1">
            {summary.max_gpu_temp_c ?? summary.acpi_temp_c ?? "—"}°C
            {summary.total_gpu_power_w != null && (
              <span className="text-[13px] sm:text-[15px] text-muted font-normal"> · {summary.total_gpu_power_w}W</span>
            )}
          </div>
          <div className="text-[10.5px] sm:text-[11.5px] text-success font-medium mt-0.5 flex items-center gap-1 truncate">
            <ShieldCheck size={12} /> {summary.completed_jobs ?? 0} / {summary.total_jobs ?? 0} User Jobs Done
          </div>
        </Card>
      </div>

      {/* Physical System GPUs — Dedicated + Integrated */}
      <div>
        <div className="flex items-center justify-between mb-2.5 flex-wrap gap-2">
          <h2 className="text-[14px] sm:text-[16px] font-semibold text-ink flex items-center gap-2">
            <CircuitBoard size={17} className="text-primary" />
            Physical System GPUs — Dedicated &amp; Integrated ({gpus.length})
          </h2>
          <div className="flex items-center gap-2 flex-wrap">
            {Array.isArray(summary.probe_sources) && summary.probe_sources.length > 0 && (
              <span className="text-[10.5px] text-teal-600 bg-teal-50 border border-teal/20 px-2 py-0.5 rounded font-mono">
                Probes: {summary.probe_sources.join(", ")}
              </span>
            )}
            <span className="text-[11px] sm:text-[12px] text-muted font-mono">
              PyTorch {summary.torch_version || "cpu"} · CUDA: {summary.cuda_available ? "Active" : "CPU Fallback"}
            </span>
          </div>
        </div>

        {gpus.length === 0 ? (
          <Card className="p-5 border border-line bg-surface space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center gap-3">
                <div className="h-11 w-11 rounded-xl bg-teal-50 text-teal-600 grid place-items-center shrink-0">
                  <Cpu size={22} />
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-[15px] font-semibold text-ink">
                      {summary.environment?.label || summary.os_label || "Host CPU Compute Runtime"}
                    </span>
                    <span className="rounded px-2 py-0.5 text-[10px] font-bold uppercase bg-amber-50 text-amber-700 border border-amber-200">
                      CPU-Only Instance
                    </span>
                  </div>
                  <p className="text-[12px] text-muted mt-0.5">
                    {summary.probe_note || "No dedicated or integrated PCIe GPU detected in this host environment."}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={handleForceProbe}
                disabled={isProbing}
                className="h-9 px-3.5 rounded-lg border border-line bg-canvas hover:bg-primary-50 text-ink text-[12px] font-medium transition cursor-pointer shrink-0"
              >
                {isProbing ? "Scanning Hardware…" : "Re-scan Host Hardware"}
              </button>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-line text-[12px]">
              <div className="rounded-lg bg-canvas p-2.5">
                <div className="text-[10.5px] text-muted">Host / Provider</div>
                <div className="font-semibold text-ink truncate">{summary.environment?.provider || summary.hostname || "Server"}</div>
              </div>
              <div className="rounded-lg bg-canvas p-2.5">
                <div className="text-[10.5px] text-muted">vCPU Allocation</div>
                <div className="font-semibold text-ink font-mono">{summary.vcpu_limit ?? summary.cpu_cores ?? 1} vCPU · {summary.cpu_pct ?? 0}%</div>
              </div>
              <div className="rounded-lg bg-canvas p-2.5">
                <div className="text-[10.5px] text-muted">Container / Host RAM</div>
                <div className="font-semibold text-ink font-mono">{summary.ram_used_gb ?? 0} / {summary.ram_total_gb ?? 0} GB</div>
              </div>
              <div className="rounded-lg bg-canvas p-2.5">
                <div className="text-[10.5px] text-muted">Thermal / Arch</div>
                <div className="font-semibold text-ink font-mono">
                  {summary.acpi_temp_c != null ? `${summary.acpi_temp_c}°C` : (summary.environment?.arch || "x86_64")}
                </div>
              </div>
            </div>
          </Card>
        ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 sm:gap-4">
          {gpus.map((g) => {
            const vramPct = Math.min(100, Math.round((g.vram_used_mb / Math.max(1, g.vram_total_mb)) * 100));
            const sharedPct = Math.min(100, Math.round((g.shared_used_mb / Math.max(1, g.shared_total_mb)) * 100));
            const isDedicated = g.gpu_type === "dedicated";
            const engineEntries = Object.entries(g.active_engines || {});

            return (
              <Card
                key={g.id}
                onClick={() => setSelectedGpu(g.id)}
                className={cn(
                  "p-4 sm:p-5 transition border bg-surface cursor-pointer",
                  selectedGpu === g.id ? "border-primary shadow-md" : "border-line hover:border-line-strong"
                )}
              >
                {/* Header */}
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-start gap-3 min-w-0">
                    <div
                      className={cn(
                        "h-11 w-11 rounded-xl grid place-items-center shrink-0",
                        isDedicated ? "bg-primary-50 text-primary" : "bg-teal-50 text-teal-600"
                      )}
                    >
                      <Cpu size={22} />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-[14px] sm:text-[15.5px] font-semibold text-ink truncate">{g.name}</span>
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide",
                            isDedicated
                              ? "bg-primary-50 text-primary border border-primary/25"
                              : "bg-teal-50 text-teal-600 border border-teal/25"
                          )}
                        >
                          {isDedicated ? "Dedicated dGPU" : "Integrated iGPU"}
                        </span>
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 text-[10px] font-bold uppercase",
                            g.status === "active"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-amber-50 text-amber-700 border border-amber-200"
                          )}
                        >
                          {g.status}
                        </span>
                        {g.pstate && (
                          <span className="rounded px-1.5 py-0.5 text-[10px] font-mono font-semibold bg-canvas border border-line text-muted">
                            {g.pstate}
                          </span>
                        )}
                      </div>
                      <div className="text-[11.5px] text-muted mt-0.5">
                        {g.vendor} · Driver {g.driver_version || "OS"} · {g.compute_role}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Bars: Utilization + Dedicated VRAM + Shared System Memory */}
                <div className="mt-4 pt-3 border-t border-line space-y-3">
                  <div>
                    <div className="flex items-center justify-between text-[12px] mb-1">
                      <span className="text-muted">GPU Engine Utilization</span>
                      <span className="font-mono font-semibold text-ink">{g.utilization_pct}%</span>
                    </div>
                    <ProgressBar value={g.utilization_pct} tone={g.utilization_pct > 80 ? "primary" : "teal"} />
                    {engineEntries.length > 0 && (
                      <div className="flex items-center gap-1.5 flex-wrap mt-1.5">
                        {engineEntries.map(([eng, val]) => (
                          <span key={eng} className="rounded bg-canvas border border-line px-1.5 py-0.5 text-[10px] font-mono text-ink-soft">
                            {eng}: {val}%
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div>
                    <div className="flex items-center justify-between text-[12px] mb-1">
                      <span className="text-muted">Dedicated VRAM</span>
                      <span className="font-mono font-semibold text-ink">
                        {Math.round(g.vram_used_mb)} / {Math.round(g.vram_total_mb)} MB ({g.vram_used_gb} / {g.vram_total_gb} GB · {vramPct}%)
                      </span>
                    </div>
                    <ProgressBar value={vramPct} tone={vramPct > 80 ? "primary" : "teal"} />
                  </div>

                  {g.shared_total_mb > 0 && (
                    <div>
                      <div className="flex items-center justify-between text-[11.5px] mb-1">
                        <span className="text-muted">Shared System GPU Memory</span>
                        <span className="font-mono font-medium text-ink-soft">
                          {Math.round(g.shared_used_mb)} / {Math.round(g.shared_total_mb)} MB ({sharedPct}%)
                        </span>
                      </div>
                      <ProgressBar value={sharedPct} tone="warning" />
                    </div>
                  )}

                  {/* Live 4-Sensor Telemetry Tiles: Temp, Power, Fan Speed, Clocks */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
                    <div className="rounded-lg bg-canvas border border-line/60 p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10.5px]">
                        <Flame size={12} className="text-orange-500 shrink-0" /> Temperature
                      </div>
                      <div className="text-[14px] font-bold text-ink mt-0.5 font-mono">
                        {g.temperature_c != null ? `${g.temperature_c}°C` : "—"}
                      </div>
                      <div className="text-[10px] text-muted truncate">Silicon sensor</div>
                    </div>

                    <div className="rounded-lg bg-canvas border border-line/60 p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10.5px]">
                        <Zap size={12} className="text-amber-500 shrink-0" /> Power Draw
                      </div>
                      <div className="text-[14px] font-bold text-ink mt-0.5 font-mono">
                        {g.power_draw_w != null ? `${g.power_draw_w}W` : "—"}
                      </div>
                      <div className="text-[10px] text-muted truncate">
                        {g.power_limit_w != null ? `Limit: ${g.power_limit_w}W` : "APU package"}
                      </div>
                    </div>

                    <div className="rounded-lg bg-canvas border border-line/60 p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10.5px]">
                        <Fan size={12} className="text-blue-500 shrink-0" /> Fan Speed
                      </div>
                      <div className="text-[13px] font-bold text-ink mt-0.5 font-mono truncate" title={g.fan_label || ""}>
                        {g.fan_speed_pct != null
                          ? `${g.fan_speed_pct}%`
                          : g.fan_rpm != null
                          ? `${g.fan_rpm} RPM`
                          : g.fan_label || "EC Auto"}
                      </div>
                      <div className="text-[10px] text-muted truncate">
                        {g.fan_speed_pct != null || g.fan_rpm != null ? "Hardware tach" : "Firmware EC"}
                      </div>
                    </div>

                    <div className="rounded-lg bg-canvas border border-line/60 p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10.5px]">
                        <Gauge size={12} className="text-teal-600 shrink-0" /> Clocks
                      </div>
                      <div className="text-[13.5px] font-bold text-ink mt-0.5 font-mono truncate">
                        {g.clock_graphics_mhz != null ? `${g.clock_graphics_mhz} MHz` : "—"}
                      </div>
                      <div className="text-[10px] text-muted truncate font-mono">
                        {g.clock_memory_mhz != null ? `Mem ${g.clock_memory_mhz} MHz` : "Dynamic boost"}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Bus / Telemetry / Assigned Task Footer */}
                <div className="mt-3 pt-2.5 border-t border-line/80 flex flex-col gap-1 text-[11px]">
                  <div className="flex items-center justify-between gap-2 text-muted font-mono flex-wrap">
                    <span className="truncate">PCI: {g.pci_bus_id || g.device_id || "Host Bus"}</span>
                    <span className="truncate">LUID: {g.luid || "—"}</span>
                    <span className="text-teal-600 font-semibold">{g.telemetry_source}</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-ink pt-0.5">
                    <Terminal size={12} className="text-primary shrink-0" />
                    <span className="font-medium truncate">{g.current_task || "Ready"}</span>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
        )}
      </div>

      {/* Pipeline Worker Nodes Grid */}
      <div>
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-[14px] sm:text-[16px] font-semibold text-ink flex items-center gap-1.5">
            <Server size={16} className="text-primary" />
            Inference &amp; Processing Workers ({nodes.length})
          </h2>
          <span className="text-[11px] sm:text-[12px] text-muted">Host-bound workers</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 sm:gap-4">
          {nodes.map((n) => {
            const vramPct = Math.min(100, Math.round((n.vramUsed / Math.max(0.1, n.vramTotal)) * 100));
            return (
              <Card
                key={n.id}
                className={cn(
                  "p-3 sm:p-4 transition border cursor-pointer",
                  selectedNode === n.id ? "border-primary shadow-md" : "border-line hover:border-line-strong"
                )}
                onClick={() => setSelectedNode(n.id)}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="text-[13.5px] font-semibold text-ink">{n.name}</span>
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 text-[9.5px] font-bold uppercase",
                          n.status === "active"
                            ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                            : "bg-amber-50 text-amber-700 border border-amber-200"
                        )}
                      >
                        {n.status}
                      </span>
                    </div>
                    <div className="text-[11px] text-muted truncate mt-0.5">{n.model}</div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      handleRestartNode(n.id, n.name);
                    }}
                    disabled={restartingId === n.id}
                    title="Restart compute worker"
                    className="h-7 w-7 rounded-lg border border-line text-muted hover:text-ink hover:bg-canvas grid place-items-center transition shrink-0 disabled:opacity-50 cursor-pointer"
                  >
                    <RefreshCw size={13} className={cn(restartingId === n.id && "animate-spin")} />
                  </button>
                </div>

                <div className="mt-3 space-y-2 pt-2.5 border-t border-line">
                  <div>
                    <div className="flex justify-between text-[11px] mb-1">
                      <span className="text-muted">Worker Load</span>
                      <span className="font-semibold text-ink font-mono">{n.utilization}%</span>
                    </div>
                    <ProgressBar value={n.utilization} tone={n.utilization > 85 ? "primary" : "teal"} />
                  </div>
                  <div>
                    <div className="flex justify-between text-[11px] mb-1">
                      <span className="text-muted">Memory Pool</span>
                      <span className="font-semibold text-ink font-mono">
                        {n.vramUsed} / {n.vramTotal} GB ({vramPct}%)
                      </span>
                    </div>
                    <ProgressBar value={vramPct} tone={vramPct > 80 ? "primary" : "teal"} />
                  </div>
                  <div className="grid grid-cols-3 gap-1.5 pt-1 text-[10.5px]">
                    <div className="rounded bg-canvas p-1.5">
                      <div className="text-muted">Temp</div>
                      <div className="font-semibold text-ink font-mono">{n.temperature != null ? `${n.temperature}°C` : "—"}</div>
                    </div>
                    <div className="rounded bg-canvas p-1.5">
                      <div className="text-muted">Power</div>
                      <div className="font-semibold text-ink font-mono">{n.powerWatts != null ? `${n.powerWatts}W` : "Host"}</div>
                    </div>
                    <div className="rounded bg-canvas p-1.5">
                      <div className="text-muted">Fan</div>
                      <div className="font-semibold text-ink font-mono truncate">
                        {n.fanSpeedPct != null ? `${n.fanSpeedPct}%` : (n.fanLabel || "EC")}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="mt-2.5 pt-2 border-t border-line/80 text-[11px]">
                  <span className="font-medium text-ink truncate block">{n.currentTask}</span>
                  <span className="text-[10.5px] text-muted truncate block">{n.assignedProject}</span>
                </div>
              </Card>
            );
          })}
        </div>
      </div>

      {/* Live Host Runtime Console */}
      <Card className="p-5">
        <h3 className="text-[16px] font-semibold text-ink mb-3 flex items-center gap-2">
          <Terminal size={17} className="text-primary" />
          Live PyTorch &amp; Host Hardware Telemetry
        </h3>
        <div className="rounded-lg bg-[#0E1626] p-4 text-[#A7ADB3] font-mono text-[12px] space-y-1 overflow-x-auto">
          <div className="text-emerald-400">
            ● [INFERENCE-ENGINE]: backend={String(summary.active_backend || "geosrnet")} · torch={String(summary.torch_version || "ready")} · device={String(summary.device || "cpu")} · weights_verified={String(Boolean(summary.weights_sha256_verified))}
          </div>
          <div>
            ✓ [HOST-GPUS]: {summary.gpu_count ?? gpus.length} detected ({summary.dedicated_gpu_count ?? 0} dedicated, {summary.integrated_gpu_count ?? 0} integrated) · {gpus.map((g) => `${g.name} [${g.temperature_c ?? "—"}°C, ${g.power_draw_w ?? "—"}W]`).join(" | ")}
          </div>
          <div>
            ✓ [HOST-MEMORY]: {summary.ram_used_gb ?? 0} GB used / {summary.ram_total_gb ?? 0} GB physical RAM · {summary.cpu_cores ?? 4} CPU threads ({summary.cpu_pct ?? 0}% load)
          </div>
          <div>
            ✓ [DISK-STORAGE]: {summary.disk_used_gb ?? 0} GB used / {summary.disk_total_gb ?? 0} GB total volume
          </div>
          <div>
            ✓ [USER-PIPELINE]: {summary.completed_jobs ?? 0} completed · {summary.active_jobs ?? 0} active · {summary.total_jobs ?? 0} total jobs
          </div>
          <div className="text-[#E4A52E]">
            ● [CACHE-SYNC]: last_flush={summary.last_flush_at || "none"} · last_rebalance={summary.last_rebalance_at || "none"}
          </div>
        </div>
      </Card>
    </div>
  );
}
