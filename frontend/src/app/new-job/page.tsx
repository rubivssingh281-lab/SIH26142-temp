"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Info,
  Clock,
  Database,
  Send,
  Check,
  Network,
  CircleDashed,
  Boxes,
  Layers as LayersIcon,
  X,
  MapPin,
  ScanLine,
  Square,
  Lock,
  ArrowRight,
  ArrowLeft,
  Move,
  CheckCircle2,
  UploadCloud,
} from "lucide-react";
import { Card, Button, Checkbox } from "@/components/ui/Primitives";
import { api } from "@/lib/api";
import { MODEL_OPTIONS, SATELLITE_SOURCES } from "@/lib/mock-data";
import type { ModelType } from "@/lib/types";
import { cn } from "@/lib/utils";
import { toast } from "@/components/ui/Toast";
import type { AoiData } from "@/components/map/LeafletAoiMap";

const LeafletAoiMap = dynamic(
  () => import("@/components/map/LeafletAoiMap").then((mod) => mod.LeafletAoiMap),
  {
    ssr: false,
    loading: () => (
      <div className="h-[320px] sm:h-[460px] w-full rounded-xl bg-canvas flex flex-col items-center justify-center border border-line gap-2">
        <span className="h-5 w-5 border-2 border-primary border-t-transparent rounded-full animate-spin" />
        <span className="text-muted text-[12px] font-medium">Initializing Leaflet Satellite Map…</span>
      </div>
    ),
  }
);

// Only the 3 requested wizard steps (previously 1, 3, 4 -> now 1, 2, 3)
const STEPS = ["Select AOI", "Configure Model", "Review & Submit"] as const;
const MODEL_ICONS: Record<ModelType, React.ElementType> = {
  gan: Boxes,
  diffusion: CircleDashed,
  transformer: Network,
  cnn: LayersIcon,
};

export default function NewJobPage() {
  const router = useRouter();
  const [step, setStep] = useState<0 | 1 | 2>(0);
  const [model, setModel] = useState<ModelType>("cnn");
  const [resolution, setResolution] = useState(2.5);
  const [bands, setBands] = useState({ rgb: true, nir: true, swir: false });
  const [project, setProject] = useState("Ladakh Border Infrastructure");
  const [projectOptions, setProjectOptions] = useState<string[]>([
    "Ladakh Border Infrastructure",
    "Arunachal Outposts",
    "Siachen Glacier",
    "Thar Strategic Border",
  ]);
  const [jobName, setJobName] = useState("SR_v2_Ladakh_AOI_01");
  const [source, setSource] = useState("sentinel-2");
  const [submitting, setSubmitting] = useState(false);
  const [showAoiModal, setShowAoiModal] = useState(false);

  // Live AOI state synchronized from interactive Leaflet map (draggable vertices + movable AOI)
  const [aoi, setAoi] = useState<AoiData>({
    coordinates: [
      [34.246, 77.545],
      [34.251, 77.575],
      [34.238, 77.592],
      [34.221, 77.578],
      [34.217, 77.548],
    ],
    centroid: { lat: 34.2345, lng: 77.5612 },
    formattedLocation: "34.2345° N, 77.5612° E",
    areaKm2: 12.64,
    isLocked: true,
    regionName: "Ladakh Ridge",
  });

  useEffect(() => {
    const savedProj = localStorage.getItem("bhudristi_selected_project");
    if (savedProj && savedProj !== "All Projects") {
      setProject(savedProj);
    }
    api.getProjects()
      .then((res) => {
        if (res?.projects?.length) {
          const names = res.projects.map((p) => p.name);
          setProjectOptions((prev) => Array.from(new Set([...names, ...prev])));
        }
      })
      .catch(() => {});
  }, []);

  const sourceObj = SATELLITE_SOURCES.find((s) => s.value === source);
  const sourceDetail = sourceObj?.detail;
  const selectedModelMeta = MODEL_OPTIONS.find((m) => m.key === model);
  const selectedBandsList = [bands.rgb && "RGB", bands.nir && "NIR", bands.swir && "SWIR"].filter(Boolean) as string[];

  const estimatedMinutes = Math.max(12, Math.round(aoi.areaKm2 * 9));
  const estimatedTimeStr = `${Math.floor(estimatedMinutes / 60)}h ${estimatedMinutes % 60}m`;
  const estimatedStorageGb = (aoi.areaKm2 * 3.85).toFixed(1);

  async function submit() {
    if (!jobName.trim()) {
      toast("Please enter a Job Name before submitting.", "error");
      setStep(1);
      return;
    }
    if (selectedBandsList.length === 0) {
      toast("Please select at least one spectral band (RGB, NIR, or SWIR).", "error");
      setStep(1);
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.submitJob({
        project,
        job_name: jobName.trim(),
        satellite_source: source,
        model,
        target_resolution_m: resolution,
        bands: selectedBandsList,
        aoi_coordinates: aoi.coordinates,
        area_km2: aoi.areaKm2,
        location: aoi.formattedLocation,
      });
      window.dispatchEvent(new Event("bhudristi-notifications-updated"));
      window.dispatchEvent(new Event("bhudristi-projects-updated"));
      toast(`Job ${res.job_id} queued for ${aoi.formattedLocation} (${aoi.areaKm2} km²)!`, "success");
      router.push(`/queue?new=${res.job_id}`);
    } catch (err: any) {
      toast(err?.message || "Failed to submit job", "error");
    } finally {
      setSubmitting(false);
    }
  }

  const copyGeoJson = () => {
    if (aoi.coordinates.length < 3) return;
    const ring = [
      ...aoi.coordinates.map(([lat, lng]) => [Number(lng.toFixed(5)), Number(lat.toFixed(5))]),
      [Number(aoi.coordinates[0][1].toFixed(5)), Number(aoi.coordinates[0][0].toFixed(5))],
    ];
    const geojson = {
      type: "Feature",
      properties: {
        name: aoi.regionName || "Locked AOI",
        area_km2: aoi.areaKm2,
        centroid: aoi.formattedLocation,
        crs: "EPSG:4326",
      },
      geometry: {
        type: "Polygon",
        coordinates: [ring],
      },
    };
    navigator.clipboard.writeText(JSON.stringify(geojson, null, 2));
    toast("Locked AOI GeoJSON copied to clipboard!", "success");
  };

  return (
    <div className="p-2.5 sm:p-3 space-y-2.5 sm:space-y-4 min-w-0 w-full">
      {/* Interactive 3-Tab Wizard Stepper (1. Select AOI, 2. Configure Model, 3. Review & Submit) */}
      <Card className="p-2.5 sm:p-4">
        {/* Mobile Stepper */}
        <div className="sm:hidden flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <div className="h-6 w-6 rounded-full bg-primary text-white grid place-items-center text-[11px] font-semibold">
              {step + 1}
            </div>
            <div>
              <div className="text-[10px] text-muted font-medium">Step {step + 1} of {STEPS.length}</div>
              <div className="text-[12.5px] font-semibold text-primary">{STEPS[step]}</div>
            </div>
          </div>
          <div className="flex items-center gap-1">
            {STEPS.map((label, i) => (
              <button
                key={label}
                type="button"
                onClick={() => setStep(i as 0 | 1 | 2)}
                className={cn(
                  "h-7 px-2 rounded-md text-[11px] font-medium transition",
                  i === step ? "bg-primary text-white" : "bg-canvas text-ink-soft border border-line"
                )}
              >
                {i + 1}
              </button>
            ))}
          </div>
        </div>

        {/* Desktop 3-Step Clickable Tabs */}
        <div className="hidden sm:flex items-center">
          {STEPS.map((label, i) => {
            const active = i === step;
            const completed = i < step;
            return (
              <div key={label} className="flex items-center flex-1 last:flex-none">
                <button
                  type="button"
                  onClick={() => setStep(i as 0 | 1 | 2)}
                  className={cn(
                    "flex items-center gap-2.5 rounded-lg px-2 py-1 transition cursor-pointer",
                    active ? "bg-primary-50/70" : "hover:bg-canvas"
                  )}
                >
                  <div
                    className={cn(
                      "h-8 w-8 rounded-full grid place-items-center text-[13px] font-semibold shrink-0 transition",
                      completed || active
                        ? "bg-primary text-white"
                        : "bg-canvas text-muted border border-line"
                    )}
                  >
                    {completed ? <Check size={16} /> : i + 1}
                  </div>
                  <span
                    className={cn(
                      "text-[13.5px] whitespace-nowrap",
                      active ? "text-primary font-semibold" : completed ? "text-ink font-medium" : "text-ink-soft"
                    )}
                  >
                    {i + 1}. {label}
                  </span>
                </button>
                {i < STEPS.length - 1 && (
                  <div className={cn("flex-1 h-px mx-3", i < step ? "bg-primary/50" : "bg-line")} />
                )}
              </div>
            );
          })}
        </div>
      </Card>

      {/* =================================================================
          STEP 1 PAGE: SELECT AOI (Interactive Map + Drag Points + Move AOI)
         ================================================================= */}
      {step === 0 && (
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-3 sm:gap-5">
          <Card className="xl:col-span-2 p-2.5 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2 sm:mb-3">
              <div className="flex items-center gap-1.5">
                <h3 className="text-[14px] sm:text-[17px] font-semibold flex items-center gap-1.5">
                  <MapPin size={16} className="text-primary" />
                  Area of Interest (AOI)
                </h3>
                <span className="text-[11px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 rounded">
                  Leaflet Live
                </span>
              </div>
              <div className="flex items-center gap-2">
                <span className="hidden md:inline-flex items-center gap-1 text-[11px] text-muted bg-canvas px-2 py-1 rounded border border-line">
                  <Move size={11} className="text-teal" /> Drag points to reshape · Drag AOI polygon to move
                </span>
                <button
                  type="button"
                  onClick={() => setShowAoiModal(true)}
                  className="inline-flex items-center gap-1 h-7 sm:h-9 px-2 sm:px-3 rounded-lg border border-line-strong text-[11px] sm:text-[13px] text-ink-soft hover:bg-canvas hover:text-primary transition"
                >
                  <ScanLine size={13} /> Details
                </button>
              </div>
            </div>

            <LeafletAoiMap
              className="h-[280px] sm:h-[460px]"
              initialPreset="ladakh"
              initialCoordinates={aoi.coordinates}
              onAoiChange={(newAoi) => setAoi(newAoi)}
            />

            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted mt-2.5 px-0.5">
              <span className="flex items-center gap-1">
                <Lock size={11} className="text-primary" />
                Locked: <strong className="text-ink">{aoi.formattedLocation}</strong>
                <span className="text-ink-soft">({aoi.coordinates.length} vertices)</span>
              </span>
              <span>Drag white nodes (right-click to remove) · Select AOI to translate entire zone</span>
            </div>
          </Card>

          {/* Right AOI Overview & Step Navigation */}
          <div className="space-y-3 sm:space-y-5 flex flex-col">
            <Card className="p-3 sm:p-5 space-y-4">
              <h3 className="text-[15px] sm:text-[17px] font-semibold text-ink">Selected Region Summary</h3>

              <div className="rounded-xl bg-canvas/70 border border-line p-3.5 space-y-2.5 text-[12.5px]">
                <div className="flex justify-between gap-2">
                  <span className="text-muted">Target Region</span>
                  <span className="font-semibold text-ink text-right">{aoi.regionName || "Custom AOI"}</span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-muted">Centroid</span>
                  <span className="font-mono text-ink text-right">{aoi.formattedLocation}</span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-muted">Coverage Area</span>
                  <span className="font-semibold text-primary text-right">{aoi.areaKm2} km²</span>
                </div>
                <div className="flex justify-between gap-2">
                  <span className="text-muted">Polygon Nodes</span>
                  <span className="font-semibold text-ink text-right">{aoi.coordinates.length} draggable points</span>
                </div>
              </div>

              <div className="rounded-xl border border-teal/25 bg-teal-50/40 p-3 text-[12px] text-ink-soft space-y-1">
                <div className="font-semibold text-teal">Interactive Map Controls</div>
                <div>• Drag any white corner circle to reshape the boundary.</div>
                <div>• Click the orange AOI polygon (or <strong>Move AOI</strong>) and drag it anywhere to relocate the entire frame.</div>
                <div>• Right-click any vertex (when &gt;3 nodes) to remove it.</div>
              </div>

              <div className="pt-1">
                <Link
                  href="/upload"
                  className="inline-flex items-center gap-1.5 text-[12px] text-primary hover:underline font-medium"
                >
                  <UploadCloud size={14} /> Or upload a multi-band GeoTIFF directly →
                </Link>
              </div>
            </Card>

            <Card className="p-3 sm:p-5">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-[14px] sm:text-[15.5px] font-semibold">Estimated Processing</h3>
                <span className="text-[11px] text-muted">Live AOI sizing</span>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <Estimate icon={<Square className="text-primary" size={15} />} label="Area" value={`${aoi.areaKm2} km²`} />
                <Estimate icon={<Clock className="text-teal" size={15} />} label="Est. Time" value={estimatedTimeStr} />
                <Estimate icon={<Database className="text-teal" size={15} />} label="Artifacts" value={`${estimatedStorageGb} GB`} />
              </div>
            </Card>

            <div className="mt-auto flex items-center justify-between gap-2 pt-1">
              <Button variant="secondary" className="h-10 sm:h-11 px-4" onClick={() => router.push("/dashboard")}>
                Cancel
              </Button>
              <Button className="h-10 sm:h-11 px-5 gap-1.5" onClick={() => setStep(1)}>
                Next: Configure Model <ArrowRight size={15} />
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* =================================================================
          STEP 2 PAGE: CONFIGURE MODEL
         ================================================================= */}
      {step === 1 && (
        <div className="max-w-5xl mx-auto">
          <Card className="p-4 sm:p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
              <div>
                <h2 className="text-[17px] sm:text-[20px] font-semibold text-ink">Step 2 · Configure Model &amp; Pipeline</h2>
                <p className="text-[12.5px] text-muted">
                  AOI Target: <strong className="text-ink">{aoi.regionName || "Selected AOI"}</strong> ({aoi.areaKm2} km² · {aoi.formattedLocation})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setStep(0)}
                className="text-[12.5px] font-medium text-primary hover:underline"
              >
                Adjust AOI on Map
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Field label="Project Workspace" required>
                <select className="select h-11" value={project} onChange={(e) => setProject(e.target.value)}>
                  {projectOptions.map((opt) => (
                    <option key={opt} value={opt}>{opt}</option>
                  ))}
                </select>
              </Field>
              <Field label="Enhancement Job Name" required>
                <input
                  className="input h-11"
                  value={jobName}
                  onChange={(e) => setJobName(e.target.value)}
                  placeholder="e.g. SR_v2_Ladakh_AOI_01"
                />
              </Field>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Field label="Satellite Source" required>
                <select className="select h-11" value={source} onChange={(e) => setSource(e.target.value)}>
                  {SATELLITE_SOURCES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
                </select>
              </Field>
              <div className="flex items-end">
                <div className="w-full rounded-lg border border-line-strong px-3.5 h-11 flex items-center gap-2.5 bg-canvas/40">
                  <ScanLine size={15} className="text-muted shrink-0" />
                  <div className="leading-tight min-w-0">
                    <div className="text-[13px] font-medium text-ink truncate">{sourceDetail?.split(" · ")[0]}</div>
                    <div className="text-[11px] text-muted truncate">{sourceDetail?.split(" · ")[1]}</div>
                  </div>
                </div>
              </div>
            </div>

            <div>
              <label className="field-label text-[13px] mb-2">Model Architecture Selector <span className="text-primary">*</span></label>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {MODEL_OPTIONS.map((m) => {
                  const Icon = MODEL_ICONS[m.key];
                  const active = model === m.key;
                  return (
                    <button
                      key={m.key}
                      type="button"
                      onClick={() => setModel(m.key)}
                      className={cn(
                        "text-left rounded-xl border p-3.5 transition relative cursor-pointer",
                        active ? "border-primary bg-primary-50/50 ring-1 ring-primary/30" : "border-line hover:border-line-strong"
                      )}
                    >
                      <span className={cn("absolute right-3 top-3 h-4 w-4 rounded-full border grid place-items-center", active ? "border-primary" : "border-line-strong")}>
                        {active && <span className="h-2 w-2 rounded-full bg-primary" />}
                      </span>
                      <Icon size={22} className={cn("mb-3", active ? "text-primary" : "text-teal")} />
                      <div className="text-[14px] font-semibold text-ink leading-tight">{m.name}</div>
                      <div className="text-[11.5px] text-muted mt-1 leading-snug">{m.description}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-5 pt-1">
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="field-label text-[13px] mb-0">Target Spatial Resolution</label>
                  <span className="text-primary font-semibold text-[14px]">{resolution.toFixed(1)}m / pixel</span>
                </div>
                <input
                  type="range"
                  min={2.5}
                  max={10}
                  step={0.5}
                  value={12.5 - resolution}
                  onChange={(e) => setResolution(12.5 - Number(e.target.value))}
                  className="w-full accent-primary h-1.5"
                />
                <div className="flex justify-between text-[11.5px] text-muted mt-1">
                  <span>10.0m (Native LR)</span>
                  <span>2.5m (4× GeoSRNet)</span>
                </div>
              </div>

              <div>
                <label className="field-label text-[13px] mb-2">Spectral Band Selection <span className="text-primary">*</span></label>
                <div className="flex flex-wrap gap-5 pt-1">
                  <Checkbox checked={bands.rgb} onChange={(v) => setBands((b) => ({ ...b, rgb: v }))} label="RGB (B2/B3/B4)" />
                  <Checkbox checked={bands.nir} onChange={(v) => setBands((b) => ({ ...b, nir: v }))} label="NIR (B8)" />
                  <Checkbox checked={bands.swir} onChange={(v) => setBands((b) => ({ ...b, swir: v }))} label="SWIR (B11/B12)" />
                </div>
              </div>
            </div>

            <div className="pt-4 border-t border-line flex items-center justify-between gap-3">
              <Button variant="secondary" className="h-11 px-4 gap-1.5" onClick={() => setStep(0)}>
                <ArrowLeft size={15} /> Back: Select AOI
              </Button>
              <Button
                className="h-11 px-5 gap-1.5"
                onClick={() => {
                  if (!jobName.trim()) {
                    toast("Please enter a Job Name", "error");
                    return;
                  }
                  if (selectedBandsList.length === 0) {
                    toast("Select at least one spectral band", "error");
                    return;
                  }
                  setStep(2);
                }}
              >
                Next: Review &amp; Submit <ArrowRight size={15} />
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* =================================================================
          STEP 3 PAGE: REVIEW & SUBMIT
         ================================================================= */}
      {step === 2 && (
        <div className="max-w-5xl mx-auto space-y-4">
          <Card className="p-4 sm:p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
              <div>
                <h2 className="text-[17px] sm:text-[20px] font-semibold text-ink">Step 3 · Review &amp; Submit Pipeline Job</h2>
                <p className="text-[12.5px] text-muted">Verify your AOI boundaries and super-resolution parameters before queueing inference.</p>
              </div>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 border border-emerald-200 px-3 py-1 text-[12px] font-semibold text-emerald-700">
                <CheckCircle2 size={14} /> Ready to Queue
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Review Panel A: AOI */}
              <div className="rounded-xl border border-line bg-canvas/40 p-4 space-y-3">
                <div className="flex items-center justify-between border-b border-line pb-2">
                  <h3 className="text-[14.5px] font-semibold text-ink flex items-center gap-1.5">
                    <MapPin size={15} className="text-primary" /> 1. Area of Interest
                  </h3>
                  <button type="button" onClick={() => setStep(0)} className="text-[12px] font-medium text-primary hover:underline">
                    Edit AOI
                  </button>
                </div>
                <div className="space-y-2 text-[13px]">
                  <div className="flex justify-between"><span className="text-muted">Region Target</span><span className="font-semibold text-ink">{aoi.regionName || "Custom AOI"}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Centroid Coordinates</span><span className="font-mono text-ink">{aoi.formattedLocation}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Surface Area</span><span className="font-semibold text-primary">{aoi.areaKm2} km²</span></div>
                  <div className="flex justify-between"><span className="text-muted">Polygon Boundary</span><span className="font-medium text-ink">{aoi.coordinates.length} vertices (EPSG:4326)</span></div>
                </div>
                <div className="pt-1 flex items-center gap-3">
                  <button type="button" onClick={() => setShowAoiModal(true)} className="text-[12px] font-medium text-teal hover:underline">
                    Inspect Vertex Coordinates
                  </button>
                  <button type="button" onClick={copyGeoJson} className="text-[12px] font-medium text-ink-soft hover:underline">
                    Copy GeoJSON
                  </button>
                </div>
              </div>

              {/* Review Panel B: Model Config */}
              <div className="rounded-xl border border-line bg-canvas/40 p-4 space-y-3">
                <div className="flex items-center justify-between border-b border-line pb-2">
                  <h3 className="text-[14.5px] font-semibold text-ink flex items-center gap-1.5">
                    <LayersIcon size={15} className="text-teal" /> 2. Model Configuration
                  </h3>
                  <button type="button" onClick={() => setStep(1)} className="text-[12px] font-medium text-primary hover:underline">
                    Edit Model
                  </button>
                </div>
                <div className="space-y-2 text-[13px]">
                  <div className="flex justify-between"><span className="text-muted">Project Workspace</span><span className="font-semibold text-ink">{project}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Job Name</span><span className="font-mono text-ink">{jobName}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Satellite Source</span><span className="font-medium text-ink">{sourceObj?.label || source}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Model Architecture</span><span className="font-semibold text-primary">{selectedModelMeta?.name || model.toUpperCase()}</span></div>
                  <div className="flex justify-between"><span className="text-muted">Target Resolution</span><span className="font-medium text-ink">{resolution.toFixed(1)}m / pixel (4× gain)</span></div>
                  <div className="flex justify-between"><span className="text-muted">Bands</span><span className="font-medium text-ink">{selectedBandsList.join(", ")}</span></div>
                </div>
              </div>
            </div>

            {/* Estimates + Pipeline Execution Chain */}
            <div className="rounded-xl border border-line bg-surface p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-[13.5px] font-semibold text-ink">Execution Pipeline &amp; Resource Estimate</h4>
                <span className="text-[11.5px] text-muted">Runs under your authenticated login ID</span>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <Estimate icon={<Square className="text-primary" size={16} />} label="AOI Footprint" value={`${aoi.areaKm2} km²`} note="WGS84 UTM" />
                <Estimate icon={<Clock className="text-teal" size={16} />} label="Est. Runtime" value={estimatedTimeStr} note="Worker queue" />
                <Estimate icon={<Database className="text-teal" size={16} />} label="Artifact Bundle" value={`${estimatedStorageGb} GB`} note="GeoTIFF + PNGs" />
              </div>
            </div>

            <div className="pt-4 border-t border-line flex flex-wrap items-center justify-between gap-3">
              <Button variant="secondary" className="h-11 px-4 gap-1.5" onClick={() => setStep(1)}>
                <ArrowLeft size={15} /> Back: Configure Model
              </Button>
              <div className="flex items-center gap-2.5">
                <Button variant="secondary" className="h-11 px-4" onClick={() => router.push("/dashboard")}>
                  Cancel
                </Button>
                <Button onClick={submit} disabled={submitting} className="h-11 px-6 gap-2 font-semibold">
                  <Send size={15} /> {submitting ? "Submitting Job…" : "Submit Job"}
                </Button>
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* AOI Details Modal */}
      {showAoiModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-150">
          <div className="w-full max-w-lg rounded-2xl border border-line bg-surface p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <ScanLine className="text-primary" size={20} />
                <h3 className="text-[17px] font-semibold text-ink">Area of Interest (AOI) Specifications</h3>
              </div>
              <button
                type="button"
                onClick={() => setShowAoiModal(false)}
                className="h-8 w-8 rounded-lg hover:bg-canvas grid place-items-center text-muted hover:text-ink transition"
              >
                <X size={18} />
              </button>
            </div>

            <div className="space-y-3 text-[13px]">
              <div className="grid grid-cols-2 gap-3 p-3 rounded-xl bg-canvas">
                <div>
                  <span className="text-muted block text-[11px]">Region Target</span>
                  <span className="font-semibold text-ink">{aoi.regionName || "Locked AOI"}</span>
                </div>
                <div>
                  <span className="text-muted block text-[11px]">Calculated Surface Area</span>
                  <span className="font-semibold text-primary">{aoi.areaKm2} km²</span>
                </div>
                <div>
                  <span className="text-muted block text-[11px]">Centroid Coordinates</span>
                  <span className="font-mono text-ink text-[12px]">{aoi.formattedLocation}</span>
                </div>
                <div>
                  <span className="text-muted block text-[11px]">Coordinate Reference (CRS)</span>
                  <span className="font-mono text-ink text-[12px]">EPSG:4326 (WGS84)</span>
                </div>
              </div>

              <div>
                <span className="text-[12px] font-semibold text-ink block mb-1.5">
                  Polygon Boundary Vertices ({aoi.coordinates.length} Nodes):
                </span>
                <div className="rounded-lg border border-line p-2.5 font-mono text-[11px] text-muted space-y-1 bg-white max-h-36 overflow-y-auto">
                  {aoi.coordinates.map(([lat, lng], i) => (
                    <div key={i}>
                      {i + 1}. [{lat.toFixed(4)}° N, {lng.toFixed(4)}° E]
                    </div>
                  ))}
                  {aoi.coordinates.length > 0 && (
                    <div className="text-primary font-semibold">
                      {aoi.coordinates.length + 1}. [{aoi.coordinates[0][0].toFixed(4)}° N, {aoi.coordinates[0][1].toFixed(4)}° E] (Closure)
                    </div>
                  )}
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-line">
              <button
                type="button"
                onClick={copyGeoJson}
                className="h-10 px-4 rounded-lg border border-line bg-surface text-[13px] font-medium text-ink hover:bg-canvas transition"
              >
                Copy GeoJSON
              </button>
              <button
                type="button"
                onClick={() => setShowAoiModal(false)}
                className="h-10 px-5 rounded-lg bg-primary text-white text-[13px] font-semibold hover:bg-primary-hover shadow-sm transition"
              >
                Confirm AOI
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Field({ label, required, children }: { label: string; required?: boolean; children: React.ReactNode }) {
  return (
    <div>
      <label className="field-label">{label} {required && <span className="text-primary">*</span>}</label>
      {children}
    </div>
  );
}

function Estimate({ icon, label, value, note }: { icon: React.ReactNode; label: string; value: string; note?: string }) {
  return (
    <div className="flex items-start gap-2 sm:gap-3">
      <div className="h-8 w-8 sm:h-10 sm:w-10 rounded-lg bg-canvas grid place-items-center shrink-0">{icon}</div>
      <div className="min-w-0">
        <div className="text-[11px] sm:text-[12px] text-muted truncate">{label}</div>
        <div className="text-[13.5px] sm:text-[17px] font-semibold text-ink truncate">{value}</div>
        {note && <div className="text-[9.5px] sm:text-[11px] text-muted truncate">{note}</div>}
      </div>
    </div>
  );
}
