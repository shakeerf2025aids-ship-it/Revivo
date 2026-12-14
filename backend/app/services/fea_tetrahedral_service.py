"""Gmsh tetrahedral volume meshing with conservative source gates and MSH2 audit."""
import subprocess
from pathlib import Path

import numpy as np

from app.core.config import Settings
from app.schemas.fea import FEATetrahedralMeshResponse
from app.services.fea_mesh_audit_service import audit_cad_surface_mesh
from app.services.fea_volume_mesh_service import probe_gmsh
from app.services.reconstruction_manager import reconstruction_manager


def _read_msh2_tetrahedra(path: Path) -> tuple[np.ndarray, np.ndarray]:
    lines = path.read_text(encoding="utf-8", errors="strict").splitlines()
    try:
        mesh_format_start = lines.index("$MeshFormat")
        mesh_format_end = lines.index("$EndMeshFormat")
        node_start = lines.index("$Nodes")
        node_end = lines.index("$EndNodes")
        element_start = lines.index("$Elements")
        element_end = lines.index("$EndElements")
    except ValueError as exc:
        raise ValueError("Gmsh output is missing required MSH2 sections.") from exc

    mesh_format = lines[mesh_format_start + 1:mesh_format_end]
    fields = mesh_format[0].split() if len(mesh_format) == 1 else []
    if len(fields) != 3 or fields[0] != "2.2" or fields[1] != "0" or fields[2] != "8":
        raise ValueError("Only ASCII Gmsh MSH 2.2 files with 8-byte floating-point values are supported.")
    if not (mesh_format_start < node_start < node_end < element_start < element_end):
        raise ValueError("Gmsh MSH2 sections are out of order.")

    def declared_count(section_start: int, section_end: int, label: str) -> int:
        if section_end <= section_start + 1:
            raise ValueError(f"Malformed Gmsh {label} section header.")
        try:
            count = int(lines[section_start + 1])
        except ValueError as exc:
            raise ValueError(f"Invalid Gmsh {label} record count.") from exc
        if count < 0:
            raise ValueError(f"Negative Gmsh {label} record count.")
        return count

    node_count = declared_count(node_start, node_end, "node")
    node_lines = lines[node_start + 2:node_end]
    if len(node_lines) != node_count:
        raise ValueError("Gmsh node section count does not match its records.")

    nodes: dict[int, tuple[float, float, float]] = {}
    for line in node_lines:
        fields = line.split()
        if len(fields) != 4:
            raise ValueError("Malformed Gmsh node record.")
        try:
            node_id = int(fields[0])
            xyz = tuple(float(value) for value in fields[1:])
        except ValueError as exc:
            raise ValueError("Invalid numeric value in Gmsh node record.") from exc
        if node_id <= 0 or node_id in nodes:
            raise ValueError("Gmsh node IDs must be positive and unique.")
        if not np.isfinite(xyz).all():
            raise ValueError("Gmsh node coordinates must be finite.")
        nodes[node_id] = xyz

    element_count = declared_count(element_start, element_end, "element")
    element_lines = lines[element_start + 2:element_end]
    if len(element_lines) != element_count:
        raise ValueError("Gmsh element section count does not match its records.")

    element_ids: set[int] = set()
    tetrahedra: list[list[int]] = []
    for line in element_lines:
        fields = line.split()
        if len(fields) < 3:
            raise ValueError("Malformed Gmsh element record.")
        try:
            element_id, element_type, tag_count = map(int, fields[:3])
        except ValueError as exc:
            raise ValueError("Invalid Gmsh element header.") from exc
        if element_id <= 0 or element_id in element_ids or element_type <= 0 or tag_count < 0:
            raise ValueError("Gmsh element IDs/types must be positive and unique, with non-negative tag counts.")
        element_ids.add(element_id)
        connectivity = fields[3 + tag_count:]
        if len(fields) < 3 + tag_count:
            raise ValueError("Gmsh element tag count exceeds its record length.")
        if element_type == 4:
            if len(connectivity) != 4:
                raise ValueError("Malformed linear tetrahedron connectivity.")
            try:
                node_ids = [int(value) for value in connectivity]
            except ValueError as exc:
                raise ValueError("Invalid node ID in tetrahedron connectivity.") from exc
            if len(set(node_ids)) != 4:
                raise ValueError("Tetrahedron connectivity contains repeated node IDs.")
            tetrahedra.append(node_ids)

    if not tetrahedra:
        raise ValueError("Gmsh completed without producing linear tetrahedral elements.")
    missing = {node_id for tet in tetrahedra for node_id in tet if node_id not in nodes}
    if missing:
        raise ValueError("Tetrahedron references a missing node.")
    ordered_ids = sorted(nodes)
    index = {node_id: i for i, node_id in enumerate(ordered_ids)}
    points = np.asarray([nodes[node_id] for node_id in ordered_ids], dtype=float)
    cells = np.asarray([[index[node_id] for node_id in tet] for tet in tetrahedra], dtype=int)
    return points, cells


def _signed_volume_edge_ratios(points: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """Return det(J)/max_edge**3, a signed dimensionless screening ratio, not a standard Jacobian metric."""
    values = []
    for cell in cells:
        p = points[cell]
        a, b, c = p[1] - p[0], p[2] - p[0], p[3] - p[0]
        determinant = float(np.linalg.det(np.column_stack((a, b, c))))
        edges = [np.linalg.norm(p[i] - p[j]) for i in range(4) for j in range(i + 1, 4)]
        max_edge = max(edges)
        values.append(determinant / (max_edge ** 3) if max_edge > 0 else 0.0)
    return np.asarray(values, dtype=float)


def generate_tetrahedral_mesh(
    reconstruction_id: str,
    settings: Settings,
) -> FEATetrahedralMeshResponse:
    capability = probe_gmsh()
    base = dict(reconstruction_id=reconstruction_id)
    if not capability.available:
        return FEATetrahedralMeshResponse(
            status="NOT_AVAILABLE", **base,
            model_units="arbitrary_model_units", source_scale_calibrated=False,
            blockers=[capability.error or "Gmsh is not operational on this host."], warnings=[],
        )

    job = reconstruction_manager.get_job(reconstruction_id, settings)
    stl_path = reconstruction_manager.resolve_cad_stl_file(reconstruction_id, settings)
    audit = audit_cad_surface_mesh(reconstruction_id, settings)
    blockers = []
    if job.cad_report is None or job.cad_report.geometry_validation_status != "PASS":
        blockers.append("CAD geometry validation must be PASS.")
    if not job.cad_report or not job.cad_report.scale_calibrated:
        blockers.append("Confirmed physical scale calibration is required.")
    if job.is_synthetic_test_fixture:
        blockers.append("Synthetic fixtures cannot be used as engineering FEA input.")
    if audit.status != "SURFACE_MESH_AUDITED":
        blockers.append("CAD STL surface audit did not pass.")
    if blockers:
        return FEATetrahedralMeshResponse(
            status="NOT_READY",
            **{**base, "model_units": job.cad_report.units if job.cad_report else "arbitrary_model_units",
               "source_scale_calibrated": bool(job.cad_report and job.cad_report.scale_calibrated)},
            blockers=blockers, warnings=audit.warnings, mesher_version=capability.version,
        )

    mesh_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id)
    output_path = mesh_dir / "fea_volume_mesh.msh"
    geo_path = mesh_dir / "fea_volume_mesh.geo"
    geo = (
        f'Merge "{stl_path.as_posix()}";\n'
        "ClassifySurfaces{40*Pi/180, 1, 1, 180*Pi/180};\n"
        "CreateGeometry;\n"
        "Surface Loop(1) = Surface{:};\n"
        "Volume(1) = {1};\n"
        "Mesh.Algorithm3D = 1;\n"
        "Mesh 3;\n"
    )
    geo_path.write_text(geo, encoding="utf-8")
    # Prevent a previous mesh from being mistaken for fresh Gmsh output.
    output_path.unlink(missing_ok=True)
    try:
        result = subprocess.run(
            [capability.resolved_executable, "-3", str(geo_path), "-format", "msh2", "-o", str(output_path), "-v", "2"],
            capture_output=True, text=True, timeout=180, check=False, cwd=str(mesh_dir),
        )
    except subprocess.TimeoutExpired:
        return FEATetrahedralMeshResponse(
            status="NOT_READY", **base, mesher_version=capability.version,
            model_units=job.cad_report.units, source_scale_calibrated=True,
            blockers=["Gmsh tetrahedral meshing timed out after 180 seconds."], warnings=[],
        )
    except OSError as exc:
        return FEATetrahedralMeshResponse(
            status="NOT_AVAILABLE", **base, mesher_version=capability.version,
            model_units=job.cad_report.units, source_scale_calibrated=True,
            blockers=[f"Gmsh could not be started: {str(exc)[:200]}"], warnings=[],
        )
    if result.returncode != 0 or not output_path.is_file():
        detail = (result.stderr or result.stdout or "No diagnostic output").strip().splitlines()
        return FEATetrahedralMeshResponse(
            status="NOT_READY", **base, mesher_version=capability.version,
            model_units=job.cad_report.units, source_scale_calibrated=True,
            blockers=["Gmsh failed to create a tetrahedral volume mesh: " + (detail[-1][:240] if detail else "Unknown error")],
            warnings=[],
        )
    try:
        points, cells = _read_msh2_tetrahedra(output_path)
        quality = _signed_volume_edge_ratios(points, cells)
        if not np.isfinite(quality).all():
            raise ValueError("Tetrahedral quality screening produced non-finite values.")
    except (OSError, ValueError, IndexError) as exc:
        return FEATetrahedralMeshResponse(
            status="NOT_READY", **base, mesher_version=capability.version,
            model_units=job.cad_report.units, source_scale_calibrated=True,
            blockers=[f"Generated MSH2 file failed validation: {str(exc)[:240]}"], warnings=[],
        )
    invalid = int(np.count_nonzero(quality <= 1e-12))
    warnings = []
    if invalid:
        warnings.append("One or more tetrahedra have non-positive or near-zero signed volume-to-edge ratio.")
    return FEATetrahedralMeshResponse(
        status="GENERATED" if invalid == 0 else "NOT_READY",
        **base, mesher_version=capability.version, mesh_file=output_path.name,
        node_count=len(points), tetrahedron_count=len(cells), inverted_or_degenerate_count=invalid,
        minimum_signed_volume_edge_ratio=float(np.min(quality)),
        mean_signed_volume_edge_ratio=float(np.mean(quality)),
        model_units=job.cad_report.units, source_scale_calibrated=True,
        blockers=[] if invalid == 0 else ["Generated volume mesh contains inverted or degenerate tetrahedra."],
        warnings=warnings,
    )
