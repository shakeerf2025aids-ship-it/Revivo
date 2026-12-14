from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
import trimesh
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from app.schemas.reconstruction import (
    BoundingBox3D,
    CalibrationAxis,
    CalibrationUnits,
    DimensionalComparisonEntry,
    DimensionalMeasurementInput,
    EngineeringValidationReport,
    GeometryStatisticsSummary,
    ModelUnits,
    ReconstructionArtifactKind,
    ReconstructionResponse,
    ValidationCheckResult,
)
from app.services.mesh_service import GeometryProcessingError, compute_bounding_box

MAX_SELF_INTERSECTION_FACES = 4000


def _segment_intersects_triangle(
    p: np.ndarray,
    q: np.ndarray,
    a: np.ndarray,
    b: np.ndarray,
    c: np.ndarray,
    eps: float = 1e-6,
) -> bool:
    """Möller-Trumbore open segment vs triangle interior intersection test."""
    direction = q - p
    e1 = b - a
    e2 = c - a
    h = np.cross(direction, e2)
    det = float(np.dot(e1, h))
    # det has cubic length units. A fixed absolute threshold incorrectly
    # rejects valid intersections for small models and can be too permissive
    # for very large coordinate scales.
    det_scale = float(np.linalg.norm(direction) * np.linalg.norm(e1) * np.linalg.norm(e2))
    det_tolerance = max(np.finfo(np.float64).tiny, 32.0 * np.finfo(np.float64).eps * det_scale)
    if det_scale == 0.0 or abs(det) <= det_tolerance:
        return False
    inv_det = 1.0 / det
    s = p - a
    u = inv_det * float(np.dot(s, h))
    if u <= eps or u >= 1.0 - eps:
        return False
    qvec = np.cross(s, e1)
    v = inv_det * float(np.dot(direction, qvec))
    if v <= eps or (u + v) >= 1.0 - eps:
        return False
    t = inv_det * float(np.dot(e2, qvec))
    return eps < t < (1.0 - eps)


def _coplanar_triangles_overlap(
    tri_a: np.ndarray,
    tri_b: np.ndarray,
) -> bool | None:
    """Return strict-area overlap for coplanar triangles, or None when non-coplanar."""
    normal_a = np.cross(tri_a[1] - tri_a[0], tri_a[2] - tri_a[0])
    normal_b = np.cross(tri_b[1] - tri_b[0], tri_b[2] - tri_b[0])
    norm_a = float(np.linalg.norm(normal_a))
    norm_b = float(np.linalg.norm(normal_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return None

    unit_a = normal_a / norm_a
    unit_b = normal_b / norm_b
    scale = max(
        float(np.max(np.ptp(np.vstack([tri_a, tri_b]), axis=0))),
        np.finfo(np.float64).tiny,
    )
    distance_tol = 64.0 * np.finfo(np.float64).eps * scale
    angular_tol = 64.0 * np.finfo(np.float64).eps
    if float(np.linalg.norm(np.cross(unit_a, unit_b))) > angular_tol:
        return None
    if abs(float(np.dot(tri_b[0] - tri_a[0], unit_a))) > distance_tol:
        return None

    drop_axis = int(np.argmax(np.abs(unit_a)))
    a2 = np.delete(tri_a, drop_axis, axis=1)
    b2 = np.delete(tri_b, drop_axis, axis=1)
    area_tol = 128.0 * np.finfo(np.float64).eps * scale * scale

    def orient(p: np.ndarray, q: np.ndarray, r: np.ndarray) -> float:
        return float((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]))

    def strictly_inside(point: np.ndarray, triangle: np.ndarray) -> bool:
        values = [
            orient(triangle[0], triangle[1], point),
            orient(triangle[1], triangle[2], point),
            orient(triangle[2], triangle[0], point),
        ]
        return all(value > area_tol for value in values) or all(value < -area_tol for value in values)

    def proper_cross(a: np.ndarray, b: np.ndarray, c: np.ndarray, d: np.ndarray) -> bool:
        o1, o2 = orient(a, b, c), orient(a, b, d)
        o3, o4 = orient(c, d, a), orient(c, d, b)
        return (
            ((o1 > area_tol and o2 < -area_tol) or (o1 < -area_tol and o2 > area_tol))
            and ((o3 > area_tol and o4 < -area_tol) or (o3 < -area_tol and o4 > area_tol))
        )

    # Centroids also catch coincident triangles, where every vertex lies
    # on the other triangle's boundary and no pair of edges properly crosses.
    centroid_a = np.mean(a2, axis=0)
    centroid_b = np.mean(b2, axis=0)
    if (
        strictly_inside(centroid_a, b2)
        or strictly_inside(centroid_b, a2)
        or any(strictly_inside(point, b2) for point in a2)
        or any(strictly_inside(point, a2) for point in b2)
    ):
        return True
    for i in range(3):
        for j in range(3):
            if proper_cross(a2[i], a2[(i + 1) % 3], b2[j], b2[(j + 1) % 3]):
                return True
    return False


def detect_self_intersections(mesh: trimesh.Trimesh) -> tuple[int | None, str]:
    """
    Screen triangle self-intersections using a sweep-and-prune AABB broad phase
    and Möller-Trumbore edge/triangle tests.

    This is a conservative screening check with a projected coplanar-overlap
    test. Shared-vertex candidate pairs are counted and reported as inconclusive
    rather than silently treated as clean.
    """
    face_count = int(len(mesh.faces))
    if face_count < 2:
        return 0, "Fewer than 2 faces; no self-intersections possible."
    if face_count > MAX_SELF_INTERSECTION_FACES:
        return (
            None,
            f"Skipped triangle intersection screening ({face_count} faces exceeds "
            f"{MAX_SELF_INTERSECTION_FACES}-face CPU limit).",
        )

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    tris = verts[faces]
    tri_min = np.min(tris, axis=1)
    tri_max = np.max(tris, axis=1)

    axis_extent = np.ptp(np.concatenate([tri_min, tri_max], axis=0), axis=0)
    sweep_axis = int(np.argmax(axis_extent))
    order = np.argsort(tri_min[:, sweep_axis], kind="mergesort")
    sorted_min = tri_min[order, sweep_axis]
    intersection_count = 0
    candidate_count = 0
    shared_vertex_candidates = 0
    non_coplanar_candidates = 0

    for order_pos, i_raw in enumerate(order):
        i = int(i_raw)
        stop_pos = int(np.searchsorted(sorted_min, tri_max[i, sweep_axis], side="right"))
        candidates = order[order_pos + 1 : stop_pos]
        if len(candidates) == 0:
            continue
        other_axes = [axis for axis in range(3) if axis != sweep_axis]
        overlaps = np.all(
            (tri_min[candidates][:, other_axes] <= tri_max[i, other_axes])
            & (tri_max[candidates][:, other_axes] >= tri_min[i, other_axes]),
            axis=1,
        )
        for j_raw in candidates[overlaps]:
            j = int(j_raw)
            candidate_count += 1
            fi = faces[i]
            fj = faces[j]
            if np.intersect1d(fi, fj, assume_unique=False).size:
                # Shared-vertex pairs still need geometric screening: they may
                # overlap beyond the expected common vertex or edge.
                shared_vertex_candidates += 1

            tri_a = tris[i]
            tri_b = tris[j]
            coplanar_overlap = _coplanar_triangles_overlap(tri_a, tri_b)
            if coplanar_overlap is None:
                non_coplanar_candidates += 1
            a1, b1, c1 = tri_a
            a2, b2, c2 = tri_b
            if coplanar_overlap is True or (
                coplanar_overlap is None
                and (
                    _segment_intersects_triangle(a1, b1, a2, b2, c2)
                    or _segment_intersects_triangle(b1, c1, a2, b2, c2)
                    or _segment_intersects_triangle(c1, a1, a2, b2, c2)
                    or _segment_intersects_triangle(a2, b2, a1, b1, c1)
                    or _segment_intersects_triangle(b2, c2, a1, b1, c1)
                    or _segment_intersects_triangle(c2, a2, a1, b1, c1)
                )
            ):
                intersection_count += 1
                if intersection_count >= 50:
                    return (
                        intersection_count,
                        "Stopped after detecting >= 50 non-adjacent self-intersecting triangle pairs.",
                    )

    if intersection_count > 0:
        return (
            intersection_count,
            f"Detected {intersection_count} non-adjacent self-intersecting triangle pair(s) "
            f"among {candidate_count} AABB candidate pair(s).",
        )
    if candidate_count == 0:
        return 0, f"No overlapping AABB pairs found among {face_count} faces."
    limitations = []
    if shared_vertex_candidates:
        limitations.append(
            f"{shared_vertex_candidates} candidate pair(s) shared indexed vertices and were screened; "
            "near-degenerate shared-feature cases may remain numerically ambiguous"
        )
    if non_coplanar_candidates:
        limitations.append(
            f"{non_coplanar_candidates} non-coplanar candidate pair(s) were screened with the edge/triangle predicate; "
            "numerical and boundary-contact limitations remain"
        )
    if not limitations:
        return (
            0,
            f"No self-intersections detected across {candidate_count} coplanar AABB candidate pair(s).",
        )
    return (
        0,
        "LIMITED_CHECK: No tested edge/triangle intersections were detected, but "
        + "; ".join(limitations)
        + "; treat this result as inconclusive.",
    )


def _select_validation_target(
    job: ReconstructionResponse,
    model_dir: Path,
    requested_artifact: ReconstructionArtifactKind | None,
) -> tuple[Path, ReconstructionArtifactKind, ModelUnits, bool]:
    """Resolve unmodified artifact path and calibration context without mutating any files."""
    resolved_dir = model_dir.resolve()
    candidates_map: dict[ReconstructionArtifactKind, list[str]] = {
        "calibrated_model": ["calibrated_model.glb", "calibrated_model.ply"],
        "surface_mesh": ["surface_mesh.glb", "surface_mesh.ply"],
        "approx_mesh": ["approx_model.glb"],
        "dense_point_cloud_filtered": ["dense_filtered.ply"],
        "dense_point_cloud_raw": ["dense_point_cloud.ply"],
        "sparse_point_cloud": ["sparse_point_cloud.ply"],
        "synthetic_fixture": ["synthetic_fixture.ply"],
    }

    if requested_artifact is not None:
        filenames = candidates_map.get(requested_artifact, [])
        for name in filenames:
            path = (resolved_dir / name).resolve()
            if path.parent == resolved_dir and path.is_file():
                is_cal = requested_artifact == "calibrated_model" or (
                    requested_artifact == "approx_mesh" and job.scale_calibration_status == "calibrated"
                )
                units: ModelUnits = (
                    job.model_units if is_cal else "arbitrary_model_units"
                )
                return path, requested_artifact, units, is_cal
        raise GeometryProcessingError(
            f"Requested validation artifact '{requested_artifact}' is not present on disk.",
            status_code=404,
            code="validation_artifact_not_found",
        )

    order: list[ReconstructionArtifactKind] = [
        "calibrated_model",
        "surface_mesh",
        "approx_mesh",
        "dense_point_cloud_filtered",
        "dense_point_cloud_raw",
        "sparse_point_cloud",
        "synthetic_fixture",
    ]
    for kind in order:
        for name in candidates_map[kind]:
            path = (resolved_dir / name).resolve()
            if path.parent == resolved_dir and path.is_file():
                is_cal = kind == "calibrated_model" or (
                    kind == "approx_mesh" and job.scale_calibration_status == "calibrated"
                )
                units = job.model_units if is_cal else "arbitrary_model_units"
                return path, kind, units, is_cal

    raise GeometryProcessingError(
        "No geometry artifact exists on disk to validate.",
        status_code=404,
        code="validation_artifact_not_found",
    )


def _load_geometry_raw(artifact_path: Path) -> trimesh.Trimesh | trimesh.PointCloud:
    """Load mesh or point cloud without silent repair or cleanup."""
    loaded = trimesh.load(artifact_path, process=False)
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if geoms:
            return geoms[0] if len(geoms) == 1 else trimesh.util.concatenate(geoms)
        clouds = [g for g in loaded.geometry.values() if isinstance(g, trimesh.PointCloud)]
        if clouds:
            return clouds[0]
        raise GeometryProcessingError("Scene contains no valid mesh or point cloud.", code="invalid_geometry")
    if isinstance(loaded, (trimesh.Trimesh, trimesh.PointCloud)):
        return loaded
    raise GeometryProcessingError("Loaded geometry format could not be validated.", code="invalid_geometry")


def _convert_length(value: float, from_unit: CalibrationUnits, to_unit: CalibrationUnits) -> float:
    if from_unit == to_unit:
        return value
    if from_unit == "meters" and to_unit == "millimeters":
        return value * 1000.0
    if from_unit == "millimeters" and to_unit == "meters":
        return value / 1000.0
    return value


def _compare_dimensions(
    *,
    bbox: BoundingBox3D | None,
    model_units: ModelUnits,
    is_calibrated: bool,
    job: ReconstructionResponse,
    measurements: list[DimensionalMeasurementInput],
) -> tuple[list[DimensionalComparisonEntry], list[str]]:
    if bbox is None or not measurements:
        return [], []

    axis_index = {"bbox_x": 0, "bbox_y": 1, "bbox_z": 2}
    cal_record = job.scale_calibration_record
    cal_axis = cal_record.reference_axis if (is_calibrated and cal_record) else None

    comparisons: list[DimensionalComparisonEntry] = []
    warnings: list[str] = []

    for ref in measurements:
        if ref.axis == "bbox_max_extent":
            raw_model_val = float(max(bbox.dimensions))
        else:
            raw_model_val = float(bbox.dimensions[axis_index[ref.axis]])

        if not is_calibrated or model_units == "arbitrary_model_units":
            msg = (
                f"Model is uncalibrated ({model_units}); physical deviation against "
                f"{ref.measured_value:g} {ref.units} cannot be calculated without physical scale calibration."
            )
            warnings.append(msg)
            comparisons.append(
                DimensionalComparisonEntry(
                    name=ref.name,
                    axis=ref.axis,
                    model_value=round(raw_model_val, 4),
                    model_units=model_units,
                    model_value_provenance="calculated",
                    measured_value=round(float(ref.measured_value), 4),
                    measured_units=ref.units,
                    absolute_deviation=None,
                    percentage_deviation=None,
                    tolerance_percent=ref.tolerance_percent,
                    status="uncalibrated_model",
                    note=msg,
                )
            )
            continue

        # Model units are guaranteed millimeters or meters here
        model_in_ref_units = _convert_length(raw_model_val, model_units, ref.units)
        abs_dev = round(abs(model_in_ref_units - float(ref.measured_value)), 4)
        pct_dev = round((abs_dev / float(ref.measured_value)) * 100.0, 3)
        within = pct_dev <= float(ref.tolerance_percent)

        if cal_axis == ref.axis:
            model_prov = "user_provided"
        elif job.mode == "single_image_approx":
            model_prov = "assumed"
        else:
            model_prov = "estimated"

        note = (
            f"Within +/-{ref.tolerance_percent:g}% tolerance ({pct_dev:.2f}% deviation)."
            if within
            else f"Deviation ({pct_dev:.2f}%) exceeds +/-{ref.tolerance_percent:g}% reference tolerance."
        )
        if not within:
            warnings.append(f"Dimensional check '{ref.name}': {note}")

        comparisons.append(
            DimensionalComparisonEntry(
                name=ref.name,
                axis=ref.axis,
                model_value=round(model_in_ref_units, 4),
                model_units=ref.units,
                model_value_provenance=model_prov,
                measured_value=round(float(ref.measured_value), 4),
                measured_units=ref.units,
                absolute_deviation=abs_dev,
                percentage_deviation=pct_dev,
                tolerance_percent=ref.tolerance_percent,
                status="within_tolerance" if within else "deviation_exceeds_tolerance",
                note=note,
            )
        )

    return comparisons, warnings


def validate_reconstruction_geometry(
    *,
    job: ReconstructionResponse,
    model_dir: Path,
    artifact_kind: ReconstructionArtifactKind | None = None,
    measurements: list[DimensionalMeasurementInput] | None = None,
) -> EngineeringValidationReport:
    """
    Evaluate reconstructed/calibrated 3D geometry without modifying source files on disk.
    """
    artifact_path, resolved_kind, active_units, is_calibrated = _select_validation_target(
        job=job,
        model_dir=model_dir,
        requested_artifact=artifact_kind,
    )
    geometry = _load_geometry_raw(artifact_path)

    is_synthetic = bool(job.is_synthetic_test_fixture or job.mode == "synthetic_ply_fixture")
    data_origin = (
        "synthetic_test_fixture"
        if is_synthetic
        else ("single_image_approximation" if job.mode == "single_image_approx" else "real_photogrammetry")
    )

    checks: list[ValidationCheckResult] = []
    warnings: list[str] = []
    errors: list[str] = []

    if is_synthetic:
        warnings.append("Validation ran on a synthetic test fixture — NOT a reconstructed physical product.")

    verts = np.asarray(getattr(geometry, "vertices", np.empty((0, 3))), dtype=np.float64)
    vertex_count = int(len(verts))
    finite_vert_mask = np.all(np.isfinite(verts), axis=1) if vertex_count > 0 else np.array([], dtype=bool)
    invalid_vertex_count = int(vertex_count - np.count_nonzero(finite_vert_mask)) if vertex_count > 0 else 0

    if vertex_count == 0:
        errors.append("Geometry contains 0 vertices.")
        checks.append(
            ValidationCheckResult(
                check_id="vertices_validity",
                name="Vertex Integrity",
                status="failed",
                details="Geometry contains no vertices.",
                metric_value=0,
            )
        )
    elif invalid_vertex_count > 0:
        errors.append(f"Geometry contains {invalid_vertex_count} non-finite (NaN/Inf) vertices.")
        checks.append(
            ValidationCheckResult(
                check_id="vertices_validity",
                name="Vertex Integrity",
                status="failed",
                details=f"Found {invalid_vertex_count} NaN/Inf vertices out of {vertex_count}.",
                metric_value=invalid_vertex_count,
            )
        )
    else:
        checks.append(
            ValidationCheckResult(
                check_id="vertices_validity",
                name="Vertex Integrity",
                status="passed",
                details=f"All {vertex_count} vertices are finite 3D coordinates.",
                metric_value=vertex_count,
            )
        )

    is_mesh = isinstance(geometry, trimesh.Trimesh)
    degenerate_count = 0
    dup_verts = 0
    dup_faces = 0
    connected_comp: int | None = None
    valid_normals: bool | None = None
    consistent_winding: bool | None = None
    watertight: bool | None = None
    valid_volume: bool | None = None
    self_intersections: int | None = None
    surface_area: float | None = None
    volume: float | None = None
    face_count = 0

    if vertex_count > 0 and invalid_vertex_count == 0:
        _, unique_v_idx = np.unique(np.round(verts, 7), axis=0, return_index=True)
        dup_verts = vertex_count - int(len(unique_v_idx))

    if is_mesh:
        faces = np.asarray(geometry.faces, dtype=np.int64)
        face_count = int(len(faces))
        valid_face_indices = (
            face_count > 0
            and vertex_count > 0
            and int(np.min(faces)) >= 0
            and int(np.max(faces)) < vertex_count
        )
        if not valid_face_indices:
            errors.append("Mesh has missing faces or out-of-range vertex indices.")
            checks.append(
                ValidationCheckResult(
                    check_id="faces_validity",
                    name="Face Index Integrity",
                    status="failed",
                    details="Mesh contains zero faces or out-of-bounds vertex indices.",
                    metric_value=face_count,
                )
            )
        else:
            checks.append(
                ValidationCheckResult(
                    check_id="faces_validity",
                    name="Face Index Integrity",
                    status="passed",
                    details=f"All {face_count} triangle faces reference valid vertex indices.",
                    metric_value=face_count,
                )
            )

        if valid_face_indices and invalid_vertex_count == 0:
            nondeg = geometry.nondegenerate_faces()
            degenerate_count = int(np.count_nonzero(~nondeg))
            if degenerate_count > 0:
                warnings.append(f"Detected {degenerate_count} degenerate zero-area triangles.")
            checks.append(
                ValidationCheckResult(
                    check_id="degenerate_triangles",
                    name="Degenerate Triangles",
                    status="warning" if degenerate_count > 0 else "passed",
                    details=(
                        f"{degenerate_count} degenerate triangles detected."
                        if degenerate_count > 0
                        else "Zero degenerate triangles detected."
                    ),
                    metric_value=degenerate_count,
                )
            )

            dup_faces = int(np.count_nonzero(~geometry.unique_faces()))
            has_dups = dup_verts > 0 or dup_faces > 0
            if has_dups:
                warnings.append(
                    f"Duplicate geometry detected ({dup_verts} duplicate vertices, {dup_faces} duplicate faces)."
                )
            checks.append(
                ValidationCheckResult(
                    check_id="duplicate_geometry",
                    name="Duplicate Vertices & Faces",
                    status="warning" if has_dups else "passed",
                    details=f"{dup_verts} duplicate vertices, {dup_faces} duplicate faces.",
                    metric_value=dup_verts + dup_faces,
                )
            )

            f_normals = getattr(geometry, "face_normals", None)
            v_normals = getattr(geometry, "vertex_normals", None)
            valid_f = (
                f_normals is not None
                and len(f_normals) == face_count
                and bool(np.all(np.isfinite(f_normals)))
                and bool(np.all(np.linalg.norm(f_normals, axis=1) > 1e-8))
            )
            valid_v = (
                v_normals is not None
                and len(v_normals) == vertex_count
                and bool(np.all(np.isfinite(v_normals)))
            )
            valid_normals = valid_f and valid_v
            consistent_winding = bool(geometry.is_winding_consistent)
            norm_ok = valid_normals and consistent_winding
            if not valid_normals:
                errors.append("Mesh has invalid or zero-length surface normals (often caused by degenerate triangles).")
            elif not consistent_winding:
                warnings.append("Triangle winding order is inconsistent across adjacent edges.")
            checks.append(
                ValidationCheckResult(
                    check_id="normals_and_winding",
                    name="Normals & Winding Consistency",
                    status="failed" if not valid_normals else ("warning" if not consistent_winding else "passed"),
                    details=f"Valid normals: {valid_normals}; consistent winding: {consistent_winding}.",
                    metric_value=norm_ok,
                )
            )

            adj = geometry.face_adjacency
            if adj is not None and len(adj) > 0:
                mat = csr_matrix(
                    (np.ones(len(adj), dtype=np.int8), (adj[:, 0], adj[:, 1])),
                    shape=(face_count, face_count),
                )
                connected_comp, _ = connected_components(mat, directed=False)
                connected_comp = int(connected_comp)
            else:
                connected_comp = face_count
            if connected_comp > 1:
                warnings.append(f"Mesh contains {connected_comp} disconnected surface components.")
            checks.append(
                ValidationCheckResult(
                    check_id="connected_components",
                    name="Connected Components",
                    status="warning" if connected_comp > 1 else "passed",
                    details=f"Mesh has {connected_comp} connected component(s).",
                    metric_value=connected_comp,
                )
            )

            watertight = bool(geometry.is_watertight)
            valid_volume = bool(geometry.is_volume)
            if not watertight:
                warnings.append("Mesh is NOT watertight (open shell); enclosed volume is unverified.")
            checks.append(
                ValidationCheckResult(
                    check_id="watertight_and_volume",
                    name="Watertightness & Volume Validity",
                    status="passed" if (watertight and valid_volume) else "warning",
                    details=f"Watertight: {watertight}; valid closed volume: {valid_volume}.",
                    metric_value=watertight,
                )
            )

            self_intersections, si_msg = detect_self_intersections(geometry)
            if self_intersections is None:
                warnings.append(si_msg)
                checks.append(
                    ValidationCheckResult(
                        check_id="self_intersections",
                        name="Non-Adjacent Self-Intersections",
                        status="skipped",
                        details=si_msg,
                        metric_value=None,
                    )
                )
            elif self_intersections > 0 or si_msg.startswith("LIMITED_CHECK:"):
                warnings.append(si_msg)
                checks.append(
                    ValidationCheckResult(
                        check_id="self_intersections",
                        name="Non-Adjacent Self-Intersections",
                        status="warning",
                        details=si_msg,
                        metric_value=self_intersections,
                    )
                )
            else:
                checks.append(
                    ValidationCheckResult(
                        check_id="self_intersections",
                        name="Non-Adjacent Self-Intersections",
                        status="passed",
                        details=si_msg,
                        metric_value=0,
                    )
                )

            surface_area = round(float(geometry.area), 4)
            volume = round(float(geometry.volume), 4) if valid_volume else None
    else:
        for cid, cname in [
            ("faces_validity", "Face Index Integrity"),
            ("degenerate_triangles", "Degenerate Triangles"),
            ("normals_and_winding", "Normals & Winding Consistency"),
            ("connected_components", "Connected Components"),
            ("watertight_and_volume", "Watertightness & Volume Validity"),
            ("self_intersections", "Non-Adjacent Self-Intersections"),
        ]:
            checks.append(
                ValidationCheckResult(
                    check_id=cid,
                    name=cname,
                    status="not_applicable",
                    details="Artifact is a point cloud; surface mesh required for triangle topology checks.",
                )
            )
        checks.append(
            ValidationCheckResult(
                check_id="duplicate_geometry",
                name="Duplicate Points",
                status="warning" if dup_verts > 0 else "passed",
                details=f"{dup_verts} duplicate coordinates found.",
                metric_value=dup_verts,
            )
        )
        warnings.append("Point cloud artifact has no surface triangles; generate a surface mesh before CAD conversion.")

    bbox: BoundingBox3D | None = None
    if vertex_count > 0 and invalid_vertex_count == 0:
        bbox = compute_bounding_box(geometry, units=active_units)
        max_extent = max(bbox.dimensions)
        if not is_calibrated:
            warnings.append("Scale is uncalibrated (arbitrary_model_units); CAD export will lack physical size.")
        checks.append(
            ValidationCheckResult(
                check_id="bounding_box_and_units",
                name="Bounding Box & Scale Provenance",
                status="warning" if (not is_calibrated or max_extent <= 1e-6) else "passed",
                details=(
                    f"Dimensions: {bbox.dimensions} ({active_units}); calibration status: "
                    f"{'calibrated' if is_calibrated else 'uncalibrated'}."
                ),
                metric_value="calibrated" if is_calibrated else "uncalibrated",
            )
        )
    else:
        checks.append(
            ValidationCheckResult(
                check_id="bounding_box_and_units",
                name="Bounding Box & Scale Provenance",
                status="failed",
                details="Cannot compute bounding box on empty or non-finite geometry.",
            )
        )

    dim_comparisons, dim_warnings = _compare_dimensions(
        bbox=bbox,
        model_units=active_units,
        is_calibrated=is_calibrated,
        job=job,
        measurements=measurements or [],
    )
    warnings.extend(dim_warnings)

    has_failed_check = any(c.status == "failed" for c in checks) or len(errors) > 0
    has_warning_check = any(c.status in ("warning", "skipped", "not_applicable") for c in checks) or len(warnings) > 0
    if has_failed_check:
        overall_status = "failed"
    elif not is_mesh:
        overall_status = "incomplete"
    elif has_warning_check:
        overall_status = "passed_with_warnings"
    else:
        overall_status = "passed"

    has_dim_exceeded = any(c.status == "deviation_exceeds_tolerance" for c in dim_comparisons)
    # CAD readiness is a strict gate, not merely the absence of detected failures.
    # A skipped or inconclusive self-intersection scan must never qualify as ready.
    required_cad_checks = {
        "vertices_validity",
        "faces_validity",
        "degenerate_triangles",
        "duplicate_geometry",
        "normals_and_winding",
        "connected_components",
        "watertight_and_volume",
        "self_intersections",
        "bounding_box_and_units",
    }
    check_status_by_id = {check.check_id: check.status for check in checks}
    required_checks_passed = all(
        check_status_by_id.get(check_id) == "passed"
        for check_id in required_cad_checks
    )
    ready_for_cad = bool(
        not has_failed_check
        and not is_synthetic
        and not has_dim_exceeded
        and is_mesh
        and is_calibrated
        and degenerate_count == 0
        and bool(valid_normals)
        and self_intersections == 0
        and required_checks_passed
    )

    stats = GeometryStatisticsSummary(
        geometry_type="triangle_mesh" if is_mesh else "point_cloud",
        vertex_count=vertex_count,
        face_count=face_count,
        point_count=None if is_mesh else vertex_count,
        degenerate_face_count=degenerate_count,
        duplicate_vertex_count=dup_verts,
        duplicate_face_count=dup_faces,
        connected_components=connected_comp,
        valid_normals=valid_normals,
        consistent_winding=consistent_winding,
        is_watertight=watertight,
        is_valid_volume=valid_volume,
        self_intersection_count=self_intersections,
        bounding_box=bbox,
        model_units=active_units,
        surface_area=surface_area,
        volume=volume,
    )

    limitations = [
        "Mesh validation evaluates discrete geometry topology and user-supplied scale only.",
        "Reconstructed meshes and single-image approximations are NOT parametric B-rep CAD solids.",
    ]
    if is_synthetic:
        limitations.append("Source model is a synthetic test fixture, not physical product geometry.")

    unverified_properties = [
        "Material grade, alloy composition, density, and heat-treatment state are unverified.",
        "Structural load capacity, stress concentration, and fatigue safety are unverified (no FEM simulation).",
        "Manufacturing tolerances, GD&T datums, and machining allowances are unverified.",
    ]

    return EngineeringValidationReport(
        report_id=uuid4().hex[:16],
        generated_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        reconstruction_id=job.reconstruction_id,
        artifact_kind=resolved_kind,
        data_origin=data_origin,
        is_synthetic_test_fixture=is_synthetic,
        overall_status=overall_status,
        ready_for_cad_stage=ready_for_cad,
        calibration_status="calibrated" if is_calibrated else "uncalibrated",
        model_units=active_units,
        scale_calibration_record=job.scale_calibration_record if is_calibrated else None,
        geometry_stats=stats,
        checks=checks,
        dimensional_comparisons=dim_comparisons,
        warnings=list(dict.fromkeys(warnings)),
        errors=list(dict.fromkeys(errors)),
        limitations=limitations,
        unverified_properties=unverified_properties,
    )
