"""Gmsh tetrahedral volume meshing with conservative source gates, MSH2 audit, and readiness reporting."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components as sparse_connected_components

from app.core.config import Settings
from app.schemas.fea import (
    FEAEngineeringReadinessResponse,
    FEATetrahedralMeshResponse,
    TetrahedralQualityDistribution,
)
from app.services.fea_mesh_audit_service import audit_cad_surface_mesh
from app.services.fea_volume_mesh_service import probe_gmsh
from app.services.reconstruction_manager import (
    ReconstructionJobError,
    reconstruction_manager,
)


_REPORT_FILENAME = "fea_volume_mesh_report.json"
_MESH_FILENAME = "fea_volume_mesh.msh"
_GEO_FILENAME = "fea_volume_mesh.geo"
_NODE_IDS_FILENAME = "fea_volume_mesh_node_ids.json"


@dataclass
class TetrahedralValidationResult:
    status: str
    validation_passed: bool
    node_count: int
    tetrahedron_count: int
    inverted_or_degenerate_count: int
    inverted_count: int
    zero_volume_count: int
    duplicate_element_count: int
    duplicate_node_reference_count: int
    missing_node_reference_count: int
    non_finite_coordinate_count: int
    extreme_dimension_count: int
    connected_volume_regions: int
    unused_node_count: int
    min_edge_length: float | None
    max_edge_length: float | None
    max_edge_aspect_ratio: float | None
    minimum_signed_volume_edge_ratio: float | None
    mean_signed_volume_edge_ratio: float | None
    minimum_radius_ratio: float | None
    mean_radius_ratio: float | None
    quality_distribution: TetrahedralQualityDistribution | None
    blockers: list[str]
    warnings: list[str]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_msh2_tetrahedra(
    path: Path,
    *,
    max_bytes: int = 100 * 1024 * 1024,
    include_node_ids: bool = False,
) -> tuple[np.ndarray, np.ndarray] | tuple[np.ndarray, np.ndarray, list[int]]:
    if not path.is_file():
        raise ValueError("Gmsh output file does not exist.")
    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        raise ValueError("Gmsh output file is empty.")
    if size_bytes > max_bytes:
        raise ValueError(f"Gmsh MSH2 file ({size_bytes} bytes) exceeds maximum allowed limit ({max_bytes} bytes).")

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

    mesh_format = lines[mesh_format_start + 1 : mesh_format_end]
    fields = mesh_format[0].split() if len(mesh_format) == 1 else []
    if len(fields) != 3 or fields[0] != "2.2" or fields[1] != "0" or fields[2] != "8":
        raise ValueError("Only ASCII Gmsh MSH 2.2 files with 8-byte floating-point values are supported.")
    if not (mesh_format_start < mesh_format_end < node_start < node_end < element_start < element_end):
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
    node_lines = lines[node_start + 2 : node_end]
    if len(node_lines) != node_count:
        raise ValueError("Gmsh node section count does not match its records.")

    nodes: dict[int, tuple[float, float, float]] = {}
    for line in node_lines:
        row_fields = line.split()
        if len(row_fields) != 4:
            raise ValueError("Malformed Gmsh node record.")
        try:
            node_id = int(row_fields[0])
            xyz = tuple(float(value) for value in row_fields[1:])
        except ValueError as exc:
            raise ValueError("Invalid numeric value in Gmsh node record.") from exc
        if node_id <= 0 or node_id in nodes:
            raise ValueError("Gmsh node IDs must be positive and unique.")
        if not np.isfinite(xyz).all():
            raise ValueError("Gmsh node coordinates must be finite.")
        nodes[node_id] = (xyz[0], xyz[1], xyz[2])

    element_count = declared_count(element_start, element_end, "element")
    element_lines = lines[element_start + 2 : element_end]
    if len(element_lines) != element_count:
        raise ValueError("Gmsh element section count does not match its records.")

    element_ids: set[int] = set()
    tetrahedra: list[list[int]] = []
    for line in element_lines:
        row_fields = line.split()
        if len(row_fields) < 3:
            raise ValueError("Malformed Gmsh element record.")
        try:
            element_id, element_type, tag_count = map(int, row_fields[:3])
        except ValueError as exc:
            raise ValueError("Invalid Gmsh element header.") from exc
        if element_id <= 0 or element_id in element_ids or element_type <= 0 or tag_count < 0:
            raise ValueError("Gmsh element IDs/types must be positive and unique, with non-negative tag counts.")
        element_ids.add(element_id)
        if len(row_fields) < 3 + tag_count:
            raise ValueError("Gmsh element tag count exceeds its record length.")
        connectivity = row_fields[3 + tag_count :]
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
    if include_node_ids:
        return points, cells, ordered_ids
    return points, cells


def _signed_volume_edge_ratios(points: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """Return det(J)/max_edge**3, a signed dimensionless screening ratio, not a standard Jacobian metric."""
    pts = np.asarray(points, dtype=float)
    tets = np.asarray(cells, dtype=int)
    if len(tets) == 0:
        return np.empty(0, dtype=float)
    p0 = pts[tets[:, 0]]
    p1 = pts[tets[:, 1]]
    p2 = pts[tets[:, 2]]
    p3 = pts[tets[:, 3]]
    a = p1 - p0
    b = p2 - p0
    c = p3 - p0
    mats = np.stack((a, b, c), axis=-1)
    determinants = np.linalg.det(mats)
    edges = np.stack(
        (
            np.linalg.norm(p1 - p0, axis=1),
            np.linalg.norm(p2 - p0, axis=1),
            np.linalg.norm(p3 - p0, axis=1),
            np.linalg.norm(p2 - p1, axis=1),
            np.linalg.norm(p3 - p1, axis=1),
            np.linalg.norm(p3 - p2, axis=1),
        ),
        axis=1,
    )
    max_edges = np.max(edges, axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratios = np.where(max_edges > 0.0, determinants / (max_edges ** 3), 0.0)
    return ratios.astype(float)


def _count_connected_tet_regions(cells: np.ndarray) -> int:
    tet_count = len(cells)
    if tet_count <= 1:
        return tet_count

    face_map: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for tet_idx, tet in enumerate(cells):
        a, b, c, d = int(tet[0]), int(tet[1]), int(tet[2]), int(tet[3])
        for face in (
            tuple(sorted((a, b, c))),
            tuple(sorted((a, b, d))),
            tuple(sorted((a, c, d))),
            tuple(sorted((b, c, d))),
        ):
            face_map[face].append(tet_idx)

    rows: list[int] = []
    cols: list[int] = []
    for sharing in face_map.values():
        if len(sharing) >= 2:
            anchor = sharing[0]
            for other in sharing[1:]:
                rows.extend((anchor, other))
                cols.extend((other, anchor))

    if not rows:
        return tet_count

    adj = coo_matrix(
        (np.ones(len(rows), dtype=np.uint8), (rows, cols)),
        shape=(tet_count, tet_count),
    ).tocsr()
    return int(sparse_connected_components(adj, directed=False, return_labels=False))


def validate_tetrahedral_mesh(
    points: np.ndarray,
    cells: np.ndarray,
    *,
    min_edge_threshold: float = 1e-9,
    max_edge_threshold: float = 1e6,
    aspect_ratio_warning_threshold: float = 25.0,
) -> TetrahedralValidationResult:
    """Validate linear tetrahedral mesh geometry, topology, connectivity, and element quality."""
    pts = np.asarray(points, dtype=float)
    tets = np.asarray(cells, dtype=int)

    if pts.ndim != 2 or pts.shape[1] != 3 or tets.ndim != 2 or tets.shape[1] != 4:
        raise ValueError("Invalid point or tetrahedron array shape; expected (N, 3) points and (M, 4) cells.")

    node_count = int(pts.shape[0])
    tet_count = int(tets.shape[0])
    non_finite_count = int(np.count_nonzero(~np.isfinite(pts).all(axis=1)))
    missing_ref_count = int(np.count_nonzero((tets < 0) | (tets >= node_count))) if node_count > 0 else tet_count * 4
    dup_node_ref_count = int(sum(1 for row in tets if len(set(int(v) for v in row)) != 4))

    blockers: list[str] = []
    warnings: list[str] = []

    if node_count < 4 or tet_count == 0:
        blockers.append("Volume mesh does not contain any linear tetrahedra.")
    if non_finite_count > 0:
        blockers.append(f"Volume mesh contains {non_finite_count} node(s) with non-finite coordinates.")
    if missing_ref_count > 0:
        blockers.append(f"Volume mesh contains {missing_ref_count} out-of-range or missing node reference(s).")
    if dup_node_ref_count > 0:
        blockers.append(f"Volume mesh contains {dup_node_ref_count} tetrahedron(a) with repeated node references.")

    if blockers:
        return TetrahedralValidationResult(
            status="NOT_READY",
            validation_passed=False,
            node_count=node_count,
            tetrahedron_count=tet_count,
            inverted_or_degenerate_count=tet_count,
            inverted_count=0,
            zero_volume_count=0,
            duplicate_element_count=0,
            duplicate_node_reference_count=dup_node_ref_count,
            missing_node_reference_count=missing_ref_count,
            non_finite_coordinate_count=non_finite_count,
            extreme_dimension_count=0,
            connected_volume_regions=0,
            unused_node_count=0,
            min_edge_length=None,
            max_edge_length=None,
            max_edge_aspect_ratio=None,
            minimum_signed_volume_edge_ratio=None,
            mean_signed_volume_edge_ratio=None,
            minimum_radius_ratio=None,
            mean_radius_ratio=None,
            quality_distribution=None,
            blockers=blockers,
            warnings=warnings,
        )

    canonical_tets = [tuple(sorted(int(v) for v in row)) for row in tets]
    duplicate_element_count = tet_count - len(set(canonical_tets))
    used_nodes = set(int(v) for v in tets.ravel())
    unused_node_count = node_count - len(used_nodes)

    p0 = pts[tets[:, 0]]
    p1 = pts[tets[:, 1]]
    p2 = pts[tets[:, 2]]
    p3 = pts[tets[:, 3]]

    e01 = p1 - p0
    e02 = p2 - p0
    e03 = p3 - p0
    e12 = p2 - p1
    e13 = p3 - p1
    e23 = p3 - p2

    determinants = np.linalg.det(np.stack((e01, e02, e03), axis=-1))
    l01 = np.linalg.norm(e01, axis=1)
    l02 = np.linalg.norm(e02, axis=1)
    l03 = np.linalg.norm(e03, axis=1)
    l12 = np.linalg.norm(e12, axis=1)
    l13 = np.linalg.norm(e13, axis=1)
    l23 = np.linalg.norm(e23, axis=1)
    edges = np.stack((l01, l02, l03, l12, l13, l23), axis=1)

    min_edge_per_tet = np.min(edges, axis=1)
    max_edge_per_tet = np.max(edges, axis=1)
    positive_max = max_edge_per_tet[max_edge_per_tet > 0.0]
    median_edge = float(np.median(positive_max)) if len(positive_max) else 1.0
    zero_vol_tol = 1e-12 * max(median_edge ** 3, 1.0)

    inverted_mask = determinants < -zero_vol_tol
    zero_vol_mask = np.abs(determinants) <= zero_vol_tol
    inverted_count = int(np.count_nonzero(inverted_mask))
    zero_volume_count = int(np.count_nonzero(zero_vol_mask))
    invalid_vol_count = inverted_count + zero_volume_count

    ratios = _signed_volume_edge_ratios(pts, tets)
    if not np.isfinite(ratios).all():
        raise ValueError("Tetrahedral quality screening produced non-finite values.")

    # Exact tetrahedron radius ratio rho = 3 * r_in / R_circum in [0, 1] for positive-volume tets.
    a0 = 0.5 * np.linalg.norm(np.cross(e01, e02), axis=1)
    a1 = 0.5 * np.linalg.norm(np.cross(e01, e03), axis=1)
    a2 = 0.5 * np.linalg.norm(np.cross(e02, e03), axis=1)
    a3 = 0.5 * np.linalg.norm(np.cross(e12, e13), axis=1)
    area_sum = a0 + a1 + a2 + a3

    pa = l01 * l23
    pb = l02 * l13
    pc = l03 * l12
    p_semi = 0.5 * (pa + pb + pc)
    radicand = np.maximum(0.0, p_semi * (p_semi - pa) * (p_semi - pb) * (p_semi - pc))
    volumes = np.abs(determinants) / 6.0
    denom = area_sum * np.sqrt(radicand)
    valid_pos = (determinants > zero_vol_tol) & (denom > 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        radius_ratios = np.where(valid_pos, np.clip((54.0 * (volumes ** 2)) / denom, 0.0, 1.0), 0.0)

    extreme_dim_mask = (min_edge_per_tet <= min_edge_threshold) | (max_edge_per_tet >= max_edge_threshold)
    extreme_dimension_count = int(np.count_nonzero(extreme_dim_mask))
    with np.errstate(divide="ignore", invalid="ignore"):
        aspect_ratios = np.where(min_edge_per_tet > 0.0, max_edge_per_tet / min_edge_per_tet, np.inf)
    max_aspect_ratio = float(np.max(aspect_ratios)) if np.isfinite(aspect_ratios).all() else float("inf")

    connected_regions = _count_connected_tet_regions(tets)

    if duplicate_element_count > 0:
        blockers.append(f"Volume mesh contains {duplicate_element_count} duplicate tetrahedral element(s).")
    if inverted_count > 0:
        blockers.append(f"Volume mesh contains {inverted_count} inverted tetrahedron(a) with negative signed determinant.")
    if zero_volume_count > 0:
        blockers.append(f"Volume mesh contains {zero_volume_count} zero-volume or collapsed tetrahedron(a).")
    if extreme_dimension_count > 0:
        blockers.append(
            f"Volume mesh contains {extreme_dimension_count} element(s) with collapsed (<={min_edge_threshold:g}) or extreme (>={max_edge_threshold:g}) edge lengths."
        )
    if connected_regions > 1:
        blockers.append(
            f"Volume mesh has {connected_regions} disconnected tetrahedral volume regions; a single connected solid volume is required."
        )

    poor_mask = (determinants > zero_vol_tol) & (ratios <= 0.05)
    acceptable_mask = (determinants > zero_vol_tol) & (ratios > 0.05) & (ratios <= 0.25)
    good_mask = (determinants > zero_vol_tol) & (ratios > 0.25)

    poor_count = int(np.count_nonzero(poor_mask))
    acceptable_count = int(np.count_nonzero(acceptable_mask))
    good_count = int(np.count_nonzero(good_mask))

    if unused_node_count > 0:
        warnings.append(
            f"Volume mesh contains {unused_node_count} unused node(s) not referenced by any linear tetrahedron."
        )
    if np.isfinite(max_aspect_ratio) and max_aspect_ratio > aspect_ratio_warning_threshold:
        warnings.append(
            f"Maximum tetrahedron edge aspect ratio is {max_aspect_ratio:.2f} (> {aspect_ratio_warning_threshold:g}); element quality may affect FEA accuracy."
        )
    if poor_count > 0:
        warnings.append(
            f"{poor_count} tetrahedron(a) have low signed volume-to-edge ratio (<= 0.05)."
        )

    distribution = TetrahedralQualityDistribution(
        min=float(np.min(ratios)),
        p10=float(np.percentile(ratios, 10)),
        median=float(np.median(ratios)),
        mean=float(np.mean(ratios)),
        max=float(np.max(ratios)),
        radius_ratio_min=float(np.min(radius_ratios)),
        radius_ratio_mean=float(np.mean(radius_ratios)),
        inverted_count=inverted_count,
        zero_volume_count=zero_volume_count,
        poor_count=poor_count,
        acceptable_count=acceptable_count,
        good_count=good_count,
    )

    if blockers:
        status = "NOT_READY"
        validation_passed = False
    elif unused_node_count > 0 or (np.isfinite(max_aspect_ratio) and max_aspect_ratio > aspect_ratio_warning_threshold):
        status = "GENERATED"
        validation_passed = False
    else:
        status = "VALIDATED"
        validation_passed = True

    return TetrahedralValidationResult(
        status=status,
        validation_passed=validation_passed,
        node_count=node_count,
        tetrahedron_count=tet_count,
        inverted_or_degenerate_count=invalid_vol_count,
        inverted_count=inverted_count,
        zero_volume_count=zero_volume_count,
        duplicate_element_count=duplicate_element_count,
        duplicate_node_reference_count=dup_node_ref_count,
        missing_node_reference_count=missing_ref_count,
        non_finite_coordinate_count=non_finite_count,
        extreme_dimension_count=extreme_dimension_count,
        connected_volume_regions=connected_regions,
        unused_node_count=unused_node_count,
        min_edge_length=float(np.min(min_edge_per_tet)),
        max_edge_length=float(np.max(max_edge_per_tet)),
        max_edge_aspect_ratio=max_aspect_ratio if np.isfinite(max_aspect_ratio) else None,
        minimum_signed_volume_edge_ratio=float(np.min(ratios)),
        mean_signed_volume_edge_ratio=float(np.mean(ratios)),
        minimum_radius_ratio=float(np.min(radius_ratios)),
        mean_radius_ratio=float(np.mean(radius_ratios)),
        quality_distribution=distribution,
        blockers=blockers,
        warnings=warnings,
    )


def _persist_volume_report(mesh_dir: Path, report: FEATetrahedralMeshResponse) -> None:
    report_path = (mesh_dir / _REPORT_FILENAME).resolve()
    if report_path.parent == mesh_dir.resolve():
        report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")


def _clear_stale_volume_artifacts(mesh_dir: Path) -> None:
    resolved_dir = mesh_dir.resolve()
    for name in (_MESH_FILENAME, _REPORT_FILENAME, _NODE_IDS_FILENAME):
        candidate = (resolved_dir / name).resolve()
        if candidate.parent == resolved_dir:
            candidate.unlink(missing_ok=True)


def generate_tetrahedral_mesh(
    reconstruction_id: str,
    settings: Settings,
) -> FEATetrahedralMeshResponse:
    capability = probe_gmsh(settings)
    base = dict(reconstruction_id=reconstruction_id)
    if not capability.available:
        return FEATetrahedralMeshResponse(
            status="NOT_AVAILABLE",
            **base,
            model_units="arbitrary_model_units",
            source_scale_calibrated=False,
            blockers=[capability.error or "Gmsh is not operational on this host."],
            warnings=[],
        )

    job = reconstruction_manager.get_job(reconstruction_id, settings)
    audit = audit_cad_surface_mesh(reconstruction_id, settings)
    blockers: list[str] = []
    if job.cad_report is None or job.cad_report.geometry_validation_status != "PASS":
        blockers.append("CAD geometry validation must be PASS.")
    if not job.cad_report or not job.cad_report.scale_calibrated:
        blockers.append("Confirmed physical scale calibration is required.")
    if job.cad_report and job.cad_report.units not in ("millimeters", "mm", "meters", "m"):
        blockers.append(
            f"Confirmed physical units (millimeters or meters) are required (found '{job.cad_report.units}')."
        )
    if job.is_synthetic_test_fixture:
        blockers.append("Synthetic fixtures cannot be used as engineering FEA input.")
    if audit.status != "SURFACE_MESH_AUDITED":
        blockers.append("CAD STL surface audit did not pass.")

    if blockers:
        return FEATetrahedralMeshResponse(
            status="NOT_READY",
            **{
                **base,
                "model_units": job.cad_report.units if job.cad_report else "arbitrary_model_units",
                "source_scale_calibrated": bool(job.cad_report and job.cad_report.scale_calibrated),
            },
            blockers=blockers,
            warnings=audit.warnings,
            mesher_version=capability.version,
        )

    stl_path = reconstruction_manager.resolve_cad_stl_file(reconstruction_id, settings).resolve()
    mesh_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    if stl_path.parent != mesh_dir:
        raise ReconstructionJobError(
            "Source CAD STL file must reside inside the reconstruction job directory.",
            status_code=400,
            code="unsafe_stl_path",
        )

    stl_posix = stl_path.as_posix()
    if any(ch in stl_posix for ch in ('"', "\n", "\r")):
        raise ReconstructionJobError(
            "Source STL path contains unsupported characters for Gmsh script generation.",
            status_code=400,
            code="unsafe_stl_path",
        )

    output_path = (mesh_dir / _MESH_FILENAME).resolve()
    geo_path = (mesh_dir / _GEO_FILENAME).resolve()
    if output_path.parent != mesh_dir or geo_path.parent != mesh_dir:
        raise ReconstructionJobError(
            "Gmsh output paths escaped reconstruction storage directory.",
            status_code=400,
            code="unsafe_mesh_path",
        )

    stl_sha = _sha256_file(stl_path) if stl_path.is_file() else None
    geo = (
        f'Merge "{stl_posix}";\n'
        "ClassifySurfaces{40*Pi/180, 1, 1, 180*Pi/180};\n"
        "CreateGeometry;\n"
        "Surface Loop(1) = Surface{:};\n"
        "Volume(1) = {1};\n"
        "Mesh.Algorithm3D = 1;\n"
        "Mesh.MshFileVersion = 2.2;\n"
        "Mesh.Binary = 0;\n"
        "Mesh 3;\n"
    )
    geo_path.write_text(geo, encoding="utf-8")

    # Always remove previous MSH outputs and reports before invoking Gmsh to prevent stale file reads.
    _clear_stale_volume_artifacts(mesh_dir)
    timeout_sec = max(5, int(settings.gmsh_timeout_seconds))

    try:
        result = subprocess.run(
            [
                str(capability.resolved_executable),
                "-3",
                str(geo_path),
                "-format",
                "msh2",
                "-o",
                str(output_path),
                "-v",
                "2",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
            cwd=str(mesh_dir),
        )
    except subprocess.TimeoutExpired:
        _clear_stale_volume_artifacts(mesh_dir)
        return FEATetrahedralMeshResponse(
            status="NOT_READY",
            **base,
            mesher_version=capability.version,
            model_units=job.cad_report.units,
            source_scale_calibrated=True,
            source_stl_sha256=stl_sha,
            blockers=[f"Gmsh tetrahedral meshing timed out after {timeout_sec} seconds."],
            warnings=[],
        )
    except OSError as exc:
        _clear_stale_volume_artifacts(mesh_dir)
        return FEATetrahedralMeshResponse(
            status="NOT_AVAILABLE",
            **base,
            mesher_version=capability.version,
            model_units=job.cad_report.units,
            source_scale_calibrated=True,
            source_stl_sha256=stl_sha,
            blockers=[f"Gmsh could not be started: {str(exc)[:200]}"],
            warnings=[],
        )

    if result.returncode != 0 or not output_path.is_file():
        _clear_stale_volume_artifacts(mesh_dir)
        detail = (result.stderr or result.stdout or "No diagnostic output").strip().splitlines()
        return FEATetrahedralMeshResponse(
            status="NOT_READY",
            **base,
            mesher_version=capability.version,
            model_units=job.cad_report.units,
            source_scale_calibrated=True,
            source_stl_sha256=stl_sha,
            blockers=[
                "Gmsh failed to create a tetrahedral volume mesh: "
                + (detail[-1][:240] if detail else "Unknown error")
            ],
            warnings=[],
        )

    try:
        points, cells, original_node_ids = _read_msh2_tetrahedra(
            output_path,
            max_bytes=int(settings.max_fea_mesh_file_bytes),
            include_node_ids=True,
        )
        validation = validate_tetrahedral_mesh(points, cells)
    except (OSError, ValueError, IndexError) as exc:
        _clear_stale_volume_artifacts(mesh_dir)
        return FEATetrahedralMeshResponse(
            status="NOT_READY",
            **base,
            mesher_version=capability.version,
            model_units=job.cad_report.units,
            source_scale_calibrated=True,
            source_stl_sha256=stl_sha,
            blockers=[f"Generated MSH2 file failed validation: {str(exc)[:240]}"],
            warnings=[],
        )

    if validation.status == "NOT_READY":
        _clear_stale_volume_artifacts(mesh_dir)
        mesh_sha = None
        mesh_file_name = None
        node_ids_sha = None
        node_ids_file_name = None
    else:
        mesh_sha = _sha256_file(output_path)
        mesh_file_name = output_path.name
        node_ids_path = (mesh_dir / _NODE_IDS_FILENAME).resolve()
        if node_ids_path.parent != mesh_dir:
            raise ValueError("Mesh node identity path escaped reconstruction storage directory.")
        node_ids_path.write_text(json.dumps({"format_version": 1, "msh_sha256": mesh_sha, "node_ids": original_node_ids}, separators=(",", ":")), encoding="utf-8")
        node_ids_sha = _sha256_file(node_ids_path)
        node_ids_file_name = node_ids_path.name

    combined_warnings = list(dict.fromkeys([*audit.warnings, *validation.warnings]))
    response = FEATetrahedralMeshResponse(
        status=validation.status,  # "VALIDATED", "GENERATED", or "NOT_READY"
        **base,
        mesher_version=capability.version,
        mesh_file=mesh_file_name,
        node_count=validation.node_count,
        tetrahedron_count=validation.tetrahedron_count,
        inverted_or_degenerate_count=validation.inverted_or_degenerate_count,
        inverted_count=validation.inverted_count,
        zero_volume_count=validation.zero_volume_count,
        duplicate_element_count=validation.duplicate_element_count,
        duplicate_node_reference_count=validation.duplicate_node_reference_count,
        missing_node_reference_count=validation.missing_node_reference_count,
        non_finite_coordinate_count=validation.non_finite_coordinate_count,
        extreme_dimension_count=validation.extreme_dimension_count,
        connected_volume_regions=validation.connected_volume_regions,
        unused_node_count=validation.unused_node_count,
        min_edge_length=validation.min_edge_length,
        max_edge_length=validation.max_edge_length,
        max_edge_aspect_ratio=validation.max_edge_aspect_ratio,
        minimum_signed_volume_edge_ratio=validation.minimum_signed_volume_edge_ratio,
        mean_signed_volume_edge_ratio=validation.mean_signed_volume_edge_ratio,
        minimum_radius_ratio=validation.minimum_radius_ratio,
        mean_radius_ratio=validation.mean_radius_ratio,
        quality_distribution=validation.quality_distribution,
        source_stl_sha256=stl_sha,
        msh_sha256=mesh_sha,
        mesh_node_ids_file=node_ids_file_name,
        mesh_node_ids_sha256=node_ids_sha,
        validation_passed=validation.validation_passed,
        model_units=job.cad_report.units,
        source_scale_calibrated=True,
        blockers=validation.blockers,
        warnings=combined_warnings,
    )
    if response.status in ("GENERATED", "VALIDATED"):
        _persist_volume_report(mesh_dir, response)
    return response


def load_persisted_volume_mesh_report(
    reconstruction_id: str,
    settings: Settings,
) -> FEATetrahedralMeshResponse | None:
    mesh_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    report_path = (mesh_dir / _REPORT_FILENAME).resolve()
    msh_path = (mesh_dir / _MESH_FILENAME).resolve()
    node_ids_path = (mesh_dir / _NODE_IDS_FILENAME).resolve()
    if report_path.parent != mesh_dir or not report_path.is_file() or not msh_path.is_file() or not node_ids_path.is_file():
        return None
    try:
        report = FEATetrahedralMeshResponse.model_validate_json(report_path.read_text(encoding="utf-8"))
        # Verify MSH matches recorded SHA-256 so external or stale edits are caught.
        if not report.msh_sha256 or _sha256_file(msh_path) != report.msh_sha256:
            return None
        if not report.mesh_node_ids_sha256 or _sha256_file(node_ids_path) != report.mesh_node_ids_sha256:
            return None
        node_identity = json.loads(node_ids_path.read_text(encoding="utf-8"))
        if node_identity.get("format_version") != 1 or node_identity.get("msh_sha256") != report.msh_sha256:
            return None
        node_ids = node_identity.get("node_ids")
        if not isinstance(node_ids, list) or len(node_ids) != report.node_count or any(not isinstance(value, int) or value <= 0 for value in node_ids) or len(set(node_ids)) != len(node_ids):
            return None
        return report
    except Exception:
        return None


def build_fea_engineering_readiness(
    reconstruction_id: str,
    settings: Settings,
) -> FEAEngineeringReadinessResponse:
    """Aggregate source geometry, scale, surface audit, Gmsh generation, and mesh validation."""
    job = reconstruction_manager.get_job(reconstruction_id, settings)
    capability = probe_gmsh(settings)
    surface_audit = audit_cad_surface_mesh(reconstruction_id, settings)
    persisted_tet = load_persisted_volume_mesh_report(reconstruction_id, settings)

    source_cad_status = (
        job.cad_report.geometry_validation_status if job.cad_report is not None else "NOT_RUN"
    )
    scale_calibrated = bool(job.cad_report and job.cad_report.scale_calibrated)
    model_units = job.cad_report.units if job.cad_report else job.model_units

    blockers: list[str] = []
    warnings: list[str] = list(surface_audit.warnings)

    if job.cad_report is None or job.cad_report.geometry_validation_status != "PASS":
        blockers.append("Source CAD geometry validation must be PASS.")
    if not scale_calibrated:
        blockers.append("Physical scale calibration is required before tetrahedral meshing.")
    if job.is_synthetic_test_fixture:
        blockers.append("Synthetic test fixtures cannot be used for engineering FEA.")
    if surface_audit.status != "SURFACE_MESH_AUDITED":
        blockers.append("CAD STL surface mesh audit must pass before volume meshing.")

    if not capability.available:
        blockers.append(capability.error or "Gmsh executable is unavailable on this host.")

    if persisted_tet is not None:
        tet_gen_status = persisted_tet.status
        tet_val_status = "VALIDATED" if persisted_tet.validation_passed else "NOT_READY"
        blockers.extend(persisted_tet.blockers)
        warnings.extend(persisted_tet.warnings)
    else:
        if not capability.available:
            tet_gen_status = "NOT_AVAILABLE"
            tet_val_status = "NOT_AVAILABLE"
        else:
            tet_gen_status = "NOT_READY"
            tet_val_status = "NOT_READY"
            blockers.append("Tetrahedral volume mesh has not yet been generated and validated.")

    if not capability.available and persisted_tet is None:
        overall_status = "NOT_AVAILABLE"
    elif persisted_tet is not None and persisted_tet.status == "VALIDATED" and not blockers:
        overall_status = "VALIDATED"
    elif persisted_tet is not None and persisted_tet.status in ("GENERATED", "VALIDATED") and surface_audit.status == "SURFACE_MESH_AUDITED":
        overall_status = "GENERATED" if persisted_tet.status == "GENERATED" or blockers else "VALIDATED"
    else:
        overall_status = "NOT_READY"

    dedup_blockers = list(dict.fromkeys(blockers))
    dedup_warnings = list(dict.fromkeys(warnings))

    return FEAEngineeringReadinessResponse(
        status=overall_status,
        reconstruction_id=reconstruction_id,
        source_geometry_validation_status=source_cad_status,
        scale_calibrated=scale_calibrated,
        model_units=model_units,
        surface_mesh_audit_status=surface_audit.status,
        surface_mesh_audit=surface_audit,
        tetrahedral_mesh_generation_status=tet_gen_status,
        tetrahedral_mesh_validation_status=tet_val_status,
        mesher_available=capability.available,
        mesher_version=persisted_tet.mesher_version if persisted_tet else capability.version,
        msh_sha256=persisted_tet.msh_sha256 if persisted_tet else None,
        source_stl_sha256=persisted_tet.source_stl_sha256 if persisted_tet else None,
        node_count=persisted_tet.node_count if persisted_tet else 0,
        tetrahedron_count=persisted_tet.tetrahedron_count if persisted_tet else 0,
        connected_volume_regions=persisted_tet.connected_volume_regions if persisted_tet else 0,
        minimum_signed_volume_edge_ratio=(
            persisted_tet.minimum_signed_volume_edge_ratio if persisted_tet else None
        ),
        mean_signed_volume_edge_ratio=(
            persisted_tet.mean_signed_volume_edge_ratio if persisted_tet else None
        ),
        minimum_radius_ratio=persisted_tet.minimum_radius_ratio if persisted_tet else None,
        mean_radius_ratio=persisted_tet.mean_radius_ratio if persisted_tet else None,
        quality_distribution=persisted_tet.quality_distribution if persisted_tet else None,
        blockers=dedup_blockers,
        warnings=dedup_warnings,
    )



def load_tetrahedral_mesh_preview(
    reconstruction_id: str,
    settings: Settings,
    *,
    max_nodes: int = 50000,
    max_tetrahedra: int = 100000,
):
    """Return a bounded preview from the hash-verified persisted MSH2 mesh."""
    from app.schemas.fea import FEAMeshPreviewResponse

    report = load_persisted_volume_mesh_report(reconstruction_id, settings)
    if report is None or report.status != "VALIDATED" or not report.validation_passed:
        raise ReconstructionJobError(
            "A hash-verified VALIDATED tetrahedral mesh is required for preview.",
            status_code=409,
            code="fea_mesh_preview_not_ready",
        )
    if report.node_count > max_nodes or report.tetrahedron_count > max_tetrahedra:
        raise ReconstructionJobError(
            f"Mesh preview limit exceeded ({report.node_count} nodes, {report.tetrahedron_count} tetrahedra).",
            status_code=413,
            code="fea_mesh_preview_too_large",
        )

    mesh_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    mesh_path = (mesh_dir / _MESH_FILENAME).resolve()
    if mesh_path.parent != mesh_dir or _sha256_file(mesh_path) != report.msh_sha256:
        raise ReconstructionJobError(
            "Mesh identity changed while preparing preview. Refresh mesh readiness.",
            status_code=409,
            code="fea_mesh_preview_stale",
        )
    try:
        points, cells, original_node_ids = _read_msh2_tetrahedra(mesh_path, include_node_ids=True)
    except (OSError, ValueError) as exc:
        raise ReconstructionJobError(
            f"Validated mesh could not be read for preview: {str(exc)[:160]}",
            status_code=409,
            code="fea_mesh_preview_invalid",
        ) from exc

    if len(points) != report.node_count or len(cells) != report.tetrahedron_count:
        raise ReconstructionJobError(
            "Mesh preview counts do not match the validated report.",
            status_code=409,
            code="fea_mesh_preview_count_mismatch",
        )
    tetrahedra = [[original_node_ids[int(index)] for index in cell] for cell in cells]
    return FEAMeshPreviewResponse(
        reconstruction_id=reconstruction_id,
        msh_sha256=report.msh_sha256,
        source_stl_sha256=report.source_stl_sha256 or "",
        model_units=report.model_units,
        node_ids=original_node_ids,
        coordinates=points.tolist(),
        tetrahedra=tetrahedra,
    )
