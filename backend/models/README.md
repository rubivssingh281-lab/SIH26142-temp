# GeoSRNet Trained Checkpoints

Place a trained checkpoint file exported from `142Final.ipynb` here:

- **Asia x4 Checkpoint** (`GeoSRNet_Asia_x4_best.pth`, SHA-256 `c970a622b3b9b582b68e1769eff6dcc9a55d6d0165b032d2fc2cde2298bb7527`, `reflectance / 2.0` normalization)
- **x4 Checkpoint** (`GeoSRNet_x4_best.pth`, SHA-256 `222131349d6ae5482fb4b3d2341dac604a04c95e76626672d3db07c54f0785d1`, `[0, 1]` physical reflectance normalization)

When either checkpoint is present and PyTorch is installed (`pip install -r requirements-ml.txt`), the backend automatically loads `GeoSRNet` for 4x Sentinel-2 inference (`INFERENCE_BACKEND=auto` or `INFERENCE_BACKEND=geosrnet`).
When no checkpoint is present, `INFERENCE_BACKEND=auto` safely falls back to `MockInferenceService` so the API and UI remain operational.
