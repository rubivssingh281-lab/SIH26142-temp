from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.endpoints.analysis import comparison as build_live_comparison
from app.api.endpoints.analysis import validation as build_live_validation
from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings
from app.core.dependencies import get_db
from app.db.models import Job
from app.repository.storage import user_owns_job
from app.services import data_service, notification_service
from app.services.email_service import send_report_email
from app.services.report_service import (
    comparison_snapshot_pdf,
    invoice_pdf,
    job_manifest_pdf,
    validation_report_pdf,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _pdf(body: bytes, filename: str) -> Response:
    return Response(
        content=body,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


async def _job_dict_for_pdf(db: AsyncSession, job_id: str, principal: Principal | None = None) -> dict:
    res = await db.execute(select(Job).where(Job.id == job_id))
    job = res.scalar_one_or_none()
    if job is not None and principal is not None and not user_owns_job(job, principal):
        raise HTTPException(status_code=403, detail="You do not have access to this job")
    if not job:
        fallback = next((j for j in data_service.QUEUE_JOBS if j["job_id"] == job_id), data_service.QUEUE_JOBS[0])
        return {**fallback, "job_id": job_id}
    return {
        "job_id": job.id,
        "project": job.project_name or job.project_id or "Workspace",
        "status": "completed" if job.status == "done" else job.status,
        "date": job.created_at.strftime("%d %b %Y") if job.created_at else "—",
        "resolution_gain": f"4x (10m → {job.target_resolution_m or 2.5}m)",
        "progress": job.progress or 0,
        "compute_node": job.compute_node or "Local-CPU",
        "gpu": job.gpu or "GeoSRNet_x4",
        "started": job.started_at.strftime("%d %b %Y %I:%M %p") if job.started_at else "—",
        "eta": "Completed" if job.status == "done" else "In Progress",
        "tiles_processed": job.tiles_processed or 1,
        "tiles_total": job.tiles_total or 1,
        "throughput_mbps": job.throughput_mbps or 0,
    }


@router.get("/reports/validation/{job_id}")
async def report_validation(
    job_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    payload = await build_live_validation(job_id, principal=principal, db=db)
    return _pdf(validation_report_pdf(payload), f"validation-report-{job_id}.pdf")


@router.get("/reports/comparison/{job_id}")
async def report_comparison(
    job_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    payload = await build_live_comparison(job_id, principal=principal, db=db)
    return _pdf(comparison_snapshot_pdf(payload), f"comparison-snapshot-{job_id}.pdf")


@router.get("/reports/job/{job_id}")
async def report_job(
    job_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    job_dict = await _job_dict_for_pdf(db, job_id, principal=principal)
    return _pdf(job_manifest_pdf(job_dict), f"job-manifest-{job_id}.pdf")


@router.get("/reports/invoice/{inv_id}")
def report_invoice(inv_id: str, amount: float = 320, date: str = ""):
    return _pdf(invoice_pdf(inv_id, amount, date or "—"), f"invoice-{inv_id}.pdf")


@router.post("/reports/{report_type}/{job_id}/email")
async def email_report_endpoint(
    report_type: str,
    job_id: str,
    body: Optional[dict] = Body(default={}),
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_email = principal.subject if "@" in principal.subject else None
    recipient = (body or {}).get("email") or user_email or settings.SMTP_FROM_EMAIL or "bhudhristi@gmail.com"

    if report_type == "validation":
        pdf_bytes = validation_report_pdf(await build_live_validation(job_id, principal=principal, db=db))
        filename = f"validation-report-{job_id}.pdf"
        human_title = "Validation Quality Report"
    elif report_type == "comparison":
        pdf_bytes = comparison_snapshot_pdf(await build_live_comparison(job_id, principal=principal, db=db))
        filename = f"comparison-snapshot-{job_id}.pdf"
        human_title = "Comparison Analysis Snapshot"
    elif report_type == "job":
        job_dict = await _job_dict_for_pdf(db, job_id, principal=principal)
        pdf_bytes = job_manifest_pdf(job_dict)
        filename = f"job-manifest-{job_id}.pdf"
        human_title = "Job Telemetry Manifest"
    elif report_type == "invoice":
        pdf_bytes = invoice_pdf(job_id, float((body or {}).get("amount", 320)), (body or {}).get("date", "12 Oct 2026"))
        filename = f"invoice-{job_id}.pdf"
        human_title = "Commercial Billing Invoice"
    else:
        raise HTTPException(status_code=400, detail=f"Unknown report type: {report_type}")

    try:
        await asyncio.to_thread(send_report_email, recipient, human_title, job_id, pdf_bytes, filename)
    except Exception as exc:
        logger.exception("report_email_delivery_failed", extra={"recipient": recipient, "error": str(exc)})
        raise HTTPException(status_code=502, detail=f"SMTP dispatch failed: {str(exc)}")

    await notification_service.create_notification(
        db,
        owner_id=owner_key(principal),
        org_id=principal.org_id,
        notif_type="success",
        title=f"{human_title} Delivered",
        message=f"PDF report for {job_id} delivered to {recipient} via SMTP.",
        href=f"/validation?job={job_id}" if report_type == "validation" else f"/comparison?job={job_id}",
        tag="Export",
    )

    return {
        "status": "success",
        "message": f"{human_title} delivered to {recipient} with attached PDF",
        "filename": filename,
    }
