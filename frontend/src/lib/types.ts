/**
 * भू DRISTI (Bhu DRISTI) — API data models.
 *
 * These TypeScript interfaces mirror the Pydantic schemas expected from the
 * FastAPI backend (see ../FASTAPI_CONTRACT.md). Both the built-in mock API
 * routes and a real FastAPI backend must serialize to these exact shapes so the
 * frontend integrates with either without code changes.
 */

export type JobStatus = "completed" | "processing" | "queued" | "failed" | "created" | "preprocessing" | "inference" | "postprocessing" | "validation" | "done";
export type ProjectStatus = "active" | "archived";
export type ModelType = "gan" | "diffusion" | "transformer" | "cnn";
export type MetricRating = "excellent" | "good" | "fair" | "poor";
export type SystemHealth = "healthy" | "degraded" | "down";

export interface KpiTrendPoint {
  t: string; // ISO-ish label
  v: number;
}

/* ------------------------------------------------------------------ Dashboard */

export interface DashboardStats {
  total_projects: number;
  active_projects: number;
  total_jobs: number;
  completed_jobs: number;
  processing_jobs: number;
  completed_this_month: number;
  storage_used_tb: number;
  storage_total_tb: number;
  storage_used_gb?: number;
  storage_total_gb?: number;
  storage_used_pct?: number;
  job_storage_mb?: number;
  drives?: Array<{ drive: string; used_gb: number; total_gb: number; pct: number }>;
}

export interface SystemStatus {
  gpu_cluster: { health: SystemHealth; utilization_pct: number; trend: KpiTrendPoint[]; label?: string; detail?: string };
  storage: { used_pct: number; trend: KpiTrendPoint[]; used_gb?: number; total_gb?: number; detail?: string };
  api_services: { status: "operational" | "down"; latency_ms?: number; os?: string };
  data_ingestion: { status: "active" | "inactive"; backend?: string; weights_verified?: boolean };
  host?: {
    cpu_pct?: number;
    cpu_cores?: number;
    ram_used_gb?: number;
    ram_total_gb?: number;
    ram_pct?: number;
    disk_used_gb?: number;
    disk_total_gb?: number;
    disk_pct?: number;
    drives?: Array<{ drive: string; used_gb: number; total_gb: number; pct: number }>;
    os_label?: string;
    hostname?: string;
    device_name?: string;
    cuda_available?: boolean;
    db_latency_ms?: number;
  };
}

export interface RecentJobPreview {
  job_id: string;
  status: JobStatus;
  area_km2: number;
  location: string;
  acquisition_date: string;
  model: string;
  resolution_gain: string;
  lr_image: string;
  sr_image: string;
  uncertainty_image: string;
  lr_resolution: string;
  sr_resolution: string;
}

export interface DashboardResponse {
  stats: DashboardStats;
  system_status: SystemStatus;
  recent_job: RecentJobPreview;
  recent_jobs: JobSummary[];
  last_updated: string;
  active_project?: string | null;
  aoi_features?: Array<{
    job_id: string;
    project: string;
    status: string;
    location: string;
    aoi_coordinates: number[][];
    sr_image?: string;
    lr_image?: string;
    uncertainty_image?: string;
    area_km2?: number;
    model?: string;
    date?: string;
  }>;
}

/* ----------------------------------------------------------------------- Jobs */

export interface JobStageProgress {
  name: string;
  state: "completed" | "in_progress" | "pending";
  detail: string;
  progress?: number;
}

export interface JobSummary {
  job_id: string;
  project: string;
  status: JobStatus;
  stage?: string;
  date: string;
  resolution_gain: string;
  progress?: number;
  compute_node?: string;
  gpu?: string;
  started?: string;
  eta?: string;
  lr_thumb?: string;
  sr_thumb?: string;
  uncertainty_thumb?: string;
  location?: string;
  area_km2?: number;
  model?: string;
  sr_resolution?: string;
  aoi_coordinates?: number[][];
}

export interface JobDetail extends JobSummary {
  stages: JobStageProgress[];
  tiles_processed: number;
  tiles_total: number;
  throughput_mbps: number;
}

export interface QueueStats {
  queued: number;
  processing: number;
  avg_progress_pct: number;
  completed_today: number;
  completed_total?: number;
  failed: number;
  total?: number;
}

export interface GpuNode {
  id?: string;
  name: string;
  utilization_pct: number;
  gpu_type?: string;
  vendor?: string;
  status?: string;
  temperature_c?: number | null;
  power_draw_w?: number | null;
  power_limit_w?: number | null;
  vram_used_gb?: number | null;
  vram_total_gb?: number | null;
  fan_label?: string | null;
  clock_graphics_mhz?: number | null;
  compute_role?: string | null;
}

export interface PhysicalGpu {
  id: string;
  index: number;
  name: string;
  vendor: string;
  gpu_type: "dedicated" | "integrated" | string;
  status: "active" | "standby" | "throttled" | string;
  luid?: string | null;
  pci_bus_id?: string | null;
  device_id?: string | null;
  driver_version?: string | null;
  pstate?: string | null;
  utilization_pct: number;
  memory_util_pct?: number;
  vram_used_mb: number;
  vram_total_mb: number;
  vram_used_gb: number;
  vram_total_gb: number;
  shared_used_mb: number;
  shared_total_mb: number;
  temperature_c?: number | null;
  power_draw_w?: number | null;
  power_limit_w?: number | null;
  fan_speed_pct?: number | null;
  fan_rpm?: number | null;
  fan_label?: string | null;
  clock_graphics_mhz?: number | null;
  clock_max_graphics_mhz?: number | null;
  clock_memory_mhz?: number | null;
  clock_max_memory_mhz?: number | null;
  clock_soc_mhz?: number | null;
  active_engines?: Record<string, number>;
  pytorch_cuda_active?: boolean;
  compute_role?: string;
  telemetry_source?: string;
  trend?: KpiTrendPoint[];
  current_task?: string;
  assigned_project?: string;
  active_jobs?: number;
  uptime?: string;
}

export interface ClusterLoad {
  health: SystemHealth;
  overall_utilization_pct: number;
  trend: KpiTrendPoint[];
  nodes: GpuNode[];
  hostname?: string;
  os_label?: string;
  cpu_pct?: number;
  cpu_cores?: number;
  ram_used_gb?: number;
  ram_total_gb?: number;
  gpu_count?: number;
  dedicated_count?: number;
  integrated_count?: number;
  active_backend?: string;
}

export interface QueueResponse {
  stats: QueueStats;
  jobs: JobDetail[];
  cluster: ClusterLoad;
  total: number;
  page: number;
  rows_per_page: number;
}

/* ------------------------------------------------------------------- Projects */

export interface TeamMember {
  initials: string;
  name: string;
  color: string;
}

export interface JobRunDot {
  date: string;
  status: JobStatus;
}

export interface Project {
  id: string;
  name: string;
  status: ProjectStatus;
  category: string;
  description: string;
  jobs: number;
  last_updated: string;
  total_area_km2: number;
  complete_pct: number;
  cover_image: string;
  recent_runs: JobRunDot[];
  team: TeamMember[];
}

export interface ProjectsResponse {
  projects: Project[];
  total: number;
  page: number;
}

/* ----------------------------------------------------------- Comparison Viewer */

export interface CropArea {
  id: string;
  label: string;
  sub: string;
  image: string;
}

export interface PixelBand {
  band: string;
  reflectance: number;
}

export interface QualityMetric {
  key: string;
  label: string;
  value: string;
  threshold: string;
  pass: boolean;
}

export interface ComparisonResponse {
  job_id: string;
  lr_image: string;
  sr_image: string;
  lr_resolution: string;
  sr_resolution: string;
  coordinate: string;
  crops: CropArea[];
  pixel: { coordinate: string; bands: PixelBand[]; valid: boolean };
  metrics: QualityMetric[];
}

/* --------------------------------------------------------- Validation Reports */

export interface ValidationMetric {
  key: string;
  label: string;
  value: string;
  unit: string;
  delta: string;
  delta_dir: "up" | "down";
  rating: MetricRating;
  trend: KpiTrendPoint[];
}

export interface MetricTrendRow {
  run: string;
  psnr: number;
  ssim: number;
  sam: number;
  ergas: number;
  lpips: number;
}

export interface TaskValidationRow {
  task: string;
  metric: string;
  result: number;
  status: "pass" | "fail";
  reference: string;
  evaluated: string;
}

export interface CorrelationPoint {
  uncertainty: number;
  error: number;
}

export interface ValidationResponse {
  job_id: string;
  compare_against: string;
  validated_at: string;
  metrics: ValidationMetric[];
  metric_trends: MetricTrendRow[];
  correlation: { r: number; points: CorrelationPoint[] };
  tasks: TaskValidationRow[];
}

/* ----------------------------------------------------------- New Job / Wizard */

export interface ModelOption {
  key: ModelType;
  name: string;
  description: string;
  avg_time: string;
  accuracy: MetricRating;
}

export interface NewJobEstimate {
  area_km2: number;
  estimated_time: string;
  estimated_storage_gb: number;
}

export interface NewJobPayload {
  project: string;
  job_name: string;
  satellite_source: string;
  model: ModelType;
  target_resolution_m: number;
  bands: string[];
  aoi_coordinates: number[][];
  area_km2?: number;
  location?: string;
  bounds?: number[][];
}

/* --------------------------------------------------------------------- Settings */

export interface DataSource {
  id: string;
  name: string;
  detail: string;
  status: "connected" | "disconnected";
  icon: string;
}

export interface SettingsResponse {
  default_model: ModelType;
  models: ModelOption[];
  target_resolution: string;
  bands: { rgb: boolean; nir: boolean; swir: boolean };
  auto_cloud_masking: boolean;
  uncertainty_map: boolean;
  gpu_allocation: number; // 1..8
  priority: "standard" | "high";
  estimated_cost_inr: number;
  data_sources: DataSource[];
}

/* --------------------------------------------------------------------- Shared */

export interface CurrentUser {
  name: string;
  role: string;
  initials: string;
}

/* ------------------------------------------------------------- Notifications */

export interface NotificationItem {
  id: string;
  type: "success" | "info" | "warning" | "alert";
  title: string;
  message: string;
  time: string;
  read: boolean;
  href: string;
  tag?: string;
}

export interface AlertRule {
  id: string;
  label?: string;
  event?: string;
  email: boolean;
  inApp: boolean;
  sms: boolean;
}

export interface NotificationPreferences {
  channels: { email: boolean; inApp: boolean; sms: boolean };
  jobAlerts: AlertRule[];
  teamAlerts: AlertRule[];
  frequency: string;
  quietHours: boolean;
  quietStart: string;
  quietEnd: string;
}

