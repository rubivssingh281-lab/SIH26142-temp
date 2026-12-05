from __future__ import annotations

import datetime
import re
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings
from app.core.dependencies import get_db
from app.db.models import Job, Project
from app.schemas import DashboardResponse
from app.services.host_telemetry import collect_host_telemetry
from app.services.providers import get_inference_status

router = APIRouter()

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
PROCESSING_STATUSES = {"queued", "processing", "preprocessing", "inference", "postprocessing", "validation"}
COMPLETED_STATUSES = {"completed", "done"}


def _job_aoi_polygon(job: Job) -> list[list[float]]:
    if job.aoi_coordinates and isinstance(job.aoi_coordinates, list) and len(job.aoi_coordinates) >= 3:
        return job.aoi_coordinates
    lat, lon = 34.2345, 77.5612
    if job.location:
        nums = re.findall(r"[-+]?\d*\.\d+|\d+", job.location)
        if len(nums) >= 2:
            lat, lon = float(nums[0]), float(nums[1])
    d = 0.018
    return [
        [round(lat + d, 4), round(lon - d, 4)],
        [round(lat + d, 4), round(lon + d, 4)],
        [round(lat - d, 4), round(lon + d, 4)],
        [round(lat - d, 4), round(lon - d, 4)],
    ]


@router.get("/dashboard", response_model=DashboardResponse)
async def dashboard(
    project: Optional[str] = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    now_ist = datetime.datetime.now(IST)
    now_utc = datetime.datetime.now(datetime.timezone.utc)

    t0 = time.perf_counter()
    # 1. Projects scoped to user ID / owner
    proj_stmt = select(Project).where(Project.owner_id == user_owner)
    projects = (await db.execute(proj_stmt)).scalars().all()

    # 2. Jobs scoped to user ID / owner (and optional project filter)
    job_stmt = select(Job).order_by(Job.created_at.desc())
    if user_owner != "anonymous":
        job_stmt = job_stmt.where(Job.owner_id == user_owner)
    else:
        job_stmt = job_stmt.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))

    all_jobs = (await db.execute(job_stmt)).scalars().all()
    db_latency_ms = max(1, round((time.perf_counter() - t0) * 1000))

    active_filter = project.strip() if project and project.strip().lower() not in ("all", "all projects", "") else None
    if active_filter:
        fl = active_filter.lower()
        jobs = [
            j for j in all_jobs
            if (j.project_id and j.project_id.lower() == fl)
            or (j.project_name and j.project_name.lower() == fl)
        ]
    else:
        jobs = all_jobs

    total_projects = len(projects)
    active_projects = sum(1 for p in projects if p.status == "active")
    total_jobs = len(jobs)
    completed_jobs = sum(1 for j in jobs if j.status in COMPLETED_STATUSES)
    processing_jobs = sum(1 for j in jobs if j.status in PROCESSING_STATUSES)

    completed_this_month = 0
    for j in jobs:
        if j.status in COMPLETED_STATUSES:
            ts = j.completed_at or j.created_at
            if ts is None:
                completed_this_month += 1
            else:
                ts_utc = ts if ts.tzinfo else ts.replace(tzinfo=datetime.timezone.utc)
                if ts_utc.year == now_utc.year and ts_utc.month == now_utc.month:
                    completed_this_month += 1

    storage_dir = Path(settings.LOCAL_STORAGE_DIR)
    storage_dir.mkdir(parents=True, exist_ok=True)
    host = collect_host_telemetry(str(storage_dir))

    job_storage_bytes = sum(int(j.storage_bytes or 0) for j in jobs)
    job_storage_mb = round(job_storage_bytes / (1024 ** 2), 2)

    ml_info = get_inference_status()
    is_geosrnet = ml_info.get("active_backend") == "geosrnet"
    model_label = str(ml_info.get("active_model_version") or "GeoSRNet_x4")

    # Latest job preview
    if jobs:
        latest = jobs[0]
        is_done = latest.status in COMPLETED_STATUSES
        latest_status = "completed" if is_done else latest.status
        gain = f"4x (10m → {latest.target_resolution_m or 2.5}m)"
        lr_img = f"/api/v1/jobs/{latest.id}/tiles/original" if is_done else "ladakh-urban"
        sr_img = f"/api/v1/jobs/{latest.id}/tiles/enhanced" if is_done else "ladakh-urban"
        unc_img = f"/api/v1/jobs/{latest.id}/tiles/uncertainty" if is_done else "ladakh-urban"
        acq_date = latest.created_at.astimezone(IST).strftime("%d %b %Y") if latest.created_at else now_ist.strftime("%d %b %Y")
        recent_job = {
            "job_id": latest.id,
            "status": latest_status,
            "area_km2": round(float(latest.area_km2 or 0.0), 2),
            "location": latest.location or "Sentinel-2 UTM Grid",
            "acquisition_date": acq_date,
            "model": f"{model_label} ({(latest.model or 'cnn').upper()})",
            "resolution_gain": gain,
            "lr_image": lr_img,
            "sr_image": sr_img,
            "uncertainty_image": unc_img,
            "lr_resolution": latest.lr_resolution or "10 m / pixel",
            "sr_resolution": latest.sr_resolution or f"{latest.target_resolution_m or 2.5} m / pixel",
        }
    else:
        recent_job = {
            "job_id": "NONE",
            "status": "created",
            "area_km2": 0.0,
            "location": "No AOI run yet",
            "acquisition_date": "—",
            "model": model_label,
            "resolution_gain": "4x (10m → 2.5m)",
            "lr_image": "empty",
            "sr_image": "empty",
            "uncertainty_image": "empty",
            "lr_resolution": "10 m / pixel",
            "sr_resolution": "2.5 m / pixel",
        }

    recent_jobs = []
    aoi_features = []
    for j in jobs[:12]:
        is_done = j.status in COMPLETED_STATUSES
        mapped_status = "completed" if is_done else j.status
        sr_t = f"/api/v1/jobs/{j.id}/tiles/enhanced" if is_done else "ladakh-urban"
        lr_t = f"/api/v1/jobs/{j.id}/tiles/original" if is_done else "ladakh-urban"
        unc_t = f"/api/v1/jobs/{j.id}/tiles/uncertainty" if is_done else "ladakh-urban"
        acq = j.created_at.astimezone(IST).strftime("%d %b %Y") if j.created_at else now_ist.strftime("%d %b %Y")
        poly = _job_aoi_polygon(j)
        recent_jobs.append({
            "job_id": j.id,
            "project": j.project_name or j.project_id or "Workspace",
            "status": mapped_status,
            "date": acq,
            "resolution_gain": "4x",
            "progress": j.progress or 0,
            "lr_thumb": lr_t,
            "sr_thumb": sr_t,
            "uncertainty_thumb": unc_t,
            "location": j.location or "Sentinel-2 UTM Grid",
            "area_km2": round(float(j.area_km2 or 0.0), 2),
            "model": f"{model_label} ({(j.model or 'cnn').upper()})",
            "sr_resolution": j.sr_resolution or f"{j.target_resolution_m or 2.5} m / pixel",
            "aoi_coordinates": poly,
        })
        aoi_features.append({
            "job_id": j.id,
            "project": j.project_name or j.project_id or "Workspace",
            "status": mapped_status,
            "location": j.location or "Sentinel-2 UTM Grid",
            "aoi_coordinates": poly,
            "sr_image": sr_t,
            "lr_image": lr_t,
            "uncertainty_image": unc_t,
            "area_km2": round(float(j.area_km2 or 0.0), 2),
            "model": f"{model_label} ({(j.model or 'cnn').upper()})",
            "date": acq,
        })

    host_gpus = host.get("gpus") or []
    gpu_summary = (
        f"{len(host_gpus)} GPU{'s' if len(host_gpus) != 1 else ''} · {host_gpus[0]['name']}"
        if host_gpus
        else host["device_name"]
    )
    gpu_tile_label = (
        f"GPUs ({host.get('dedicated_gpu_count', 0)}d / {host.get('integrated_gpu_count', 0)}i)"
        if host_gpus
        else "CPU / Compute"
    )
    return {
        "stats": {
            "total_projects": total_projects,
            "active_projects": active_projects,
            "total_jobs": total_jobs,
            "completed_jobs": completed_jobs,
            "processing_jobs": processing_jobs,
            "completed_this_month": completed_this_month,
            "storage_used_tb": host["disk_used_tb"],
            "storage_total_tb": host["disk_total_tb"],
            "storage_used_gb": host["disk_used_gb"],
            "storage_total_gb": host["disk_total_gb"],
            "storage_used_pct": host["disk_pct"],
            "job_storage_mb": job_storage_mb,
            "drives": host["drives"],
        },
        "system_status": {
            "gpu_cluster": {
                "health": "healthy" if ml_info.get("torch_available") else "degraded",
                "utilization_pct": max(int(host.get("gpu_util_pct") or 0), host["cpu_pct"]),
                "trend": host.get("gpu_trend") if host_gpus else host["cpu_trend"],
                "label": gpu_tile_label,
                "detail": f"{host['cpu_pct']}% CPU · {gpu_summary}",
            },
            "storage": {
                "used_pct": host["disk_pct"],
                "trend": host["ram_trend"],
                "used_gb": host["ram_used_gb"],
                "total_gb": host["ram_total_gb"],
                "detail": f"{host['ram_used_gb']} / {host['ram_total_gb']} GB RAM ({host['ram_pct']}%)",
            },
            "api_services": {
                "status": "operational",
                "latency_ms": db_latency_ms,
                "os": host["os_label"],
            },
            "data_ingestion": {
                "status": "active" if ml_info.get("use_real_geospatial") else "inactive",
                "backend": ml_info.get("active_backend", "geosrnet"),
                "weights_verified": bool(ml_info.get("weights_sha256_verified")),
            },
            "host": {
                **host,
                "db_latency_ms": db_latency_ms,
            },
        },
        "recent_job": recent_job,
        "recent_jobs": recent_jobs,
        "last_updated": now_ist.strftime("%I:%M:%S %p IST"),
        "active_project": active_filter,
        "aoi_features": aoi_features,
    }
