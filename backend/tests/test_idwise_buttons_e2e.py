from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.dependencies import get_db as core_get_db
from app.db import models  # noqa: F401
from app.db.models import Job, User
from app.db.session import Base
from app.db.session import get_db as session_get_db
from app.main import app
from app.repository.storage import object_storage
from app.services.job_service import JobService
from app.utils.security import create_access_token, get_password_hash


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provide an isolated SQLite DB, local object storage, and AUTH_ENABLED=True."""
    db_file = tmp_path / "test_idwise.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _init():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add_all([
                User(
                    email="alice@ntro.gov.in",
                    hashed_password=get_password_hash("AlicePass!123"),
                    name="Alice Verma",
                    first_name="Alice",
                    last_name="Verma",
                    organization="NTRO — Imagery Analysis",
                    is_verified=True,
                    is_active=True,
                    role="Admin",
                ),
                User(
                    email="bob@ntro.gov.in",
                    hashed_password=get_password_hash("BobPass!123"),
                    name="Bob Sharma",
                    first_name="Bob",
                    last_name="Sharma",
                    organization="NTRO — Imagery Analysis",
                    is_verified=True,
                    is_active=True,
                    role="Analyst",
                ),
            ])
            await session.commit()

    asyncio.run(_init())

    async def _override_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[core_get_db] = _override_db
    app.dependency_overrides[session_get_db] = _override_db

    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "dev")
    monkeypatch.setattr(settings, "LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setattr(object_storage, "local_root", tmp_path / "storage")
    monkeypatch.setattr(object_storage, "_use_local", True)
    monkeypatch.setattr(JobService, "_can_use_celery", staticmethod(lambda: False))

    # Route background in-process execution and app lifespan to test sessionmaker
    import app.db.session as db_session_mod
    import app.main as main_mod
    import app.services.email_service as email_mod

    monkeypatch.setattr(db_session_mod, "AsyncSessionLocal", session_factory)
    monkeypatch.setattr(main_mod, "AsyncSessionLocal", session_factory)
    # Prevent slow external SMTP timeouts during automated unit tests
    monkeypatch.setattr(email_mod, "_dispatch_smtp_email", lambda msg, recipient: None)

    alice_token = create_access_token({"sub": "alice@ntro.gov.in", "role": "Admin", "organization": "NTRO — Imagery Analysis"})
    bob_token = create_access_token({"sub": "bob@ntro.gov.in", "role": "Analyst", "organization": "NTRO — Imagery Analysis"})

    try:
        with TestClient(app) as client:
            yield SimpleNamespace(
                client=client,
                alice_headers={"Authorization": f"Bearer {alice_token}"},
                bob_headers={"Authorization": f"Bearer {bob_token}"},
                alice_token=alice_token,
                bob_token=bob_token,
                session_factory=session_factory,
            )
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def test_cross_user_isolation_across_results_exports_reports_and_query_token(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    env = isolated_env

    # Prevent background runner from racing with explicit simulate-complete call
    async def _noop_enqueue(db, job_id, background_tasks=None):
        return True, ""

    monkeypatch.setattr(JobService, "enqueue_job", staticmethod(_noop_enqueue))

    env_submit = env.client.post(
        "/api/v1/jobs",
        headers=env.alice_headers,
        json={
            "project": "Alice Sector",
            "job_name": "Alice AOI Job",
            "satellite_source": "sentinel-2",
            "model": "cnn",
            "target_resolution_m": 2.5,
            "bands": ["RGB", "NIR"],
            "aoi_coordinates": [[34.24, 77.54], [34.25, 77.57], [34.22, 77.57]],
            "area_km2": 12.5,
            "location": "34.2345° N, 77.5612° E",
        },
    )
    assert env_submit.status_code in (200, 201, 202), env_submit.text
    job_id = env_submit.json()["job_id"]

    # Complete synchronously as Alice
    comp = env.client.post(f"/api/v1/jobs/{job_id}/simulate-complete", headers=env.alice_headers)
    assert comp.status_code == 200, comp.text

    # Alice can access results, tile (both Bearer header and ?token= query param), metrics, apps, export, and report
    assert env.client.get(f"/api/v1/jobs/{job_id}/results", headers=env.alice_headers).status_code == 200
    assert env.client.get(f"/api/v1/jobs/{job_id}/tiles/enhanced?token={env.alice_token}").status_code == 200
    assert env.client.get(f"/api/v1/jobs/{job_id}/metrics", headers=env.alice_headers).status_code == 200
    assert env.client.get(f"/api/v1/jobs/{job_id}/applications/agriculture", headers=env.alice_headers).status_code == 200
    assert env.client.get(f"/api/v1/jobs/{job_id}/export", headers=env.alice_headers).status_code == 200
    assert env.client.get(f"/api/v1/reports/job/{job_id}", headers=env.alice_headers).status_code == 200

    # Bob (different login ID in same organization!) is strictly blocked (403) on EVERY endpoint
    assert env.client.get(f"/api/v1/jobs/{job_id}", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/results", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/tiles/enhanced", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/tiles/enhanced?token={env.bob_token}").status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/uncertainty", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/metrics", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/applications/agriculture", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/jobs/{job_id}/export", headers=env.bob_headers).status_code == 403
    assert env.client.get(f"/api/v1/reports/job/{job_id}", headers=env.bob_headers).status_code == 403
    assert env.client.post(f"/api/v1/jobs/{job_id}/retry", headers=env.bob_headers).status_code == 403
    assert env.client.delete(f"/api/v1/jobs/{job_id}", headers=env.bob_headers).status_code == 403


def test_job_retry_delete_and_cluster_endpoints(isolated_env, monkeypatch: pytest.MonkeyPatch):
    env = isolated_env
    # Avoid real background task running mid-test when testing retry state transition
    async def _noop_enqueue(db, job_id, background_tasks=None):
        return True, ""

    monkeypatch.setattr(JobService, "enqueue_job", staticmethod(_noop_enqueue))

    res = env.client.post(
        "/api/v1/jobs",
        headers=env.alice_headers,
        json={"project": "Retry Test", "job_name": "Retry Job", "satellite_source": "sentinel-2", "model": "cnn", "target_resolution_m": 2.5},
    )
    assert res.status_code in (200, 201, 202), res.text
    job_id = res.json()["job_id"]

    # Mark failed in DB
    async def _mark_failed():
        async with env.session_factory() as s:
            await s.execute(update(Job).where(Job.id == job_id).values(status="failed", progress=25, error_code="test"))
            await s.commit()

    asyncio.run(_mark_failed())

    retried = env.client.post(f"/api/v1/jobs/{job_id}/retry", headers=env.alice_headers)
    assert retried.status_code == 202
    assert retried.json()["status"] == "queued"

    # Cluster endpoints
    cl = env.client.get("/api/v1/cluster/status", headers=env.alice_headers)
    assert cl.status_code == 200
    assert len(cl.json()["nodes"]) >= 3

    assert env.client.post("/api/v1/cluster/flush", headers=env.alice_headers).status_code == 200
    assert env.client.post("/api/v1/cluster/rebalance", headers=env.alice_headers).status_code == 200
    assert env.client.post("/api/v1/cluster/nodes/node-01/restart", headers=env.alice_headers).status_code == 200
    assert env.client.post("/api/v1/cluster/nodes/unknown-node/restart", headers=env.alice_headers).status_code == 404

    # Delete job removes it cleanly
    deleted = env.client.delete(f"/api/v1/jobs/{job_id}", headers=env.alice_headers)
    assert deleted.status_code == 200
    assert env.client.get(f"/api/v1/jobs/{job_id}", headers=env.alice_headers).status_code == 404


def test_profile_password_workspace_ssrf_and_export_zip(isolated_env):
    env = isolated_env

    # 1. Profile update & persistence
    prof = env.client.put(
        "/api/v1/auth/profile",
        headers=env.alice_headers,
        json={"name": "Alice K. Verma", "department": "EO Intelligence", "region": "Dehradun, India"},
    )
    assert prof.status_code == 200
    assert prof.json()["user"]["name"] == "Alice K. Verma"
    assert env.client.get("/api/v1/auth/me", headers=env.alice_headers).json()["department"] == "EO Intelligence"

    # 2. Phone OTP send + verify
    otp_send = env.client.post("/api/v1/auth/phone/send-otp", headers=env.alice_headers, json={"phone": "+91 9811122334"})
    assert otp_send.status_code == 200
    dev_code = otp_send.json()["dev_otp"]
    otp_ver = env.client.post(
        "/api/v1/auth/phone/verify-otp",
        headers=env.alice_headers,
        json={"phone": "+91 9811122334", "otp": dev_code},
    )
    assert otp_ver.status_code == 200
    assert otp_ver.json()["phone"] == "+91 9811122334"

    # 3. Workspace settings: Team invite, API Key, Webhook + SSRF block, Billing & Export ZIP
    inv = env.client.post(
        "/api/v1/settings/team/invite",
        headers=env.alice_headers,
        json={"email": "teammate@ntro.gov.in", "role": "Analyst"},
    )
    assert inv.status_code == 200
    assert len(inv.json()["team_members"]) >= 2

    # Bob's workspace stays completely separate!
    bob_ws = env.client.get("/api/v1/settings/workspace", headers=env.bob_headers).json()
    assert not any(m["email"] == "teammate@ntro.gov.in" for m in bob_ws["team_members"])

    key_res = env.client.post("/api/v1/settings/api-keys", headers=env.alice_headers, json={"name": "CI Key"})
    assert key_res.status_code == 200
    assert key_res.json()["secret_key"].startswith("tsa_live_")
    key_id = key_res.json()["api_key"]["id"]
    rev = env.client.post(f"/api/v1/settings/api-keys/{key_id}/revoke", headers=env.alice_headers)
    assert rev.status_code == 200
    assert rev.json()["api_keys"][0]["status"] == "Revoked"

    # SSRF guard blocks metadata IP / localhost webhooks
    ssrf = env.client.post(
        "/api/v1/settings/webhooks",
        headers=env.alice_headers,
        json={"name": "Metadata", "endpoint": "http://169.254.169.254/latest/meta-data"},
    )
    assert ssrf.status_code == 400

    # Billing save & cleanup
    assert env.client.put("/api/v1/settings/billing", headers=env.alice_headers, json={"budget_limit_inr": 250000}).status_code == 200
    assert env.client.post("/api/v1/settings/billing/cleanup", headers=env.alice_headers).status_code == 200

    # Real account ZIP export
    exp = env.client.get("/api/v1/settings/export", headers=env.alice_headers)
    assert exp.status_code == 200
    assert "application/zip" in exp.headers["content-type"]
    zf = zipfile.ZipFile(io.BytesIO(exp.content))
    assert "profile.json" in zf.namelist()
    assert "jobs.json" in zf.namelist()

    # 4. Change password + deactivate account
    bad_pw = env.client.post(
        "/api/v1/auth/change-password",
        headers=env.alice_headers,
        json={"current_password": "wrong", "new_password": "NewPassword!123"},
    )
    assert bad_pw.status_code == 400
    good_pw = env.client.post(
        "/api/v1/auth/change-password",
        headers=env.alice_headers,
        json={"current_password": "AlicePass!123", "new_password": "NewPassword!123"},
    )
    assert good_pw.status_code == 200

    deact = env.client.post(
        "/api/v1/auth/deactivate",
        headers=env.alice_headers,
        json={"confirmation": "DEACTIVATE"},
    )
    assert deact.status_code == 200

    blocked_login = env.client.post(
        "/api/v1/auth/login",
        json={"email": "alice@ntro.gov.in", "password": "NewPassword!123"},
    )
    assert blocked_login.status_code == 403


def test_dashboard_live_pc_telemetry_and_recent_job_mapping(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    env = isolated_env

    async def _noop_enqueue(db, job_id, background_tasks=None):
        return True, ""

    monkeypatch.setattr(JobService, "enqueue_job", staticmethod(_noop_enqueue))

    # Alice creates a job; Bob still sees 0 jobs in his own ID-isolated dashboard
    sub = env.client.post(
        "/api/v1/jobs",
        headers=env.alice_headers,
        json={
            "project": "Ladakh Mapping Test",
            "job_name": "Map AOI 01",
            "satellite_source": "sentinel-2",
            "model": "cnn",
            "target_resolution_m": 2.5,
            "location": "34.2345° N, 77.5612° E",
        },
    )
    assert sub.status_code in (200, 201, 202), sub.text
    job_id = sub.json()["job_id"]
    assert env.client.post(f"/api/v1/jobs/{job_id}/simulate-complete", headers=env.alice_headers).status_code == 200

    dash_alice = env.client.get("/api/v1/dashboard", headers=env.alice_headers).json()
    assert dash_alice["stats"]["storage_total_gb"] > 0
    assert dash_alice["stats"]["storage_used_gb"] >= 0
    assert len(dash_alice["stats"]["drives"]) >= 1
    assert dash_alice["system_status"]["host"]["ram_total_gb"] > 0
    assert dash_alice["system_status"]["host"]["cpu_cores"] >= 1
    assert any(j["job_id"] == job_id and j["sr_thumb"] for j in dash_alice["recent_jobs"])
    assert any(f["job_id"] == job_id and len(f["aoi_coordinates"]) >= 3 for f in dash_alice["aoi_features"])

    dash_bob = env.client.get("/api/v1/dashboard", headers=env.bob_headers).json()
    assert dash_bob["stats"]["total_jobs"] == 0
    assert dash_bob["recent_jobs"] == []

    # Two-layer project delete verification: wrong confirm_name rejected (400), exact name cascades cleanly
    projs = env.client.get("/api/v1/projects", headers=env.alice_headers).json()["projects"]
    target_proj = next(p for p in projs if p["name"] == "Ladakh Mapping Test")
    bad_del = env.client.delete(
        f"/api/v1/projects/{target_proj['id']}?confirm_name=WrongName",
        headers=env.alice_headers,
    )
    assert bad_del.status_code == 400
    good_del = env.client.delete(
        f"/api/v1/projects/{target_proj['id']}?confirm_name=Ladakh%20Mapping%20Test",
        headers=env.alice_headers,
    )
    assert good_del.status_code == 200
    assert good_del.json()["deleted_jobs"] >= 1
    assert env.client.get(f"/api/v1/jobs/{job_id}", headers=env.alice_headers).status_code == 404
