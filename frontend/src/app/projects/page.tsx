"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Search,
  ChevronDown,
  LayoutGrid,
  List,
  Plus,
  MoreVertical,
  ExternalLink,
  Briefcase,
  CalendarDays,
  Maximize2,
  ChevronLeft,
  ChevronRight,
  X,
  FolderPlus,
  SlidersHorizontal,
  ClipboardList,
  Eye,
  Trash2,
  AlertTriangle,
  ShieldAlert,
  CheckCircle2,
} from "lucide-react";
import { api } from "@/lib/api";
import { useFetch } from "@/lib/useFetch";
import { toast } from "@/components/ui/Toast";
import { Card, Donut, ProgressBar, Pill } from "@/components/ui/Primitives";
import { SatelliteTile } from "@/components/map/SatelliteTile";
import { LoadingState, ErrorState } from "@/components/ui/PageState";
import { PROJECT_CATEGORIES } from "@/lib/mock-data";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function ProjectsPage() {
  const router = useRouter();
  const [category, setCategory] = useState("All");
  const [sort, setSort] = useState("recent");
  const [q, setQ] = useState("");
  const [view, setView] = useState<"grid" | "list">("grid");
  const [page, setPage] = useState(1);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);

  // Two-layer project deletion modal states
  const [projectToDelete, setProjectToDelete] = useState<Project | null>(null);
  const [deleteStep, setDeleteStep] = useState<1 | 2>(1);
  const [confirmDeleteInput, setConfirmDeleteInput] = useState("");
  const [deletingProject, setDeletingProject] = useState(false);

  // New Project form states
  const [newProjectName, setNewProjectName] = useState("");
  const [newProjectCategory, setNewProjectCategory] = useState("Border Infrastructure");
  const [newProjectDescription, setNewProjectDescription] = useState("");
  const [newProjectArea, setNewProjectArea] = useState("1450");

  const { data, error, loading, refetch } = useFetch(
    () => api.getProjects({ category, q, sort, page }),
    [category, q, sort, page]
  );

  const requestDeleteProject = (proj: Project) => {
    setProjectToDelete(proj);
    setDeleteStep(1);
    setConfirmDeleteInput("");
  };

  const handleConfirmTwoLayerDelete = async () => {
    if (!projectToDelete) return;
    if (confirmDeleteInput.trim() !== projectToDelete.name.trim()) {
      toast(`Type "${projectToDelete.name}" exactly to confirm deletion.`, "error");
      return;
    }
    setDeletingProject(true);
    try {
      await api.deleteProject(projectToDelete.id, confirmDeleteInput.trim());
      const activeSaved = localStorage.getItem("bhudristi_selected_project");
      if (activeSaved === projectToDelete.name) {
        localStorage.setItem("bhudristi_selected_project", "All Projects");
        window.dispatchEvent(new CustomEvent("bhudristi-project-changed", { detail: "All Projects" }));
      }
      if (selectedProjectId === projectToDelete.id) {
        setSelectedProjectId(null);
      }
      window.dispatchEvent(new Event("bhudristi-projects-updated"));
      window.dispatchEvent(new Event("bhudristi-notifications-updated"));
      toast(`Project "${projectToDelete.name}" permanently deleted.`, "success");
      setProjectToDelete(null);
      setConfirmDeleteInput("");
      setDeleteStep(1);
      refetch();
    } catch (err: any) {
      toast(err?.message || "Failed to delete project", "error");
    } finally {
      setDeletingProject(false);
    }
  };

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newProjectName.trim()) {
      toast("Please enter a project name", "error");
      return;
    }

    const name = newProjectName.trim();
    try {
      await api.createProject({
        name,
        category: newProjectCategory,
        description: newProjectDescription.trim(),
        total_area_km2: Number(newProjectArea) || 0,
      });
      localStorage.setItem("bhudristi_selected_project", name);
      window.dispatchEvent(new Event("bhudristi-projects-updated"));
      window.dispatchEvent(new Event("bhudristi-notifications-updated"));
      window.dispatchEvent(new CustomEvent("bhudristi-project-changed", { detail: name }));
      setShowCreateModal(false);
      toast(`Project "${name}" created in database and set as active workspace!`, "success");
      setNewProjectName("");
      setNewProjectDescription("");
      refetch();
    } catch (err: any) {
      toast(err?.message || "Failed to create project", "error");
    }
  };

  const handleOpenProject = (name: string) => {
    localStorage.setItem("bhudristi_selected_project", name);
    toast(`Active workspace switched to "${name}"`, "info");
    router.push("/dashboard");
  };

  const handleToggleSelect = (id: string) => {
    setSelectedProjectId((prev) => (prev === id ? null : id));
  };

  return (
    <div className="p-2.5 sm:p-3 space-y-2.5 sm:space-y-3 min-w-0 w-full">
      {/* Header: Title + Create Button on top, compact filters below */}
      <div className="flex items-center justify-between gap-2 sm:hidden">
        <h1 className="text-[18px] font-semibold text-ink">All Projects</h1>
        <button
          onClick={() => setShowCreateModal(true)}
          className="inline-flex items-center gap-1 h-8 px-2.5 rounded-lg bg-primary text-white text-[11.5px] font-semibold shadow-sm"
        >
          <Plus size={14} /> New Project
        </button>
      </div>

      <div className="flex flex-col sm:flex-row sm:flex-wrap sm:items-end gap-2 sm:gap-4">
        <h1 className="text-[24px] font-semibold text-ink hidden sm:block">All Projects</h1>
        <div className="relative flex-1 min-w-0 sm:min-w-[200px] max-w-full sm:max-w-[360px]">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input className="input pl-9 h-9 sm:h-11 text-[12px] sm:text-[14px]" placeholder="Search projects..." value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <select
              value={sort}
              onChange={(e) => {
                setSort(e.target.value);
                setPage(1);
              }}
              className="select w-[130px] sm:w-[150px] h-9 sm:h-11 text-[12px] sm:text-[14px]"
            >
              <option value="recent">Recent</option>
              <option value="name">Name</option>
              <option value="area">Area</option>
            </select>
            <ChevronDown size={14} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none" />
          </div>
          <div className="inline-flex rounded-lg border border-line-strong p-0.5 sm:p-1 gap-1 shrink-0">
            <button onClick={() => setView("grid")} className={cn("h-7 w-7 sm:h-9 sm:w-9 grid place-items-center rounded-md", view === "grid" ? "bg-primary-50 text-primary" : "text-muted")}><LayoutGrid size={15} /></button>
            <button onClick={() => setView("list")} className={cn("h-7 w-7 sm:h-9 sm:w-9 grid place-items-center rounded-md", view === "list" ? "bg-primary-50 text-primary" : "text-muted")}><List size={15} /></button>
          </div>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="hidden sm:inline-flex items-center justify-center gap-2 h-11 px-4 rounded-lg bg-primary hover:bg-primary-hover text-white text-[13.5px] sm:text-[14px] font-semibold shadow-sm transition sm:ml-auto"
        >
          <Plus size={17} /> Create New Project
        </button>
      </div>

      {/* Category pills (swipeable horizontally on mobile) */}
      <div className="flex overflow-x-auto no-scrollbar gap-1.5 sm:gap-2 pb-1 -mx-2.5 px-2.5 sm:mx-0 sm:px-0">
        {PROJECT_CATEGORIES.map((c) => (
          <button key={c} onClick={() => { setCategory(c); setPage(1); }}
            className={cn("h-7 sm:h-9 px-2.5 sm:px-4 rounded-lg text-[11.5px] sm:text-[13.5px] font-medium border transition shrink-0 whitespace-nowrap",
              category === c ? "bg-primary text-white border-primary" : "bg-surface text-ink-soft border-line hover:bg-canvas")}>
            {c}
          </button>
        ))}
      </div>

      {loading && !data ? <LoadingState /> : error ? <ErrorState error={error} /> : data && (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 sm:gap-5 items-start">
            {data.projects.map((p, idx) => {
              const isSelected = selectedProjectId ? p.id === selectedProjectId : idx === 0;
              return isSelected ? (
                <FeaturedCard
                  key={p.id}
                  p={p}
                  onOpen={() => handleOpenProject(p.name)}
                  onToggle={() => handleToggleSelect(p.id)}
                  onDelete={() => requestDeleteProject(p)}
                />
              ) : (
                <CompactCard
                  key={p.id}
                  p={p}
                  onSelect={() => setSelectedProjectId(p.id)}
                  onOpen={() => handleOpenProject(p.name)}
                  onDelete={() => requestDeleteProject(p)}
                />
              );
            })}
          </div>

          {data.total > 12 && (
            <div className="flex items-center justify-center gap-1.5 pt-4">
              <PageBtn onClick={() => setPage((p) => Math.max(1, p - 1))}><ChevronLeft size={15} /></PageBtn>
              {Array.from({ length: Math.max(1, Math.ceil(data.total / 12)) }, (_, idx) => idx + 1).map((n) => (
                <PageBtn key={n} active={n === page} onClick={() => setPage(n)}>
                  {n}
                </PageBtn>
              ))}
              <PageBtn onClick={() => setPage((p) => Math.min(Math.ceil(data.total / 12), p + 1))}><ChevronRight size={15} /></PageBtn>
            </div>
          )}
        </>
      )}

      {/* CREATE NEW PROJECT MODAL */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-150">
          <div className="w-full max-w-lg rounded-2xl border border-line bg-surface p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <FolderPlus className="text-primary" size={22} />
                <h3 className="text-[18px] font-semibold text-ink">Create New Observation Project</h3>
              </div>
              <button
                type="button"
                onClick={() => setShowCreateModal(false)}
                className="h-8 w-8 rounded-lg hover:bg-canvas grid place-items-center text-muted hover:text-ink transition"
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleCreateProject} className="space-y-4 text-[13px]">
              <div>
                <label className="field-label">Project Mission Name *</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Pangong Tso Surveillance Corridor"
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  className="input"
                  autoFocus
                />
              </div>

              <div>
                <label className="field-label">Strategic Category *</label>
                <select
                  value={newProjectCategory}
                  onChange={(e) => setNewProjectCategory(e.target.value)}
                  className="select"
                >
                  <option>Border Infrastructure</option>
                  <option>Glacial &amp; Hydrology</option>
                  <option>Desert &amp; Arid Zones</option>
                  <option>Urban &amp; Forward Bases</option>
                  <option>Coastal &amp; Maritime</option>
                </select>
              </div>

              <div>
                <label className="field-label">Mission Brief &amp; Scope</label>
                <textarea
                  rows={3}
                  placeholder="Describe observation mandate, Sentinel-2 target frequency, and operational focus…"
                  value={newProjectDescription}
                  onChange={(e) => setNewProjectDescription(e.target.value)}
                  className="w-full rounded-lg border border-line bg-surface p-3 text-[13px] outline-none focus:border-primary"
                />
              </div>

              <div>
                <label className="field-label">Target Area (km²)</label>
                <input
                  type="number"
                  value={newProjectArea}
                  onChange={(e) => setNewProjectArea(e.target.value)}
                  className="input"
                />
              </div>

              <div className="rounded-lg bg-canvas p-3 text-[12px] text-muted space-y-1">
                <div>🔒 <strong>Security Classification:</strong> Level 3 - NTRO Restricted Workspace</div>
                <div>🛰️ <strong>Default Super-Resolution Pipeline:</strong> TerraSharp v2.1 (4x Resolution Gain)</div>
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-line">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="h-10 px-4 rounded-lg border border-line bg-surface font-medium text-ink hover:bg-canvas transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="h-10 px-5 rounded-lg bg-primary text-white font-semibold hover:bg-primary-hover shadow-sm transition"
                >
                  Initialize Project
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* TWO-LAYER PROJECT DELETION CONFIRMATION MODAL */}
      {projectToDelete && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-150"
          onClick={() => {
            if (!deletingProject) {
              setProjectToDelete(null);
              setDeleteStep(1);
              setConfirmDeleteInput("");
            }
          }}
        >
          <div
            className="w-full max-w-md rounded-2xl border border-red-200 bg-surface p-6 shadow-2xl space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-red-100 pb-3">
              <div className="flex items-center gap-2.5 text-red-600">
                {deleteStep === 1 ? <AlertTriangle size={22} /> : <ShieldAlert size={22} />}
                <div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-red-500">
                    Confirmation Layer {deleteStep} of 2
                  </div>
                  <h3 className="text-[17px] font-semibold text-ink">
                    {deleteStep === 1 ? "Delete Observation Project?" : "Type Project Name to Confirm"}
                  </h3>
                </div>
              </div>
              <button
                type="button"
                disabled={deletingProject}
                onClick={() => {
                  setProjectToDelete(null);
                  setDeleteStep(1);
                  setConfirmDeleteInput("");
                }}
                className="h-8 w-8 rounded-lg hover:bg-canvas grid place-items-center text-muted hover:text-ink transition disabled:opacity-40"
              >
                <X size={18} />
              </button>
            </div>

            {deleteStep === 1 ? (
              <>
                <div className="rounded-xl border border-red-200 bg-red-50/70 p-3.5 text-[13px] text-red-900 space-y-1.5">
                  <p className="font-semibold">
                    Are you sure you want to delete project &ldquo;{projectToDelete.name}&rdquo;?
                  </p>
                  <p className="text-[12px] text-red-800/90 leading-relaxed">
                    This alert confirms that deleting this project will permanently remove its workspace configuration,{" "}
                    <strong>{projectToDelete.jobs} associated job(s)</strong>, and{" "}
                    <strong>{projectToDelete.total_area_km2.toLocaleString()} km²</strong> AOI history. This action cannot be undone.
                  </p>
                </div>

                <div className="flex items-center justify-end gap-2.5 pt-2">
                  <button
                    type="button"
                    onClick={() => {
                      setProjectToDelete(null);
                      setDeleteStep(1);
                    }}
                    className="h-10 px-4 rounded-lg border border-line bg-surface text-[13px] font-medium text-ink hover:bg-canvas transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteStep(2)}
                    className="h-10 px-4 rounded-lg bg-red-600 text-white text-[13px] font-semibold hover:bg-red-700 shadow-sm transition"
                  >
                    Yes, Continue to Step 2 →
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="space-y-2.5 text-[13px] text-ink-soft">
                  <p>
                    For final verification, type the exact project name{" "}
                    <span className="inline-block rounded bg-red-50 border border-red-200 px-1.5 py-0.5 font-mono font-bold text-red-700 select-all">
                      {projectToDelete.name}
                    </span>{" "}
                    below to permanently delete it:
                  </p>
                  <input
                    type="text"
                    value={confirmDeleteInput}
                    onChange={(e) => setConfirmDeleteInput(e.target.value)}
                    placeholder={`Type "${projectToDelete.name}"`}
                    autoFocus
                    className="h-10 w-full rounded-lg border border-red-300 bg-white px-3 text-[13px] font-mono text-ink outline-none focus:border-red-600 focus:ring-2 focus:ring-red-500/15"
                  />
                  {confirmDeleteInput.trim() === projectToDelete.name.trim() && (
                    <div className="flex items-center gap-1.5 text-[12px] font-medium text-emerald-700">
                      <CheckCircle2 size={14} /> Project name matches — ready to delete.
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-between gap-2 pt-2">
                  <button
                    type="button"
                    disabled={deletingProject}
                    onClick={() => {
                      setDeleteStep(1);
                      setConfirmDeleteInput("");
                    }}
                    className="h-10 px-3.5 rounded-lg border border-line bg-surface text-[13px] font-medium text-ink-soft hover:bg-canvas transition disabled:opacity-40"
                  >
                    ← Back
                  </button>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={deletingProject}
                      onClick={() => {
                        setProjectToDelete(null);
                        setDeleteStep(1);
                        setConfirmDeleteInput("");
                      }}
                      className="h-10 px-4 rounded-lg border border-line bg-surface text-[13px] font-medium text-ink hover:bg-canvas transition disabled:opacity-40"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={deletingProject || confirmDeleteInput.trim() !== projectToDelete.name.trim()}
                      onClick={handleConfirmTwoLayerDelete}
                      className="h-10 px-4 rounded-lg bg-red-600 text-white text-[13px] font-semibold hover:bg-red-700 shadow-sm transition disabled:opacity-45 disabled:cursor-not-allowed inline-flex items-center gap-1.5"
                    >
                      <Trash2 size={14} />
                      {deletingProject ? "Deleting…" : "Permanently Delete"}
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function FeaturedCard({
  p,
  onOpen,
  onToggle,
  onDelete,
}: {
  p: Project;
  onOpen: () => void;
  onToggle?: () => void;
  onDelete?: () => void;
}) {
  const runs = p.recent_runs && p.recent_runs.length > 0 ? p.recent_runs : [];

  const team =
    p.team && p.team.length > 0
      ? p.team
      : [{ initials: "OP", name: "Workspace Owner", color: "#D6532B" }];

  return (
    <Card className="rounded-2xl border border-line bg-surface overflow-hidden flex flex-col shadow-xs ring-1 ring-primary/25 transition-all duration-200">
      <div className="relative h-[200px] sm:h-[220px]">
        <SatelliteTile seed={p.cover_image} variant="sr" className="h-full w-full" />
        <div className="absolute right-3.5 top-3.5">
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200 shadow-2xs">
            {cap(p.status)}
          </span>
        </div>
      </div>
      <div className="p-4 sm:p-5 flex-1 flex flex-col justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-[18px] sm:text-[19px] font-bold text-ink">{p.name}</h3>
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200">
              {cap(p.status)}
            </span>
          </div>
          <p className="text-[13px] text-muted mt-1 leading-snug">{p.description}</p>

          <div className="grid grid-cols-4 gap-2 mt-4 items-center">
            <Stat icon={<Briefcase size={14} className="text-muted" />} value={String(p.jobs)} label="Jobs" />
            <Stat icon={<CalendarDays size={14} className="text-muted" />} value={p.last_updated} label="Last updated" small />
            <Stat icon={<Maximize2 size={14} className="text-muted" />} value={`${p.total_area_km2.toLocaleString()} km²`} label="Total area" small />
            <div className="flex flex-col items-center">
              <Donut value={p.complete_pct} size={52} color="#0F8C7F" />
              <span className="text-[11px] text-muted mt-1 font-medium">Complete</span>
            </div>
          </div>

          <div className="mt-5">
            <div className="text-[13px] font-semibold text-ink mb-3">Recent Job Runs</div>
            {runs.length === 0 ? (
              <div className="text-[12px] text-muted py-1.5">No enhancement jobs executed yet.</div>
            ) : (
              <div className="flex items-center px-1">
                {runs.map((r, i) => (
                  <div key={i} className="flex-1 flex flex-col items-center relative">
                    {i < runs.length - 1 && (
                      <div className="absolute top-[7px] left-1/2 w-full h-[2px] bg-[#99D5CF]" />
                    )}
                    <span
                      className={cn(
                        "relative z-10 h-3.5 w-3.5 rounded-full border-2 border-white shadow-2xs",
                        r.status === "completed"
                          ? "bg-[#D97706]"
                          : r.status === "failed"
                          ? "bg-[#E11D48]"
                          : "bg-[#D1D5DB]"
                      )}
                    />
                    <span className="text-[11px] text-muted mt-2 whitespace-nowrap">{r.date}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="mt-5 flex items-center justify-between gap-3 pt-1">
          <div>
            <div className="text-[13px] font-semibold text-ink mb-1.5">Team Members</div>
            <div className="flex -space-x-1.5 items-center">
              {team.map((t) => (
                <span
                  key={t.initials}
                  className="h-8 w-8 rounded-full ring-2 ring-white grid place-items-center text-[11px] font-bold text-white shadow-2xs select-none"
                  style={{ background: t.color }}
                  title={t.name}
                >
                  {t.initials}
                </span>
              ))}
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {onDelete && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onDelete();
                }}
                title="Delete project (two-step confirmation)"
                className="inline-flex items-center justify-center h-10 w-10 rounded-lg border border-red-200 bg-red-50/70 hover:bg-red-100 text-red-600 transition cursor-pointer shrink-0"
              >
                <Trash2 size={16} />
              </button>
            )}
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onOpen();
              }}
              className="inline-flex items-center gap-2 h-10 px-4 sm:px-5 rounded-lg bg-[#D2691E] hover:bg-[#b85816] text-white text-[13.5px] font-semibold shadow-xs transition cursor-pointer shrink-0"
            >
              Open Project <ExternalLink size={15} />
            </button>
          </div>
        </div>
      </div>
    </Card>
  );
}

function CompactCard({
  p,
  onSelect,
  onOpen,
  onDelete,
}: {
  p: Project;
  onSelect: () => void;
  onOpen: () => void;
  onDelete: () => void;
}) {
  const router = useRouter();
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <Card
      onClick={onSelect}
      className="rounded-2xl border border-line bg-surface overflow-hidden flex flex-col shadow-xs hover:shadow-md hover:border-line-strong transition-all duration-200 cursor-pointer group"
    >
      <div className="relative h-[140px] sm:h-[150px]">
        <SatelliteTile seed={p.cover_image} variant="sr" className="h-full w-full" />
        <div className="absolute right-3 top-3 flex items-center gap-1.5 z-10">
          <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200 shadow-2xs">
            {cap(p.status)}
          </span>
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              setMenuOpen(!menuOpen);
            }}
            className="h-8 w-8 grid place-items-center rounded-lg bg-white shadow-2xs text-ink-soft hover:text-ink transition cursor-pointer border border-slate-200/60"
            aria-label="More options"
          >
            <MoreVertical size={16} />
          </button>
        </div>

        {menuOpen && (
          <div
            onClick={(e) => e.stopPropagation()}
            className="absolute right-3 top-12 z-20 w-44 rounded-xl border border-line bg-surface p-1.5 shadow-xl text-[12px]"
          >
            <button
              onClick={() => {
                setMenuOpen(false);
                onOpen();
              }}
              className="w-full text-left px-2.5 py-1.5 rounded-md hover:bg-canvas flex items-center gap-2 text-ink font-medium"
            >
              <Eye size={13} /> Open in Dashboard
            </button>
            <button
              onClick={() => {
                setMenuOpen(false);
                router.push("/queue");
              }}
              className="w-full text-left px-2.5 py-1.5 rounded-md hover:bg-canvas flex items-center gap-2 text-ink-soft"
            >
              <SlidersHorizontal size={13} /> Queue Jobs
            </button>
            <button
              onClick={() => {
                setMenuOpen(false);
                router.push("/validation");
              }}
              className="w-full text-left px-2.5 py-1.5 rounded-md hover:bg-canvas flex items-center gap-2 text-ink-soft"
            >
              <ClipboardList size={13} /> Validation Reports
            </button>
            <button
              onClick={() => {
                setMenuOpen(false);
                onDelete();
              }}
              className="w-full text-left px-2.5 py-1.5 rounded-md hover:bg-red-50 flex items-center gap-2 text-red-600 font-medium"
            >
              <Trash2 size={13} /> Delete Project
            </button>
          </div>
        )}
      </div>

      <div className="p-4 flex-1 flex flex-col justify-between">
        <div>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[16px] font-bold text-ink group-hover:text-primary transition">
              {p.name}
            </h3>
          </div>

          <div className="grid grid-cols-4 gap-2 mt-3 items-center">
            <div>
              <div className="font-bold text-ink text-[16px]">{p.jobs}</div>
              <div className="text-[11px] text-muted">Jobs</div>
            </div>
            <div>
              <div className="font-bold text-ink text-[12.5px]">{p.last_updated}</div>
              <div className="text-[11px] text-muted">Last updated</div>
            </div>
            <div>
              <div className="font-bold text-ink text-[12.5px]">{p.total_area_km2.toLocaleString()} km²</div>
              <div className="text-[11px] text-muted">Total area</div>
            </div>
            <div className="flex flex-col items-center">
              <Donut value={p.complete_pct} size={48} color="#0F8C7F" />
              <span className="text-[10.5px] text-muted mt-1 font-medium">Complete</span>
            </div>
          </div>

          <div className="mt-3.5">
            <div className="h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
              <div
                className="h-full rounded-full bg-[#0F8C7F] transition-all duration-500"
                style={{ width: `${p.complete_pct}%` }}
              />
            </div>
          </div>
        </div>

        <div className="mt-3.5 pt-2.5 border-t border-line flex justify-end">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onOpen();
            }}
            className="text-[13px] font-semibold text-[#D2691E] hover:underline inline-flex items-center gap-1 cursor-pointer"
          >
            Open Project →
          </button>
        </div>
      </div>
    </Card>
  );
}

function Stat({ icon, value, label, small }: { icon?: React.ReactNode; value: string; label: string; small?: boolean }) {
  return (
    <div>
      <div className={cn("font-semibold text-ink flex items-center gap-1", small ? "text-[12.5px]" : "text-[16px]")}>
        {icon && <span className="text-muted">{icon}</span>}{value}
      </div>
      <div className="text-[11px] text-muted">{label}</div>
    </div>
  );
}

function PageBtn({ children, active, onClick }: { children: React.ReactNode; active?: boolean; onClick?: () => void }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "h-9 min-w-9 px-2 grid place-items-center rounded-md text-[13px] transition",
        active ? "bg-primary text-white font-semibold" : "border border-line hover:bg-canvas text-ink-soft"
      )}
    >
      {children}
    </button>
  );
}

function cap(s: string) { return s.charAt(0).toUpperCase() + s.slice(1); }
