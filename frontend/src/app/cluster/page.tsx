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
} from "lucide-react";
import { api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { LoadingState, ErrorState } from "@/components/ui/PageState";
import { toast } from "@/components/ui/Toast";
import { Card, ProgressBar } from "@/components/ui/Primitives";
import { cn } from "@/lib/utils";

interface GpuNode {
  id: string;
  name: string;
  model: string;
  status: "active" | "standby" | "throttled";
  vramUsed: number;
  vramTotal: number;
  utilization: number;
  temperature: number;
  powerWatts: number;
  powerMax: number;
  fanSpeedPct: number;
  currentTask: string;
  assignedProject: string;
}

export default function ClusterPage() {
  const { data, error, loading, refetch } = useFetch(() => api.cluster.status(), []);
  const [nodes, setNodes] = useState<GpuNode[]>([]);
  const [summary, setSummary] = useState<Record<string, any>>({});
  const [isRebalancing, setIsRebalancing] = useState(false);
  const [isFlushing, setIsFlushing] = useState(false);
  const [restartingId, setRestartingId] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<string>("node-01");

  useEffect(() => {
    if (data?.nodes) setNodes(data.nodes as GpuNode[]);
    if (data?.summary) setSummary(data.summary);
  }, [data]);

  useEffect(() => {
    const timer = setInterval(() => {
      refetch();
    }, 8000);
    return () => clearInterval(timer);
  }, [refetch]);

  if (loading && nodes.length === 0) return <div className="p-6"><LoadingState /></div>;
  if (error && nodes.length === 0) return <div className="p-6"><ErrorState error={error} /></div>;

  const totalVramUsed = nodes.reduce((acc, n) => acc + n.vramUsed, 0);
  const totalVram = nodes.reduce((acc, n) => acc + n.vramTotal, 0);
  const avgUtil = nodes.length ? Math.round(nodes.reduce((acc, n) => acc + n.utilization, 0) / nodes.length) : 0;
  const totalPower = nodes.reduce((acc, n) => acc + n.powerWatts, 0);
  const maxPowerKw = nodes.length ? (nodes.reduce((acc, n) => acc + n.powerMax, 0) / 1000).toFixed(1) : "1.0";

  const handleRebalance = async () => {
    setIsRebalancing(true);
    toast("Rebalancing queued & active jobs across worker nodes…", "loading");
    try {
      const res = await api.cluster.rebalance();
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as GpuNode[]);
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
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as GpuNode[]);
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
    toast(`Restarting compute worker ${name}…`, "info");
    try {
      const res = await api.cluster.restartNode(id);
      if (Array.isArray(res?.nodes)) setNodes(res.nodes as GpuNode[]);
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
    <div className="p-2.5 sm:p-3 space-y-2.5 sm:space-y-3 min-w-0 w-full">
      {/* Top breadcrumb & action bar */}
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between border-b border-line pb-3 sm:pb-4">
        <div>
          <div className="flex items-center gap-1.5 text-[11px] sm:text-[12px] text-muted mb-0.5 sm:mb-1">
            <Link href="/queue" className="inline-flex items-center gap-1 text-primary hover:underline">
              <ArrowLeft size={12} /> Queue
            </Link>
            <span>/</span>
            <span>Cluster Telemetry</span>
          </div>
          <h1 className="text-[18px] sm:text-[26px] font-semibold text-ink flex items-center gap-2 sm:gap-3">
            <Server className="text-primary shrink-0" size={20} />
            Hardware &amp; Inference Cluster
          </h1>
          <p className="text-[11.5px] sm:text-[13px] text-muted mt-0.5">
            Real-time telemetry and NCCL peer-to-peer interconnect for NTRO PS-26142
          </p>
        </div>

        <div className="grid grid-cols-2 sm:flex sm:items-center gap-2">
          <button
            onClick={handleFlushCache}
            disabled={isFlushing}
            className="inline-flex items-center justify-center gap-1 h-8 sm:h-10 px-2 sm:px-3.5 rounded-lg border border-line bg-surface text-[11px] sm:text-[12.5px] font-medium text-ink hover:bg-canvas transition disabled:opacity-60"
          >
            <RotateCcw size={13} />
            {isFlushing ? "Flushing…" : "Flush VRAM"}
          </button>
          <button
            onClick={handleRebalance}
            disabled={isRebalancing}
            className="inline-flex items-center justify-center gap-1.5 h-8 sm:h-10 px-2.5 sm:px-4 rounded-lg bg-primary text-white text-[11px] sm:text-[12.5px] font-semibold hover:bg-primary-hover shadow-sm transition disabled:opacity-60"
          >
            <Sliders size={14} />
            {isRebalancing ? "Rebalancing…" : "Rebalance"}
          </button>
        </div>
      </div>

      {/* Aggregate Overview KPI Banner: Sideways swipeable on mobile */}
      <div className="flex overflow-x-auto gap-2 pb-1 snap-x snap-mandatory no-scrollbar sm:grid sm:grid-cols-2 md:grid-cols-4 sm:gap-4 -mx-2.5 px-2.5 sm:mx-0 sm:px-0">
        <Card className="w-[140px] sm:w-auto shrink-0 snap-start p-2.5 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <Cpu size={14} className="text-primary shrink-0" /> Workers / Cores
          </div>
          <div className="text-[20px] sm:text-[28px] font-bold text-ink mt-0.5 sm:mt-1">{nodes.length} · {summary.cpu_cores ?? 4}c</div>
          <div className="text-[10px] sm:text-[11.5px] text-emerald-700 font-medium mt-0.5 flex items-center gap-1 truncate">
            <CheckCircle2 size={12} /> {String(summary.active_backend || "geosrnet").toUpperCase()} Ready
          </div>
        </Card>

        <Card className="w-[140px] sm:w-auto shrink-0 snap-start p-2.5 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <Activity size={14} className="text-[#0F8C7F] shrink-0" /> Aggregate Load
          </div>
          <div className="text-[20px] sm:text-[28px] font-bold text-ink mt-0.5 sm:mt-1">{avgUtil}%</div>
          <div className="text-[10px] sm:text-[11.5px] text-muted mt-0.5 truncate">{summary.active_jobs ?? 0} Active Jobs</div>
        </Card>

        <Card className="w-[155px] sm:w-auto shrink-0 snap-start p-2.5 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <HardDrive size={14} className="text-amber-600 shrink-0" /> Host Memory
          </div>
          <div className="text-[20px] sm:text-[28px] font-bold text-ink mt-0.5 sm:mt-1">
            {Number(summary.ram_used_gb ?? totalVramUsed).toFixed(1)} <span className="text-[13px] sm:text-[16px] text-muted font-normal">/ {Number(summary.ram_total_gb ?? totalVram).toFixed(0)}GB</span>
          </div>
          <div className="text-[10px] sm:text-[11.5px] text-muted mt-0.5 truncate">Device: {String(summary.device || "cpu").toUpperCase()}</div>
        </Card>

        <Card className="w-[145px] sm:w-auto shrink-0 snap-start p-2.5 sm:p-4 bg-gradient-to-br from-surface to-canvas/40 border-line">
          <div className="text-[11px] sm:text-[12px] text-muted flex items-center gap-1 truncate">
            <Zap size={14} className="text-yellow-600 shrink-0" /> Completed Runs
          </div>
          <div className="text-[20px] sm:text-[28px] font-bold text-ink mt-0.5 sm:mt-1">
            {summary.completed_jobs ?? 0} <span className="text-[13px] sm:text-[16px] text-muted font-normal">/ {summary.total_jobs ?? 0}</span>
          </div>
          <div className="text-[10px] sm:text-[11.5px] text-emerald-700 font-medium mt-0.5 flex items-center gap-1 truncate">
            <ShieldCheck size={12} /> {totalPower}W · {maxPowerKw}kW Est.
          </div>
        </Card>
      </div>

      {/* Worker Nodes Detailed Grid */}
      <div>
        <div className="flex items-center justify-between mb-2 sm:mb-3">
          <h2 className="text-[14px] sm:text-[16px] font-semibold text-ink flex items-center gap-1.5">
            <Server size={16} className="text-primary" />
            Worker Accelerator Nodes
          </h2>
          <span className="text-[11px] sm:text-[12px] text-muted">Refresh 5s</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 sm:gap-4">
          {nodes.map((n) => {
            const vramPct = Math.round((n.vramUsed / n.vramTotal) * 100);
            return (
              <Card
                key={n.id}
                className={cn(
                  "p-3 sm:p-5 transition border",
                  selectedNode === n.id ? "border-primary shadow-md" : "border-line hover:border-line-strong"
                )}
                onClick={() => setSelectedNode(n.id)}
              >
                <div className="flex items-start justify-between">
                  <div className="flex items-center gap-2 sm:gap-3">
                    <div className="h-8 w-8 sm:h-11 sm:w-11 rounded-lg sm:rounded-xl bg-primary-50 text-primary grid place-items-center font-bold text-[13px] sm:text-[15px] shrink-0">
                      <Cpu size={18} className="sm:hidden" />
                      <Cpu size={22} className="hidden sm:block" />
                    </div>
                    <div>
                      <div className="flex items-center gap-1.5 sm:gap-2">
                        <span className="text-[13px] sm:text-[15px] font-semibold text-ink">{n.name}</span>
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 text-[9.5px] sm:text-[10px] font-bold uppercase",
                            n.status === "active"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-amber-50 text-amber-700 border border-amber-200"
                          )}
                        >
                          {n.status}
                        </span>
                      </div>
                      <div className="text-[11px] sm:text-[12px] text-muted">{n.model}</div>
                    </div>
                  </div>

                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleRestartNode(n.id, n.name);
                    }}
                    disabled={restartingId === n.id}
                    title="Restart compute worker"
                    className="h-7 w-7 sm:h-8 sm:w-8 rounded-lg border border-line text-muted hover:text-ink hover:bg-canvas grid place-items-center transition shrink-0 disabled:opacity-50"
                  >
                    <RefreshCw size={12} className={cn("sm:hidden", restartingId === n.id && "animate-spin")} />
                    <RefreshCw size={14} className={cn("hidden sm:block", restartingId === n.id && "animate-spin")} />
                  </button>
                </div>

                {/* Metrics Breakdown */}
                <div className="mt-3 sm:mt-5 space-y-2 sm:space-y-3 pt-2 sm:pt-3 border-t border-line">
                  <div>
                    <div className="flex justify-between text-[11px] sm:text-[12px] mb-1">
                      <span className="text-muted">Compute Core</span>
                      <span className="font-semibold text-ink">{n.utilization}%</span>
                    </div>
                    <ProgressBar
                      value={n.utilization}
                      tone={n.utilization > 85 ? "primary" : "teal"}
                    />
                  </div>

                  <div>
                    <div className="flex justify-between text-[11px] sm:text-[12px] mb-1">
                      <span className="text-muted">VRAM Allocation</span>
                      <span className="font-semibold text-ink">
                        {n.vramUsed} / {n.vramTotal} GB ({vramPct}%)
                      </span>
                    </div>
                    <ProgressBar
                      value={vramPct}
                      tone={vramPct > 80 ? "primary" : "teal"}
                    />
                  </div>

                  <div className="grid grid-cols-3 gap-1.5 sm:gap-2 pt-1 text-[10px] sm:text-[11.5px]">
                    <div className="rounded-md sm:rounded-lg bg-canvas p-1.5 sm:p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10px] sm:text-[11px]">
                        <Flame size={12} className="text-orange-600 shrink-0" /> Temp
                      </div>
                      <div className="text-[12px] sm:text-[14px] font-semibold text-ink mt-0.5">
                        {n.temperature}°C
                      </div>
                    </div>

                    <div className="rounded-md sm:rounded-lg bg-canvas p-1.5 sm:p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10px] sm:text-[11px]">
                        <Zap size={12} className="text-yellow-600 shrink-0" /> Power
                      </div>
                      <div className="text-[12px] sm:text-[14px] font-semibold text-ink mt-0.5">
                        {n.powerWatts}W
                      </div>
                    </div>

                    <div className="rounded-md sm:rounded-lg bg-canvas p-1.5 sm:p-2.5">
                      <div className="text-muted flex items-center gap-1 text-[10px] sm:text-[11px]">
                        <Gauge size={12} className="text-blue-600 shrink-0" /> Fan
                      </div>
                      <div className="text-[12px] sm:text-[14px] font-semibold text-ink mt-0.5">
                        {n.fanSpeedPct}%
                      </div>
                    </div>
                  </div>
                </div>

                {/* Current Active Task */}
                <div className="mt-2.5 sm:mt-4 pt-2 sm:pt-3 border-t border-line/80 flex items-start gap-1.5 sm:gap-2 text-[11px] sm:text-[12px]">
                  <Terminal size={13} className="text-primary shrink-0 mt-0.5" />
                  <div className="min-w-0 flex-1">
                    <span className="font-medium text-ink truncate block">{n.currentTask}</span>
                    <span className="text-[10px] sm:text-[11px] text-muted truncate block">{n.assignedProject}</span>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      </div>

      {/* Cluster Interconnect Topology & Logs */}
      <Card className="p-5">
        <h3 className="text-[16px] font-semibold text-ink mb-3 flex items-center gap-2">
          <Terminal size={17} className="text-primary" />
          Live PyTorch &amp; GeoSRNet Worker Telemetry
        </h3>
        <div className="rounded-lg bg-[#0E1626] p-4 text-[#A7ADB3] font-mono text-[12px] space-y-1 overflow-x-auto">
          <div className="text-emerald-400">
            ● [INFERENCE-ENGINE]: backend={String(summary.active_backend || "geosrnet")} · device={String(summary.device || "cpu")} · weights_verified={String(Boolean(summary.weights_sha256_verified))}
          </div>
          <div>
            ✓ [HOST-MEMORY]: {summary.ram_used_gb ?? 0} GB used / {summary.ram_total_gb ?? 0} GB physical RAM · {summary.cpu_cores ?? 4} CPU threads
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
