import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components as sparse_connected_components

from app.core.config import Settings
from app.schemas.fea import FEASurfaceMeshAuditResponse
from app.services.mesh_service import load_mesh
from app.services.reconstruction_manager import (
    ReconstructionJobError,
    reconstruction_manager,
)


def audit_cad_surface_mesh(
    reconstruction_id: str,
    settings: Settings,
) -> FEASurfaceMeshAuditResponse:
    """Audit a rendered CAD STL surface only; never generate or solve a volume mesh."""
    job = reconstruction_manager.get_job(reconstruction_id, settings)
    try:
        stl_path = reconstruction_manager.resolve_cad_stl_file(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        if exc.code in {"cad_stl_not_rendered", "cad_stl_export_unavailable", "cad_stl_missing"}:
            return FEASurfaceMeshAuditResponse(
                status="NOT_READY",
                reconstruction_id=reconstruction_id,
                vertex_count=0,
                face_count=0,
                degenerate_face_count=0,
                connected_components=0,
                watertight=False,
                winding_consistent=False,
                valid_volume=False,
                volume_model_units_cubed=None,
                model_units=job.cad_report.units if job.cad_report else job.model_units,
                scale_calibrated=bool(job.cad_report and job.cad_report.scale_calibrated),
                blockers=[
                    exc.message,
                    "An audited STL surface is not a tetrahedral finite-element volume mesh; tetrahedral meshing and element-quality checks remain required.",
                ],
                warnings=[],
            )
        raise

    mesh = load_mesh(stl_path)

    degenerate = int(np.count_nonzero(mesh.area_faces <= 1e-12))
    face_adjacency = mesh.face_adjacency
    if len(mesh.faces) == 0:
        components = 0
    elif len(face_adjacency) == 0:
        components = len(mesh.faces)
    else:
        rows = np.concatenate((face_adjacency[:, 0], face_adjacency[:, 1]))
        cols = np.concatenate((face_adjacency[:, 1], face_adjacency[:, 0]))
        adjacency = coo_matrix(
            (np.ones(len(rows), dtype=np.uint8), (rows, cols)),
            shape=(len(mesh.faces), len(mesh.faces)),
        ).tocsr()
        components = int(sparse_connected_components(adjacency, directed=False, return_labels=False))
    watertight = bool(mesh.is_watertight)
    winding = bool(mesh.is_winding_consistent)
    valid_volume = bool(mesh.is_volume)
    blockers: list[str] = []
    warnings: list[str] = []

    if job.cad_report is None or job.cad_report.geometry_validation_status != "PASS":
        blockers.append("The CAD render geometry-validation status is not PASS.")
    if degenerate:
        blockers.append(f"Surface mesh contains {degenerate} degenerate or near-zero-area faces.")
    if components != 1:
        blockers.append(
            f"Surface mesh has {components} connected components; exactly one is required for this bracket audit."
        )
    if not watertight:
        blockers.append("Surface mesh is not watertight.")
    if not winding:
        blockers.append("Surface mesh face winding is inconsistent.")
    if not valid_volume:
        blockers.append("Surface mesh does not define a valid enclosed volume.")
    if not job.cad_report or not job.cad_report.scale_calibrated:
        blockers.append("CAD geometry has no confirmed physical scale calibration.")
    if job.mode != "multi_view_photogrammetry":
        warnings.append(
            "Source reconstruction is not real multi-view photogrammetry; the CAD model may depend on image-derived or user-edited assumptions."
        )
    if job.is_synthetic_test_fixture:
        blockers.append("Synthetic test fixtures cannot be used as engineering FEA input.")
    blockers.append(
        "An audited STL surface is not a tetrahedral finite-element volume mesh; tetrahedral meshing and element-quality checks remain required."
    )
    blockers.append("Loads and supports have not been mapped to verified mesh node or element sets.")
    blockers.append("No finite-element solver has been run; stress, displacement, and safety factor are unavailable.")

    status = (
        "SURFACE_MESH_AUDITED"
        if not any(
            "degenerate" in item
            or "connected components" in item
            or "watertight" in item
            or "winding" in item
            or "valid enclosed volume" in item
            or "geometry-validation" in item
            or "physical scale" in item
            or "Synthetic test" in item
            for item in blockers
        )
        else "NOT_READY"
    )

    volume = abs(float(mesh.volume)) if valid_volume else None
    return FEASurfaceMeshAuditResponse(
        status=status,
        reconstruction_id=reconstruction_id,
        vertex_count=len(mesh.vertices),
        face_count=len(mesh.faces),
        degenerate_face_count=degenerate,
        connected_components=components,
        watertight=watertight,
        winding_consistent=winding,
        valid_volume=valid_volume,
        volume_model_units_cubed=volume,
        model_units=job.cad_report.units if job.cad_report else "arbitrary_model_units",
        scale_calibrated=bool(job.cad_report and job.cad_report.scale_calibrated),
        blockers=blockers,
        warnings=warnings,
    )
