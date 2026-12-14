# REVIVO FEA Pipeline, Gmsh Meshing & Gated Solver Prerequisites

## Current scope

REVIVO implements CAD STL surface auditing, gated Gmsh tetrahedral volume meshing (`MSH 2.2` ASCII), 10-point tetrahedral mesh validation, unified engineering readiness reporting (`NOT_AVAILABLE`, `NOT_READY`, `GENERATED`, `VALIDATED`), solver capability probing (`FreeCADCmd` and CalculiX `ccx`), user-confirmed FEA input preflight, and a strict prerequisite-gated solver service (`POST /api/fea/solve/{reconstruction_id}`).

It **never** infers material properties, loads, or boundary supports from a product photograph and **never** claims `structural_safety_verified` or `manufacturing_ready` from an unexecuted or simplified simulation.

## Endpoints

- `GET /api/fea/capabilities`: probes configured FreeCAD and CalculiX executables (`--version` / `-v`).
- `GET /api/fea/volume-mesh/capabilities`: probes configured Gmsh executable (`REVIVO_GMSH_EXECUTABLE` or `GMSH_EXECUTABLE`).
- `POST /api/fea/mesh-audit/{reconstruction_id}`: audits rendered CAD STL surface geometry (`SURFACE_MESH_AUDITED` or `NOT_READY`).
- `POST /api/fea/volume-mesh/{reconstruction_id}`: removes stale MSH outputs, generates `fea_volume_mesh.msh` via Gmsh when STL & calibrated units pass, and runs full tetrahedral validation.
- `GET /api/fea/readiness/{reconstruction_id}`: returns unified engineering readiness status (`NOT_AVAILABLE`, `NOT_READY`, `GENERATED`, `VALIDATED`) with quality metrics, warnings, and blockers.
- `POST /api/fea/preflight`: validates user-supplied material properties, load vector, and descriptive load/support fields (`NOT_RUN`).
- `POST /api/fea/solve/{reconstruction_id}`: runs CalculiX linear-static FEA (`SOLVED`, `NOT_READY`, `NOT_AVAILABLE`, `FAILED`) **only** when CAD validation (`PASS`), physical units calibration, validated tetrahedral mesh, explicit `linear_static` type, user confirmations (`confirm_material_properties`, `confirm_loads`, `confirm_supports`), and an operational `ccx` binary are all present.

## Configuration

Set `GMSH_EXECUTABLE`, `FREECAD_EXECUTABLE`, and `CALCULIX_EXECUTABLE` in `backend/.env` when those tools are installed on the host.
