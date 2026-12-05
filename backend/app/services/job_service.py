from __future__ import annotations

import asyncio
import logging
import math
import re
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
from fastapi import BackgroundTasks
from PIL import Image
from PIL.Image import DecompressionBombError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import Project
from app.repository.storage import StorageRepository, object_storage
from app.workers.tasks import process_job

logger = logging.getLogger(__name__)


def slugify_project(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "default-project").strip().lower()).strip("-")
    return slug or f"project-{uuid.uuid4().hex[:6]}"


async def ensure_project_exists(
    db: AsyncSession,
    owner_id: str,
    org_id: Optional[str],
    project_name: str,
    area_km2: float = 0.0,
    category: str = "Border Infrastructure",
    description: str = "",
) -> Project:
    clean_name = (project_name or "Default Workspace").strip()
    slug = slugify_project(clean_name)
    project_id = f"{slug}-{uuid.uuid5(uuid.NAMESPACE_DNS, f'{owner_id}:{slug}').hex[:6]}"

    res = await db.execute(
        select(Project).where(Project.owner_id == owner_id, Project.name == clean_name)
    )
    existing = res.scalar_one_or_none()
    if existing:
        return existing

    proj = Project(
        id=project_id,
        owner_id=owner_id,
        org_id=org_id,
        name=clean_name,
        status="active",
        category=category,
        description=description or f"Super-resolution observation workspace for {clean_name}.",
        total_area_km2=round(float(area_km2 or 0.0), 2),
        cover_image="ladakh-mtn",
    )
    db.add(proj)
    await db.commit()
    await db.refresh(proj)
    return proj


def synthesize_aoi_geotiff(
    aoi_coordinates: list[list[float]] | None = None,
    location: str | None = None,
    area_km2: float = 12.64,
    width: int = 48,
    height: int = 48,
) -> bytes:
    """Create a georeferenced 4-band Sentinel-2 10m UTM GeoTIFF seeded from the AOI."""
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    lat, lon = 34.2345, 77.5612
    if aoi_coordinates and len(aoi_coordinates) > 0:
        lats = [float(pt[0]) for pt in aoi_coordinates if len(pt) >= 2]
        lons = [float(pt[1]) for pt in aoi_coordinates if len(pt) >= 2]
        if lats and lons:
            lat = sum(lats) / len(lats)
            lon = sum(lons) / len(lons)
    elif location:
        nums = re.findall(r"[-+]?\d*\.\d+|\d+", location)
        if len(nums) >= 2:
            lat, lon = float(nums[0]), float(nums[1])

    zone = max(1, min(60, int((lon + 180.0) / 6.0) + 1))
    epsg = f"EPSG:{32600 + zone if lat >= 0 else 32700 + zone}"
    easting = 500000.0 + (lon - ((zone - 1) * 6 - 180 + 3)) * 85000.0
    northing = lat * 111000.0 if lat >= 0 else 10000000.0 + lat * 111000.0

    # Deterministic spatial structure seeded from AOI coordinates
    seed = abs(int((lat * 10000 + lon * 10000))) % (2**31 - 1)
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    xn = x / float(width)
    yn = y / float(height)

    phase = float(rng.uniform(0.5, 3.0))
    terrain = 0.5 + 0.3 * np.sin(xn * 6.0 + phase) * np.cos(yn * 5.0 - phase)
    parcels = ((np.floor(xn * 6 + rng.uniform()) + np.floor(yn * 6)) % 2) * 0.08
    roads = np.where((np.abs(xn - 0.45) < 0.04) | (np.abs(yn - 0.52) < 0.04), 0.14, 0.0)
    noise = rng.normal(0.0, 0.015, size=(height, width)).astype(np.float32)

    b02 = np.clip(0.06 + 0.12 * terrain + roads + noise, 0.02, 0.85)
    b03 = np.clip(0.08 + 0.16 * terrain + parcels * 0.6 + roads + noise, 0.02, 0.85)
    b04 = np.clip(0.07 + 0.18 * (1.0 - terrain * 0.5) + parcels + roads + noise, 0.02, 0.85)
    b08 = np.clip(0.18 + 0.28 * terrain + parcels * 1.4 - roads * 0.4 + noise, 0.02, 0.90)
    stack = np.stack([b02, b03, b04, b08]).astype(np.float32)

    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": 4,
        "dtype": "float32",
        "crs": epsg,
        "transform": from_origin(easting, northing, 10.0, 10.0),
        "compress": "deflate",
    }
    with MemoryFile() as mem:
        with mem.open(**profile) as dst:
            dst.write(stack)
            dst.descriptions = ("B2", "B3", "B4", "B8")
        return mem.read()


class JobService:
    @staticmethod
    def _validate_upload(filename: str, file_bytes: bytes):
        if not filename or not filename.lower().endswith((".tif", ".tiff")):
            raise ValueError("corrupt_file")
        if len(file_bytes) > settings.MAX_UPLOAD_BYTES:
            raise ValueError("oversized")

        try:
            with Image.open(BytesIO(file_bytes)) as image:
                if image.format != "TIFF":
                    raise ValueError("corrupt_file")
                width, height = image.size
                image.verify()
        except (DecompressionBombError, OSError):
            raise ValueError("corrupt_file")

        if width * height > settings.MAX_RASTER_PIXELS:
            raise ValueError("oversized")
        if len(image.getbands()) > settings.MAX_RASTER_BANDS:
            raise ValueError("missing_bands")

    @staticmethod
    async def create_job(
        db: AsyncSession,
        filename: str,
        file_bytes: bytes,
        owner_id: str = "anonymous",
        org_id: Optional[str] = None,
        project_id: Optional[str] = None,
        project_name: Optional[str] = None,
        model: str = "cnn",
        target_resolution_m: float = 2.5,
        bands: Optional[list[str]] = None,
        area_km2: float = 12.64,
        location: str = "Uploaded GeoTIFF Scene",
    ) -> str:
        JobService._validate_upload(filename, file_bytes)
        job_id = str(uuid.uuid4())

        object_key = "input/original.tif"
        object_storage.write_object(job_id, object_key, file_bytes)

        clean_project = project_name or "Custom GeoTIFF Uploads"
        proj = await ensure_project_exists(db, owner_id, org_id, clean_project, area_km2=area_km2)

        from app.services.orchestrator import _host_compute_labels

        compute_node, gpu_label = _host_compute_labels()
        job_data = {
            "id": job_id,
            "name": f"Job {Path(filename).name}",
            "project_id": project_id or proj.id,
            "project_name": proj.name,
            "owner_id": owner_id,
            "org_id": org_id,
            "status": "created",
            "model": model,
            "satellite_source": "sentinel-2",
            "target_resolution_m": target_resolution_m,
            "bands": bands or ["B2", "B3", "B4", "B8"],
            "area_km2": area_km2,
            "location": location,
            "compute_node": compute_node,
            "gpu": gpu_label,
            "lr_resolution": "10 m / pixel",
            "sr_resolution": f"{target_resolution_m} m / pixel",
            "lr_image_key": object_key,
            "storage_bytes": len(file_bytes),
        }

        try:
            await StorageRepository.create_job(db, job_data)
        except Exception:
            object_storage.delete_object(job_id, object_key)
            raise

        return job_id

    @staticmethod
    async def patch_config(db: AsyncSession, job_id: str, config: Dict[str, Any]) -> Tuple[bool, str]:
        job = await StorageRepository.get_job(db, job_id)
        if not job:
            return False, "not_found"

        if job.status != "created":
            return False, "not_ready"

        updates = {
            "model": config.get("model", job.model),
            "target_resolution_m": config.get("target_resolution_m"),
            "bands": config.get("bands"),
            "aoi_coordinates": config.get("aoi_coordinates"),
        }
        await StorageRepository.update_job(db, job_id, updates)
        return True, ""

    @staticmethod
    def _can_use_celery() -> bool:
        mode = settings.TASK_RUNNER.lower()
        if mode == "inprocess":
            return False
        if mode == "celery":
            return True
        try:
            import redis

            client = redis.Redis(
                host=settings.REDIS_HOST,
                port=settings.REDIS_PORT,
                socket_connect_timeout=0.3,
                socket_timeout=0.3,
            )
            return bool(client.ping())
        except Exception:
            return False

    @staticmethod
    async def _run_inprocess_job(job_id: str) -> None:
        from app.db.session import AsyncSessionLocal
        from app.services.orchestrator import Orchestrator

        async with AsyncSessionLocal() as session:
            await Orchestrator.run_pipeline(session, job_id)

    @staticmethod
    async def enqueue_job(
        db: AsyncSession,
        job_id: str,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> Tuple[bool, str]:
        job = await StorageRepository.get_job(db, job_id)
        if not job:
            return False, "not_found"

        if job.status not in ("created", "queued"):
            return False, "not_ready"

        if job.status != "queued":
            await StorageRepository.update_job(db, job_id, {"status": "queued"})

        if JobService._can_use_celery():
            process_job.delay(job_id)
        elif background_tasks is not None:
            background_tasks.add_task(JobService._run_inprocess_job, job_id)
        else:
            asyncio.create_task(JobService._run_inprocess_job(job_id))

        return True, ""
