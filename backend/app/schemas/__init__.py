from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field

class JobStatus(str, Enum):
    created = "created"
    queued = "queued"
    processing = "processing"
    preprocessing = "preprocessing"
    inference = "inference"
    postprocessing = "postprocessing"
    validation = "validation"
    completed = "completed"
    done = "done"
    failed = "failed"

class ModelType(str, Enum):
    gan = "gan"
    diffusion = "diffusion"
    transformer = "transformer"
    cnn = "cnn"

class MetricRating(str, Enum):
    excellent = "excellent"
    good = "good"
    fair = "fair"
    poor = "poor"

class KpiTrendPoint(BaseModel):
    t: str
    v: float

# ---------- Dashboard ----------
class DashboardStats(BaseModel):
    total_projects: int
    active_projects: int
    total_jobs: int
    completed_jobs: int
    processing_jobs: int
    completed_this_month: int
    storage_used_tb: float
    storage_total_tb: float
    storage_used_gb: float = 0.0
    storage_total_gb: float = 0.0
    storage_used_pct: int = 0
    job_storage_mb: float = 0.0
    drives: list[dict] = []

class GpuClusterStatus(BaseModel):
    health: str
    utilization_pct: int
    trend: list[KpiTrendPoint]
    label: str = ""
    detail: str = ""

class StorageStatus(BaseModel):
    used_pct: int
    trend: list[KpiTrendPoint]
    used_gb: float = 0.0
    total_gb: float = 0.0
    detail: str = ""

class SystemStatus(BaseModel):
    gpu_cluster: GpuClusterStatus
    storage: StorageStatus
    api_services: dict
    data_ingestion: dict
    host: dict = {}

class JobSummary(BaseModel):
    job_id: str
    project: str
    status: JobStatus
    date: str
    resolution_gain: str
    stage: str | None = None
    progress: int | None = None
    compute_node: str | None = None
    gpu: str | None = None
    started: str | None = None
    eta: str | None = None
    lr_thumb: str | None = None
    sr_thumb: str | None = None
    uncertainty_thumb: str | None = None
    location: str | None = None
    area_km2: float | None = None
    model: str | None = None
    sr_resolution: str | None = None
    aoi_coordinates: list[list[float]] = []

class RecentJobPreview(BaseModel):
    job_id: str
    status: JobStatus
    area_km2: float
    location: str
    acquisition_date: str
    model: str
    resolution_gain: str
    lr_image: str
    sr_image: str
    uncertainty_image: str
    lr_resolution: str
    sr_resolution: str

class DashboardResponse(BaseModel):
    stats: DashboardStats
    system_status: SystemStatus
    recent_job: RecentJobPreview
    recent_jobs: list[JobSummary]
    last_updated: str
    active_project: Optional[str] = None
    aoi_features: list[dict] = []

# ---------- Queue ----------
class JobStageProgress(BaseModel):
    name: str
    state: str
    detail: str
    progress: int | None = None

class JobDetail(JobSummary):
    stages: list[JobStageProgress] = []
    tiles_processed: int = 0
    tiles_total: int = 0
    throughput_mbps: float = 0

class QueueStats(BaseModel):
    queued: int
    processing: int
    avg_progress_pct: int
    completed_today: int
    completed_total: int = 0
    failed: int
    total: int = 0

class GpuNode(BaseModel):
    name: str
    utilization_pct: int
    id: str | None = None
    gpu_type: str | None = None
    vendor: str | None = None
    status: str | None = None
    temperature_c: float | None = None
    power_draw_w: float | None = None
    power_limit_w: float | None = None
    vram_used_gb: float | None = None
    vram_total_gb: float | None = None
    fan_label: str | None = None
    clock_graphics_mhz: int | None = None
    compute_role: str | None = None

class ClusterLoad(BaseModel):
    health: str
    overall_utilization_pct: int
    trend: list[KpiTrendPoint]
    nodes: list[GpuNode]
    hostname: str | None = None
    os_label: str | None = None
    cpu_pct: int | None = None
    cpu_cores: int | None = None
    ram_used_gb: float | None = None
    ram_total_gb: float | None = None
    gpu_count: int = 0
    dedicated_count: int = 0
    integrated_count: int = 0
    active_backend: str | None = None

class QueueResponse(BaseModel):
    stats: QueueStats
    jobs: list[JobDetail]
    cluster: ClusterLoad
    total: int
    page: int
    rows_per_page: int

# ---------- Projects ----------
class TeamMember(BaseModel):
    initials: str
    name: str
    color: str

class JobRunDot(BaseModel):
    date: str
    status: JobStatus

class Project(BaseModel):
    id: str
    name: str
    status: str
    category: str
    description: str
    jobs: int
    last_updated: str
    total_area_km2: float
    complete_pct: int
    cover_image: str
    recent_runs: list[JobRunDot] = []
    team: list[TeamMember] = []

class ProjectsResponse(BaseModel):
    projects: list[Project]
    total: int
    page: int


class ProjectCreatePayload(BaseModel):
    name: str
    category: str = "Border Infrastructure"
    description: str = ""
    total_area_km2: float = 0.0
    cover_image: str = "ladakh-mtn"

# ---------- Comparison ----------
class CropArea(BaseModel):
    id: str
    label: str
    sub: str
    image: str

class PixelBand(BaseModel):
    band: str
    reflectance: float

class QualityMetric(BaseModel):
    key: str
    label: str
    value: str
    threshold: str
    pass_: bool = Field(alias="pass")

    class Config:
        populate_by_name = True

class ComparisonResponse(BaseModel):
    job_id: str
    lr_image: str
    sr_image: str
    lr_resolution: str
    sr_resolution: str
    coordinate: str
    crops: list[CropArea]
    pixel: dict
    metrics: list[QualityMetric]

# ---------- Validation ----------
class ValidationMetric(BaseModel):
    key: str
    label: str
    value: str
    unit: str
    delta: str
    delta_dir: str
    rating: MetricRating
    trend: list[KpiTrendPoint]

class MetricTrendRow(BaseModel):
    run: str
    psnr: float
    ssim: float
    sam: float
    ergas: float
    lpips: float

class TaskValidationRow(BaseModel):
    task: str
    metric: str
    result: float
    status: str
    reference: str
    evaluated: str

class ValidationResponse(BaseModel):
    job_id: str
    compare_against: str
    validated_at: str
    metrics: list[ValidationMetric]
    metric_trends: list[MetricTrendRow]
    correlation: dict
    tasks: list[TaskValidationRow]

# ---------- Settings ----------
class ModelOption(BaseModel):
    key: ModelType
    name: str
    description: str
    avg_time: str
    accuracy: MetricRating

class DataSource(BaseModel):
    id: str
    name: str
    detail: str
    status: str
    icon: str

class SettingsResponse(BaseModel):
    default_model: ModelType
    models: list[ModelOption]
    target_resolution: str
    bands: dict
    auto_cloud_masking: bool
    uncertainty_map: bool
    gpu_allocation: int
    priority: str
    estimated_cost_inr: float
    data_sources: list[DataSource]

# ---------- New Job ----------
class NewJobPayload(BaseModel):
    project: str
    job_name: str
    satellite_source: str
    model: ModelType
    target_resolution_m: float
    bands: list[str]
    aoi_coordinates: list[list[float]] = []
    area_km2: Optional[float] = 12.64
    location: Optional[str] = "34.2345° N, 77.5612° E"
    bounds: Optional[list[list[float]]] = None

class NewJobEstimate(BaseModel):
    area_km2: float
    estimated_time: str
    estimated_storage_gb: float
