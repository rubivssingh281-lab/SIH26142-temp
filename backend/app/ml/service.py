"""Production InferenceService adapter wrapping GeoSRNet x4."""

from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path
from typing import Any, Callable

import numpy as np

from app.core.config import settings
from app.services.inference import InferenceConfig, SRResult

logger = logging.getLogger(__name__)


def resolve_checkpoint_path(explicit_path: str | Path | None = None) -> Path | None:
    """Resolve the active GeoSRNet checkpoint from explicit config or backend/models/."""
    if explicit_path:
        p = Path(explicit_path)
        return p if p.is_file() else None
    if settings.GEOSRNET_MODEL_PATH:
        p = Path(settings.GEOSRNET_MODEL_PATH)
        return p if p.is_file() else None

    models_dir = Path(settings.GEOSRNET_MODELS_DIR)
    for name in ("GeoSRNet_Asia_x4_best.pth", "GeoSRNet_x4_best.pth"):
        candidate = models_dir / name
        if candidate.is_file():
            return candidate
    if models_dir.is_dir():
        for candidate in sorted(models_dir.glob("*.pth")):
            if candidate.is_file():
                return candidate
    return None


def _select_device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class GeoSRNetInferenceService:
    """Tiled 4x GeoSRNet inference with TTA-based uncertainty estimation."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        expected_sha256: str | None = None,
        device: str | None = None,
    ) -> None:
        import torch
        from app.ml.geosrnet import EXPECTED_CHECKPOINT_SHA256, KNOWN_CHECKPOINTS, GeoSRNet

        resolved_path = resolve_checkpoint_path(model_path)
        if resolved_path is None:
            models_dir = Path(settings.GEOSRNET_MODELS_DIR)
            raise FileNotFoundError(
                f"GeoSRNet checkpoint not found in {models_dir}. "
                "Place GeoSRNet_Asia_x4_best.pth or GeoSRNet_x4_best.pth in backend/models/ "
                "or set GEOSRNET_MODEL_PATH."
            )

        actual_sha256 = _sha256_file(resolved_path)
        self.sha256 = actual_sha256
        known = KNOWN_CHECKPOINTS.get(actual_sha256)

        target_sha256 = expected_sha256 if expected_sha256 is not None else settings.GEOSRNET_EXPECTED_SHA256
        if target_sha256:
            self.sha256_verified = actual_sha256 == target_sha256
            if not self.sha256_verified:
                logger.warning(
                    "geosrnet_checkpoint_sha256_mismatch",
                    extra={"expected": target_sha256, "actual": actual_sha256},
                )
        else:
            self.sha256_verified = known is not None

        if known is not None:
            self.reflectance_scale = float(known["reflectance_scale"])
            self.model_version = str(known["model_version"])
        elif "asia" in resolved_path.name.lower():
            self.reflectance_scale = 2.0
            self.model_version = "GeoSRNet_Asia_x4_v1.0"
        else:
            self.reflectance_scale = 1.0
            self.model_version = "GeoSRNet_x4_v1.0"

        self.device = device or _select_device()
        self.model_path = resolved_path
        self._lock = threading.Lock()
        self.model = GeoSRNet().to(self.device)
        state = torch.load(resolved_path, map_location="cpu", weights_only=True)
        self.model.load_state_dict(state, strict=True)
        self.model.eval()
        self.parameter_count = sum(p.numel() for p in self.model.parameters())
        self.expected_sha256 = EXPECTED_CHECKPOINT_SHA256
        logger.info(
            "geosrnet_loaded",
            extra={
                "checkpoint": resolved_path.name,
                "device": self.device,
                "parameters": self.parameter_count,
                "reflectance_scale": self.reflectance_scale,
                "sha256_verified": self.sha256_verified,
            },
        )

    def _run_tta_tile(self, tile_tensor: Any) -> tuple[np.ndarray, np.ndarray]:
        """Run 4-way geometric TTA on a [1, 4, H, W] normalized tensor and return mean & std."""
        import torch

        transforms: list[
            tuple[Callable[[torch.Tensor], torch.Tensor], Callable[[torch.Tensor], torch.Tensor]]
        ] = [
            (lambda t: t, lambda t: t),
            (lambda t: torch.flip(t, dims=[3]), lambda t: torch.flip(t, dims=[3])),
            (lambda t: torch.flip(t, dims=[2]), lambda t: torch.flip(t, dims=[2])),
            (lambda t: torch.flip(t, dims=[2, 3]), lambda t: torch.flip(t, dims=[2, 3])),
        ]

        preds = []
        with torch.inference_mode():
            for fwd, inv in transforms:
                out = inv(self.model(fwd(tile_tensor)))
                preds.append(out.float().cpu().numpy()[0] * self.reflectance_scale)

        stacked = np.stack(preds, axis=0)  # [4, 4, sH, sW]
        mean_sr = np.mean(stacked, axis=0)
        std_map = np.mean(np.std(stacked, axis=0), axis=0)
        return mean_sr, std_map

    def predict(self, lr: Any, valid_mask: Any, config: InferenceConfig) -> SRResult:
        """Super-resolve a [4, H, W] reflectance tensor in [0, 1] by 4x."""
        import torch

        lr_array = np.asarray(lr, dtype=np.float32)
        if lr_array.ndim != 3 or lr_array.shape[0] != 4:
            raise ValueError(f"Expected LR tensor shape [4, H, W], got {lr_array.shape}")

        mask = np.asarray(valid_mask, dtype=bool)
        if mask.shape != lr_array.shape[1:]:
            raise ValueError(
                f"Expected valid_mask shape {lr_array.shape[1:]}, got {mask.shape}"
            )

        scale = config.scale
        if scale != 4:
            raise ValueError(f"GeoSRNet supports scale=4 only, got scale={scale}")

        _, height, width = lr_array.shape
        clean_lr = np.where(mask[None, :, :] & np.isfinite(lr_array), lr_array, 0.0).astype(np.float32)

        default_tile = 512 if self.device == "cuda" else settings.GEOSRNET_TILE_SIZE
        tile_size = max(16, min(config.tile, default_tile) if config.tile else default_tile)
        overlap = max(0, min(config.overlap, settings.GEOSRNET_TILE_OVERLAP))

        sr_out = np.zeros((4, height * scale, width * scale), dtype=np.float32)
        unc_out = np.zeros((height * scale, width * scale), dtype=np.float32)

        with self._lock:
            for y in range(0, height, tile_size):
                for x in range(0, width, tile_size):
                    tile_h = min(tile_size, height - y)
                    tile_w = min(tile_size, width - x)
                    y0 = max(0, y - overlap)
                    x0 = max(0, x - overlap)
                    y1 = min(height, y + tile_h + overlap)
                    x1 = min(width, x + tile_w + overlap)

                    patch = clean_lr[:, y0:y1, x0:x1] / self.reflectance_scale
                    tensor_in = torch.from_numpy(patch).unsqueeze(0).to(self.device)
                    mean_pred, std_pred = self._run_tta_tile(tensor_in)

                    cy = (y - y0) * scale
                    cx = (x - x0) * scale
                    sr_out[:, y * scale : (y + tile_h) * scale, x * scale : (x + tile_w) * scale] = (
                        mean_pred[:, cy : cy + tile_h * scale, cx : cx + tile_w * scale]
                    )
                    unc_out[y * scale : (y + tile_h) * scale, x * scale : (x + tile_w) * scale] = (
                        std_pred[cy : cy + tile_h * scale, cx : cx + tile_w * scale]
                    )

        sr_mask = np.repeat(np.repeat(mask, scale, axis=0), scale, axis=1)
        sr_out = np.clip(sr_out, 0.0, 1.0)
        sr_out[:, ~sr_mask] = 0.0

        normalized_unc = np.clip(unc_out * 10.0, 0.0, 1.0).astype(np.float32)
        normalized_unc[~sr_mask] = 1.0

        return SRResult(
            sr=sr_out.astype(np.float32),
            uncertainty=normalized_unc,
            meta={
                "model_version": self.model_version,
                "architecture": "EDSR-lite",
                "parameters": self.parameter_count,
                "calibration_status": "provisional" if self.sha256_verified else "not_evaluated",
                "thresholds": {"psnr": 32.0, "ssim": 0.85, "sam": 2.5},
                "device": self.device,
                "tta_samples": 4,
            },
        )


def create_service() -> GeoSRNetInferenceService:
    """Factory entrypoint compatible with INFERENCE_FACTORY=app.ml.service:create_service."""
    return GeoSRNetInferenceService()
