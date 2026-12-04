"""Replaceable service providers for the processing pipeline.

Production integrations replace these provider functions without changing routes
or orchestration logic.
"""

from __future__ import annotations

import importlib.util
import logging
from importlib import import_module
from pathlib import Path
from typing import Callable, cast

from app.core.config import settings
from app.services.inference import InferenceService, MockInferenceService
from app.services.preprocessing import (
    MockPreprocessingService,
    PreprocessingService,
    RasterioPreprocessingService,
)
from app.services.validation import MockValidationService, ValidationService

logger = logging.getLogger(__name__)

_preprocessing_service = (
    RasterioPreprocessingService() if settings.USE_REAL_GEOSPATIAL else MockPreprocessingService()
)
_inference_service = MockInferenceService()
_validation_service = MockValidationService()
_inference_factory_service: InferenceService | None = None
_active_inference_backend: str = "mock"


def get_preprocessing_service() -> PreprocessingService:
    return _preprocessing_service


def _torch_installed() -> bool:
    return importlib.util.find_spec("torch") is not None


def _load_geosrnet_service() -> InferenceService:
    from app.ml.service import create_service

    return create_service()


def get_inference_service() -> InferenceService:
    global _inference_factory_service, _active_inference_backend

    backend = settings.INFERENCE_BACKEND.lower()
    if backend == "mock":
        _active_inference_backend = "mock"
        return _inference_service

    if _inference_factory_service is not None:
        return _inference_factory_service

    if backend == "geosrnet":
        _inference_factory_service = _load_geosrnet_service()
        _active_inference_backend = "geosrnet"
        return _inference_factory_service

    if backend == "auto":
        from app.ml.service import resolve_checkpoint_path

        ckpt = resolve_checkpoint_path()
        if _torch_installed() and ckpt is not None:
            try:
                _inference_factory_service = _load_geosrnet_service()
                _active_inference_backend = "geosrnet"
                return _inference_factory_service
            except Exception as exc:
                logger.warning("geosrnet_autoload_failed_falling_back_to_mock", extra={"error": str(exc)})
        _active_inference_backend = "mock"
        return _inference_service

    if not settings.INFERENCE_FACTORY:
        raise RuntimeError("inference_not_configured")
    module_name, factory_name = settings.INFERENCE_FACTORY.rsplit(":", 1)
    factory_module = import_module(module_name)
    factory = cast(Callable[[], InferenceService], getattr(factory_module, factory_name))
    _inference_factory_service = factory()
    _active_inference_backend = backend
    return _inference_factory_service


def get_inference_status() -> dict[str, object]:
    """Return non-blocking status of the ML inference backend and GeoSRNet checkpoint."""
    from app.ml.geosrnet import GEOSRNET_MODEL_SPECS
    from app.ml.service import resolve_checkpoint_path

    ckpt = resolve_checkpoint_path()
    torch_ready = _torch_installed()
    weights_present = ckpt is not None
    service = get_inference_service()
    sha256_verified = bool(getattr(service, "sha256_verified", False))
    device = getattr(service, "device", "cpu")
    model_version = getattr(service, "model_version", None)

    return {
        "configured_mode": settings.INFERENCE_BACKEND,
        "active_backend": _active_inference_backend,
        "use_real_geospatial": settings.USE_REAL_GEOSPATIAL,
        "torch_available": torch_ready,
        "weights_path": str(ckpt) if ckpt else str(Path(settings.GEOSRNET_MODELS_DIR)),
        "weights_present": weights_present,
        "weights_sha256_verified": sha256_verified,
        "active_model_version": model_version,
        "device": device,
        "model_specs": GEOSRNET_MODEL_SPECS,
    }


def get_validation_service() -> ValidationService:
    return _validation_service
