"""ML model readiness, architecture metadata, and synthetic benchmark endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app.services.providers import get_inference_status

router = APIRouter()


@router.get("/ml/status")
def ml_status():
    """Report active inference backend, PyTorch availability, and GeoSRNet checkpoint state."""
    return get_inference_status()
