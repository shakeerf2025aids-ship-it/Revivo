# RIVIVO Backend API Reference

Base URL (local development): `http://127.0.0.1:8000`
Interactive OpenAPI docs: `GET /docs`

## System & Health

### `GET /`
Returns service readiness and links to `/health` and `/docs`.

### `GET /health`
Returns backend health status (`status`, `service`, `version`).

---

## Engineering Intelligence Agent (Phase 4)

### `POST /api/products/analyze`
Multipart form upload running the LangGraph + Gemini Vision analysis workflow.

- **Form fields**:
  - `image` (required): JPG, JPEG, or PNG up to 10 MB (validated by extension, MIME type, and Pillow decoding).
  - `product_name` (optional)
  - `material` (optional)
  - `application` (optional)
- **Provenance rules**: Visual observations carry `image_observation`, user context carries `user_provided`, unverified dimensions remain marked unknown. Returns `503` if `GOOGLE_API_KEY` is missing or `502`/`504` on Gemini failures without exposing secrets.

---

## 3D Reconstruction & Geometry Processing (Phase 5 – 5.3)

### `GET /api/reconstructions/capabilities`
Reports actual runtime geometry and photogrammetry capabilities without pretending tools work based on file presence alone:
- `trimesh_available`: boolean
- `open3d_available`: boolean
- `colmap_available`: boolean (`true` only when the configured `COLMAP_EXECUTABLE` executes `-h` with exit code `0`)
- `colmap_executable_configured`: string
- `colmap_version`: string or `null`
- `colmap_error`: string diagnostic when `colmap_available` is `false`
- `supported_export_formats`: `["glb", "stl", "ply"]`

### `POST /api/reconstructions`
Creates an asynchronous reconstruction job (`202 Accepted`).

- **Common form fields**:
  - `mode`: `"single_image_approx"` or `"multi_view_photogrammetry"`
  - `images`: 1 image for Mode A; 2–24 ordered JPG/JPEG/PNG images for Mode B.
- **Mode A form fields (optional, all proportions marked `assumed` unless user supplies calibration)**:
  - `profile_type`: `"l_bracket"` | `"plate"` | `"block"`
  - `base_length_units`, `flange_height_units`, `width_units`, `thickness_units` (positive floats)
  - `calibrated_base_length_mm` (optional positive float > 0; converts `model_units` to `millimeters` and sets `scale_calibration_status` to `"calibrated"`)

### `GET /api/reconstructions/{reconstruction_id}`
Returns job status (`queued`, `processing`, `completed`, `failed`), `source_image_count`, `registered_image_count` (when reported by COLMAP `images.txt`/`images.bin`), `model_file_url`, `available_formats`, `bounding_box`, `model_units`, `scale_calibration_status`, `processing_errors`, `colmap_diagnostics`, `intermediate_artifacts_retained`, and explicit safety flags (`manufacturing_ready: false`, `is_parametric_cad: false`, `structural_safety_verified: false`).

### `GET /api/reconstructions/{reconstruction_id}/geometry`
Returns `GeometryMetadataResponse` (`vertex_count`, `face_count`, `point_count`, `bounding_box`, `mesh_dimensions`, `model_units`, `scale_calibration_status`, separated `measured_values`, `estimated_values`, `assumed_values`, and `cleanup_report`). Returns `409` while running or `422` if failed.

### `GET /api/reconstructions/{reconstruction_id}/model?format=glb|stl|ply`
Streams the generated GLB/STL mesh (Mode A) or sparse PLY point cloud / fixture (Mode B / synthetic fixture).

### `PATCH /api/reconstructions/{reconstruction_id}/assumptions`
Regenerates Mode A approximate geometry using updated `SingleViewAssumptions` JSON.

### `DELETE /api/reconstructions/{reconstruction_id}/intermediates`
Removes retained `colmap_work` intermediate artifacts for `reconstruction_id` while preserving the final exported model (`sparse_point_cloud.ply`) and `metadata.json`. Returns `IntermediateCleanupResponse`.

### `POST /api/reconstructions/fixtures/ply?kind=point_cloud|mesh`
Generates a labeled synthetic PLY test fixture (`is_synthetic_test_fixture: true`) to verify PLY browser rendering independently of COLMAP. Not reconstructed product geometry.
