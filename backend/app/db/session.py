import os
import logging
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base, sessionmaker
from app.core.config import settings

logger = logging.getLogger(__name__)

Base = declarative_base()

# --- Async Engine & Session (for FastAPI async dependencies) ---
async_connect_args = {}
async_engine_kwargs = {
    "echo": settings.ENVIRONMENT == "dev",
    "pool_pre_ping": True,
}

if "sqlite" in settings.DATABASE_URL:
    async_connect_args["check_same_thread"] = False
else:
    async_engine_kwargs.update({
        "pool_recycle": 300,
        "pool_size": 10,
        "max_overflow": 10,
    })

engine = create_async_engine(
    settings.DATABASE_URL,
    connect_args=async_connect_args,
    **async_engine_kwargs
)

AsyncSessionLocal = async_sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session


# --- Sync Engine & Session (for migrations, worker scripts, and sync operations) ---
sync_connect_args = {}
sync_engine_kwargs = {
    "pool_pre_ping": True,
}

if "sqlite" in settings.SYNC_DATABASE_URL:
    sync_connect_args["check_same_thread"] = False
else:
    sync_engine_kwargs.update({
        "pool_recycle": 300,
        "pool_size": 5,
        "max_overflow": 10,
    })

sync_engine = create_engine(
    settings.SYNC_DATABASE_URL,
    connect_args=sync_connect_args,
    **sync_engine_kwargs
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=sync_engine)

def get_sync_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db_tables():
    """Create all registered tables and apply idempotent column upgrades."""
    from sqlalchemy import inspect, text

    try:
        Base.metadata.create_all(bind=sync_engine)
        inspector = inspect(sync_engine)
        tables = set(inspector.get_table_names())
        column_upgrades: dict[str, dict[str, str]] = {
            "jobs": {
                "project_name": "VARCHAR",
                "location": "VARCHAR",
                "compute_node": "VARCHAR",
                "gpu": "VARCHAR",
                "tiles_processed": "INTEGER DEFAULT 0",
                "tiles_total": "INTEGER DEFAULT 0",
                "throughput_mbps": "DOUBLE PRECISION DEFAULT 0.0",
                "storage_bytes": "BIGINT DEFAULT 0",
            },
            "users": {
                "phone": "VARCHAR",
                "department": "VARCHAR",
                "employee_id": "VARCHAR",
                "clearance_level": "VARCHAR",
                "region": "VARCHAR",
                "avatar_url": "TEXT",
                "dark_mode": "BOOLEAN DEFAULT FALSE",
                "email_digest": "VARCHAR DEFAULT 'Daily'",
                "landing_page": "VARCHAR DEFAULT 'Dashboard'",
                "timezone": "VARCHAR DEFAULT '(GMT+05:30) Asia/Kolkata (IST)'",
                "two_factor_enabled": "BOOLEAN DEFAULT FALSE",
            },
            "user_settings": {
                "data_sources_config": "JSON",
                "api_keys": "JSON",
                "webhooks": "JSON",
                "team_members": "JSON",
                "security_config": "JSON",
                "billing_config": "JSON",
                "sessions_log": "JSON",
            },
        }
        with sync_engine.begin() as conn:
            for table_name, cols in column_upgrades.items():
                if table_name not in tables:
                    continue
                existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
                for col_name, col_type in cols.items():
                    if col_name not in existing_cols:
                        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))
        logger.info("db_tables_initialized_successfully")
    except Exception as exc:
        logger.warning(f"init_db_tables warning: {exc}")
