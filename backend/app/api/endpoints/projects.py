from __future__ import annotations

from pathlib import Path
import shutil
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, get_current_principal, owner_key
from app.core.config import settings
from app.core.dependencies import get_db
from app.db.models import Job, JobStage, Project
from app.repository.storage import object_storage
from app.schemas import ProjectCreatePayload, ProjectsResponse
from app.services import notification_service
from app.services.job_service import ensure_project_exists

router = APIRouter()

COMPLETED_STATUSES = {"done", "completed"}


def _cover_for_category(category: str) -> str:
    c = (category or "").lower()
    if "agri" in c:
        return "punjab-fields"
    if "urban" in c:
        return "mumbai-urban"
    if "disaster" in c or "flood" in c or "glacier" in c:
        return "siachen-snow"
    if "coastal" in c:
        return "kerala-flood"
    return "ladakh-mtn"


def _initials(owner_id: str) -> str:
    local = owner_id.split("@")[0] if "@" in owner_id else owner_id
    parts = [p for p in local.replace(".", " ").replace("_", " ").split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return (local[:2] or "OP").upper()


@router.get("/projects", response_model=ProjectsResponse)
async def list_projects(
    category: Optional[str] = None,
    q: Optional[str] = None,
    sort: Optional[str] = None,
    page: int = 1,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)

    proj_stmt = select(Project).where(Project.owner_id == user_owner).order_by(Project.created_at.desc())
    proj_rows = (await db.execute(proj_stmt)).scalars().all()

    jobs_stmt = select(Job).order_by(Job.created_at.desc())
    if user_owner != "anonymous":
        jobs_stmt = jobs_stmt.where(Job.owner_id == user_owner)
    else:
        jobs_stmt = jobs_stmt.where(or_(Job.owner_id == "anonymous", Job.owner_id.is_(None)))
    job_rows = (await db.execute(jobs_stmt)).scalars().all()

    jobs_by_proj: dict[str, list[Job]] = {}
    for j in job_rows:
        key = j.project_id or j.project_name or "default"
        jobs_by_proj.setdefault(key, []).append(j)
        if j.project_name and j.project_name != key:
            jobs_by_proj.setdefault(j.project_name, []).append(j)

    items = []
    for p in proj_rows:
        p_jobs = jobs_by_proj.get(p.id) or jobs_by_proj.get(p.name) or []
        total_jobs = len(p_jobs)
        done_jobs = sum(1 for j in p_jobs if j.status in COMPLETED_STATUSES)
        complete_pct = round((done_jobs / total_jobs) * 100) if total_jobs > 0 else 0
        computed_area = sum(float(j.area_km2 or 0.0) for j in p_jobs)
        area = round(computed_area if computed_area > 0 else float(p.total_area_km2 or 0.0), 2)

        recent_runs = [
            {
                "date": j.created_at.strftime("%d %b") if j.created_at else "Today",
                "status": "completed" if j.status in COMPLETED_STATUSES else j.status,
            }
            for j in p_jobs[:5]
        ]

        latest_ts = p_jobs[0].created_at if p_jobs and p_jobs[0].created_at else p.created_at
        items.append({
            "id": p.id,
            "name": p.name,
            "status": p.status,
            "category": p.category or "Border Infrastructure",
            "description": p.description or "",
            "jobs": total_jobs,
            "last_updated": latest_ts.strftime("%d %b %Y") if latest_ts else "Today",
            "total_area_km2": area,
            "complete_pct": complete_pct,
            "cover_image": p.cover_image or _cover_for_category(p.category or ""),
            "recent_runs": recent_runs,
            "team": [
                {
                    "initials": _initials(user_owner),
                    "name": user_owner.split("@")[0].title() if "@" in user_owner else "Operator",
                    "color": "#D6532B",
                }
            ],
        })

    if category and category not in (None, "All"):
        if category == "Active":
            items = [p for p in items if p["status"] == "active"]
        elif category == "Archived":
            items = [p for p in items if p["status"] == "archived"]
        else:
            items = [p for p in items if p["category"] == category]

    if q:
        ql = q.lower()
        items = [p for p in items if ql in p["name"].lower() or ql in p["description"].lower()]

    if sort == "name":
        items.sort(key=lambda p: p["name"].lower())
    elif sort == "area":
        items.sort(key=lambda p: p["total_area_km2"], reverse=True)

    per_page = 12
    safe_page = max(1, int(page or 1))
    paged = items[(safe_page - 1) * per_page : safe_page * per_page]
    return {"projects": paged, "total": len(items), "page": safe_page}


@router.post("/projects", status_code=201)
async def create_project(
    payload: ProjectCreatePayload,
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Project name is required")

    proj = await ensure_project_exists(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        project_name=name,
        area_km2=payload.total_area_km2,
        category=payload.category,
        description=payload.description,
    )
    proj.cover_image = _cover_for_category(payload.category)
    await db.commit()
    await db.refresh(proj)

    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="success",
        title="Observation Project Created",
        message=f'Project "{proj.name}" ({proj.category}) initialized in your workspace.',
        href="/projects",
        tag="Project",
    )

    return {
        "id": proj.id,
        "name": proj.name,
        "status": proj.status,
        "category": proj.category,
        "description": proj.description,
        "jobs": 0,
        "last_updated": proj.created_at.strftime("%d %b %Y") if proj.created_at else "Today",
        "total_area_km2": proj.total_area_km2,
        "complete_pct": 0,
        "cover_image": proj.cover_image,
        "recent_runs": [],
        "team": [],
    }


@router.delete("/projects/{project_id}")
async def delete_project(
    project_id: str,
    confirm_name: Optional[str] = Query(default=None),
    principal: Principal = Depends(get_current_principal),
    db: AsyncSession = Depends(get_db),
):
    user_owner = owner_key(principal)
    res = await db.execute(
        select(Project).where(Project.id == project_id, Project.owner_id == user_owner)
    )
    proj = res.scalar_one_or_none()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    if confirm_name is not None and confirm_name.strip() != proj.name.strip():
        raise HTTPException(
            status_code=400,
            detail=f'Confirmation name mismatch. Please type "{proj.name}" exactly.',
        )

    # Clean up jobs and stored artifacts belonging to this user's project
    job_rows = (
        await db.execute(
            select(Job).where(
                Job.owner_id == user_owner,
                or_(Job.project_id == proj.id, Job.project_name == proj.name),
            )
        )
    ).scalars().all()

    deleted_jobs = len(job_rows)
    for j in job_rows:
        if object_storage._is_local():
            job_dir = (Path(settings.LOCAL_STORAGE_DIR) / j.id).resolve()
            if job_dir.exists() and job_dir.is_dir():
                shutil.rmtree(job_dir, ignore_errors=True)
        await db.execute(delete(JobStage).where(JobStage.job_id == j.id))
        await db.execute(delete(Job).where(Job.id == j.id))

    deleted_name = proj.name
    await db.execute(delete(Project).where(Project.id == project_id, Project.owner_id == user_owner))
    await db.commit()

    await notification_service.create_notification(
        db,
        owner_id=user_owner,
        org_id=principal.org_id,
        notif_type="alert",
        title="Project Deleted",
        message=f'Project "{deleted_name}" and {deleted_jobs} associated job(s) were permanently removed.',
        href="/projects",
        tag="Project",
    )
    return {
        "status": "ok",
        "project_id": project_id,
        "deleted_jobs": deleted_jobs,
        "message": f'Project "{deleted_name}" deleted',
    }
