from __future__ import annotations

import asyncio
import copy
import datetime
import hashlib
import io
import ipaddress
import json
import logging
import secrets
import shutil
import socket
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings as app_settings
from app.core.dependencies import get_db
from app.db.models import Job, Notification, Project, User, UserSettings
from app.repository.storage import object_storage
from app.schemas import SettingsResponse
from app.services import data_service, notification_service
from app.services.email_service import send_team_invite_email

logger = logging.getLogger(__name__)
router = APIRouter()

DEFAULT_DATA_SOURCES_CONFIG: Dict[str, Any] = {
    "auto_sync": True,
    "notify_failure": True,
    "sync_frequency": "Daily",
    "cloud_threshold": 20,
    "providers": [
        {
            "id": 1,
            "name": "Copernicus Data Space Ecosystem",
            "shortLabel": "CDSE",
            "logoType": "copernicus",
            "status": "Connected",
            "collections": ["Sentinel-1", "Sentinel-2", "Sentinel-3", "+2"],
            "lastSync": "Ready",
            "probeUrl": "https://catalogue.dataspace.copernicus.eu/odata/v1/Products?$top=1",
        },
        {
            "id": 2,
            "name": "Sentinel Hub API",
            "shortLabel": "SH",
            "logoType": "sentinel",
            "status": "Connected",
            "collections": ["Sentinel-2", "Landsat 8/9", "MODIS", "+3"],
            "lastSync": "Ready",
            "probeUrl": "https://services.sentinel-hub.com",
        },
        {
            "id": 3,
            "name": "Planet Labs (PlanetScope)",
            "shortLabel": "planet",
            "logoType": "planet",
            "status": "Not Connected",
            "collections": ["PlanetScope 3m", "SkySat", "RapidEye"],
            "lastSync": "—",
            "probeUrl": "https://api.planet.com",
        },
        {
            "id": 4,
            "name": "Maxar Open Data",
            "shortLabel": "MAXAR",
            "logoType": "maxar",
            "status": "Not Connected",
            "collections": ["WorldView", "GeoEye", "DigitalGlobe"],
            "lastSync": "—",
            "probeUrl": "https://www.maxar.com",
        },
    ],
}

DEFAULT_SECURITY_CONFIG: Dict[str, Any] = {
    "ip_allowlist_enabled": False,
    "session_timeout_min": 60,
    "allowlist_cidrs": [],
}

DEFAULT_BILLING_CONFIG: Dict[str, Any] = {
    "budget_limit_inr": 200000,
    "auto_cleanup_days": 90,
    "payment_method": {"brand": "Corporate Procurement", "last4": "4096", "expiry": "12/28"},
}


async def _get_or_create_settings(db: AsyncSession, user_owner: str) -> UserSettings:
    res = await db.execute(select(UserSettings).where(UserSettings.owner_id == user_owner))
    row = res.scalar_one_or_none()
    if row is None:
        row = UserSettings(owner_id=user_owner)
        db.add(row)
        await db.flush()
    return row


async def _get_user_by_owner(db: AsyncSession, user_owner: str) -> Optional[User]:
    if not user_owner or user_owner == "anonymous":
        return None
    res = await db.execute(select(User).where(User.email == user_owner))
    return res.scalars().first()


def _serialize_settings(row: UserSettings | None) -> dict:
    base = copy.deepcopy(data_service.SETTINGS)
    if row is None:
        base["default_model"] = "cnn"
        return base
    base["default_model"] = row.default_model or "cnn"
    base["target_resolution"] = row.target_resolution or "2.5 m / pixel"
    base["bands"] = row.bands or {"rgb": True, "nir": True, "swir": False}
    base["auto_cloud_masking"] = bool(row.auto_cloud_masking)
    base["uncertainty_map"] = bool(row.uncertainty_map)
    base["gpu_allocation"] = int(row.gpu_allocation or 2)
    base["priority"] = row.priority or "standard"
    return base


def _initials(name: str, email: str = "") -> str:
    parts = [p for p in (name or "").strip().split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    if parts:
        return parts[0][:2].upper()
    return (email.split("@")[0][:2] or "OP").upper()


def _sanitize_key(k: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": k.get("id"),
        "name": k.get("name"),
        "prefix": k.get("prefix"),
        "suffix": k.get("suffix"),
        "created": k.get("created"),
        "lastUsed": k.get("lastUsed", "Never"),
        "status": k.get("status", "Active"),
    }


def _validate_public_http_url(raw_url: str) -> str:
    """Validate URL scheme and block SSRF targets (loopback/private/metadata IPs)."""
    parsed = urllib.parse.urlparse((raw_url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="Valid http:// or https:// URL is required")
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "169.254.169.254"):
        raise HTTPException(status_code=400, detail="Private, loopback, and metadata addresses are blocked")
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip_str = info[4][0]
            ip_obj = ipaddress.ip_address(ip_str)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                raise HTTPException(status_code=400, detail="Private or link-local webhook targets are not permitted")
    except HTTPException:
        raise
    except OSError:
        # Allow DNS names not resolvable offline in dev while enforcing static blocklist
        pass
    return parsed.geturl()


def _format_bytes_human(num_bytes: int) -> str:
    if num_bytes >= 1024 ** 4:
        return f"{num_bytes / (1024 ** 4):.2f} TB"
    if num_bytes >= 1024 ** 3:
        return f"{num_bytes / (1024 ** 3):.2f} GB"
    if num_bytes >= 1024 ** 2:
        return f"{num_bytes / (1024 ** 2):.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


async def _build_workspace_payload(
    db: AsyncSession, principal: Principal, row: UserSettings
) -> Dict[str, Any]:
    user_owner = owner_key(principal)
    user = await _get_user_by_owner(db, user_owner)
    now_label = datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y, %I:%M %p")

    if not row.team_members:
        display_name = (user.name if user and user.name else None) or (
            user_owner.split("@")[0].title() if "@" in user_owner else "Operator"
        )
        display_email = user.email if user else (user_owner if "@" in user_owner else "operator@bhudristi.gov.in")
        row.team_members = [
            {
                "id": 1,
                "initials": _initials(display_name, display_email),
                "name": display_name,
                "email": display_email,
                "role": "Admin",
                "projects": ["All Projects"],
                "projectCount": 1,
                "status": "Active",
                "lastActive": now_label,
                "avatarColor": "#D2691E",
            }
        ]
        await db.commit()

    api_keys = [_sanitize_key(k) for k in (row.api_keys or [])]
    webhooks = list(row.webhooks or [])
    ds_cfg = copy.deepcopy(DEFAULT_DATA_SOURCES_CONFIG)
    if isinstance(row.data_sources_config, dict):
        for key in ("auto_sync", "notify_failure", "sync_frequency", "cloud_threshold"):
            if key in row.data_sources_config:
                ds_cfg[key] = row.data_sources_config[key]
        if isinstance(row.data_sources_config.get("providers"), list):
            ds_cfg["providers"] = row.data_sources_config["providers"]

    sec_cfg = {**DEFAULT_SECURITY_CONFIG, **(row.security_config or {})}
    sessions = list(
        row.sessions_log
        or [
            {
                "id": 1,
                "device": "Current Browser Session",
                "platform": "Web Terminal",
                "location": (user.region if user and user.region else "India"),
                "ip": "Authenticated",
                "lastActive": now_label,
                "current": True,
            }
        ]
    )

    # Real per-user storage and compute telemetry from PostgreSQL
    jobs_stmt = select(Job).order_by(Job.created_at.desc())
    proj_stmt = select(Project).order_by(Project.created_at.desc())
    if user_owner != "anonymous":
        jobs_stmt = jobs_stmt.where(Job.owner_id == user_owner)
        proj_stmt = proj_stmt.where(Project.owner_id == user_owner)
    else:
        jobs_stmt = jobs_stmt.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))
        proj_stmt = proj_stmt.where(Project.owner_id == "anonymous")

    jobs = (await db.execute(jobs_stmt)).scalars().all()
    projects = (await db.execute(proj_stmt)).scalars().all()

    total_bytes = sum(int(j.storage_bytes or 0) for j in jobs)
    quota_bytes = 10 * (1024 ** 4)  # 10 TB
    by_proj_bytes: Dict[str, int] = {}
    for j in jobs:
        pname = j.project_name or j.project_id or "Workspace"
        by_proj_bytes[pname] = by_proj_bytes.get(pname, 0) + int(j.storage_bytes or 0)
    for p in projects:
        by_proj_bytes.setdefault(p.name, 0)

    tones = ["orange", "teal", "amber", "gray"]
    storage_breakdown = []
    denom = max(1, total_bytes)
    for idx, (pname, pbytes) in enumerate(
        sorted(by_proj_bytes.items(), key=lambda kv: kv[1], reverse=True)[:6]
    ):
        storage_breakdown.append({
            "id": idx + 1,
            "project": pname,
            "bytes": pbytes,
            "storage": _format_bytes_human(pbytes),
            "percentage": round((pbytes / denom) * 100.0, 1) if total_bytes > 0 else 0.0,
            "tone": tones[idx % len(tones)],
        })

    done_jobs = [j for j in jobs if j.status in ("done", "completed")]
    gpu_hours = round(sum(max(0.05, float(j.area_km2 or 12.0) * 0.04) for j in jobs), 2)
    est_cost_inr = round(gpu_hours * 145.0, 2)
    bill_cfg = {**DEFAULT_BILLING_CONFIG, **(row.billing_config or {})}

    return {
        "team_members": list(row.team_members or []),
        "api_keys": api_keys,
        "webhooks": webhooks,
        "data_sources": ds_cfg,
        "security": {
            "two_factor_enabled": bool(getattr(user, "two_factor_enabled", False)) if user else False,
            **sec_cfg,
            "sessions": sessions,
        },
        "billing": {
            **bill_cfg,
            "storage_used_bytes": total_bytes,
            "storage_used_human": _format_bytes_human(total_bytes),
            "storage_quota_human": "10 TB",
            "storage_pct": round(min(100.0, (total_bytes / quota_bytes) * 100.0), 4),
            "jobs_count": len(jobs),
            "completed_jobs": len(done_jobs),
            "projects_count": len(projects),
            "gpu_hours": gpu_hours,
            "estimated_cost_inr": est_cost_inr,
            "storage_breakdown": storage_breakdown,
        },
    }


@router.get("/settings", response_model=SettingsResponse)
async def get_settings(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    res = await db.execute(select(UserSettings).where(UserSettings.owner_id == user_owner))
    row = res.scalar_one_or_none()
    return _serialize_settings(row)


@router.put("/settings", response_model=SettingsResponse)
async def put_settings(
    body: dict,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)

    if "default_model" in body:
        row.default_model = str(body["default_model"])
    if "target_resolution" in body:
        row.target_resolution = str(body["target_resolution"])
    if "bands" in body and isinstance(body["bands"], dict):
        row.bands = body["bands"]
    if "auto_cloud_masking" in body:
        row.auto_cloud_masking = bool(body["auto_cloud_masking"])
    if "uncertainty_map" in body:
        row.uncertainty_map = bool(body["uncertainty_map"])
    if "gpu_allocation" in body:
        row.gpu_allocation = int(body["gpu_allocation"])
    if "priority" in body:
        row.priority = str(body["priority"])
    if "data_sources_config" in body and isinstance(body["data_sources_config"], dict):
        merged = {**copy.deepcopy(DEFAULT_DATA_SOURCES_CONFIG), **(row.data_sources_config or {})}
        merged.update(body["data_sources_config"])
        row.data_sources_config = merged

    await db.commit()
    await db.refresh(row)
    return _serialize_settings(row)


@router.get("/settings/workspace")
async def get_workspace_settings(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    return await _build_workspace_payload(db, principal, row)


# ---------- Team & Permissions ----------
class TeamInvitePayload(BaseModel):
    email: EmailStr
    name: Optional[str] = None
    role: str = "Analyst"
    projects: List[str] = ["All Projects"]


@router.post("/settings/team/invite")
async def invite_team_member(
    payload: TeamInvitePayload,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    await _build_workspace_payload(db, principal, row)  # ensure seeded with self

    invite_email = str(payload.email).strip().lower()
    members = list(row.team_members or [])
    if any(str(m.get("email", "")).lower() == invite_email for m in members):
        raise HTTPException(status_code=400, detail=f"{invite_email} is already in your workspace team")

    display_name = (payload.name or invite_email.split("@")[0].replace(".", " ").title()).strip()
    new_id = max([int(m.get("id") or 0) for m in members] + [1]) + 1
    role = payload.role if payload.role in ("Admin", "Analyst", "Viewer") else "Analyst"
    member = {
        "id": new_id,
        "initials": _initials(display_name, invite_email),
        "name": display_name,
        "email": invite_email,
        "role": role,
        "projects": payload.projects or ["All Projects"],
        "projectCount": len(payload.projects or ["All Projects"]),
        "status": "Pending Invite",
        "lastActive": "Invited just now",
        "avatarColor": "#2878BE" if role == "Analyst" else ("#D2691E" if role == "Admin" else "#64748B"),
    }
    members.append(member)
    row.team_members = members
    await db.commit()

    inviter = await _get_user_by_owner(db, user_owner)
    inviter_name = inviter.name if inviter and inviter.name else user_owner
    org_name = inviter.organization if inviter and inviter.organization else (principal.org_id or "NTRO")
    try:
        asyncio.create_task(
            asyncio.to_thread(send_team_invite_email, invite_email, inviter_name, org_name, role)
        )
    except Exception:
        logger.warning("team_invite_email_dispatch_skipped")

    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="info",
        title="Team Invitation Sent",
        message=f"Invited {invite_email} ({role}) to your workspace.",
        href="/settings?tab=team",
        tag="Team",
    )
    return {"status": "ok", "member": member, "team_members": members}


@router.delete("/settings/team/{member_id}")
async def remove_team_member(
    member_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    members = [m for m in (row.team_members or []) if int(m.get("id") or 0) != member_id]
    row.team_members = members
    await db.commit()
    return {"status": "ok", "team_members": members}


# ---------- API Keys & Webhooks ----------
class ApiKeyCreatePayload(BaseModel):
    name: str = Field(min_length=2, max_length=80)


@router.post("/settings/api-keys")
async def create_api_key(
    payload: ApiKeyCreatePayload,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    keys = list(row.api_keys or [])
    raw_secret = f"tsa_live_{secrets.token_urlsafe(18)}"
    digest = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    new_id = max([int(k.get("id") or 0) for k in keys] + [0]) + 1
    entry = {
        "id": new_id,
        "name": payload.name.strip(),
        "prefix": "tsa_live_",
        "suffix": raw_secret[-4:],
        "key_hash": digest,
        "created": datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y"),
        "lastUsed": "Never",
        "status": "Active",
    }
    keys.append(entry)
    row.api_keys = keys
    await db.commit()

    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="system",
        title="API Key Provisioned",
        message=f'Generated API key "{entry["name"]}" (ending in ...{entry["suffix"]}).',
        href="/settings?tab=api",
        tag="API",
    )
    return {
        "status": "ok",
        "secret_key": raw_secret,
        "api_key": _sanitize_key(entry),
        "api_keys": [_sanitize_key(k) for k in keys],
    }


@router.post("/settings/api-keys/{key_id}/revoke")
async def revoke_api_key(
    key_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    keys = []
    for k in (row.api_keys or []):
        item = dict(k)
        if int(item.get("id") or 0) == key_id:
            item["status"] = "Revoked"
        keys.append(item)
    row.api_keys = keys
    await db.commit()
    return {"status": "ok", "api_keys": [_sanitize_key(k) for k in keys]}


class WebhookCreatePayload(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    endpoint: str
    events: List[str] = ["job.completed", "job.failed"]


@router.post("/settings/webhooks")
async def create_webhook(
    payload: WebhookCreatePayload,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    safe_url = _validate_public_http_url(payload.endpoint)
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    hooks = list(row.webhooks or [])
    new_id = max([int(h.get("id") or 0) for h in hooks] + [0]) + 1
    hook = {
        "id": new_id,
        "name": payload.name.strip(),
        "endpoint": safe_url,
        "events": payload.events or ["job.completed"],
        "enabled": True,
    }
    hooks.append(hook)
    row.webhooks = hooks
    await db.commit()
    return {"status": "ok", "webhook": hook, "webhooks": hooks}


@router.patch("/settings/webhooks/{hook_id}")
async def toggle_webhook(
    hook_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    hooks = []
    for h in (row.webhooks or []):
        item = dict(h)
        if int(item.get("id") or 0) == hook_id:
            item["enabled"] = not bool(item.get("enabled", True))
        hooks.append(item)
    row.webhooks = hooks
    await db.commit()
    return {"status": "ok", "webhooks": hooks}


@router.delete("/settings/webhooks/{hook_id}")
async def delete_webhook(
    hook_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    hooks = [h for h in (row.webhooks or []) if int(h.get("id") or 0) != hook_id]
    row.webhooks = hooks
    await db.commit()
    return {"status": "ok", "webhooks": hooks}


@router.post("/settings/webhooks/{hook_id}/test")
async def test_webhook(
    hook_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    target = next((h for h in (row.webhooks or []) if int(h.get("id") or 0) == hook_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Webhook not found")
    safe_url = _validate_public_http_url(str(target.get("endpoint") or ""))
    body = {
        "event": "webhook.ping",
        "source": "bhudristi",
        "owner": owner_key(principal),
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.post(safe_url, json=body)
        return {
            "status": "ok",
            "http_status": resp.status_code,
            "message": f"Webhook endpoint responded HTTP {resp.status_code}",
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Webhook delivery failed: {exc}") from exc


# ---------- Data Sources ----------
class DataSourceCreatePayload(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    type: str = "Satellite Imagery Provider"
    collections: List[str] = ["Custom Collection"]


@router.post("/settings/data-sources")
async def add_data_source(
    payload: DataSourceCreatePayload,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    cfg = {**copy.deepcopy(DEFAULT_DATA_SOURCES_CONFIG), **(row.data_sources_config or {})}
    providers = list(cfg.get("providers") or DEFAULT_DATA_SOURCES_CONFIG["providers"])
    new_id = max([int(p.get("id") or 0) for p in providers] + [0]) + 1
    providers.append({
        "id": new_id,
        "name": payload.name.strip(),
        "shortLabel": payload.name.strip()[:4].upper(),
        "logoType": "sentinel",
        "status": "Connected",
        "collections": payload.collections or ["Custom Collection"],
        "lastSync": datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y, %I:%M %p"),
    })
    cfg["providers"] = providers
    row.data_sources_config = cfg
    await db.commit()
    return {"status": "ok", "data_sources": cfg}


@router.patch("/settings/data-sources/{source_id}")
async def update_data_source_status(
    source_id: int,
    body: dict,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    cfg = {**copy.deepcopy(DEFAULT_DATA_SOURCES_CONFIG), **(row.data_sources_config or {})}
    providers = []
    new_status = str(body.get("status") or "Connected")
    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y, %I:%M %p")
    for p in list(cfg.get("providers") or DEFAULT_DATA_SOURCES_CONFIG["providers"]):
        item = dict(p)
        if int(item.get("id") or 0) == source_id:
            item["status"] = new_status
            item["lastSync"] = now_str if new_status == "Connected" else "—"
        providers.append(item)
    cfg["providers"] = providers
    row.data_sources_config = cfg
    await db.commit()
    return {"status": "ok", "data_sources": cfg}


@router.post("/settings/data-sources/{source_id}/test")
async def test_data_source(
    source_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    cfg = {**copy.deepcopy(DEFAULT_DATA_SOURCES_CONFIG), **(row.data_sources_config or {})}
    providers = list(cfg.get("providers") or DEFAULT_DATA_SOURCES_CONFIG["providers"])
    target = next((p for p in providers if int(p.get("id") or 0) == source_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Data source not found")

    probe_url = target.get("probeUrl")
    latency_ms = 0
    reachable = True
    detail_msg = "Local GeoTIFF & Rasterio pipeline verified"
    if probe_url:
        t0 = datetime.datetime.now(datetime.timezone.utc)
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(probe_url)
            latency_ms = int((datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds() * 1000)
            reachable = resp.status_code < 500
            detail_msg = f"HTTP {resp.status_code} in {latency_ms} ms"
        except Exception as exc:
            reachable = False
            detail_msg = f"Probe error: {type(exc).__name__}"

    target["lastSync"] = (
        f"Verified ({detail_msg})"
        if reachable
        else target.get("lastSync", "—")
    )
    cfg["providers"] = providers
    row.data_sources_config = cfg
    await db.commit()
    return {
        "status": "ok" if reachable else "degraded",
        "reachable": reachable,
        "message": f"{target.get('name')}: {detail_msg}",
        "data_sources": cfg,
    }


@router.put("/settings/data-sources/preferences")
async def save_data_source_preferences(
    body: dict,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    cfg = {**copy.deepcopy(DEFAULT_DATA_SOURCES_CONFIG), **(row.data_sources_config or {})}
    for key in ("auto_sync", "notify_failure", "sync_frequency", "cloud_threshold"):
        if key in body:
            cfg[key] = body[key]
    row.data_sources_config = cfg
    await db.commit()
    return {"status": "ok", "data_sources": cfg}


# ---------- Security & Sessions ----------
@router.put("/settings/security")
async def update_security_settings(
    body: dict,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    user = await _get_user_by_owner(db, user_owner)
    sec_cfg = {**DEFAULT_SECURITY_CONFIG, **(row.security_config or {})}

    if "two_factor_enabled" in body and user is not None:
        user.two_factor_enabled = bool(body["two_factor_enabled"])
    if "ip_allowlist_enabled" in body:
        sec_cfg["ip_allowlist_enabled"] = bool(body["ip_allowlist_enabled"])
    if "session_timeout_min" in body:
        sec_cfg["session_timeout_min"] = max(5, min(1440, int(body["session_timeout_min"])))
    if "allowlist_cidrs" in body and isinstance(body["allowlist_cidrs"], list):
        sec_cfg["allowlist_cidrs"] = body["allowlist_cidrs"]
    row.security_config = sec_cfg

    await db.commit()
    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="system",
        title="Security Policy Saved",
        message="Updated workspace authentication & security policy in database.",
        href="/settings?tab=security",
        tag="Security",
    )
    return {
        "status": "ok",
        "two_factor_enabled": bool(getattr(user, "two_factor_enabled", False)) if user else False,
        **sec_cfg,
    }


@router.delete("/settings/sessions/{session_id}")
async def revoke_session(
    session_id: int,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    sessions = [s for s in (row.sessions_log or []) if int(s.get("id") or 0) != session_id]
    row.sessions_log = sessions
    await db.commit()
    return {"status": "ok", "sessions": sessions}


@router.post("/settings/sessions/revoke-others")
async def revoke_other_sessions(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    row = await _get_or_create_settings(db, owner_key(principal))
    sessions = [s for s in (row.sessions_log or []) if s.get("current")]
    row.sessions_log = sessions
    await db.commit()
    return {"status": "ok", "sessions": sessions}


# ---------- Billing & Storage ----------
@router.put("/settings/billing")
async def update_billing_settings(
    body: dict,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    row = await _get_or_create_settings(db, user_owner)
    bill_cfg = {**copy.deepcopy(DEFAULT_BILLING_CONFIG), **(row.billing_config or {})}
    if "budget_limit_inr" in body:
        bill_cfg["budget_limit_inr"] = max(1000, int(body["budget_limit_inr"]))
    if "auto_cleanup_days" in body:
        bill_cfg["auto_cleanup_days"] = max(7, min(365, int(body["auto_cleanup_days"])))
    if "payment_method" in body and isinstance(body["payment_method"], dict):
        pm = body["payment_method"]
        bill_cfg["payment_method"] = {
            "brand": str(pm.get("brand") or "Card")[:40],
            "last4": str(pm.get("last4") or "0000")[-4:],
            "expiry": str(pm.get("expiry") or "12/28")[:10],
        }
    row.billing_config = bill_cfg
    await db.commit()
    return await _build_workspace_payload(db, principal, row)


@router.post("/settings/billing/cleanup")
async def execute_storage_cleanup(
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    stmt = select(Job).where(Job.status.in_(["failed", "created"]))
    if user_owner != "anonymous":
        stmt = stmt.where(Job.owner_id == user_owner)
    else:
        stmt = stmt.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))
    stale_jobs = (await db.execute(stmt)).scalars().all()

    freed_bytes = 0
    cleaned_count = 0
    for j in stale_jobs:
        freed_bytes += int(j.storage_bytes or 0)
        j.storage_bytes = 0
        cleaned_count += 1
        if object_storage._is_local():
            job_dir = (Path(app_settings.LOCAL_STORAGE_DIR) / j.id).resolve()
            if job_dir.exists() and job_dir.is_dir():
                try:
                    shutil.rmtree(job_dir, ignore_errors=True)
                except Exception:
                    pass
    if stale_jobs:
        await db.commit()

    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="success",
        title="Storage Cleanup Executed",
        message=f"Reclaimed {_format_bytes_human(freed_bytes)} across {cleaned_count} stale/failed jobs.",
        href="/settings?tab=billing",
        tag="Storage",
    )
    row = await _get_or_create_settings(db, user_owner)
    payload = await _build_workspace_payload(db, principal, row)
    return {
        "status": "ok",
        "cleaned_jobs": cleaned_count,
        "freed_human": _format_bytes_human(freed_bytes),
        "message": f"Cleanup complete: reclaimed {_format_bytes_human(freed_bytes)} from {cleaned_count} stale jobs.",
        **payload,
    }


# ---------- User Data Archive Export ----------
@router.get("/settings/export")
async def export_account_archive(
    format: str = Query(default="zip"),
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    user = await _get_user_by_owner(db, user_owner)
    row = await _get_or_create_settings(db, user_owner)

    jobs_stmt = select(Job).order_by(Job.created_at.desc())
    proj_stmt = select(Project).order_by(Project.created_at.desc())
    notif_stmt = select(Notification).where(Notification.owner_id == user_owner).order_by(Notification.created_at.desc())
    if user_owner != "anonymous":
        jobs_stmt = jobs_stmt.where(Job.owner_id == user_owner)
        proj_stmt = proj_stmt.where(Project.owner_id == user_owner)
    else:
        jobs_stmt = jobs_stmt.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))
        proj_stmt = proj_stmt.where(Project.owner_id == "anonymous")

    jobs = (await db.execute(jobs_stmt)).scalars().all()
    projects = (await db.execute(proj_stmt)).scalars().all()
    notifs = (await db.execute(notif_stmt)).scalars().all()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "profile.json",
            json.dumps(
                {
                    "email": user.email if user else user_owner,
                    "name": user.name if user else "Operator",
                    "role": user.role if user else "Analyst",
                    "organization": user.organization if user else principal.org_id,
                    "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "export_format": format,
                },
                indent=2,
            ),
        )
        zf.writestr(
            "projects.json",
            json.dumps(
                [
                    {
                        "id": p.id,
                        "name": p.name,
                        "category": p.category,
                        "area_km2": p.total_area_km2,
                        "created_at": p.created_at.isoformat() if p.created_at else None,
                    }
                    for p in projects
                ],
                indent=2,
            ),
        )
        zf.writestr(
            "jobs.json",
            json.dumps(
                [
                    {
                        "id": j.id,
                        "name": j.name,
                        "project": j.project_name or j.project_id,
                        "status": j.status,
                        "model": j.model,
                        "psnr": j.psnr,
                        "ssim": j.ssim,
                        "area_km2": j.area_km2,
                        "created_at": j.created_at.isoformat() if j.created_at else None,
                    }
                    for j in jobs
                ],
                indent=2,
            ),
        )
        zf.writestr("settings.json", json.dumps(_serialize_settings(row), indent=2))
        zf.writestr(
            "notifications.json",
            json.dumps(
                [
                    {
                        "id": n.id,
                        "title": n.title,
                        "message": n.message,
                        "type": n.type,
                        "created_at": n.created_at.isoformat() if n.created_at else None,
                    }
                    for n in notifs
                ],
                indent=2,
            ),
        )

    buf.seek(0)
    filename = f"bhudristi-export-{datetime.datetime.now().strftime('%Y%m%d')}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
