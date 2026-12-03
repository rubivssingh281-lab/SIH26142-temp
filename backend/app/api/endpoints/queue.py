from __future__ import annotations

import asyncio
import datetime
import logging
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.dependencies import get_db
from app.db.models import Job
from app.schemas import QueueResponse
from app.services.providers import get_inference_status

logger = logging.getLogger(__name__)

router = APIRouter()

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
PROCESSING_STATUSES = {"processing", "preprocessing", "inference", "postprocessing", "validation"}
COMPLETED_STATUSES = {"completed", "done"}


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
            {"name": "Pre-processing", "state": "completed" if p >= 15 else "in_progress", "detail": job.error_message or "Stopped"},
            {"name": "Model Inference", "state": "pending", "detail": "Aborted"},
            {"name": "Post-processing", "state": "pending", "detail": "Aborted"},
            {"name": "Validation", "state": "pending", "detail": "Aborted"},
        ]
    return [
        {"name": "Pre-processing", "state": "completed" if p >= 30 else "in_progress", "detail": "Completed" if p >= 30 else "Preparing tensors"},
        {"name": "Model Inference", "state": "completed" if p >= 70 else ("in_progress" if p >= 30 else "pending"), "detail": "GeoSRNet ×4", "progress": p if 30 <= p < 70 else None},
        {"name": "Post-processing", "state": "completed" if p >= 85 else ("in_progress" if p >= 70 else "pending"), "detail": "GeoTIFF & PNGs"},
        {"name": "Validation", "state": "in_progress" if p >= 85 else "pending", "detail": "PSNR / SSIM / NDVI"},
    ]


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

    result = await asyncio.wait_for(db.execute(query), timeout=3.0)
    all_jobs = result.scalars().all()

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
            if ql not in j.id.lower() and ql not in (j.name or "").lower() and ql not in proj_label.lower():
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
        filtered.append({
            "job_id": j.id,
            "project": proj_label,
            "status": mapped_status,
            "date": j.created_at.astimezone(IST).strftime("%d %b %Y") if j.created_at else "",
            "resolution_gain": f"4x (10m → {j.target_resolution_m or 2.5}m)",
            "progress": int(j.progress or 0),
            "compute_node": j.compute_node or "Local-Worker-01",
            "gpu": j.gpu or "GeoSRNet_x4 (CPU)",
            "started": j.started_at.astimezone(IST).strftime("%d %b %Y %I:%M %p") if j.started_at else "—",
            "eta": "Completed" if is_done else ("Failed" if j.status == "failed" else "In Progress"),
            "lr_thumb": f"/api/v1/jobs/{j.id}/tiles/original" if is_done else "ladakh-01",
            "sr_thumb": f"/api/v1/jobs/{j.id}/tiles/enhanced" if is_done else "ladakh-01",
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
    avg_prog = round(sum(active_progress) / len(active_progress)) if active_progress else (100 if done_cnt > 0 else 0)

    ml_info = get_inference_status()
    util = min(95, 12 + proc_cnt * 25)
    cluster = {
        "health": "healthy" if ml_info.get("torch_available") else "degraded",
        "overall_utilization_pct": util,
        "trend": [{"t": str(i), "v": min(95, util + (i % 4) * 3)} for i in range(16)],
        "nodes": [
            {"name": f"GeoSRNet-{str(ml_info.get('device', 'cpu')).upper()}-01", "utilization_pct": util},
            {"name": "Rasterio-Preproc-01", "utilization_pct": min(90, 8 + proc_cnt * 15)},
        ],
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
            "failed": failed_cnt,
        },
        "jobs": paged_jobs,
        "cluster": cluster,
        "total": len(filtered),
        "page": safe_page,
        "rows_per_page": rows_per_page,
    }
