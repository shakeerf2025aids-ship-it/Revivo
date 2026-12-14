import subprocess
import time
from pathlib import Path
from typing import Callable

import numpy as np
import trimesh
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import Delaunay, QhullError, cKDTree

from app.core.config import Settings
from app.schemas.reconstruction import SurfaceMeshMethod, SurfaceMeshReport
from app.services.mesh_service import (
    GeometryProcessingError,
    build_colmap_command,
    cleanup_mesh,
    load_mesh,
    validate_geometry,
)


class SurfaceReconstructionError(Exception):
    """Raised when surface mesh reconstruction or topology validation fails."""

    def __init__(
        self,
        message: str,
        code: str = "surface_mesh_failed",
        report: SurfaceMeshReport | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.report = report


def inspect_mesh_topology(mesh: trimesh.Trimesh) -> dict[str, object]:
    """Validate triangle mesh topology, normals, connected components, and watertightness."""
    validate_geometry(mesh)

    face_normals = getattr(mesh, "face_normals", None)
    vertex_normals = getattr(mesh, "vertex_normals", None)
    valid_face_normals = (
        face_normals is not None
        and len(face_normals) == len(mesh.faces)
        and bool(np.all(np.isfinite(face_normals)))
        and bool(np.all(np.linalg.norm(face_normals, axis=1) > 1e-8))
    )
    valid_vertex_normals = (
        vertex_normals is not None
        and len(vertex_normals) == len(mesh.vertices)
        and bool(np.all(np.isfinite(vertex_normals)))
    )
    valid_normals = valid_face_normals and valid_vertex_normals
    consistent_winding = bool(mesh.is_winding_consistent)

    face_count = int(len(mesh.faces))
    if face_count == 0:
        component_count = 0
    else:
        adj = mesh.face_adjacency
        if adj is not None and len(adj) > 0:
            mat = csr_matrix(
                (np.ones(len(adj), dtype=np.int8), (adj[:, 0], adj[:, 1])),
                shape=(face_count, face_count),
            )
            component_count, _ = connected_components(mat, directed=False)
            component_count = int(component_count)
        else:
            component_count = face_count

    return {
        "vertex_count": int(len(mesh.vertices)),
        "face_count": face_count,
        "valid_normals": valid_normals,
        "consistent_winding": consistent_winding,
        "connected_components": component_count,
        "is_watertight": bool(mesh.is_watertight),
        "is_valid_volume": bool(mesh.is_volume),
    }


def _extract_alpha_boundary_mesh(pts: np.ndarray, alpha_radius: float) -> trimesh.Trimesh | None:
    tet = Delaunay(pts)
    simplices = tet.simplices
    if len(simplices) == 0:
        return None

    p = pts[simplices]
    a = p[:, 1] - p[:, 0]
    b = p[:, 2] - p[:, 0]
    c = p[:, 3] - p[:, 0]
    cross_bc = np.cross(b, c)
    cross_ca = np.cross(c, a)
    cross_ab = np.cross(a, b)
    denom = 2.0 * np.einsum("ij,ij->i", a, cross_bc)
    valid = np.abs(denom) > 1e-10

    num = (
        np.sum(a * a, axis=1, keepdims=True) * cross_bc
        + np.sum(b * b, axis=1, keepdims=True) * cross_ca
        + np.sum(c * c, axis=1, keepdims=True) * cross_ab
    )
    radii = np.full(len(simplices), np.inf, dtype=np.float64)
    radii[valid] = np.linalg.norm(num[valid], axis=1) / np.abs(denom[valid])

    kept = simplices[radii <= alpha_radius]
    if len(kept) == 0:
        return None

    # Extract exterior faces (shared by exactly 1 kept tetrahedron) + opposite interior vertex.
    face_triples = np.vstack(
        [kept[:, [0, 1, 2]], kept[:, [0, 1, 3]], kept[:, [0, 2, 3]], kept[:, [1, 2, 3]]]
    )
    opp_verts = np.concatenate([kept[:, 3], kept[:, 2], kept[:, 1], kept[:, 0]])
    sorted_faces = np.sort(face_triples, axis=1)
    _, first_idx, counts = np.unique(sorted_faces, axis=0, return_index=True, return_counts=True)
    boundary_mask = counts == 1
    if not np.any(boundary_mask):
        return None

    b_idx = first_idx[boundary_mask]
    faces = face_triples[b_idx].copy()
    opps = opp_verts[b_idx]

    v0 = pts[faces[:, 0]]
    v1 = pts[faces[:, 1]]
    v2 = pts[faces[:, 2]]
    signed = np.einsum("ij,ij->i", np.cross(v1 - v0, v2 - v0), pts[opps] - v0)
    flip = signed > 0
    faces[flip] = faces[flip][:, [0, 2, 1]]

    mesh = trimesh.Trimesh(vertices=pts, faces=faces, process=True)
    mesh.remove_unreferenced_vertices()
    return mesh


def reconstruct_surface_alpha_shape(
    cloud: trimesh.PointCloud,
    *,
    alpha_multiplier: float = 2.6,
) -> tuple[trimesh.Trimesh, SurfaceMeshReport]:
    """
    Generate a surface triangle mesh from a 3D point cloud using pure SciPy/Trimesh
    3D Delaunay alpha-shape boundary extraction (permitted under Windows Application Control).
    """
    started = time.perf_counter()
    method_label = "SciPy 3D Delaunay alpha-shape surface extraction (CPU)"

    try:
        validate_geometry(cloud)
    except GeometryProcessingError as exc:
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            failure_reason=exc.message,
        )
        raise SurfaceReconstructionError(exc.message, code=exc.code, report=report) from exc

    pts = np.asarray(cloud.vertices, dtype=np.float64)
    _, unique_idx = np.unique(np.round(pts, 7), axis=0, return_index=True)
    pts = pts[np.sort(unique_idx)]
    if len(pts) < 8:
        msg = f"Surface meshing requires at least 8 distinct 3D points (got {len(pts)})."
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="insufficient_points_for_mesh", report=report)

    dists, _ = cKDTree(pts).query(pts, k=min(4, len(pts)))
    nn_distances = dists[:, 1:]
    nn_median = float(np.median(nn_distances))
    if not np.isfinite(nn_median) or nn_median <= 1e-10:
        msg = "Point cloud spacing is degenerate; cannot compute alpha-shape radius."
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="degenerate_point_spacing", report=report)

    try:
        mesh = _extract_alpha_boundary_mesh(pts, nn_median * alpha_multiplier)
        if mesh is None or len(mesh.faces) < 4:
            # Retry once with a moderately wider circumradius bound for uneven point density.
            mesh = _extract_alpha_boundary_mesh(pts, nn_median * (alpha_multiplier * 1.45))
    except QhullError as exc:
        msg = f"Point cloud is coplanar or geometrically degenerate; 3D Delaunay triangulation failed: {exc}"
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="coplanar_or_degenerate_points", report=report) from exc

    if mesh is None or len(mesh.faces) < 4:
        msg = "Alpha-shape reconstruction failed to produce a valid surface triangle mesh."
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="empty_alpha_surface", report=report)

    try:
        cleaned_mesh, _cleanup = cleanup_mesh(mesh)
        topo = inspect_mesh_topology(cleaned_mesh)
    except GeometryProcessingError as exc:
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=round(time.perf_counter() - started, 4),
            failure_reason=exc.message,
        )
        raise SurfaceReconstructionError(exc.message, code=exc.code, report=report) from exc

    limitations = [
        "Mesh topology reflects Delaunay alpha-shape proximity over input points; occluded or sparse regions remain approximate.",
        "Not parametric CAD and not manufacturing-ready geometry.",
    ]
    if not topo["is_watertight"]:
        limitations.append("Generated mesh is NOT watertight (open boundaries or disconnected surface regions present).")
    if not topo["valid_normals"]:
        limitations.append("One or more face/vertex normals failed non-zero/finite validation.")

    report = SurfaceMeshReport(
        method=method_label,
        attempted=True,
        succeeded=True,
        vertex_count=int(topo["vertex_count"]),
        face_count=int(topo["face_count"]),
        valid_normals=bool(topo["valid_normals"]),
        consistent_winding=bool(topo["consistent_winding"]),
        connected_components=int(topo["connected_components"]),
        is_watertight=bool(topo["is_watertight"]),
        is_valid_volume=bool(topo["is_valid_volume"]),
        processing_time_seconds=round(time.perf_counter() - started, 4),
        failure_reason=None,
        limitations=limitations,
    )
    return cleaned_mesh, report


def reconstruct_surface_colmap_poisson(
    *,
    colmap_executable: str,
    input_ply_path: Path,
    output_ply_path: Path,
    work_dir: Path,
    timeout_seconds: int,
    command_runner: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None = None,
) -> tuple[trimesh.Trimesh, SurfaceMeshReport, dict[str, object]]:
    """Run COLMAP poisson_mesher and validate resulting surface mesh topology."""
    started = time.perf_counter()
    method_label = "COLMAP screened Poisson surface reconstruction"
    cmd = build_colmap_command(
        colmap_executable,
        [
            "poisson_mesher",
            "--input_path",
            str(input_ply_path),
            "--output_path",
            str(output_ply_path),
        ],
    )

    try:
        if command_runner is not None:
            proc = command_runner(cmd, work_dir)
        else:
            proc = subprocess.run(
                cmd,
                cwd=str(work_dir),
                capture_output=True,
                text=True,
                timeout=max(5, int(timeout_seconds)),
                check=False,
            )
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.perf_counter() - started, 4)
        msg = f"COLMAP poisson_mesher timed out after {timeout_seconds} seconds."
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=elapsed,
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="colmap_poisson_mesher_timeout", report=report) from exc
    except OSError as exc:
        elapsed = round(time.perf_counter() - started, 4)
        msg = f"COLMAP poisson_mesher launcher failed: {exc}"
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=elapsed,
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="colmap_poisson_mesher_launcher_error", report=report) from exc

    elapsed = round(time.perf_counter() - started, 4)
    excerpt = (proc.stderr or proc.stdout or "").strip()[:300]
    if proc.returncode != 0 or not output_ply_path.is_file():
        msg = f"COLMAP poisson_mesher failed (exit code {proc.returncode}). {excerpt}".strip()
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=elapsed,
            failure_reason=msg,
        )
        raise SurfaceReconstructionError(msg, code="colmap_poisson_mesher_failed", report=report)

    try:
        loaded = load_mesh(output_ply_path)
        cleaned, _cleanup = cleanup_mesh(loaded)
        topo = inspect_mesh_topology(cleaned)
    except GeometryProcessingError as exc:
        report = SurfaceMeshReport(
            method=method_label,
            attempted=True,
            succeeded=False,
            processing_time_seconds=elapsed,
            failure_reason=exc.message,
        )
        raise SurfaceReconstructionError(exc.message, code=exc.code, report=report) from exc

    limitations = [
        "Poisson surface reconstruction interpolates smooth closed surfaces over oriented dense points and may fill unobserved cavities.",
        "Not parametric CAD and not manufacturing-ready geometry.",
    ]
    if not topo["is_watertight"]:
        limitations.append("Generated mesh is NOT watertight after cleanup.")

    report = SurfaceMeshReport(
        method=method_label,
        attempted=True,
        succeeded=True,
        vertex_count=int(topo["vertex_count"]),
        face_count=int(topo["face_count"]),
        valid_normals=bool(topo["valid_normals"]),
        consistent_winding=bool(topo["consistent_winding"]),
        connected_components=int(topo["connected_components"]),
        is_watertight=bool(topo["is_watertight"]),
        is_valid_volume=bool(topo["is_valid_volume"]),
        processing_time_seconds=elapsed,
        failure_reason=None,
        limitations=limitations,
    )
    stage_info = {
        "exit_code": int(proc.returncode),
        "duration_seconds": elapsed,
        "command_excerpt": excerpt or None,
    }
    return cleaned, report, stage_info
