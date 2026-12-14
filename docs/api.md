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
- `scipy_surface_meshing_available`: boolean
- `colmap_cpu_only_default`: boolean
- `supported_surface_methods`: `["auto", "scipy_alpha_shape"]` (plus `"colmap_poisson"` when COLMAP is operational)
- `openscad_available`: boolean (`true` only when configured `OPENSCAD_EXECUTABLE` executes `--version` cleanly)
- `openscad_executable_configured`: string or `null`
- `openscad_version`: string or `null`
- `openscad_error`: string or `null`
- `openscad_install_hint`: string or `null`

### `POST /api/reconstructions`
Creates an asynchronous reconstruction job (`202 Accepted`).

- **Common form fields**:
  - `mode`: `"single_image_approx"` or `"multi_view_photogrammetry"`
  - `images`: 1 image for Mode A; 2–24 ordered JPG/JPEG/PNG images for Mode B.
- **Mode A form fields (optional, all proportions marked `assumed` unless user supplies calibration)**:
  - `profile_type`: `"l_bracket"` | `"plate"` | `"block"`
  - `base_length_units`, `flange_height_units`, `width_units`, `thickness_units` (positive floats)
  - `calibrated_base_length_mm` (optional positive float > 0; converts `model_units` to `millimeters` and sets `scale_calibration_status` to `"calibrated"`)
- **Mode B form fields (Phase 5.4)**:
  - `multiview_target`: `"sparse_only"` (default) | `"dense_point_cloud"` | `"dense_and_mesh"`
  - `enable_outlier_filtering`: boolean (default `true`)
  - `outlier_std_ratio`: float (0.5–10.0, default `2.5`)
  - `downsample_voxel_size`: optional positive float (model units)
  - `surface_method`: `"auto"` | `"scipy_alpha_shape"` | `"colmap_poisson"`

### `GET /api/reconstructions/{reconstruction_id}`
Returns job status (`queued`, `processing`, `completed`, `failed`), `reconstruction_stage`, `source_image_count`, `registered_image_count`, `stages` (per-stage status, exit code, execution duration), `artifacts` (separate sparse cloud, unmodified raw dense cloud, filtered cloud, surface mesh), `point_cloud_report`, `surface_mesh_report` (valid normals, consistent winding, connected components, watertightness), `colmap_diagnostics`, `intermediate_artifacts_retained`, and explicit safety flags (`manufacturing_ready: false`, `is_parametric_cad: false`, `structural_safety_verified: false`).

### `GET /api/reconstructions/{reconstruction_id}/geometry`
Returns `GeometryMetadataResponse` (`vertex_count`, `face_count`, `point_count`, `bounding_box`, `mesh_dimensions`, `model_units`, `scale_calibration_status`, separated `measured_values`, `estimated_values`, `assumed_values`, and `cleanup_report`). Returns `409` while running or `422` if failed.

### `GET /api/reconstructions/{reconstruction_id}/model?format=glb|stl|ply&artifact=...`
Streams the requested artifact (`sparse_point_cloud`, `dense_point_cloud_raw`, `dense_point_cloud_filtered`, `surface_mesh`, `approx_mesh`, `synthetic_fixture`) or the primary stage output in `glb`, `stl`, or `ply`.

### `POST /api/reconstructions/{reconstruction_id}/surface-mesh`
Filters and optionally voxel-downsamples an existing completed point-cloud reconstruction (preserving its unmodified source artifact) and generates a validated surface triangle mesh (`scipy_alpha_shape` on CPU or `colmap_poisson`). Returns updated `ReconstructionResponse` with `point_cloud_report`, `surface_mesh_report`, `quality_report`, and separate `artifacts`.

### `POST /api/reconstructions/{reconstruction_id}/calibrate`
Applies user-provided physical scale (`reference_length`, `units` in `millimeters` | `meters`, `axis` in `bbox_max_extent` | `bbox_x` | `bbox_y` | `bbox_z`) to a completed geometry, rejecting near-zero/unsupported reference axes (`422`), preserving original source artifacts untouched, exporting a separate `calibrated_model` artifact, distinguishing `user_provided` reference measurements from uniformly scaled `estimated` dimensions, and updating `quality_report`.

### `POST /api/reconstructions/{reconstruction_id}/validate`
Runs Phase 5.6 engineering geometry checks (`vertices_validity`, `faces_validity`, `degenerate_triangles`, `duplicate_geometry`, `normals_and_winding`, `connected_components`, `watertight_and_volume`, pure-NumPy `self_intersections`, `bounding_box_and_units`) and compares independent physical `measurements` against calibrated geometry without mutating source artifacts.

### `GET /api/reconstructions/{reconstruction_id}/validation-report`
Returns stored `EngineeringValidationReport` JSON (`?download=true` adds attachment header).

### `GET /api/reconstructions/{reconstruction_id}/validation-report.pdf`
Generates and streams a formatted ReportLab PDF Engineering Geometry Validation Report (`application/pdf`).

### `PATCH /api/reconstructions/{reconstruction_id}/assumptions`
Regenerates Mode A approximate geometry using updated `SingleViewAssumptions` JSON.

### `DELETE /api/reconstructions/{reconstruction_id}/intermediates`
Removes retained `colmap_work` intermediate artifacts for `reconstruction_id` while preserving final exported clouds, surface meshes, and `metadata.json`. Returns `IntermediateCleanupResponse`.

### `POST /api/reconstructions/fixtures/ply?kind=point_cloud|mesh|dense_point_cloud`
Generates a labeled synthetic PLY test fixture (`is_synthetic_test_fixture: true`) to verify PLY browser rendering and CPU point-cloud-to-surface-mesh processing independently of COLMAP. Not reconstructed product geometry.

---

## Parametric OpenSCAD CAD Generation & STL Validation

### `POST /api/reconstructions/cad-spec`
Validates `SingleViewAssumptions` and returns the canonical `CanonicalBracketSpec` (bounding box, volume, surface area, mounting hole center coordinates, and units) shared between OpenSCAD export and the Three.js preview. Supports optional query param `apply_calibration=true` when `calibrated_base_length_mm` is set.

### `GET /api/reconstructions/{reconstruction_id}/cad-source`
Generates and downloads an editable `.scad` OpenSCAD script (`application/x-openscad`) confined inside the reconstruction storage directory. Applies calibrated millimeter scaling automatically when `calibrated_base_length_mm` is set.

### `POST /api/reconstructions/{reconstruction_id}/cad-render`
Accepts `{ "apply_calibration": bool | null, "dimension_tolerance": float }` and runs the configured OpenSCAD CLI via subprocess argument arrays (with timeout and temporary-file cleanup) to export `revivo_parametric_bracket.stl`, then validates the STL with Trimesh (file integrity, vertex/face counts, bounding box, axis deviations, surface area, volume, watertightness, degenerate faces, connected components, normal consistency, and hole clearance/genus checks). Returns updated `ReconstructionResponse` containing `cad_report` (`PASS`, `WARNING`, `FAILED`, or `NOT_AVAILABLE`; never claims `manufacturing_ready`).

### `GET /api/reconstructions/{reconstruction_id}/cad-stl`
Downloads the OpenSCAD-rendered STL artifact (`model/stl`) after a successful `cad-render` export. Returns `404` or `409` if no valid STL has been rendered.
