from __future__ import annotations

import datetime
import shutil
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
from app.services.providers import get_inference_status

router = APIRouter()

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
PROCESSING_STATUSES = {"queued", "processing", "preprocessing", "inference", "postprocessing", "validation"}
COMPLETED_STATUSES = {"completed", "done"}


def _disk_stats() -> tuple[int, float]:
    target = Path(settings.LOCAL_STORAGE_DIR)
    target.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(target)
    used_pct = round((usage.used / usage.total) * 100) if usage.total else 0
    total_tb = round(usage.total / (1024 ** 4), 2)
    return used_pct, max(total_tb, 0.1)


@router.get("/dashboard", response_model=DashboardResponse)
async def dashboard(
    project: Optional[str] = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    now_ist = datetime.datetime.now(IST)
    now_utc = datetime.datetime.now(datetime.timezone.utc)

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

    storage_bytes = sum(int(j.storage_bytes or 0) for j in jobs)
    storage_used_tb = round(storage_bytes / (1024 ** 4), 4)
    disk_used_pct, disk_total_tb = _disk_stats()

    ml_info = get_inference_status()
    is_geosrnet = ml_info.get("active_backend") == "geosrnet"
    model_label = str(ml_info.get("active_model_version") or "GeoSRNet_x4")

    # Build sparkline trends from recent job activity
    recent_progress = [int(j.progress or 0) for j in reversed(jobs[:12])]
    while len(recent_progress) < 12:
        recent_progress.insert(0, 20 if is_geosrnet else 10)
    gpu_trend = [{"t": str(i), "v": v} for i, v in enumerate(recent_progress)]
    storage_trend = [{"t": str(i), "v": disk_used_pct} for i in range(12)]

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

    recent_jobs = [
        {
            "job_id": j.id,
            "project": j.project_name or j.project_id or "Workspace",
            "status": "completed" if j.status in COMPLETED_STATUSES else j.status,
            "date": j.created_at.astimezone(IST).strftime("%d %b %Y") if j.created_at else now_ist.strftime("%d %b %Y"),
            "resolution_gain": "4x",
            "progress": j.progress or 0,
        }
        for j in jobs[:6]
    ]

    aoi_features = [
        {
            "job_id": j.id,
            "project": j.project_name or j.project_id or "Workspace",
            "status": "completed" if j.status in COMPLETED_STATUSES else j.status,
            "location": j.location or "",
            "aoi_coordinates": j.aoi_coordinates or [],
        }
        for j in jobs[:10]
        if j.aoi_coordinates
    ]

    return {
        "stats": {
            "total_projects": total_projects,
            "active_projects": active_projects,
            "total_jobs": total_jobs,
            "completed_jobs": completed_jobs,
            "processing_jobs": processing_jobs,
            "completed_this_month": completed_this_month,
            "storage_used_tb": storage_used_tb,
            "storage_total_tb": disk_total_tb,
        },
        "system_status": {
            "gpu_cluster": {
                "health": "healthy" if ml_info.get("torch_available") else "degraded",
                "utilization_pct": min(95, 15 + processing_jobs * 20),
                "trend": gpu_trend,
            },
            "storage": {"used_pct": disk_used_pct, "trend": storage_trend},
            "api_services": {"status": "operational"},
            "data_ingestion": {"status": "active"},
        },
        "recent_job": recent_job,
        "recent_jobs": recent_jobs,
        "last_updated": now_ist.strftime("%I:%M:%S %p IST"),
        "active_project": active_filter,
        "aoi_features": aoi_features,
    }
