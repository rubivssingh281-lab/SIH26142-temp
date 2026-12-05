from __future__ import annotations

import asyncio
import datetime
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings
from app.core.dependencies import get_db
from app.db.models import Job
from app.repository.storage import object_storage
from app.schemas import QueueResponse
from app.services.host_telemetry import collect_host_telemetry
from app.services.orchestrator import _host_compute_labels
from app.services.providers import get_inference_status

logger = logging.getLogger(__name__)

router = APIRouter()

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
PROCESSING_STATUSES = {"processing", "preprocessing", "inference", "postprocessing", "validation"}
COMPLETED_STATUSES = {"completed", "done"}

_STAGE_LABELS = {
    "queued": "Queued for worker slot",
    "preparing_tensors": "Pre-processing GeoTIFF bands",
    "running_model": "GeoSRNet ×4 inference",
    "restoring_geo_metadata": "Restoring UTM & GeoTIFF tags",
    "computing_metrics": "Computing PSNR / SSIM / NDVI",
    "complete": "Completed",
}


def _fmt_duration(seconds: float) -> str:
    secs = max(1, round(seconds))
    if secs < 60:
        return f"{secs}s"
    mins, rem = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {rem:02d}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h {mins:02d}m"


def _compute_live_timing(j: Job, now_utc: datetime.datetime) -> tuple[str, str]:
    """Compute realistic live 'started' and 'est. completion' strings from DB timestamps."""
    is_done = j.status in COMPLETED_STATUSES
    progress = int(j.progress or 0)

    started_dt = j.started_at
    if started_dt and not started_dt.tzinfo:
        started_dt = started_dt.replace(tzinfo=datetime.timezone.utc)
    completed_dt = j.completed_at
    if completed_dt and not completed_dt.tzinfo:
        completed_dt = completed_dt.replace(tzinfo=datetime.timezone.utc)

    if started_dt:
        ts_ist = started_dt.astimezone(IST)
        elapsed_s = max(0.0, (now_utc - started_dt).total_seconds())
        if j.status in PROCESSING_STATUSES:
            started_str = f"{ts_ist.strftime('%I:%M:%S %p')} · {_fmt_duration(elapsed_s)} ago"
        else:
            started_str = ts_ist.strftime("%d %b %Y %I:%M %p")
    elif j.status == "queued":
        started_str = "Waiting for worker"
    else:
        started_str = "—"

    if is_done:
        if started_dt and completed_dt:
            dur = max(0.5, (completed_dt - started_dt).total_seconds())
            eta_str = f"Done in {_fmt_duration(dur)}"
        else:
            eta_str = "Completed"
    elif j.status == "failed":
        eta_str = "Failed · Retry available"
    elif j.status == "queued":
        area = max(1.0, float(j.area_km2 or 12.6))
        est_secs = max(4, min(180, round(area * 0.6)))
        eta_str = f"Queued · Est. ~{_fmt_duration(est_secs)}"
    elif started_dt:
        elapsed_s = max(0.5, (now_utc - started_dt).total_seconds())
        if progress >= 85:
            eta_str = f"Finalizing ({progress}%)"
        else:
            eff_prog = max(progress, 8)
            rem_s = max(2, round(elapsed_s * (100 - eff_prog) / eff_prog))
            eta_str = f"~{_fmt_duration(rem_s)} left ({progress}%)"
    else:
        eta_str = f"In Progress ({progress}%)"

    return started_str, eta_str


def _build_stages(job: Job) -> list[dict]:
    p = int(job.progress or 0)
    status = job.status
    if status in COMPLETED_STATUSES:
        psnr_txt = f" · PSNR {job.psnr:.2f} dB" if job.psnr else ""
        ssim_txt = f" · SSIM {job.ssim:.3f}" if job.ssim else ""
        return [
            {"name": "Pre-processing", "state": "completed", "detail": "Completed · Rasterio BOA"},
            {"name": "Model Inference", "state": "completed", "detail": f"Completed{psnr_txt}"},
            {"name": "Post-processing", "state": "completed", "detail": "Completed · GeoTIFF restored"},
            {"name": "Validation", "state": "completed", "detail": f"Completed{ssim_txt}"},
        ]
    if status == "failed":
        return [
            {"name": "Pre-processing", "state": "completed" if p >= 18 else "in_progress", "detail": job.error_message or "Stopped"},
            {"name": "Model Inference", "state": "pending", "detail": "Aborted"},
            {"name": "Post-processing", "state": "pending", "detail": "Aborted"},
            {"name": "Validation", "state": "pending", "detail": "Aborted"},
        ]
    if status == "queued":
        return [
            {"name": "Pre-processing", "state": "pending", "detail": "Queued"},
            {"name": "Model Inference", "state": "pending", "detail": "GeoSRNet ×4"},
            {"name": "Post-processing", "state": "pending", "detail": "GeoTIFF & PNGs"},
            {"name": "Validation", "state": "pending", "detail": "PSNR / SSIM / NDVI"},
        ]
    return [
        {"name": "Pre-processing", "state": "completed" if p >= 30 else "in_progress", "detail": "Completed" if p >= 30 else "Preparing tensors", "progress": p if p < 30 else None},
        {"name": "Model Inference", "state": "completed" if p >= 70 else ("in_progress" if p >= 30 else "pending"), "detail": "Completed" if p >= 70 else "GeoSRNet ×4", "progress": p if 30 <= p < 70 else None},
        {"name": "Post-processing", "state": "completed" if p >= 85 else ("in_progress" if p >= 70 else "pending"), "detail": "Completed" if p >= 85 else "GeoTIFF & PNGs", "progress": p if 70 <= p < 85 else None},
        {"name": "Validation", "state": "in_progress" if p >= 85 else "pending", "detail": "PSNR / SSIM / NDVI", "progress": p if p >= 85 else None},
    ]


def _preview_exists(job_id: str, rel_key: str) -> bool:
    try:
        return object_storage.read_object(job_id, rel_key) is not None
    except Exception:
        return False


@router.get("/queue", response_model=QueueResponse)
async def queue(
    page: int = 1,
    status: Optional[str] = None,
    project: Optional[str] = None,
    date_range: Optional[str] = None,
    q: Optional[str] = None,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    query = select(Job).order_by(Job.created_at.desc())
    if user_owner != "anonymous":
        query = query.where(Job.owner_id == user_owner)
    else:
        query = query.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))

    storage_dir = Path(settings.LOCAL_STORAGE_DIR)
    storage_dir.mkdir(parents=True, exist_ok=True)
    result, host = await asyncio.gather(
        asyncio.wait_for(db.execute(query), timeout=3.0),
        asyncio.to_thread(collect_host_telemetry, str(storage_dir)),
    )
    all_jobs = result.scalars().all()
    default_node, default_gpu = await asyncio.to_thread(_host_compute_labels)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff: Optional[datetime.datetime] = None
    if date_range == "today":
        cutoff = now_utc - datetime.timedelta(days=1)
    elif date_range == "7d":
        cutoff = now_utc - datetime.timedelta(days=7)
    elif date_range == "30d":
        cutoff = now_utc - datetime.timedelta(days=30)

    filtered = []
    for j in all_jobs:
        if cutoff and j.created_at:
            dt = j.created_at if j.created_at.tzinfo else j.created_at.replace(tzinfo=datetime.timezone.utc)
            if dt < cutoff:
                continue
        proj_label = j.project_name or j.project_id or "Workspace"
        if project and project != "all" and project.lower() not in proj_label.lower():
            continue
        if q:
            ql = q.lower()
            node_str = (j.compute_node or default_node).lower()
            if (
                ql not in j.id.lower()
                and ql not in (j.name or "").lower()
                and ql not in proj_label.lower()
                and ql not in node_str
            ):
                continue

        mapped_status = "completed" if j.status == "done" else j.status
        if status and status != "all":
            if status == "completed" and j.status not in COMPLETED_STATUSES:
                continue
            elif status == "processing" and j.status not in PROCESSING_STATUSES:
                continue
            elif status not in ("completed", "processing") and mapped_status != status:
                continue

        is_done = j.status in COMPLETED_STATUSES
        has_lr = is_done or _preview_exists(j.id, "preview/original.png")
        has_sr = is_done or _preview_exists(j.id, "preview/enhanced.png")
        started_str, eta_str = _compute_live_timing(j, now_utc)
        stage_txt = _STAGE_LABELS.get(str(j.stage or ""), str(j.stage or mapped_status))

        filtered.append({
            "job_id": j.id,
            "project": proj_label,
            "status": mapped_status,
            "stage": stage_txt,
            "date": j.created_at.astimezone(IST).strftime("%d %b %Y") if j.created_at else "",
            "resolution_gain": f"4x (10m → {j.target_resolution_m or 2.5}m)",
            "progress": int(j.progress or 0),
            "compute_node": j.compute_node or default_node,
            "gpu": j.gpu or default_gpu,
            "started": started_str,
            "eta": eta_str,
            "lr_thumb": f"/api/v1/jobs/{j.id}/tiles/original" if has_lr else f"pending:{j.id}",
            "sr_thumb": f"/api/v1/jobs/{j.id}/tiles/enhanced" if has_sr else f"pending:{j.id}",
            "tiles_processed": int(j.tiles_processed or 0),
            "tiles_total": int(j.tiles_total or 1),
            "throughput_mbps": float(j.throughput_mbps or 0.0),
            "stages": _build_stages(j),
        })

    queued_cnt = sum(1 for j in all_jobs if j.status == "queued")
    proc_cnt = sum(1 for j in all_jobs if j.status in PROCESSING_STATUSES)
    done_cnt = sum(1 for j in all_jobs if j.status in COMPLETED_STATUSES)
    failed_cnt = sum(1 for j in all_jobs if j.status == "failed")
    active_progress = [int(j.progress or 0) for j in all_jobs if j.status in PROCESSING_STATUSES]
    avg_prog = round(sum(active_progress) / len(active_progress)) if active_progress else (100 if done_cnt > 0 and proc_cnt == 0 else 0)

    ml_info = get_inference_status()
    host_gpus = host.get("gpus") or []
    cluster_nodes = []
    for g in host_gpus:
        cluster_nodes.append({
            "id": g.get("id"),
            "name": g.get("name"),
            "utilization_pct": int(g.get("utilization_pct") or 0),
            "gpu_type": g.get("gpu_type"),
            "vendor": g.get("vendor"),
            "status": g.get("status"),
            "temperature_c": g.get("temperature_c"),
            "power_draw_w": g.get("power_draw_w"),
            "power_limit_w": g.get("power_limit_w"),
            "vram_used_gb": g.get("vram_used_gb"),
            "vram_total_gb": g.get("vram_total_gb"),
            "fan_label": g.get("fan_label"),
            "clock_graphics_mhz": g.get("clock_graphics_mhz"),
            "compute_role": g.get("compute_role"),
        })
    cluster_nodes.append({
        "id": "host-cpu",
        "name": f"Host CPU ({host.get('cpu_cores', 4)} cores)",
        "utilization_pct": int(host.get("cpu_pct") or 0),
        "gpu_type": "cpu",
        "vendor": platform_cpu_vendor(host.get("os_label")),
        "status": "active" if proc_cnt > 0 else "standby",
        "temperature_c": host.get("acpi_temp_c"),
        "vram_used_gb": host.get("ram_used_gb"),
        "vram_total_gb": host.get("ram_total_gb"),
        "compute_role": "PyTorch + Rasterio Compute",
    })

    # Overall cluster utilization blends real GPU activity + host CPU + active job load
    gpu_peak = int(host.get("gpu_util_pct") or 0)
    cpu_pct = int(host.get("cpu_pct") or 0)
    overall_util = max(gpu_peak, cpu_pct if not host.get("cuda_available") else gpu_peak)
    trend_src = host.get("gpu_trend") if any(p["v"] > 0 for p in (host.get("gpu_trend") or [])) else host.get("cpu_trend", [])

    cluster = {
        "health": "healthy" if ml_info.get("torch_available") else "degraded",
        "overall_utilization_pct": overall_util,
        "trend": trend_src or [{"t": str(i), "v": overall_util} for i in range(12)],
        "nodes": cluster_nodes,
        "hostname": host.get("hostname"),
        "os_label": host.get("os_label"),
        "cpu_pct": cpu_pct,
        "cpu_cores": host.get("cpu_cores"),
        "ram_used_gb": host.get("ram_used_gb"),
        "ram_total_gb": host.get("ram_total_gb"),
        "gpu_count": len(host_gpus),
        "dedicated_count": int(host.get("dedicated_gpu_count") or 0),
        "integrated_count": int(host.get("integrated_gpu_count") or 0),
        "active_backend": str(ml_info.get("active_backend") or "geosrnet"),
    }

    rows_per_page = 10
    safe_page = max(1, int(page or 1))
    start_idx = (safe_page - 1) * rows_per_page
    paged_jobs = filtered[start_idx : start_idx + rows_per_page]

    return {
        "stats": {
            "queued": queued_cnt,
            "processing": proc_cnt,
            "avg_progress_pct": avg_prog,
            "completed_today": done_cnt,
            "completed_total": done_cnt,
            "failed": failed_cnt,
            "total": len(all_jobs),
        },
        "jobs": paged_jobs,
        "cluster": cluster,
        "total": len(filtered),
        "page": safe_page,
        "rows_per_page": rows_per_page,
    }


def platform_cpu_vendor(os_label: Optional[str]) -> str:
    return os_label or "Host System"
