from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import rasterio
import torch
from fastapi.testclient import TestClient
from PIL import Image
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app
from app.ml.geosrnet import EXPECTED_PARAMETER_COUNT, GeoSRNet
from app.ml.service import GeoSRNetInferenceService, resolve_checkpoint_path
from app.repository.storage import StorageRepository, object_storage
from app.services.inference import InferenceConfig
from app.services.orchestrator import Orchestrator
from app.services.preprocessing import RasterioPreprocessingService


def _make_sample_sentinel2_geotiff(width: int = 32, height: int = 32) -> bytes:
    """Create a 4-band Sentinel-2 style 10m UTM GeoTIFF in memory."""
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    base = (x + y) / float(width + height)
    bands = np.stack([
        0.08 + 0.15 * base,
        0.10 + 0.20 * base,
        0.12 + 0.18 * (1.0 - base),
        0.25 + 0.25 * base,
    ]).astype(np.float32)

    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": 4,
        "dtype": "float32",
        "crs": "EPSG:32643",
        "transform": from_origin(600000.0, 3800000.0, 10.0, 10.0),
    }
    with MemoryFile() as mem:
        with mem.open(**profile) as dst:
            dst.write(bands)
        return mem.read()


class TestGeoSRNetIntegration(unittest.TestCase):
    def test_geosrnet_parameter_count_and_forward_shape(self) -> None:
        model = GeoSRNet()
        param_count = sum(p.numel() for p in model.parameters())
        self.assertEqual(param_count, EXPECTED_PARAMETER_COUNT)

        x = torch.rand(1, 4, 32, 32, dtype=torch.float32)
        with torch.inference_mode():
            y = model(x)
        self.assertEqual(tuple(y.shape), (1, 4, 128, 128))
        self.assertTrue(torch.isfinite(y).all())

    def test_geosrnet_service_tiled_inference_and_masking(self) -> None:
        model = GeoSRNet()
        with tempfile.TemporaryDirectory() as tmp:
            ckpt_path = Path(tmp) / "GeoSRNet_Asia_x4_best.pth"
            torch.save(model.state_dict(), ckpt_path)

            service = GeoSRNetInferenceService(
                model_path=ckpt_path,
                expected_sha256="",
                device="cpu",
            )
            lr = np.random.default_rng(7).uniform(0.05, 0.45, size=(4, 40, 40)).astype(np.float32)
            valid_mask = np.ones((40, 40), dtype=bool)
            valid_mask[0:4, 0:4] = False

            result = service.predict(
                lr,
                valid_mask,
                InferenceConfig(model="cnn", scale=4, tile=24, overlap=8),
            )

            self.assertEqual(result.sr.shape, (4, 160, 160))
            self.assertEqual(result.uncertainty.shape, (160, 160))
            self.assertTrue(np.all((result.sr >= 0.0) & (result.sr <= 1.0)))
            self.assertTrue(np.all((result.uncertainty >= 0.0) & (result.uncertainty <= 1.0)))
            self.assertTrue(np.all(result.sr[:, :16, :16] == 0.0))
            self.assertTrue(np.all(result.uncertainty[:16, :16] == 1.0))
            self.assertEqual(result.meta["parameters"], EXPECTED_PARAMETER_COUNT)
            self.assertEqual(result.meta["model_version"], "GeoSRNet_Asia_x4_v1.0")

    def test_orchestrator_real_geotiff_with_actual_checkpoint(self) -> None:
        ckpt_path = resolve_checkpoint_path()
        if ckpt_path is None:
            self.skipTest("No trained GeoSRNet checkpoint present in backend/models/")

        geotiff_bytes = _make_sample_sentinel2_geotiff(32, 32)
        service = GeoSRNetInferenceService(model_path=ckpt_path, device="cpu")
        pre = RasterioPreprocessingService()

        job = SimpleNamespace(id="geosrnet-real-geotiff", model="cnn", lr_image_key="input/original.tif")
        stored: dict[str, bytes] = {}

        async def fake_get(db, job_id):
            return job

        async def fake_update(db, job_id, values):
            for key, value in values.items():
                setattr(job, key, value)

        orig_get = StorageRepository.get_job
        orig_update = StorageRepository.update_job
        orig_read = object_storage.read_object
        orig_write = object_storage.write_object
        orig_orch_inf = sys.modules[Orchestrator.__module__].get_inference_service
        orig_orch_pre = sys.modules[Orchestrator.__module__].get_preprocessing_service
        try:
            StorageRepository.get_job = staticmethod(fake_get)
            StorageRepository.update_job = staticmethod(fake_update)
            object_storage.read_object = lambda job_id, key: geotiff_bytes
            object_storage.write_object = lambda job_id, key, data: stored.__setitem__(key, data)
            sys.modules[Orchestrator.__module__].get_inference_service = lambda: service
            sys.modules[Orchestrator.__module__].get_preprocessing_service = lambda: pre

            asyncio.run(Orchestrator.run_pipeline(None, job.id))
        finally:
            StorageRepository.get_job = orig_get
            StorageRepository.update_job = orig_update
            object_storage.read_object = orig_read
            object_storage.write_object = orig_write
            sys.modules[Orchestrator.__module__].get_inference_service = orig_orch_inf
            sys.modules[Orchestrator.__module__].get_preprocessing_service = orig_orch_pre

        self.assertEqual(job.status, "done")
        manifest = json.loads(stored["manifest.json"])
        self.assertEqual(manifest["crs"], "EPSG:32643")
        self.assertEqual(manifest["bands"], ["B2", "B3", "B4", "B8"])
        self.assertEqual(manifest["output_size"], [128, 128])
        self.assertEqual(manifest["calibration_status"], "provisional")
        self.assertTrue(manifest["bounds"])

        # Verify output GeoTIFF preserves UTM CRS and 2.5m (4x) resolution
        with MemoryFile(stored["output/enhanced.tif"]) as mem:
            with mem.open() as ds:
                self.assertEqual(ds.width, 128)
                self.assertEqual(ds.height, 128)
                self.assertEqual(ds.count, 4)
                self.assertEqual(ds.crs.to_string(), "EPSG:32643")
                self.assertEqual(ds.res, (2.5, 2.5))

        Image.open(io.BytesIO(stored["preview/enhanced.png"])).verify()
        Image.open(io.BytesIO(stored["preview/uncertainty.png"])).verify()

    def test_ml_status_endpoint_reports_active_checkpoint(self) -> None:
        with TestClient(app) as client:
            res = client.get("/api/v1/ml/status")
            self.assertEqual(res.status_code, 200)
            payload = res.json()
            self.assertEqual(payload["model_specs"]["model_name"], "GeoSRNet_Asia_x4")
            self.assertEqual(payload["model_specs"]["parameters"], EXPECTED_PARAMETER_COUNT)
            self.assertTrue(payload["torch_available"])
            self.assertTrue(payload["use_real_geospatial"])
            if resolve_checkpoint_path() is not None:
                self.assertEqual(payload["active_backend"], "geosrnet")
                self.assertTrue(payload["weights_present"])
                self.assertTrue(payload["weights_sha256_verified"])


if __name__ == "__main__":
    unittest.main()
