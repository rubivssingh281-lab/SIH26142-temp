import asyncio
import datetime
import json
import logging
import os
import platform
import time

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from app.repository.storage import StorageRepository, object_storage
from app.services import notification_service
from app.services.applications import ApplicationService
from app.services.artifacts import (
    enhanced_tiff,
    rgb_png,
    uncertainty_png,
    uncertainty_tiff,
)
from app.services.geospatial import georeferenced_tiffs
from app.services.gpu_telemetry import collect_gpu_telemetry
from app.services.inference import InferenceConfig
from app.services.providers import (
    get_inference_service,
    get_preprocessing_service,
    get_validation_service,
)

logger = logging.getLogger(__name__)


def _host_compute_labels() -> tuple[str, str]:
    """Build real host compute_node and accelerator labels for live queue rows."""
    host = platform.node() or "LocalHost"
    snap = collect_gpu_telemetry()
    gpus = snap.get("gpus") or []
    cuda_ok = bool(snap.get("cuda_available"))
    cores = os.cpu_count() or 4
    if cuda_ok and gpus:
        cuda_names = [g["name"] for g in gpus if g.get("pytorch_cuda_active")]
        gpu_label = cuda_names[0] if cuda_names else gpus[0]["name"]
        return f"{host} · CUDA Worker", f"{gpu_label} (CUDA)"
    if gpus:
        primary_gpu = gpus[0]["name"]
        return f"{host} · Local-Worker", f"CPU ({cores}c) · Host: {primary_gpu}"
    return f"{host} · Local-Worker", f"CPU ({cores} cores)"


class Orchestrator:
    @staticmethod
    async def _update_stage(
        db: AsyncSession,
        job_id: str,
        status: str,
        stage: str,
        progress: int,
        extra: dict | None = None,
    ) -> bool:
        job = await StorageRepository.get_job(db, job_id)
        if not job:
            return False
        payload = {
            "status": status,
            "stage": stage,
            "progress": progress,
        }
        if extra:
            payload.update(extra)
        await StorageRepository.update_job(db, job_id, payload)
        return True

    @staticmethod
    async def _fail_job(db: AsyncSession, job_id: str, code: str, msg: str, owner_id: str | None = None):
        logger.error(f"Job {job_id} failed: [{code}] {msg}")
        await StorageRepository.update_job(db, job_id, {
            "status": "failed",
            "error_code": code,
            "error_message": msg,
        })
        if db is not None and owner_id:
            try:
                await notification_service.create_notification(
                    db,
                    owner_id=owner_id,
                    notif_type="alert",
                    title=f"Job {job_id} Failed",
                    message=f"Pipeline stopped ({code}): {msg[:180]}",
                    href="/queue",
                    tag="Failed",
                )
            except Exception:
                pass

    @staticmethod
    async def run_pipeline(db: AsyncSession, job_id: str):
        owner_id: str | None = None
        org_id: str | None = None
        started_perf = time.perf_counter()
        try:
            job = await StorageRepository.get_job(db, job_id)
            if not job:
                logger.error(f"Job {job_id} not found during execution.")
                return

            owner_id = getattr(job, "owner_id", None)
            org_id = getattr(job, "org_id", None)

            compute_node, gpu_label = await asyncio.to_thread(_host_compute_labels)
            await StorageRepository.update_job(db, job_id, {
                "started_at": datetime.datetime.now(datetime.timezone.utc),
                "compute_node": compute_node,
                "gpu": gpu_label,
                "status": "preprocessing",
                "stage": "preparing_tensors",
                "progress": 10,
            })

            input_bytes = await asyncio.to_thread(object_storage.read_object, job_id, job.lr_image_key)

            # 1. Preprocessing
            if not await Orchestrator._update_stage(db, job_id, "preprocessing", "preparing_tensors", 18):
                return
            lr_tensor, valid_mask, geo_meta = await asyncio.to_thread(
                get_preprocessing_service().process, input_bytes
            )
            tiles_count = max(1, (geo_meta["width"] * geo_meta["height"]) // (256 * 256) or 1)

            # Save LR PNG preview immediately so the Queue UI displays real imagery mid-run
            orig_png = await asyncio.to_thread(rgb_png, lr_tensor)
            await asyncio.to_thread(object_storage.write_object, job_id, "preview/original.png", orig_png)

            # 2. Inference
            if not await Orchestrator._update_stage(
                db,
                job_id,
                "inference",
                "running_model",
                38,
                {"tiles_processed": 0, "tiles_total": tiles_count},
            ):
                return
            inf_config = InferenceConfig(model=job.model, scale=4)
            sr_result = await asyncio.to_thread(
                get_inference_service().predict, lr_tensor, valid_mask, inf_config
            )

            # 3. Postprocessing
            elapsed_mid = max(0.05, time.perf_counter() - started_perf)
            mid_mbps = round(((len(input_bytes or b"") + len(orig_png)) / (1024 * 1024)) / elapsed_mid, 2)
            if not await Orchestrator._update_stage(
                db,
                job_id,
                "postprocessing",
                "restoring_geo_metadata",
                70,
                {"tiles_processed": max(1, tiles_count // 2), "tiles_total": tiles_count, "throughput_mbps": mid_mbps},
            ):
                return
            if geo_meta.get("georeferenced"):
                enhanced_bytes, uncertainty_bytes, bounds = await asyncio.to_thread(
                    georeferenced_tiffs, sr_result.sr, sr_result.uncertainty, geo_meta, inf_config.scale
                )
            else:
                enhanced_bytes = await asyncio.to_thread(enhanced_tiff, sr_result.sr)
                uncertainty_bytes = await asyncio.to_thread(uncertainty_tiff, sr_result.uncertainty)
                bounds = None
            await asyncio.to_thread(object_storage.write_object, job_id, "output/enhanced.tif", enhanced_bytes)
            await asyncio.to_thread(object_storage.write_object, job_id, "output/uncertainty.tif", uncertainty_bytes)

            enh_png = await asyncio.to_thread(rgb_png, sr_result.sr)
            unc_png = await asyncio.to_thread(uncertainty_png, sr_result.uncertainty)
            await asyncio.to_thread(object_storage.write_object, job_id, "preview/enhanced.png", enh_png)
            await asyncio.to_thread(object_storage.write_object, job_id, "preview/uncertainty.png", unc_png)

            # 4. Validation & Application Overlays
            elapsed_val = max(0.05, time.perf_counter() - started_perf)
            val_mbps = round(
                ((len(input_bytes or b"") + len(enhanced_bytes) + len(enh_png)) / (1024 * 1024)) / elapsed_val,
                2,
            )
            if not await Orchestrator._update_stage(
                db,
                job_id,
                "validation",
                "computing_metrics",
                88,
                {"tiles_processed": tiles_count, "tiles_total": tiles_count, "throughput_mbps": val_mbps},
            ):
                return
            metrics_summary = await asyncio.to_thread(
                get_validation_service().compute_metrics, sr_result.sr, lr_tensor
            )
            metrics_bytes = json.dumps(metrics_summary).encode("utf-8")
            await asyncio.to_thread(object_storage.write_object, job_id, "metrics.json", metrics_bytes)

            applications = await asyncio.to_thread(ApplicationService.build, sr_result.sr, job_id)
            app_bytes_total = 0
            for application_name, application_data in applications.items():
                payload = json.dumps(application_data).encode("utf-8")
                app_bytes_total += len(payload)
                await asyncio.to_thread(
                    object_storage.write_object, job_id, f"applications/{application_name}.json", payload
                )

            manifest = {
                "model_version": sr_result.meta["model_version"],
                "crs": geo_meta["crs"],
                "transform": geo_meta["transform"],
                "input_size": [geo_meta["width"], geo_meta["height"]],
                "output_size": [sr_result.sr.shape[2], sr_result.sr.shape[1]],
                "bands": geo_meta["bands"],
                "scale_factor": inf_config.scale,
                "output_resolution_m": 2.5,
                "calibration_status": sr_result.meta.get("calibration_status", "not_evaluated"),
                "degradation_tier": 0,
                "validation_level": ["self_consistency"],
                "bounds": bounds if bounds else geo_meta.get("bounds"),
            }
            uncertainty = np.asarray(sr_result.uncertainty)
            manifest["confidence_summary"] = {
                "high": round(float(np.mean(uncertainty <= 0.33)), 6),
                "medium": round(float(np.mean((uncertainty > 0.33) & (uncertainty <= 0.66))), 6),
                "low": round(float(np.mean(uncertainty > 0.66)), 6),
            }
            manifest_bytes = json.dumps(manifest).encode("utf-8")
            object_storage.write_object(job_id, "manifest.json", manifest_bytes)

            total_bytes = (
                len(input_bytes or b"")
                + len(enhanced_bytes)
                + len(uncertainty_bytes)
                + len(orig_png)
                + len(enh_png)
                + len(unc_png)
                + len(metrics_bytes)
                + len(manifest_bytes)
                + app_bytes_total
            )
            tiles_count = max(1, (geo_meta["width"] * geo_meta["height"]) // (256 * 256) or 1)

            elapsed_total = max(0.05, time.perf_counter() - started_perf)
            final_mbps = round((total_bytes / (1024 * 1024)) / elapsed_total, 2)

            # 5. Done
            if not await StorageRepository.get_job(db, job_id):
                return
            await StorageRepository.update_job(db, job_id, {
                "status": "done",
                "stage": "complete",
                "progress": 100,
                "sr_image_key": "preview/enhanced.png",
                "uncertainty_image_key": "preview/uncertainty.png",
                "psnr": metrics_summary.get("psnr", 0.0),
                "ssim": metrics_summary.get("ssim", 0.0),
                "scale_factor": inf_config.scale,
                "output_res_m": 2.5,
                "metrics_summary": metrics_summary,
                "calibration_status": sr_result.meta.get("calibration_status", "not_evaluated"),
                "degradation_tier": 0,
                "validation_level": ["self_consistency"],
                "tiles_processed": tiles_count,
                "tiles_total": tiles_count,
                "throughput_mbps": final_mbps,
                "storage_bytes": total_bytes,
                "compute_node": compute_node,
                "gpu": f"{sr_result.meta.get('model_version', 'GeoSRNet_x4')} · {gpu_label}",
                "completed_at": datetime.datetime.now(datetime.timezone.utc),
            })

            if db is not None and owner_id:
                try:
                    psnr = metrics_summary.get("psnr", 0.0)
                    ssim = metrics_summary.get("ssim", 0.0)
                    await notification_service.create_notification(
                        db,
                        owner_id=owner_id,
                        org_id=org_id,
                        notif_type="success",
                        title=f"Job {job_id} Completed",
                        message=f"Super-resolution ×4 finished ({sr_result.meta['model_version']} · PSNR {psnr} dB, SSIM {ssim}).",
                        href=f"/comparison?job={job_id}",
                        tag="Completed",
                    )
                except Exception as exc:
                    logger.warning("completion_notification_failed", extra={"error": str(exc)})

            logger.info(f"Job {job_id} completed successfully.")

        except Exception as e:
            await Orchestrator._fail_job(db, job_id, "internal_error", str(e), owner_id=owner_id)
            raise
