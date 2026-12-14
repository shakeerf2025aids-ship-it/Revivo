from pathlib import Path

import trimesh

from app.schemas.reconstruction import (
    ArtifactSummary,
    CalibrationAxis,
    GeometryDimensionEntry,
    MeshCleanupReport,
    ModelFormat,
    ReconstructionQualityReport,
    ReconstructionResponse,
    ScaleCalibrationRecord,
    ScaleCalibrationRequest,
)
from app.services.mesh_service import (
    GeometryProcessingError,
    build_geometry_metadata,
    compute_bounding_box,
    export_mesh,
    load_mesh,
    load_point_cloud,
)
from app.services.point_cloud_service import save_point_cloud_ply
from app.services.surface_mesh_service import inspect_mesh_topology


def build_reconstruction_quality_report(response: ReconstructionResponse) -> ReconstructionQualityReport:
    """
    Build an honest reconstruction quality and telemetry summary from observed data only.

    Never invents quality scores or claims engineering accuracy without calibration/validation.
    """
    if response.is_synthetic_test_fixture or response.mode == "synthetic_ply_fixture":
        data_origin = "synthetic_test_fixture"
    elif response.mode == "single_image_approx":
        data_origin = "single_image_approximation"
    else:
        data_origin = "real_photogrammetry"

    sparse_artifact = next(
        (a for a in response.artifacts if a.artifact_kind == "sparse_point_cloud"),
        None,
    )
    dense_filtered = next(
        (a for a in response.artifacts if a.artifact_kind == "dense_point_cloud_filtered"),
        None,
    )
    dense_raw = next(
        (a for a in response.artifacts if a.artifact_kind == "dense_point_cloud_raw"),
        None,
    )
    mesh_artifact = next(
        (a for a in response.artifacts if a.artifact_kind in ("surface_mesh", "approx_mesh")),
        None,
    )

    sparse_count = sparse_artifact.point_count if sparse_artifact else None
    if (
        sparse_count is None
        and response.mode == "multi_view_photogrammetry"
        and response.reconstruction_stage == "sparse_point_cloud"
        and response.status == "completed"
    ):
        sparse_count = response.point_count

    dense_count = (
        response.point_cloud_report.downsampled_point_count
        if response.point_cloud_report is not None
        else (
            dense_filtered.point_count
            if dense_filtered
            else (dense_raw.point_count if dense_raw else None)
        )
    )

    sm = response.surface_mesh_report
    mesh_verts = sm.vertex_count if sm and sm.succeeded else (mesh_artifact.vertex_count if mesh_artifact else None)
    mesh_faces = sm.face_count if sm and sm.succeeded else (mesh_artifact.face_count if mesh_artifact else None)
    components = sm.connected_components if sm and sm.succeeded else None
    valid_normals = sm.valid_normals if sm and sm.succeeded else None
    watertight = (
        sm.is_watertight
        if sm and sm.succeeded
        else (
            response.geometry_metadata.cleanup_report.is_watertight
            if response.geometry_metadata and response.geometry_metadata.cleanup_report
            else None
        )
    )

    input_count = (
        response.source_image_count
        if response.source_image_count is not None
        else len(response.source_images)
    )
    scale_calibrated = response.scale_calibration_status == "calibrated"

    warnings: list[str] = []
    if data_origin == "synthetic_test_fixture":
        warnings.append("Synthetic test geometry — NOT reconstructed from physical product photographs.")
    elif data_origin == "single_image_approximation":
        warnings.append("Single-image visual approximation only; hidden geometry is assumed.")

    if not scale_calibrated:
        warnings.append(
            "Scale is uncalibrated (arbitrary_model_units); physical dimensions cannot be inferred."
        )

    if (
        response.mode == "multi_view_photogrammetry"
        and response.registered_image_count is not None
        and input_count > 0
        and response.registered_image_count < input_count
    ):
        warnings.append(
            f"Only {response.registered_image_count} of {input_count} source photographs registered in sparse alignment."
        )

    if watertight is False:
        warnings.append("Surface mesh is NOT watertight (open boundaries or missing regions detected).")
    if components is not None and components > 1:
        warnings.append(f"Surface mesh contains {components} disconnected components.")
    if valid_normals is False:
        warnings.append("Surface mesh failed non-zero/finite normal validation.")

    failures = list(response.processing_errors)
    if sm and not sm.succeeded and sm.failure_reason and sm.failure_reason not in failures:
        failures.append(sm.failure_reason)
    for st in response.stages:
        if st.status == "failed" and st.error and st.error not in failures:
            failures.append(st.error)

    return ReconstructionQualityReport(
        data_origin=data_origin,
        is_real_photogrammetry=(data_origin == "real_photogrammetry"),
        input_image_count=input_count,
        registered_image_count=response.registered_image_count,
        sparse_point_count=sparse_count,
        dense_point_count=dense_count,
        surface_mesh_vertex_count=mesh_verts,
        surface_mesh_face_count=mesh_faces,
        connected_components=components,
        valid_normals=valid_normals,
        watertight=watertight,
        scale_calibrated=scale_calibrated,
        warnings=warnings,
        failures=failures,
    )


def _select_calibration_source(model_dir: Path, job: ReconstructionResponse) -> tuple[Path, str, bool]:
    """Select the highest-fidelity uncalibrated source geometry on disk without overwriting source files."""
    candidates: list[tuple[Path, str, bool]] = [
        (model_dir / "surface_mesh.glb", "surface_mesh", True),
        (model_dir / "dense_filtered.ply", "dense_point_cloud_filtered", False),
        (model_dir / "dense_point_cloud.ply", "dense_point_cloud_raw", False),
        (model_dir / "sparse_point_cloud.ply", "sparse_point_cloud", False),
        (model_dir / "synthetic_fixture.ply", "synthetic_fixture", (job.face_count or 0) > 0),
        (model_dir / "approx_model.glb", "approx_mesh", True),
    ]
    for path, kind, is_mesh in candidates:
        if path.is_file():
            return path, kind, is_mesh
    raise GeometryProcessingError(
        "No valid reconstruction geometry exists on disk to calibrate.",
        status_code=404,
        code="calibration_source_missing",
    )


def _axis_span(dimensions: list[float], axis: CalibrationAxis) -> float:
    axis_map = {
        "bbox_x": dimensions[0],
        "bbox_y": dimensions[1],
        "bbox_z": dimensions[2],
        "bbox_max_extent": max(dimensions),
    }
    return float(axis_map[axis])


def calibrate_reconstruction_geometry(
    *,
    job: ReconstructionResponse,
    request: ScaleCalibrationRequest,
    model_dir: Path,
) -> ReconstructionResponse:
    """
    Apply user-supplied physical scale calibration to a completed reconstruction geometry,
    preserving unmodified source files and clearly separating calibrated reference vs estimated axes.
    """
    source_path, source_kind, prefer_mesh = _select_calibration_source(model_dir, job)
    if prefer_mesh:
        geometry: trimesh.Trimesh | trimesh.PointCloud = load_mesh(source_path)
    else:
        geometry = load_point_cloud(source_path)

    raw_bbox = compute_bounding_box(geometry, units="arbitrary_model_units")
    span = _axis_span(raw_bbox.dimensions, request.axis)
    if span <= 1e-6:
        raise GeometryProcessingError(
            f"Reconstruction geometry has near-zero extent ({span:.6g}) along '{request.axis}'; "
            "this reference measurement is not supported by the geometry.",
            status_code=422,
            code="unsupported_reference_axis",
        )

    scale_factor = float(request.reference_length) / span
    scaled_geom = geometry.copy()
    scaled_geom.apply_scale(scale_factor)

    is_mesh = isinstance(scaled_geom, trimesh.Trimesh)
    if is_mesh:
        exported = export_mesh(
            scaled_geom,
            model_dir,
            base_name="calibrated_model",
            formats=("glb", "stl", "ply"),
        )
        primary_format: ModelFormat = "glb"
        available_formats: list[ModelFormat] = ["glb", "stl", "ply"]
        topo = inspect_mesh_topology(scaled_geom)
        cleanup_report = MeshCleanupReport(
            removed_duplicate_faces=0,
            removed_degenerate_faces=0,
            merged_vertices=0,
            is_watertight=bool(topo["is_watertight"]),
            is_valid_volume=bool(topo["is_valid_volume"]),
        )
    else:
        save_point_cloud_ply(scaled_geom, model_dir / "calibrated_model.ply")
        primary_format = "ply"
        available_formats = ["ply"]
        cleanup_report = None

    calibrated_bbox = compute_bounding_box(scaled_geom, units=request.units)
    axis_labels = {
        "bbox_max_extent": "Maximum bounding-box extent",
        "bbox_x": "Bounding-box X extent",
        "bbox_y": "Bounding-box Y extent",
        "bbox_z": "Bounding-box Z extent",
    }
    measured_values = [
        GeometryDimensionEntry(
            name=f"User calibration reference ({axis_labels[request.axis]})",
            value=round(float(request.reference_length), 4),
            units=request.units,
            provenance="user_provided",
            editable=True,
            note=request.notes or f"Applied uniform scale factor {scale_factor:.6g} from {source_kind}.",
        )
    ]
    estimated_values = [
        GeometryDimensionEntry(
            name=f"Scaled {label} extent",
            value=round(float(val), 4),
            units=request.units,
            provenance="estimated",
            editable=False,
            note=(
                "Derived via uniform isotropic scaling from one user-provided reference axis; "
                "independent physical measurements along all orthogonal axes are not verified."
            ),
        )
        for label, val in zip(("X", "Y", "Z"), calibrated_bbox.dimensions)
    ]

    calibrated_meta = build_geometry_metadata(
        reconstruction_id=job.reconstruction_id,
        geometry=scaled_geom,
        model_format=primary_format,
        available_formats=available_formats,
        model_units=request.units,
        scale_calibrated=True,
        measured_values=measured_values,
        estimated_values=estimated_values,
        assumed_values=job.geometry_metadata.assumed_values if job.geometry_metadata else [],
        cleanup_report=cleanup_report,
    )

    calibration_record = ScaleCalibrationRecord(
        calibrated=True,
        reference_value=round(float(request.reference_length), 4),
        reference_units=request.units,
        reference_axis=request.axis,
        uncalibrated_span=round(float(span), 6),
        scale_factor=round(float(scale_factor), 6),
        method=f"Uniform isotropic scaling along {request.axis} from user-supplied physical reference",
        provenance="user_provided",
        applied_to_artifact=source_kind,
        calibrated_dimensions=calibrated_bbox.dimensions,
        notes=request.notes,
    )

    artifacts = [a for a in job.artifacts if a.artifact_kind != "calibrated_model"]
    artifacts.append(
        ArtifactSummary(
            artifact_kind="calibrated_model",
            label=f"Scale-Calibrated Model ({request.units})",
            geometry_type="triangle_mesh" if is_mesh else "point_cloud",
            model_format=primary_format,
            available_formats=available_formats,
            download_url=f"/api/reconstructions/{job.reconstruction_id}/model?artifact=calibrated_model&format={primary_format}",
            vertex_count=calibrated_meta.vertex_count,
            face_count=calibrated_meta.face_count,
            point_count=calibrated_meta.point_count,
            bounding_box=calibrated_bbox,
            model_units=request.units,
            scale_calibration_status="calibrated",
            is_source_preserved=False,
            notes=[
                f"Scaled from {source_kind} using {request.reference_length:g} {request.units} on {request.axis}; unmodified source retained."
            ],
        )
    )

    calibrated_limitation = (
        f"Physical scale calibrated via user-provided {request.reference_length:g} {request.units} "
        f"along {request.axis}; orthogonal extents remain uniformly scaled estimates unless independently measured."
    )
    updated_limitations = [
        lim
        for lim in (job.known_limitations or [])
        if "scale is uncalibrated" not in lim.lower() and "arbitrary_model_units" not in lim.lower()
    ]
    if calibrated_limitation not in updated_limitations:
        updated_limitations.insert(0, calibrated_limitation)

    updated = job.model_copy(
        update={
            "model_file_url": f"/api/reconstructions/{job.reconstruction_id}/model?artifact=calibrated_model&format={primary_format}",
            "model_format": primary_format,
            "available_formats": available_formats,
            "vertex_count": calibrated_meta.vertex_count,
            "face_count": calibrated_meta.face_count,
            "point_count": calibrated_meta.point_count,
            "bounding_box": calibrated_bbox,
            "model_units": request.units,
            "scale_calibration_status": "calibrated",
            "geometry_metadata": calibrated_meta,
            "artifacts": artifacts,
            "scale_calibration_record": calibration_record,
            "known_limitations": updated_limitations,
        }
    )
    return updated.model_copy(update={"quality_report": build_reconstruction_quality_report(updated)})
