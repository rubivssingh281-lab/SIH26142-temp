from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.dependencies import get_db
from app.db.session import Base
from app.main import app
from app.utils.security import create_access_token


class TestLiveIdWiseWorkspace(unittest.TestCase):
    def test_idwise_dashboard_notifications_projects_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test_idwise.db"
            engine = create_async_engine(
                f"sqlite+aiosqlite:///{db_path.as_posix()}",
                connect_args={"check_same_thread": False},
            )
            session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

            import asyncio

            async def _init() -> None:
                async with engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all)

            asyncio.run(_init())

            async def override_get_db():
                async with session_maker() as session:
                    yield session

            app.dependency_overrides[get_db] = override_get_db
            try:
                token_a = create_access_token({"sub": "alice@company.com", "role": "Analyst", "organization": "AcmeGeo"})
                token_b = create_access_token({"sub": "bob@company.com", "role": "Analyst", "organization": "AcmeGeo"})
                hdr_a = {"Authorization": f"Bearer {token_a}"}
                hdr_b = {"Authorization": f"Bearer {token_b}"}

                with TestClient(app) as client:
                    # 1. Both users start with 0 fake projects/jobs/notifications
                    dash_a0 = client.get("/api/v1/dashboard", headers=hdr_a).json()
                    self.assertEqual(dash_a0["stats"]["total_projects"], 0)
                    self.assertEqual(dash_a0["stats"]["total_jobs"], 0)
                    self.assertEqual(dash_a0["recent_job"]["job_id"], "NONE")
                    self.assertEqual(client.get("/api/v1/notifications", headers=hdr_a).json(), [])

                    # 2. Alice creates a project -> appears in Alice's projects, dashboard & notifications, NOT Bob's
                    proj_res = client.post(
                        "/api/v1/projects",
                        headers=hdr_a,
                        json={
                            "name": "Company Corridor Alpha",
                            "category": "Border Infrastructure",
                            "description": "Live company AOI",
                            "total_area_km2": 24.5,
                        },
                    )
                    self.assertEqual(proj_res.status_code, 201)

                    dash_a1 = client.get("/api/v1/dashboard", headers=hdr_a).json()
                    dash_b1 = client.get("/api/v1/dashboard", headers=hdr_b).json()
                    self.assertEqual(dash_a1["stats"]["total_projects"], 1)
                    self.assertEqual(dash_b1["stats"]["total_projects"], 0)

                    notifs_a = client.get("/api/v1/notifications", headers=hdr_a).json()
                    notifs_b = client.get("/api/v1/notifications", headers=hdr_b).json()
                    self.assertEqual(len(notifs_a), 1)
                    self.assertEqual(len(notifs_b), 0)
                    self.assertFalse(notifs_a[0]["read"])

                    # 3. Mark notification read & verify persistence
                    nid = notifs_a[0]["id"]
                    self.assertEqual(client.post(f"/api/v1/notifications/{nid}/read", headers=hdr_a).status_code, 200)
                    self.assertTrue(client.get("/api/v1/notifications", headers=hdr_a).json()[0]["read"])

                    # 4. Alice saves settings -> isolated from Bob
                    client.put("/api/v1/settings", headers=hdr_a, json={"default_model": "transformer", "gpu_allocation": 4})
                    self.assertEqual(client.get("/api/v1/settings", headers=hdr_a).json()["default_model"], "transformer")
                    self.assertEqual(client.get("/api/v1/settings", headers=hdr_b).json()["default_model"], "cnn")

                    # 5. Alice clears notifications
                    self.assertEqual(client.delete("/api/v1/notifications", headers=hdr_a).status_code, 200)
                    self.assertEqual(client.get("/api/v1/notifications", headers=hdr_a).json(), [])
            finally:
                app.dependency_overrides.clear()
                asyncio.run(engine.dispose())


if __name__ == "__main__":
    unittest.main()
