from __future__ import annotations

import asyncio
import datetime
import logging
import random
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings
from app.core.dependencies import get_db
from app.core.errors import APIError
from app.db.models import Job, JobStage
from app.repository.storage import StorageRepository, object_storage, user_owns_job
from app.schemas import NewJobEstimate
from app.services import notification_service
from app.services.email_service import send_job_notification_email
from app.services.job_service import (
    JobService,
    ensure_project_exists,
    synthesize_aoi_geotiff,
)
from app.services.orchestrator import Orchestrator, _host_compute_labels

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/jobs/estimate", response_model=NewJobEstimate)
async def estimate(body: dict):
    area = float(body.get("area_km2", 12.64))
    minutes = max(20, round(area * 11))
    return {
        "area_km2": round(area, 2),
        "estimated_time": f"{minutes // 60}h {minutes % 60:02d}m",
        "estimated_storage_gb": round(area * 3.85, 1),
    }


@router.post("/jobs", status_code=201)
async def submit_job(
    request: Request,
    background_tasks: BackgroundTasks,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    content_type = request.headers.get("content-type", "")
    user_owner = owner_key(principal)
    user_email = principal.subject if "@" in principal.subject else settings.SMTP_FROM_EMAIL

    # Branch 1: Multipart file upload (GeoTIFF)
    if "multipart/form-data" in content_type:
        form = await request.form()
        file = form.get("file")
        if not file or not isinstance(file, UploadFile):
            raise APIError(400, "missing_file", "File field required for multipart uploads")

        chunks = []
        total_bytes = 0
        while True:
            chunk = await file.read(min(1024 * 1024, settings.MAX_UPLOAD_BYTES + 1 - total_bytes))
            if not chunk:
                break
            chunks.append(chunk)
            total_bytes += len(chunk)
            if total_bytes > settings.MAX_UPLOAD_BYTES:
                raise APIError(413, "oversized", "Uploaded file exceeds the maximum allowed size")

        file_bytes = b"".join(chunks)
        project_name = str(form.get("project") or "Custom GeoTIFF Uploads")
        model_choice = str(form.get("model") or "cnn").lower()
        auto_run = str(form.get("auto_run") or "false").lower() == "true"

        try:
            job_id = await JobService.create_job(
                db,
                file.filename,
                file_bytes,
                owner_id=user_owner,
                org_id=principal.org_id,
                project_name=project_name,
                model=model_choice,
            )
        except ValueError as e:
            if str(e) == "corrupt_file":
                raise APIError(400, "corrupt_file", "Uploaded file must be a valid GeoTIFF (.tif or .tiff)")
            if str(e) == "oversized":
                raise APIError(413, "oversized", "Uploaded file exceeds the configured upload or raster limits")
            if str(e) == "missing_bands":
                raise APIError(400, "missing_bands", "Uploaded raster contains too many bands")
            raise APIError(500, "internal_error", str(e))

        if auto_run:
            await JobService.enqueue_job(db, job_id, background_tasks=background_tasks)

        job_info = {
            "job_id": job_id,
            "project": project_name,
            "resolution_gain": "4x (10m → 2.5m)",
            "model": f"GeoSRNet ({model_choice.upper()})",
            "compute_node": "Local-CPU / GeoSRNet",
        }
        try:
            asyncio.create_task(asyncio.to_thread(send_job_notification_email, user_email, job_info, "queued"))
        except Exception:
            logger.exception("smtp_notification_failed_for_uploaded_job")

        await notification_service.create_notification(
            db,
            owner_id=user_owner,
            org_id=principal.org_id,
            notif_type="info",
            title=f"Job {job_id} Uploaded",
            message=f"GeoTIFF {file.filename} validated and staged under {project_name}.",
            href="/queue",
            tag="Upload",
        )

        return {"job_id": job_id, "status": "queued"}

    # Branch 2: JSON payload from Frontend wizard (NewJobPayload)
    if "application/json" not in content_type:
        raise RequestValidationError([{"loc": ["body"], "msg": "Field required", "type": "missing"}])
    try:
        body = await request.json()
    except Exception:
        raise RequestValidationError([{"loc": ["body"], "msg": "Invalid JSON", "type": "value_error.json"}])
    if not body:
        raise RequestValidationError([{"loc": ["body"], "msg": "Field required", "type": "missing"}])

    project_name = str(body.get("project") or "Ladakh Border Infrastructure")
    job_name = str(body.get("job_name") or "SR_v2_job")
    model_key = str(body.get("model") or "cnn").lower()
    target_res = float(body.get("target_resolution_m") or 2.5)
    source = str(body.get("satellite_source") or "sentinel-2")
    bands = body.get("bands") or ["RGB", "NIR"]
    aoi_coordinates = body.get("aoi_coordinates") or []
    try:
        area_km2 = round(float(body.get("area_km2") or 12.64), 2)
    except (ValueError, TypeError):
        area_km2 = 12.64
    location = str(body.get("location") or "34.2345° N, 77.5612° E")

    stamp = datetime.datetime.now().strftime("%Y%m%d")
    rand = random.randint(1000, 9999)
    job_id = f"SR_v2_{stamp}_{rand}"

    proj = await ensure_project_exists(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        project_name=project_name,
        area_km2=area_km2,
    )

    geotiff_bytes = synthesize_aoi_geotiff(
        aoi_coordinates=aoi_coordinates,
        location=location,
        area_km2=area_km2,
    )
    object_key = "input/original.tif"
    object_storage.write_object(job_id, object_key, geotiff_bytes)

    compute_node, gpu_label = await asyncio.to_thread(_host_compute_labels)
    job_data = {
        "id": job_id,
        "name": job_name,
        "project_id": proj.id,
        "project_name": proj.name,
        "owner_id": user_owner,
        "org_id": principal.org_id,
        "status": "queued",
        "stage": "queued",
        "model": model_key,
        "satellite_source": source,
        "target_resolution_m": target_res,
        "bands": bands,
        "aoi_coordinates": aoi_coordinates,
        "progress": 5,
        "area_km2": area_km2,
        "location": location,
        "compute_node": compute_node,
        "gpu": gpu_label,
        "lr_resolution": "10 m / pixel",
        "sr_resolution": f"{target_res} m / pixel",
        "lr_image_key": object_key,
        "storage_bytes": len(geotiff_bytes),
    }
    await StorageRepository.create_job(db, job_data)

    await JobService.enqueue_job(db, job_id, background_tasks=background_tasks)

    try:
        asyncio.create_task(
            asyncio.to_thread(
                send_job_notification_email,
                user_email,
                {
                    "job_id": job_id,
                    "project": proj.name,
                    "resolution_gain": f"4x (10m → {target_res}m)",
                    "model": model_key.upper(),
                    "area_km2": area_km2,
                    "location": location,
                },
                "created",
            )
        )
    except Exception as exc:
        logger.warning(f"Could not dispatch SMTP job created notification: {exc}")

    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="info",
        title=f"Job {job_id} Scheduled",
        message=f"Inference queued for {proj.name} ({location}, {area_km2} km² · {model_key.upper()}).",
        href="/queue",
        tag="Inference",
    )

    return {
        "job_id": job_id,
        "status": "queued",
        "submitted": job_name,
    }


@router.post("/jobs/{job_id}/simulate-complete")
async def simulate_complete_job(
    job_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    job = await StorageRepository.get_job(db, job_id)
    if not job:
        raise APIError(404, "not_found", "Job not found")
    if not user_owns_job(job, principal):
        raise APIError(403, "forbidden", "Job belongs to another user")

    if job.status != "done":
        if not object_storage.read_object(job_id, job.lr_image_key or "input/original.tif"):
            geotiff = synthesize_aoi_geotiff(job.aoi_coordinates, job.location, job.area_km2 or 12.64)
            object_storage.write_object(job_id, "input/original.tif", geotiff)
        await Orchestrator.run_pipeline(db, job_id)
        job = await StorageRepository.get_job(db, job_id)

    return {
        "status": "ok",
        "job": {
            "job_id": job.id,
            "project": job.project_name or job.project_id or "Workspace",
            "status": "completed" if job.status == "done" else job.status,
            "progress": job.progress,
            "psnr": job.psnr,
            "ssim": job.ssim,
        },
    }


@router.delete("/jobs/{job_id}")
async def cancel_job(
    job_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    res = await db.execute(select(Job).where(Job.id == job_id))
    job = res.scalar_one_or_none()
    if not job:
        raise APIError(404, "not_found", "Job not found")
    if job.owner_id and job.owner_id != user_owner and user_owner != "anonymous":
        raise APIError(403, "forbidden", "Job belongs to another user")

    for obj_key in (
        job.lr_image_key or "input/original.tif",
        job.sr_image_key or "preview/enhanced.png",
        job.uncertainty_image_key or "preview/uncertainty.png",
        "preview/original.png",
        "output/enhanced.tif",
        "output/uncertainty.tif",
        "metrics.json",
        "manifest.json",
        "applications/agriculture.json",
        "applications/urban.json",
        "applications/disaster.json",
    ):
        try:
            object_storage.delete_object(job_id, obj_key.replace(f"{job_id}/", ""))
        except Exception:
            pass

    await db.execute(delete(JobStage).where(JobStage.job_id == job_id))
    await db.execute(delete(Job).where(Job.id == job_id))
    await db.commit()
    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="system",
        title=f"Job {job_id} Deleted",
        message="Job record and generated GeoTIFF/preview artifacts were removed.",
        href="/queue",
        tag="Queue",
    )
    return {"status": "ok", "job_id": job_id, "message": f"Job {job_id} deleted"}


@router.get("/jobs")
async def list_jobs(
    page: int = 1,
    limit: int = 10,
    status: Optional[str] = None,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    query = select(Job).order_by(Job.created_at.desc())
    count_query = select(func.count(Job.id))

    if user_owner != "anonymous":
        query = query.where(Job.owner_id == user_owner)
        count_query = count_query.where(Job.owner_id == user_owner)
    else:
        query = query.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))
        count_query = count_query.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))

    if status:
        query = query.where(Job.status == status)
        count_query = count_query.where(Job.status == status)

    total = (await db.execute(count_query)).scalar() or 0
    query = query.limit(limit).offset((page - 1) * limit)
    result = await asyncio.wait_for(db.execute(query), timeout=3.0)
    db_jobs = result.scalars().all()

    jobs_list = [
        {
            "id": job.id,
            "name": job.name,
            "project_id": job.project_id,
            "project_name": job.project_name,
            "status": job.status,
            "stage": job.stage,
            "progress": job.progress,
            "model": job.model,
            "error_code": job.error_code,
            "error_message": job.error_message,
        }
        for job in db_jobs
    ]

    return {
        "jobs": jobs_list,
        "page": page,
        "total": total,
        "rows_per_page": limit,
    }


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    job = await asyncio.wait_for(StorageRepository.get_job(db, job_id), timeout=3.0)
    if not job:
        raise APIError(404, "not_found", "Job not found")

    user_owner = owner_key(principal)
    if job.owner_id and job.owner_id != user_owner and user_owner != "anonymous":
        raise APIError(403, "forbidden", "Job belongs to another user")

    lr_url = object_storage.get_presigned_url(job_id, job.lr_image_key) if job.lr_image_key else None

    return {
        "id": job.id,
        "name": job.name,
        "project_id": job.project_id,
        "project_name": job.project_name,
        "status": job.status,
        "stage": job.stage,
        "progress": job.progress,
        "model": job.model,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "lr_image_url": lr_url,
    }


class ConfigPayload(BaseModel):
    model: str
    target_resolution_m: float
    bands: list[str]
    aoi_coordinates: list[list[float]]


@router.patch("/jobs/{job_id}/config")
async def patch_config(
    job_id: str,
    config: ConfigPayload,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    existing = await StorageRepository.get_job(db, job_id)
    if existing and not user_owns_job(existing, principal):
        raise APIError(403, "forbidden", "Job belongs to another user")
    success, reason = await JobService.patch_config(db, job_id, config.model_dump())
    if not success:
        if reason == "not_found":
            raise APIError(404, "not_found", "Job not found")
        elif reason == "not_ready":
            raise APIError(409, "not_ready", "Job is not in 'created' state")
    return {"status": "ok"}


@router.post("/jobs/{job_id}/run", status_code=202)
async def run_job(
    job_id: str,
    background_tasks: BackgroundTasks,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    existing = await StorageRepository.get_job(db, job_id)
    if existing and not user_owns_job(existing, principal):
        raise APIError(403, "forbidden", "Job belongs to another user")
    success, reason = await JobService.enqueue_job(db, job_id, background_tasks=background_tasks)
    if not success:
        if reason == "not_found":
            raise APIError(404, "not_found", "Job not found")
        elif reason == "not_ready":
            raise APIError(409, "not_ready", "Job is not in 'created' state")
    return {"status": "queued"}


@router.post("/jobs/{job_id}/retry", status_code=202)
async def retry_job(
    job_id: str,
    background_tasks: BackgroundTasks,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    job = await StorageRepository.get_job(db, job_id)
    if not job:
        raise APIError(404, "not_found", "Job not found")
    if not user_owns_job(job, principal):
        raise APIError(403, "forbidden", "Job belongs to another user")
    if job.status in ("processing", "preprocessing", "inference", "postprocessing", "validation"):
        return {"status": job.status, "job_id": job.id, "message": "Job is already processing"}

    if not job.lr_image_key or not object_storage.read_object(job.id, job.lr_image_key):
        geotiff_bytes = synthesize_aoi_geotiff(
            aoi_coordinates=job.aoi_coordinates or [],
            location=job.location,
            area_km2=float(job.area_km2 or 12.64),
        )
        object_storage.write_object(job.id, "input/original.tif", geotiff_bytes)
        await StorageRepository.update_job(db, job.id, {"lr_image_key": "input/original.tif"})

    await StorageRepository.update_job(db, job.id, {
        "status": "queued",
        "stage": "queued",
        "progress": 0,
        "error_code": None,
        "error_message": None,
        "started_at": None,
        "completed_at": None,
    })
    await JobService.enqueue_job(db, job.id, background_tasks=background_tasks)
    await notification_service.create_notification(
        db,
        owner_id=owner_key(principal),
        org_id=principal.org_id,
        notif_type="info",
        title=f"Job {job.id} Re-queued",
        message=f"Retrying GeoSRNet ×4 pipeline for {job.project_name or job.name}.",
        href="/queue",
        tag="Retry",
    )
    return {"status": "queued", "job_id": job.id, "message": "Job re-queued for GeoSRNet inference"}
