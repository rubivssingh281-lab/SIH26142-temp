"""Database-backed per-user notification and preference service."""

from __future__ import annotations

import copy
import datetime
import logging
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Notification, UserSettings

logger = logging.getLogger(__name__)

DEFAULT_NOTIFICATION_PREFERENCES: Dict[str, Any] = {
    "channels": {"email": True, "inApp": True, "sms": False},
    "jobAlerts": [
        {"id": "job_completed", "event": "Job completed successfully", "email": True, "inApp": True, "sms": False},
        {"id": "job_failed", "event": "Job failed or timed out", "email": True, "inApp": True, "sms": True},
        {"id": "cloud_cover", "event": "Cloud cover exceeds threshold", "email": False, "inApp": True, "sms": False},
        {"id": "validation_ready", "event": "Validation metrics ready", "email": True, "inApp": True, "sms": False},
    ],
    "teamAlerts": [
        {"id": "member_joined", "event": "New analyst joined team", "email": True, "inApp": True, "sms": False},
        {"id": "quota_warning", "event": "Monthly compute quota at 80%", "email": True, "inApp": True, "sms": True},
    ],
    "frequency": "Real-time",
    "quietHours": False,
    "quietStart": "10:00 PM",
    "quietEnd": "07:00 AM",
}


def format_relative_time(created_at: Optional[datetime.datetime]) -> str:
    if not created_at:
        return "Just now"
    now = datetime.datetime.now(datetime.timezone.utc)
    dt = created_at if created_at.tzinfo else created_at.replace(tzinfo=datetime.timezone.utc)
    seconds = max(0, int((now - dt).total_seconds()))
    if seconds < 60:
        return "Just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def serialize_notification(row: Notification) -> Dict[str, Any]:
    return {
        "id": row.id,
        "type": row.type,
        "title": row.title,
        "message": row.message,
        "time": format_relative_time(row.created_at),
        "read": bool(row.read),
        "href": row.href or "/dashboard",
        "tag": row.tag,
    }


async def create_notification(
    db: AsyncSession,
    owner_id: str,
    notif_type: str,
    title: str,
    message: str,
    href: str = "/dashboard",
    tag: Optional[str] = None,
    org_id: Optional[str] = None,
    notif_id: Optional[str] = None,
) -> Notification:
    item = Notification(
        id=notif_id or f"notif-{uuid.uuid4().hex[:10]}",
        owner_id=owner_id.strip().lower() or "anonymous",
        org_id=org_id,
        type=notif_type,
        title=title,
        message=message,
        href=href,
        tag=tag,
        read=False,
        dismissed=False,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def list_notifications(db: AsyncSession, owner_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    norm_owner = owner_id.strip().lower() or "anonymous"
    stmt = (
        select(Notification)
        .where(Notification.owner_id == norm_owner, Notification.dismissed.is_(False))
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    res = await db.execute(stmt)
    rows = res.scalars().all()
    return [serialize_notification(r) for r in rows]


async def mark_notification_read(db: AsyncSession, owner_id: str, item_id: str) -> bool:
    norm_owner = owner_id.strip().lower() or "anonymous"
    stmt = select(Notification).where(Notification.id == item_id, Notification.owner_id == norm_owner)
    res = await db.execute(stmt)
    row = res.scalar_one_or_none()
    if not row:
        return False
    row.read = True
    await db.commit()
    return True


async def mark_all_notifications_read(db: AsyncSession, owner_id: str) -> None:
    norm_owner = owner_id.strip().lower() or "anonymous"
    await db.execute(
        update(Notification)
        .where(Notification.owner_id == norm_owner, Notification.read.is_(False))
        .values(read=True)
    )
    await db.commit()


async def dismiss_notification(db: AsyncSession, owner_id: str, item_id: str) -> None:
    norm_owner = owner_id.strip().lower() or "anonymous"
    await db.execute(
        update(Notification)
        .where(Notification.id == item_id, Notification.owner_id == norm_owner)
        .values(dismissed=True)
    )
    await db.commit()


async def clear_all_notifications(db: AsyncSession, owner_id: str) -> None:
    norm_owner = owner_id.strip().lower() or "anonymous"
    await db.execute(delete(Notification).where(Notification.owner_id == norm_owner))
    await db.commit()


async def get_notification_preferences(db: AsyncSession, owner_id: str) -> Dict[str, Any]:
    norm_owner = owner_id.strip().lower() or "anonymous"
    res = await db.execute(select(UserSettings).where(UserSettings.owner_id == norm_owner))
    row = res.scalar_one_or_none()
    if row and row.notification_preferences:
        merged = copy.deepcopy(DEFAULT_NOTIFICATION_PREFERENCES)
        merged.update(row.notification_preferences)
        return merged
    return copy.deepcopy(DEFAULT_NOTIFICATION_PREFERENCES)


async def save_notification_preferences(
    db: AsyncSession, owner_id: str, updates: Dict[str, Any]
) -> Dict[str, Any]:
    norm_owner = owner_id.strip().lower() or "anonymous"
    res = await db.execute(select(UserSettings).where(UserSettings.owner_id == norm_owner))
    row = res.scalar_one_or_none()
    current = copy.deepcopy(DEFAULT_NOTIFICATION_PREFERENCES)
    if row and row.notification_preferences:
        current.update(row.notification_preferences)
    current.update(updates)

    if row is None:
        row = UserSettings(owner_id=norm_owner, notification_preferences=current)
        db.add(row)
    else:
        row.notification_preferences = current
    await db.commit()
    return current
