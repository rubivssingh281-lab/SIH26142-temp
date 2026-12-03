from __future__ import annotations

import asyncio
import logging
import uuid
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings
from app.core.dependencies import get_db
from app.services import notification_service
from app.services.email_service import (
    async_dispatch_email_by_type,
    get_email_catalog,
    get_formatted_timestamps,
    send_test_notification_email,
)
from app.services.supabase_email_templates import get_all_supabase_templates

logger = logging.getLogger(__name__)
router = APIRouter()


class UniversalEmailRequest(BaseModel):
    email: EmailStr
    type: str
    extra: Optional[dict] = None
    provider: Optional[str] = "auto"


class BatchEmailRequest(BaseModel):
    email: Optional[EmailStr] = None


class NotificationItemModel(BaseModel):
    id: str
    type: str
    title: str
    message: str
    time: str
    read: bool
    href: str
    tag: Optional[str] = None


class TestNotificationRequest(BaseModel):
    email: Optional[EmailStr] = None
    channel: Optional[str] = "Email"


def add_in_app_notification(item: dict) -> None:
    """Best-effort async-safe fire-and-forget notification helper for legacy callers."""
    async def _persist() -> None:
        from app.db.session import AsyncSessionLocal

        try:
            async with AsyncSessionLocal() as session:
                await notification_service.create_notification(
                    session,
                    owner_id=item.get("owner_id") or "anonymous",
                    org_id=item.get("org_id"),
                    notif_type=item.get("type", "info"),
                    title=item.get("title", "Notification"),
                    message=item.get("message", ""),
                    href=item.get("href", "/dashboard"),
                    tag=item.get("tag"),
                    notif_id=item.get("id"),
                )
        except Exception as exc:
            logger.warning("async_notification_persist_failed", extra={"error": str(exc)})

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_persist())
    except RuntimeError:
        pass


@router.get("/notifications", response_model=List[NotificationItemModel])
async def list_notifications(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    return await notification_service.list_notifications(db, owner_key(principal))


@router.post("/notifications/read-all")
async def mark_all_read(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    await notification_service.mark_all_notifications_read(db, owner_key(principal))
    return {"status": "ok", "message": "All notifications marked as read"}


@router.post("/notifications/{item_id}/read")
async def mark_read(
    item_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    found = await notification_service.mark_notification_read(db, owner_key(principal), item_id)
    if not found:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"status": "ok"}


@router.delete("/notifications/{item_id}")
async def dismiss_notification(
    item_id: str,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    await notification_service.dismiss_notification(db, owner_key(principal), item_id)
    return {"status": "ok"}


@router.delete("/notifications")
async def clear_notifications(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    await notification_service.clear_all_notifications(db, owner_key(principal))
    return {"status": "ok", "message": "All notifications cleared"}


@router.post("/notifications/test")
async def send_test_notification(
    req: TestNotificationRequest,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_email = req.email or (principal.subject if "@" in principal.subject else None)
    target_email = user_email or settings.SMTP_FROM_EMAIL or "bhudhristi@gmail.com"
    channel = req.channel or "Email"

    try:
        await asyncio.to_thread(send_test_notification_email, target_email, channel)
    except Exception as exc:
        logger.exception("test_smtp_notification_failed", extra={"email": target_email, "error": str(exc)})
        raise HTTPException(status_code=502, detail=f"SMTP dispatch failed: {str(exc)}")

    _, ist_str = get_formatted_timestamps()
    await notification_service.create_notification(
        db,
        owner_id=owner_key(principal),
        org_id=principal.org_id,
        notif_type="success",
        title="SMTP Test Notification Dispatched",
        message=f"Verified live test message delivered to {target_email} via {settings.SMTP_HOST}.",
        href="/settings",
        tag="SMTP",
        notif_id=f"notif-test-{uuid.uuid4().hex[:8]}",
    )

    return {
        "status": "success",
        "message": f"Test notification sent to {target_email} via SMTP ({settings.SMTP_HOST})",
        "timestamp": ist_str,
    }


@router.get("/notifications/settings")
async def get_notification_settings(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    return await notification_service.get_notification_preferences(db, owner_key(principal))


@router.put("/notifications/settings")
async def update_notification_settings(
    body: dict,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    prefs = await notification_service.save_notification_preferences(db, owner_key(principal), body)
    return {"status": "ok", "preferences": prefs}


@router.get("/notifications/email/catalog")
async def list_email_catalog():
    return {
        "total": 18,
        "smtp_server": settings.effective_smtp_host,
        "smtp_port": settings.effective_smtp_port,
        "smtp_user": settings.effective_smtp_user,
        "supabase_configured": bool(settings.SUPABASE_URL and "PROJECT_REF" not in settings.SUPABASE_URL),
        "types": get_email_catalog(),
    }


@router.get("/notifications/email/supabase-templates")
async def list_supabase_templates():
    return get_all_supabase_templates()


@router.post("/notifications/email/send-type")
async def send_email_by_type(
    payload: UniversalEmailRequest,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    try:
        res = await async_dispatch_email_by_type(
            email=str(payload.email),
            email_type=payload.type,
            extra=payload.extra,
            provider=payload.provider or "auto",
        )
        await notification_service.create_notification(
            db,
            owner_id=owner_key(principal),
            org_id=principal.org_id,
            notif_type="info",
            title=f"Email Dispatched ({payload.type})",
            message=f"Sent {payload.type} email to {payload.email}.",
            href="/settings",
            tag="Email",
        )
        return res
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        logger.exception("send_email_by_type_failed", extra={"email": payload.email, "type": payload.type, "error": str(exc)})
        raise HTTPException(status_code=502, detail=f"Email dispatch failed: {str(exc)}")


@router.post("/notifications/email/send-all-samples")
async def send_all_sample_emails_endpoint(payload: BatchEmailRequest, background_tasks: BackgroundTasks):
    target = str(payload.email or settings.effective_smtp_from or "bhudhristi@gmail.com")
    catalog = get_email_catalog()

    async def _runner():
        for item in catalog:
            t = item["id"]
            try:
                await async_dispatch_email_by_type(target, t, item.get("sample_extra"))
                await asyncio.sleep(0.5)
            except Exception as e:
                logger.warning(f"Batch sample dispatch failed for {t}: {e}")

    background_tasks.add_task(_runner)
    return {
        "status": "queued",
        "recipient": target,
        "total_dispatches": len(catalog),
        "message": f"Queued {len(catalog)} sample emails for delivery to {target}.",
    }
