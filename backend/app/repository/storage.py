from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, current_principal, owner_key
from app.core.config import settings
from app.db.models import Job

logger = logging.getLogger(__name__)


def user_owns_job(job: Job, principal: Principal) -> bool:
    """Return True if the principal owns the job (or no specific owner is bound in dev/anonymous mode)."""
    user_owner = owner_key(principal)
    if not job.owner_id:
        return True
    if user_owner == "anonymous" and job.owner_id == "anonymous":
        return True
    return job.owner_id.strip().lower() == user_owner


class ObjectStorage:
    """Object storage with S3/MinIO support and seamless local filesystem fallback."""

    def __init__(self) -> None:
        self.s3_client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY,
            aws_secret_access_key=settings.S3_SECRET_KEY,
            region_name=settings.S3_REGION,
            config=BotoConfig(connect_timeout=1, read_timeout=3, retries={"max_attempts": 1}),
        )
        self.bucket = settings.S3_BUCKET_JOBS
        self.local_root = Path(settings.LOCAL_STORAGE_DIR)
        self._bucket_ready = False
        self._use_local: Optional[bool] = None

    def _is_local(self) -> bool:
        if self._use_local is not None:
            return self._use_local
        mode = settings.STORAGE_BACKEND.lower()
        if mode == "local":
            self._use_local = True
            return True
        if mode == "s3":
            self._use_local = False
            return False
        # Auto mode: probe S3/MinIO quickly; fall back to local disk when unavailable
        try:
            self._ensure_bucket()
            self._bucket_ready = True
            self._use_local = False
        except (ClientError, BotoCoreError, OSError) as exc:
            logger.info("s3_unavailable_using_local_storage", extra={"error": str(exc)})
            self._use_local = True
        return self._use_local

    def _ensure_ready(self) -> None:
        if self._is_local():
            self.local_root.mkdir(parents=True, exist_ok=True)
            return
        if not self._bucket_ready:
            self._ensure_bucket()
            self._bucket_ready = True

    def _ensure_bucket(self) -> None:
        try:
            self.s3_client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.s3_client.create_bucket(Bucket=self.bucket)

    def _local_path(self, job_id: str, object_key: str) -> Path:
        base = (self.local_root / job_id).resolve()
        target = (base / object_key).resolve()
        if not str(target).startswith(str(base)):
            raise ValueError("Invalid object key path")
        return target

    def write_object(self, job_id: str, object_key: str, data: bytes) -> None:
        self._ensure_ready()
        if self._is_local():
            target = self._local_path(job_id, object_key)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return
        key = f"{job_id}/{object_key}"
        self.s3_client.put_object(Bucket=self.bucket, Key=key, Body=data)

    def read_object(self, job_id: str, object_key: str) -> Optional[bytes]:
        self._ensure_ready()
        if self._is_local():
            target = self._local_path(job_id, object_key)
            return target.read_bytes() if target.is_file() else None
        key = f"{job_id}/{object_key}"
        try:
            response = self.s3_client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except ClientError as e:
            if e.response["Error"]["Code"] == "NoSuchKey":
                return None
            raise

    def delete_object(self, job_id: str, object_key: str) -> None:
        self._ensure_ready()
        if self._is_local():
            target = self._local_path(job_id, object_key)
            if target.is_file():
                target.unlink()
            return
        key = f"{job_id}/{object_key}"
        self.s3_client.delete_object(Bucket=self.bucket, Key=key)

    def get_presigned_url(self, job_id: str, object_key: str, expiration: int = 3600) -> Optional[str]:
        self._ensure_ready()
        if self._is_local():
            return None
        key = f"{job_id}/{object_key}"
        try:
            self.s3_client.head_object(Bucket=self.bucket, Key=key)
            return self.s3_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expiration,
            )
        except ClientError:
            return None


object_storage = ObjectStorage()


class StorageRepository:
    """Adapter bridging StorageRepository interface to SQLAlchemy & ObjectStorage."""

    @staticmethod
    def write_object(job_id: str, object_key: str, data: bytes) -> None:
        object_storage.write_object(job_id, object_key, data)

    @staticmethod
    def read_object(job_id: str, object_key: str) -> Optional[bytes]:
        return object_storage.read_object(job_id, object_key)

    @staticmethod
    def get_presigned_url(job_id: str, object_key: str) -> Optional[str]:
        return object_storage.get_presigned_url(job_id, object_key)

    @staticmethod
    async def create_job(db: AsyncSession, job_data: dict) -> Job:
        if settings.AUTH_ENABLED:
            principal = current_principal()
            if not principal.org_id:
                raise PermissionError("organization_context_required")
            job_data = {
                **job_data,
                "org_id": principal.org_id,
                "owner_id": job_data.get("owner_id") or owner_key(principal),
            }
        job = Job(**job_data)
        db.add(job)
        await db.commit()
        await db.refresh(job)
        return job

    @staticmethod
    async def update_job(db: AsyncSession, job_id: str, updates: Dict[str, Any]) -> None:
        result = await db.execute(select(Job).where(Job.id == job_id))
        job = result.scalar_one_or_none()
        if job:
            for key, value in updates.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            await db.commit()

    @staticmethod
    async def get_job(db: AsyncSession, job_id: str) -> Optional[Job]:
        query = select(Job).where(Job.id == job_id)
        if settings.AUTH_ENABLED:
            query = query.where(Job.org_id == current_principal().org_id)
        result = await db.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def recover_interrupted_jobs(db: AsyncSession) -> int:
        result = await db.execute(select(Job).where(Job.status.not_in(["done", "failed"])))
        jobs = result.scalars().all()
        for job in jobs:
            job.status = "failed"
            job.stage = "interrupted"
            job.progress = min(job.progress or 0, 99)
            job.error_code = "interrupted"
            job.error_message = "Job was interrupted by a service restart"
        if jobs:
            await db.commit()
        return len(jobs)
