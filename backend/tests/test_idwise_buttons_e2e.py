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


def test_live_queue_stages_and_multigpu_cluster(
    isolated_env, monkeypatch: pytest.MonkeyPatch
):
    import datetime
    import os
    from app.repository.storage import object_storage

    env = isolated_env

    async def _noop_enqueue(db, job_id, background_tasks=None):
        return True, ""

    monkeypatch.setattr(JobService, "enqueue_job", staticmethod(_noop_enqueue))

    sub = env.client.post(
        "/api/v1/jobs",
        headers=env.alice_headers,
        json={
            "project": "Live Queue Probe",
            "job_name": "Siachen Tile",
            "satellite_source": "sentinel-2",
            "model": "cnn",
            "target_resolution_m": 2.5,
        },
    )
    assert sub.status_code in (200, 201, 202), sub.text
    job_id = sub.json()["job_id"]

    # Put job in-flight at 'inference' (45%) with LR preview already emitted
    object_storage.write_object(job_id, "preview/original.png", b"\x89PNG\r\n\x1a\n")

    async def _mark_inflight():
        started = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=6)
        async with env.session_factory() as s:
            await s.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(status="inference", stage="running_model", progress=45, started_at=started)
            )
            await s.commit()

    asyncio.run(_mark_inflight())

    q_alice = env.client.get("/api/v1/queue", headers=env.alice_headers).json()
    assert q_alice["stats"]["processing"] == 1
    assert q_alice["stats"]["total"] >= 1
    row = next(j for j in q_alice["jobs"] if j["job_id"] == job_id)
    assert row["status"] == "inference"
    assert row["progress"] == 45
    assert "45%" in row["eta"]
    assert "ago" in row["started"]
    assert row["lr_thumb"] == f"/api/v1/jobs/{job_id}/tiles/original"
    assert env.client.get(f"/api/v1/jobs/{job_id}/tiles/original?token={env.alice_token}").status_code == 200

    # Bob stays isolated on queue counts & rows
    q_bob = env.client.get("/api/v1/queue", headers=env.bob_headers).json()
    assert q_bob["stats"]["processing"] == 0
    assert q_bob["jobs"] == []

    # Cluster returns real host GPUs (dedicated + integrated when present)
    cl = env.client.get("/api/v1/cluster/status", headers=env.alice_headers).json()
    assert "gpus" in cl
    assert cl["summary"]["gpu_count"] == len(cl["gpus"])
    if os.name == "nt":
        assert cl["summary"]["gpu_count"] >= 1
        types = {g["gpu_type"] for g in cl["gpus"]}
        assert types.issubset({"dedicated", "integrated"})
        for g in cl["gpus"]:
            assert g["vram_total_mb"] >= 0
            assert g["fan_label"]
            assert g["telemetry_source"]


def test_linux_sysfs_multigpu_and_render_cloud_probes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services import gpu_telemetry

    # 1. Verify simulated Linux sysfs tree detects BOTH Integrated Intel iGPU & Dedicated AMD dGPU
    sys_root = tmp_path / "sys"
    intel_dev = sys_root / "class" / "drm" / "card0" / "device"
    intel_hw = intel_dev / "hwmon" / "hwmon0"
    intel_hw.mkdir(parents=True)
    (intel_dev / "vendor").write_text("0x8086\n")
    (intel_dev / "device").write_text("0x9a49\n")
    (intel_dev / "product_name").write_text("Intel Iris Xe Graphics\n")
    (intel_dev / "uevent").write_text("DRIVER=i915\nPCI_SLOT_NAME=0000:00:02.0\n")
    (intel_dev.parent / "gt_cur_freq_mhz").write_text("1150\n")
    (intel_dev.parent / "gt_max_freq_mhz").write_text("1350\n")
    (intel_hw / "temp1_input").write_text("44000\n")

    amd_dev = sys_root / "class" / "drm" / "card1" / "device"
    amd_hw = amd_dev / "hwmon" / "hwmon1"
    amd_hw.mkdir(parents=True)
    (amd_dev / "vendor").write_text("0x1002\n")
    (amd_dev / "device").write_text("0x744c\n")
    (amd_dev / "product_name").write_text("AMD Radeon RX 7900 XT\n")
    (amd_dev / "uevent").write_text("DRIVER=amdgpu\nPCI_SLOT_NAME=0000:03:00.0\n")
    (amd_dev / "gpu_busy_percent").write_text("64\n")
    (amd_dev / "mem_info_vram_used").write_text(str(2048 * 1024 * 1024))
    (amd_dev / "mem_info_vram_total").write_text(str(20480 * 1024 * 1024))
    (amd_hw / "temp1_input").write_text("58000\n")
    (amd_hw / "power1_average").write_text("145000000\n")
    (amd_hw / "power1_cap").write_text("300000000\n")
    (amd_hw / "fan1_input").write_text("1420\n")
    (amd_hw / "pwm1").write_text("128\n")

    drm_gpus = gpu_telemetry._query_linux_drm_gpus(str(sys_root))
    assert len(drm_gpus) == 2
    by_name = {g["name"]: g for g in drm_gpus}
    assert by_name["Intel Iris Xe Graphics"]["gpu_type"] == "integrated"
    assert by_name["Intel Iris Xe Graphics"]["temperature_c"] == 44.0
    assert by_name["Intel Iris Xe Graphics"]["clock_graphics_mhz"] == 1150

    amd_card = by_name["AMD Radeon RX 7900 XT"]
    assert amd_card["gpu_type"] == "dedicated"
    assert amd_card["utilization_pct"] == 64
    assert amd_card["vram_total_mb"] == 20480.0
    assert amd_card["temperature_c"] == 58.0
    assert amd_card["power_draw_w"] == 145.0
    assert amd_card["power_limit_w"] == 300.0
    assert amd_card["fan_rpm"] == 1420
    assert amd_card["fan_speed_pct"] == 50

    # 2. Verify Render Cloud environment detection works cleanly without false hardware claims
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_SERVICE_NAME", "bhu-dristi-api")
    env_info = gpu_telemetry.detect_runtime_environment()
    assert env_info["provider"] == "Render Cloud"
    assert env_info["containerized"] is True
    assert "bhu-dristi-api" in env_info["label"]
