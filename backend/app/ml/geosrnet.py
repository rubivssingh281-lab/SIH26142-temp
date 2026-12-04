"""EDSR-lite GeoSRNet x4 architecture extracted from Integrated-CNN-Models (142Final.ipynb)."""

from __future__ import annotations

from typing import Any, Final

import torch
import torch.nn as nn
import torch.nn.functional as F

EXPECTED_PARAMETER_COUNT: Final[int] = 502_324
EXPECTED_CHECKPOINT_SHA256: Final[str] = (
    "c970a622b3b9b582b68e1769eff6dcc9a55d6d0165b032d2fc2cde2298bb7527"
)

KNOWN_CHECKPOINTS: Final[dict[str, dict[str, Any]]] = {
    "c970a622b3b9b582b68e1769eff6dcc9a55d6d0165b032d2fc2cde2298bb7527": {
        "filename": "GeoSRNet_Asia_x4_best.pth",
        "model_version": "GeoSRNet_Asia_x4_v1.0",
        "reflectance_scale": 2.0,
    },
    "222131349d6ae5482fb4b3d2341dac604a04c95e76626672d3db07c54f0785d1": {
        "filename": "GeoSRNet_x4_best.pth",
        "model_version": "GeoSRNet_x4_v1.0",
        "reflectance_scale": 1.0,
    },
}

GEOSRNET_MODEL_SPECS: Final[dict[str, Any]] = {
    "model_name": "GeoSRNet_Asia_x4",
    "architecture": "EDSR-lite",
    "parameters": EXPECTED_PARAMETER_COUNT,
    "scale_factor": 4,
    "input_bands": ["B02", "B03", "B04", "B08"],
    "normalization": "physical BOA reflectance / 2.0",
    "checkpoint_filename": "GeoSRNet_Asia_x4_best.pth",
    "expected_sha256": EXPECTED_CHECKPOINT_SHA256,
    "synthetic_test_metrics": {
        "supervision": "40m -> 10m synthetic downsampled Sentinel-2",
        "test_scenes": 17,
        "test_patches": 136,
        "model_mae": 0.005802,
        "bicubic_mae": 0.006363,
        "model_psnr_db": 38.989,
        "bicubic_psnr_db": 38.078,
        "model_sam_deg": 1.756,
        "model_ndvi_rmse": 0.15559,
        "bicubic_ndvi_rmse": 0.173725,
    },
    "limitations": [
        "Training supervision is synthetic 40m-to-10m reconstruction.",
        "The 2.5m output is a sampling grid, not independently verified 2.5m ground resolving power.",
        "Independent higher-resolution reference validation remains pending.",
    ],
}


class ResBlock(nn.Module):
    """Residual block with 0.1 residual scaling (EDSR-lite)."""

    def __init__(self) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(48, 48, 3, padding=1),
            nn.ReLU(inplace=True),
            nn.Conv2d(48, 48, 3, padding=1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + 0.1 * self.net(x)


class GeoSRNet(nn.Module):
    """EDSR-lite 4x super-resolution CNN for 4-band Sentinel-2 imagery (502,324 params)."""

    def __init__(self) -> None:
        super().__init__()
        self.head = nn.Conv2d(4, 48, 3, padding=1)
        self.body = nn.Sequential(*[ResBlock() for _ in range(8)])
        self.up = nn.Sequential(
            nn.Conv2d(48, 192, 3, padding=1),
            nn.PixelShuffle(2),
            nn.ReLU(),
            nn.Conv2d(48, 192, 3, padding=1),
            nn.PixelShuffle(2),
            nn.ReLU(),
        )
        self.tail = nn.Conv2d(48, 4, 3, padding=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        features = self.head(x)
        features = features + self.body(features)
        bicubic_base = F.interpolate(
            x, scale_factor=4, mode="bicubic", align_corners=False
        )
        return bicubic_base + self.tail(self.up(features))
