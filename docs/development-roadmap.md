# Development Roadmap

Implement one milestone at a time and verify it before continuing.

## Phase 0 — Project scaffold

- Create and verify the modular repository structure.
- Add project documentation and secret-safe configuration templates.
- Configure runtime environments only after the scaffold is verified.

## Phase 1 — Foundation test

- Set up Python 3.11 backend and the initial lightweight dependencies.
- Set up React/Vite frontend and its selected Tailwind integration.
- Add a minimal FastAPI application with `GET /health`.
- Connect the frontend to the backend health endpoint.
- Independently test both applications and verify browser-to-backend communication.

## Phase 2–5 — Application milestones

1. Recreate the RIVIVO landing page from the supplied reference. *(Completed)*
2. Recreate the engineering workspace from the supplied reference. *(Completed)*
3. Connect navigation and workspace routing. *(Completed)*
4. Implement product image upload (`POST /api/products/analyze`). *(Completed)*
5. Implement the Gemini-based Engineering Intelligence Agent. *(Completed with `google-genai`; live API verification depends on valid local `GOOGLE_API_KEY`)*
6. Implement the structured LangGraph workflow. *(Completed)*
7. Implement Phase 5 / 5.3 geometry processing & reconstruction pipelines:
   - Mode A: Single-image parameterized visual approximation (GLB/STL export, editable assumptions, optional user-supplied mm calibration). *(Completed)*
   - PLY point-cloud and mesh preview + synthetic viewer test fixtures. *(Completed)*
   - Mode B: Multi-view COLMAP sparse SfM integration (Windows `.bat`/`.cmd`/`.exe` launcher support, execution probe, stage timeouts, registered-image validation, sparse PLY output, intermediate artifact cleanup). *(Code & mocked tests completed; real-photo validation requires approved host COLMAP installation)*
   - Phase 5.4 Dense MVS, Point-Cloud Filtering & Surface Mesh Generation: `image_undistorter` -> `patch_match_stereo` -> `stereo_fusion` stage orchestration (preserving unmodified source PLY), invalid/outlier filtering & voxel downsampling, CPU SciPy 3D Delaunay alpha-shape surface meshing + optional COLMAP `poisson_mesher`, topology/normal/component/watertightness validation, and separate sparse/dense/mesh UI inspection. *(Code, SciPy meshing & mocked COLMAP tests verified; real-photo COLMAP MVS execution requires approved host COLMAP installation with GPU/CUDA stereo support where applicable)*
   - Phase 5.5 Scale Calibration & Quality Telemetry: CUDA GPU + COLMAP command capability probe, `POST /api/reconstructions/{id}/calibrate` user-reference scaling (`calibrated_model` preserving unmodified source files and separating `user_provided` reference vs `estimated` orthogonal extents), honest `ReconstructionQualityReport` telemetry without invented quality scores, and explicit real-vs-synthetic provenance UI. *(Code, calibration/quality API tests & synthetic UI verification completed; real physical-photo validation blocked on host due to missing COLMAP binary)*
   - Phase 5.6 Engineering Geometry Validation: Discrete mesh/cloud checks (vertex/face integrity, degenerate triangles, duplicate vertices/faces, normals/winding consistency, connected components, watertightness/volume, pure-NumPy AABB + Möller-Trumbore self-intersections), dimensional deviation calculator (`measured` vs `user_provided`/`estimated` + `calculated` % error), ReportLab PDF export (`validation-report.pdf`), and dedicated Geometry Validation workspace UI. *(Code, mesh-defect tests, PDF export & synthetic UI verification completed; real-product mesh validation requires real reconstructed geometry)*
8. Implement mounting-bracket redesign recommendations. *(Deferred)*
9. Implement parameterized OpenSCAD generation. *(Deferred)*
10. Implement CAD execution and solid STL export. *(Deferred)*
11. Implement engineering validation and benchmarking. *(Deferred)*
12. Implement PDF engineering report generation. *(Deferred)*
13. Perform end-to-end testing. *(Ongoing per phase)*

Do not skip or combine milestones unless the project owner changes the sequence.

## Deferred engineering tools

Do not install heavyweight geometry, photogrammetry, CAD, or simulation tools during initial setup. Evaluate and install them only when their corresponding milestone requires them.

## Completion reporting

At the end of each phase, report completed work, files created or changed, commands run, test evidence, errors and fixes, limitations, and the exact next action. Claim success only for work that was actually executed and verified.
