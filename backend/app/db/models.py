from sqlalchemy import Column, String, Float, Integer, JSON, DateTime, ForeignKey, Boolean, BigInteger, Text
from sqlalchemy.sql import func
from app.db.session import Base
import uuid


class Job(Base):
    __tablename__ = "jobs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False)
    project_id = Column(String, index=True)
    project_name = Column(String, nullable=True)
    org_id = Column(String, index=True)
    owner_id = Column(String, index=True)

    status = Column(String, default="created", nullable=False, index=True)
    stage = Column(String, nullable=True)
    model = Column(String, nullable=False)
    satellite_source = Column(String)
    target_resolution_m = Column(Float)
    bands = Column(JSON)
    aoi_coordinates = Column(JSON)

    # Progress and Metrics
    progress = Column(Integer, default=0)
    error_code = Column(String, nullable=True)
    error_message = Column(String, nullable=True)

    # Metadata for dashboard & queue
    area_km2 = Column(Float)
    location = Column(String, nullable=True)
    lr_resolution = Column(String)
    sr_resolution = Column(String)
    compute_node = Column(String, nullable=True)
    gpu = Column(String, nullable=True)
    tiles_processed = Column(Integer, default=0)
    tiles_total = Column(Integer, default=0)
    throughput_mbps = Column(Float, default=0.0)
    storage_bytes = Column(BigInteger, default=0)

    # Storage Object Keys
    lr_image_key = Column(String)
    sr_image_key = Column(String)
    uncertainty_image_key = Column(String)

    # Metrics
    psnr = Column(Float)
    ssim = Column(Float)
    scale_factor = Column(Integer)
    output_res_m = Column(Float)
    metrics_summary = Column(JSON)
    calibration_status = Column(String, default="not_evaluated")
    degradation_tier = Column(Integer)
    validation_level = Column(JSON)

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class JobStage(Base):
    __tablename__ = "job_stages"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    job_id = Column(String, ForeignKey("jobs.id"), index=True)
    name = Column(String)
    state = Column(String)
    detail = Column(String)
    progress = Column(Integer, default=0)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class Project(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True)
    owner_id = Column(String, index=True, nullable=False)
    org_id = Column(String, index=True, nullable=True)
    name = Column(String, nullable=False)
    status = Column(String, default="active", nullable=False)
    category = Column(String, default="Border Infrastructure")
    description = Column(String, default="")
    total_area_km2 = Column(Float, default=0.0)
    cover_image = Column(String, default="ladakh-mtn")

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String, primary_key=True, default=lambda: f"notif-{uuid.uuid4().hex[:10]}")
    owner_id = Column(String, index=True, nullable=False)
    org_id = Column(String, index=True, nullable=True)
    type = Column(String, default="info", nullable=False)
    title = Column(String, nullable=False)
    message = Column(String, nullable=False)
    href = Column(String, default="/dashboard")
    tag = Column(String, nullable=True)
    read = Column(Boolean, default=False, nullable=False)
    dismissed = Column(Boolean, default=False, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())


class UserSettings(Base):
    __tablename__ = "user_settings"

    owner_id = Column(String, primary_key=True)
    default_model = Column(String, default="cnn")
    target_resolution = Column(String, default="2.5 m / pixel")
    bands = Column(JSON, default=lambda: {"rgb": True, "nir": True, "swir": False})
    auto_cloud_masking = Column(Boolean, default=True)
    uncertainty_map = Column(Boolean, default=True)
    gpu_allocation = Column(Integer, default=2)
    priority = Column(String, default="standard")
    data_sources_config = Column(JSON, nullable=True)
    api_keys = Column(JSON, nullable=True)
    webhooks = Column(JSON, nullable=True)
    team_members = Column(JSON, nullable=True)
    security_config = Column(JSON, nullable=True)
    billing_config = Column(JSON, nullable=True)
    sessions_log = Column(JSON, nullable=True)
    notification_preferences = Column(JSON, nullable=True)

    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=True)
    name = Column(String, nullable=True)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    is_verified = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    role = Column(String, default="Analyst")
    organization = Column(String, default="NTRO — Imagery Analysis")
    default_jurisdiction = Column(String, default="INDIA")
    phone = Column(String, nullable=True)
    department = Column(String, nullable=True)
    employee_id = Column(String, nullable=True)
    clearance_level = Column(String, nullable=True)
    region = Column(String, nullable=True)
    avatar_url = Column(Text, nullable=True)
    dark_mode = Column(Boolean, default=False)
    email_digest = Column(String, default="Daily")
    landing_page = Column(String, default="Dashboard")
    timezone = Column(String, default="(GMT+05:30) Asia/Kolkata (IST)")
    two_factor_enabled = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class OTPRecord(Base):
    __tablename__ = "otp_records"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, index=True, nullable=False)
    otp_code = Column(String, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class OTP(Base):
    __tablename__ = "otps"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, index=True, nullable=False)
    code = Column(String, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
