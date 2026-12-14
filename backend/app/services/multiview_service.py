import shutil
import struct
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import trimesh

from app.core.config import Settings
from app.schemas.reconstruction import (
    ArtifactSummary,
    GeometryMetadataResponse,
    MeshCleanupReport,
    ModelFormat,
    MultiViewOptions,
    PointCloudProcessingReport,
    ProcessingStageRecord,
    SurfaceMeshReport,
)
from app.services.mesh_service import (
    GeometryProcessingError,
    build_colmap_command,
    build_geometry_metadata,
    export_mesh,
    load_point_cloud,
    load_raw_point_cloud,
    probe_colmap_executable,
)
from app.services.point_cloud_service import (
    filter_and_downsample_point_cloud,
    save_point_cloud_ply,
)
from app.services.surface_mesh_service import (
    SurfaceReconstructionError,
    reconstruct_surface_alpha_shape,
    reconstruct_surface_colmap_poisson,
)


class MultiViewReconstructionError(Exception):
    """Raised when COLMAP is unavailable or photogrammetric reconstruction fails."""

    def __init__(
        self,
        message: str,
        code: str = "multiview_failed",
        diagnostics: list[str] | None = None,
        registered_image_count: int | None = None,
        stages: list[ProcessingStageRecord] | None = None,
        artifacts: list[ArtifactSummary] | None = None,
        point_cloud_report: PointCloudProcessingReport | None = None,
        surface_mesh_report: SurfaceMeshReport | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.diagnostics = diagnostics or []
        self.registered_image_count = registered_image_count
        self.stages = stages or []
        self.artifacts = artifacts or []
        self.point_cloud_report = point_cloud_report
        self.surface_mesh_report = surface_mesh_report


@dataclass(frozen=True)
class MultiViewReconstructionOutput:
    reconstruction_method: str
    reconstruction_stage: str
    model_format: ModelFormat
    available_formats: list[ModelFormat]
    exported_files: dict[ModelFormat, Path]
    geometry_metadata: GeometryMetadataResponse
    quality_assessment: str
    confidence_score: float | None
    known_limitations: list[str]
    source_image_count: int
    registered_image_count: int | None = None
    intermediate_artifacts_retained: bool = True
    colmap_diagnostics: list[str] = field(default_factory=list)
    stages: list[ProcessingStageRecord] = field(default_factory=list)
    artifacts: list[ArtifactSummary] = field(default_factory=list)
    point_cloud_report: PointCloudProcessingReport | None = None
    surface_mesh_report: SurfaceMeshReport | None = None


def _default_runner(
    cmd: list[str],
    cwd: Path,
    timeout_seconds: int = 300,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=max(5, int(timeout_seconds)),
        check=False,
    )


def _summarize_process_output(proc: subprocess.CompletedProcess[str]) -> str:
    combined = (proc.stderr or proc.stdout or "").strip()
    if not combined:
        return ""
    lines = [line.strip() for line in combined.splitlines() if line.strip()]
    return " | ".join(lines[:3])[:400]


def parse_registered_image_count(sparse_model_dir: Path) -> int | None:
    """
    Determine registered image count from COLMAP sparse outputs without fabrication.

    Supports both images.txt (two data lines per image) and binary images.bin
    (unsigned 64-bit count header). Returns None if neither file is present.
    """
    images_txt = sparse_model_dir / "images.txt"
    if images_txt.is_file():
        lines = images_txt.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("# Number of images:"):
                raw_value = stripped.split(":", 1)[1].split(",", 1)[0].strip()
                try:
                    return max(0, int(raw_value))
                except ValueError:
                    pass
        data_lines = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]
        return len(data_lines) // 2

    images_bin = sparse_model_dir / "images.bin"
    if images_bin.is_file():
        header = images_bin.read_bytes()[:8]
        if len(header) == 8:
            return int(struct.unpack("<Q", header)[0])

    return None


def cleanup_multiview_intermediates(output_dir: Path) -> list[str]:
    """Remove intermediate COLMAP workspace files while preserving final PLY/metadata."""
    resolved_out = output_dir.resolve()
    work_dir = (resolved_out / "colmap_work").resolve()
    removed: list[str] = []
    if work_dir.parent == resolved_out and work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=False)
        removed.append("colmap_work")
    return removed


def _run_colmap_stage(
    step_name: str,
    cmd: list[str],
    work_dir: Path,
    timeout_seconds: int,
    command_runner: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None,
    diagnostics: list[str],
    stages: list[ProcessingStageRecord],
    registered_image_count: int | None = None,
    artifacts: list[ArtifactSummary] | None = None,
) -> subprocess.CompletedProcess[str]:
    started = time.perf_counter()
    try:
        if command_runner is not None:
            proc = command_runner(cmd, work_dir)
        else:
            proc = _default_runner(cmd, work_dir, timeout_seconds=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.perf_counter() - started, 4)
        msg = f"COLMAP {step_name} timed out after {timeout_seconds} seconds."
        diagnostics.append(f"{step_name}: timed out after {timeout_seconds}s ({elapsed:.2f}s)")
        stages.append(
            ProcessingStageRecord(
                stage=step_name,
                status="failed",
                duration_seconds=elapsed,
                exit_code=None,
                error=msg,
            )
        )
        raise MultiViewReconstructionError(
            msg,
            code=f"colmap_{step_name}_timeout",
            diagnostics=list(diagnostics),
            registered_image_count=registered_image_count,
            stages=list(stages),
            artifacts=list(artifacts or []),
        ) from exc
    except OSError as exc:
        elapsed = round(time.perf_counter() - started, 4)
        msg = f"COLMAP {step_name} launcher execution failed: {exc}"
        diagnostics.append(f"{step_name}: launcher error ({exc})")
        stages.append(
            ProcessingStageRecord(
                stage=step_name,
                status="failed",
                duration_seconds=elapsed,
                exit_code=None,
                error=msg,
            )
        )
        raise MultiViewReconstructionError(
            msg,
            code=f"colmap_{step_name}_launcher_error",
            diagnostics=list(diagnostics),
            registered_image_count=registered_image_count,
            stages=list(stages),
            artifacts=list(artifacts or []),
        ) from exc

    elapsed = round(time.perf_counter() - started, 4)
    excerpt = _summarize_process_output(proc)
    diagnostics.append(
        f"{step_name}: exit={proc.returncode} ({elapsed:.2f}s)" + (f" ({excerpt[:160]})" if excerpt else "")
    )
    if proc.returncode != 0:
        msg = f"COLMAP {step_name} failed (exit code {proc.returncode}). {excerpt}".strip()
        stages.append(
            ProcessingStageRecord(
                stage=step_name,
                status="failed",
                duration_seconds=elapsed,
                exit_code=int(proc.returncode),
                command_excerpt=excerpt or None,
                error=msg,
            )
        )
        raise MultiViewReconstructionError(
            msg,
            code=f"colmap_{step_name}_failed",
            diagnostics=list(diagnostics),
            registered_image_count=registered_image_count,
            stages=list(stages),
            artifacts=list(artifacts or []),
        )

    stages.append(
        ProcessingStageRecord(
            stage=step_name,
            status="completed",
            duration_seconds=elapsed,
            exit_code=int(proc.returncode),
            command_excerpt=excerpt or None,
        )
    )
    return proc


def _safe_raw_cloud_bbox(raw_cloud: trimesh.PointCloud):
    pts = np.asarray(raw_cloud.vertices, dtype=np.float64)
    finite = pts[np.all(np.isfinite(pts), axis=1)]
    if len(finite) == 0:
        return None
    temp = trimesh.PointCloud(finite)
    return build_geometry_metadata(
        reconstruction_id="raw-preview",
        geometry=temp,
        model_format="ply",
        available_formats=["ply"],
        model_units="arbitrary_model_units",
        scale_calibrated=False,
    ).bounding_box


def run_multiview_reconstruction(
    reconstruction_id: str,
    image_dir: Path,
    output_dir: Path,
    settings: Settings,
    command_runner: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None = None,
    colmap_available_override: bool | None = None,
    options: MultiViewOptions | None = None,
) -> MultiViewReconstructionOutput:
    """
    Execute COLMAP sparse SfM and optional dense stereo/fusion, point-cloud filtering,
    and surface mesh generation. Never fabricates output when a stage fails.
    """
    active_options = options or MultiViewOptions()
    diagnostics: list[str] = []
    stages: list[ProcessingStageRecord] = []
    artifacts: list[ArtifactSummary] = []

    if colmap_available_override is not None:
        has_colmap = colmap_available_override
        colmap_exe = (settings.colmap_executable or "colmap").strip() or "colmap"
        if not has_colmap:
            raise MultiViewReconstructionError(
                "COLMAP binary is not installed or unavailable. "
                "Multi-view photogrammetry cannot run until COLMAP is installed and verified.",
                code="colmap_unavailable",
                diagnostics=["probe: overridden to unavailable"],
            )
    else:
        probe = probe_colmap_executable(settings)
        if not probe.operational or not probe.resolved_path:
            detail = probe.error or "COLMAP binary is not installed or failed startup verification."
            raise MultiViewReconstructionError(
                f"{detail} Multi-view photogrammetry cannot run until COLMAP is operational.",
                code="colmap_unavailable",
                diagnostics=[f"probe: failed ({detail})"],
            )
        colmap_exe = probe.resolved_path
        diagnostics.append(f"probe: ok ({probe.version})")

    ordered_views = sorted(image_dir.glob("view_*.png"))
    source_image_count = len(ordered_views)
    if source_image_count < 2:
        raise MultiViewReconstructionError(
            "Multi-view reconstruction requires at least 2 ordered preprocessed views.",
            code="insufficient_views",
            diagnostics=diagnostics,
        )

    work_dir = output_dir.resolve() / "colmap_work"
    sparse_dir = work_dir / "sparse"
    dense_dir = work_dir / "dense"
    db_path = work_dir / "database.db"
    work_dir.mkdir(parents=True, exist_ok=True)
    sparse_dir.mkdir(parents=True, exist_ok=True)

    cpu_only = not settings.colmap_use_gpu
    feat_args = [
        "feature_extractor",
        "--database_path",
        str(db_path),
        "--image_path",
        str(image_dir),
    ]
    match_args = [
        "exhaustive_matcher",
        "--database_path",
        str(db_path),
    ]
    if cpu_only:
        feat_args.extend(["--SiftExtraction.use_gpu", "0"])
        match_args.extend(["--SiftMatching.use_gpu", "0"])

    timeout_seconds = max(5, int(settings.colmap_timeout_seconds))
    sparse_steps = [
        ("feature_extraction", build_colmap_command(colmap_exe, feat_args)),
        ("feature_matching", build_colmap_command(colmap_exe, match_args)),
        (
            "sparse_mapping",
            build_colmap_command(
                colmap_exe,
                [
                    "mapper",
                    "--database_path",
                    str(db_path),
                    "--image_path",
                    str(image_dir),
                    "--output_path",
                    str(sparse_dir),
                ],
            ),
        ),
    ]

    for step_name, cmd in sparse_steps:
        _run_colmap_stage(
            step_name=step_name,
            cmd=cmd,
            work_dir=work_dir,
            timeout_seconds=timeout_seconds,
            command_runner=command_runner,
            diagnostics=diagnostics,
            stages=stages,
        )

    sparse_model_dir = sparse_dir / "0"
    if not sparse_model_dir.exists():
        diagnostics.append("sparse_validation: sparse/0 not created")
        raise MultiViewReconstructionError(
            "COLMAP sparse mapper did not produce a reconstructed camera/point model. "
            "Verify image overlap, lighting consistency, and textured visual features.",
            code="colmap_no_sparse_model",
            diagnostics=diagnostics,
            registered_image_count=0,
            stages=stages,
        )

    registered_count = parse_registered_image_count(sparse_model_dir)
    if registered_count is not None:
        diagnostics.append(f"sparse_validation: registered_images={registered_count}/{source_image_count}")
        if registered_count == 0:
            raise MultiViewReconstructionError(
                "COLMAP sparse mapper registered 0 of "
                f"{source_image_count} images. Check image overlap, focus, and shared features.",
                code="colmap_zero_registered_images",
                diagnostics=diagnostics,
                registered_image_count=0,
                stages=stages,
            )
        if registered_count < 2:
            raise MultiViewReconstructionError(
                f"COLMAP sparse mapper registered only {registered_count} of {source_image_count} images; "
                "at least 2 registered overlapping views are required.",
                code="colmap_insufficient_registered_images",
                diagnostics=diagnostics,
                registered_image_count=registered_count,
                stages=stages,
            )
    else:
        diagnostics.append("sparse_validation: images.txt/images.bin not present; registered_image_count=unknown")

    sparse_ply_path = (output_dir.resolve() / "sparse_point_cloud.ply").resolve()
    convert_cmd = build_colmap_command(
        colmap_exe,
        [
            "model_converter",
            "--input_path",
            str(sparse_model_dir),
            "--output_path",
            str(sparse_ply_path),
            "--output_type",
            "PLY",
        ],
    )
    _run_colmap_stage(
        step_name="model_conversion",
        cmd=convert_cmd,
        work_dir=work_dir,
        timeout_seconds=timeout_seconds,
        command_runner=command_runner,
        diagnostics=diagnostics,
        stages=stages,
        registered_image_count=registered_count,
    )
    if not sparse_ply_path.is_file():
        raise MultiViewReconstructionError(
            "COLMAP failed to export the reconstructed sparse point cloud to PLY.",
            code="colmap_export_failed",
            diagnostics=diagnostics,
            registered_image_count=registered_count,
            stages=stages,
        )

    sparse_cloud = load_point_cloud(sparse_ply_path)
    sparse_point_count = int(len(sparse_cloud.vertices))
    if sparse_point_count < 10:
        raise MultiViewReconstructionError(
            f"Reconstructed sparse point cloud contains too few 3D points ({sparse_point_count}) to represent geometry.",
            code="insufficient_reconstructed_points",
            diagnostics=diagnostics,
            registered_image_count=registered_count,
            stages=stages,
        )

    sparse_metadata = build_geometry_metadata(
        reconstruction_id=reconstruction_id,
        geometry=sparse_cloud,
        model_format="ply",
        available_formats=["ply"],
        model_units="arbitrary_model_units",
        scale_calibrated=False,
        measured_values=[],
        estimated_values=[],
        assumed_values=[],
        cleanup_report=None,
    )
    sparse_artifact = ArtifactSummary(
        artifact_kind="sparse_point_cloud",
        label="Sparse SfM Point Cloud",
        geometry_type="point_cloud",
        model_format="ply",
        available_formats=["ply"],
        download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=sparse_point_cloud&format=ply",
        vertex_count=sparse_metadata.vertex_count,
        face_count=0,
        point_count=sparse_metadata.point_count,
        bounding_box=sparse_metadata.bounding_box,
        model_units="arbitrary_model_units",
        scale_calibration_status="uncalibrated",
        is_source_preserved=True,
        notes=["Sparse Structure-from-Motion keypoint cloud; not a dense point cloud or surface mesh."],
    )
    artifacts.append(sparse_artifact)

    reg_summary = (
        f" across {registered_count}/{source_image_count} registered views"
        if registered_count is not None
        else f" from {source_image_count} source views"
    )

    if active_options.target == "sparse_only":
        intermediates_retained = True
        if not settings.preserve_multiview_intermediates:
            cleanup_multiview_intermediates(output_dir)
            intermediates_retained = False
            diagnostics.append("cleanup: colmap_work removed per configuration")
        else:
            diagnostics.append("cleanup: colmap_work retained for inspection")

        return MultiViewReconstructionOutput(
            reconstruction_method="COLMAP sparse Structure-from-Motion (SfM) photogrammetry",
            reconstruction_stage="sparse_point_cloud",
            model_format="ply",
            available_formats=["ply"],
            exported_files={"ply": sparse_ply_path},
            geometry_metadata=sparse_metadata,
            quality_assessment=f"COLMAP sparse SfM succeeded with {sparse_point_count} reconstructed 3D points{reg_summary}.",
            confidence_score=None,
            known_limitations=[
                "Sparse photogrammetric point cloud is uncalibrated; scale is in arbitrary_model_units.",
                "Dense surface meshing requires running dense stereo/fusion and surface meshing steps.",
                "Occluded surfaces not visible across overlapping photographs are absent from the point cloud.",
            ],
            source_image_count=source_image_count,
            registered_image_count=registered_count,
            intermediate_artifacts_retained=intermediates_retained,
            colmap_diagnostics=diagnostics,
            stages=stages,
            artifacts=artifacts,
        )

    # Dense pipeline: image_undistorter -> patch_match_stereo -> stereo_fusion
    dense_dir.mkdir(parents=True, exist_ok=True)
    dense_raw_ply = (output_dir.resolve() / "dense_point_cloud.ply").resolve()

    dense_steps = [
        (
            "image_undistortion",
            build_colmap_command(
                colmap_exe,
                [
                    "image_undistorter",
                    "--image_path",
                    str(image_dir),
                    "--input_path",
                    str(sparse_model_dir),
                    "--output_path",
                    str(dense_dir),
                    "--output_type",
                    "COLMAP",
                ],
            ),
        ),
        (
            "dense_stereo",
            build_colmap_command(
                colmap_exe,
                [
                    "patch_match_stereo",
                    "--workspace_path",
                    str(dense_dir),
                    "--workspace_format",
                    "COLMAP",
                    "--PatchMatchStereo.geom_consistency",
                    "true",
                ],
            ),
        ),
        (
            "dense_fusion",
            build_colmap_command(
                colmap_exe,
                [
                    "stereo_fusion",
                    "--workspace_path",
                    str(dense_dir),
                    "--workspace_format",
                    "COLMAP",
                    "--input_type",
                    "geometric",
                    "--output_path",
                    str(dense_raw_ply),
                ],
            ),
        ),
    ]

    for step_name, cmd in dense_steps:
        _run_colmap_stage(
            step_name=step_name,
            cmd=cmd,
            work_dir=work_dir,
            timeout_seconds=timeout_seconds,
            command_runner=command_runner,
            diagnostics=diagnostics,
            stages=stages,
            registered_image_count=registered_count,
            artifacts=artifacts,
        )

    if not dense_raw_ply.is_file():
        msg = "COLMAP stereo_fusion exited cleanly but did not produce dense_point_cloud.ply."
        stages.append(
            ProcessingStageRecord(stage="dense_fusion_validation", status="failed", error=msg)
        )
        raise MultiViewReconstructionError(
            msg,
            code="colmap_dense_fusion_missing_output",
            diagnostics=diagnostics,
            registered_image_count=registered_count,
            stages=stages,
            artifacts=artifacts,
        )

    try:
        raw_dense_cloud = load_raw_point_cloud(dense_raw_ply)
    except GeometryProcessingError as exc:
        stages.append(
            ProcessingStageRecord(stage="dense_cloud_validation", status="failed", error=exc.message)
        )
        raise MultiViewReconstructionError(
            exc.message,
            code=exc.code,
            diagnostics=diagnostics,
            registered_image_count=registered_count,
            stages=stages,
            artifacts=artifacts,
        ) from exc

    raw_artifact = ArtifactSummary(
        artifact_kind="dense_point_cloud_raw",
        label="Dense Fused Point Cloud (Unmodified Source)",
        geometry_type="point_cloud",
        model_format="ply",
        available_formats=["ply"],
        download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=dense_point_cloud_raw&format=ply",
        vertex_count=int(len(raw_dense_cloud.vertices)),
        face_count=0,
        point_count=int(len(raw_dense_cloud.vertices)),
        bounding_box=_safe_raw_cloud_bbox(raw_dense_cloud),
        model_units="arbitrary_model_units",
        scale_calibration_status="uncalibrated",
        is_source_preserved=True,
        notes=["Unmodified COLMAP stereo_fusion PLY preserved before invalid-point removal or downsampling."],
    )
    artifacts.append(raw_artifact)

    # Filter / downsample into a separate derived artifact while leaving dense_point_cloud.ply untouched.
    filter_started = time.perf_counter()
    configured_voxel = (
        active_options.downsample_voxel_size
        if active_options.downsample_voxel_size is not None
        else (settings.dense_voxel_downsample_size if settings.dense_voxel_downsample_size > 0 else None)
    )
    try:
        filtered_cloud, pc_report = filter_and_downsample_point_cloud(
            raw_dense_cloud,
            remove_outliers=active_options.enable_outlier_filtering,
            outlier_std_ratio=active_options.outlier_std_ratio,
            voxel_size=configured_voxel,
        )
        dense_filtered_ply = save_point_cloud_ply(
            filtered_cloud,
            output_dir.resolve() / "dense_filtered.ply",
        )
    except GeometryProcessingError as exc:
        elapsed = round(time.perf_counter() - filter_started, 4)
        stages.append(
            ProcessingStageRecord(
                stage="point_cloud_filtering",
                status="failed",
                duration_seconds=elapsed,
                error=exc.message,
            )
        )
        raise MultiViewReconstructionError(
            exc.message,
            code=exc.code,
            diagnostics=diagnostics,
            registered_image_count=registered_count,
            stages=stages,
            artifacts=artifacts,
        ) from exc

    stages.append(
        ProcessingStageRecord(
            stage="point_cloud_filtering",
            status="completed",
            duration_seconds=round(time.perf_counter() - filter_started, 4),
            command_excerpt=pc_report.filter_method,
        )
    )
    diagnostics.append(
        f"point_cloud_filtering: raw={pc_report.raw_point_count} valid={pc_report.valid_point_count} "
        f"out={pc_report.removed_outlier_points} final={pc_report.downsampled_point_count}"
    )

    filtered_meta = build_geometry_metadata(
        reconstruction_id=reconstruction_id,
        geometry=filtered_cloud,
        model_format="ply",
        available_formats=["ply"],
        model_units="arbitrary_model_units",
        scale_calibrated=False,
    )
    filtered_artifact = ArtifactSummary(
        artifact_kind="dense_point_cloud_filtered",
        label="Dense Point Cloud (Filtered)",
        geometry_type="point_cloud",
        model_format="ply",
        available_formats=["ply"],
        download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=dense_point_cloud_filtered&format=ply",
        vertex_count=filtered_meta.vertex_count,
        face_count=0,
        point_count=filtered_meta.point_count,
        bounding_box=filtered_meta.bounding_box,
        model_units="arbitrary_model_units",
        scale_calibration_status="uncalibrated",
        is_source_preserved=False,
        notes=[f"Filtered via {pc_report.filter_method}."],
    )
    artifacts.append(filtered_artifact)

    if active_options.target == "dense_point_cloud":
        intermediates_retained = True
        if not settings.preserve_multiview_intermediates:
            cleanup_multiview_intermediates(output_dir)
            intermediates_retained = False
            diagnostics.append("cleanup: colmap_work removed per configuration")

        return MultiViewReconstructionOutput(
            reconstruction_method="COLMAP dense MVS stereo fusion + point-cloud filtering",
            reconstruction_stage="dense_point_cloud",
            model_format="ply",
            available_formats=["ply"],
            exported_files={"ply": dense_filtered_ply},
            geometry_metadata=filtered_meta,
            quality_assessment=(
                f"COLMAP dense MVS produced {pc_report.raw_point_count} raw points "
                f"({pc_report.downsampled_point_count} after filtering){reg_summary}."
            ),
            confidence_score=None,
            known_limitations=[
                "Dense MVS point cloud is uncalibrated; scale is in arbitrary_model_units.",
                "A point cloud is not a closed surface mesh or manufacturing-ready CAD.",
                "Original raw fused cloud is preserved separately from filtered output.",
            ],
            source_image_count=source_image_count,
            registered_image_count=registered_count,
            intermediate_artifacts_retained=intermediates_retained,
            colmap_diagnostics=diagnostics,
            stages=stages,
            artifacts=artifacts,
            point_cloud_report=pc_report,
        )

    # Dense + Surface Mesh Generation
    try:
        if active_options.surface_method == "colmap_poisson":
            poisson_ply = work_dir / "meshed_poisson.ply"
            surface_mesh, surface_report, stage_info = reconstruct_surface_colmap_poisson(
                colmap_executable=colmap_exe,
                input_ply_path=dense_filtered_ply,
                output_ply_path=poisson_ply,
                work_dir=work_dir,
                timeout_seconds=timeout_seconds,
                command_runner=command_runner,
            )
            stages.append(
                ProcessingStageRecord(
                    stage="surface_mesh_generation",
                    status="completed",
                    duration_seconds=float(stage_info["duration_seconds"]),
                    exit_code=int(stage_info["exit_code"]),
                    command_excerpt=stage_info["command_excerpt"],
                )
            )
        else:
            surface_mesh, surface_report = reconstruct_surface_alpha_shape(filtered_cloud)
            stages.append(
                ProcessingStageRecord(
                    stage="surface_mesh_generation",
                    status="completed",
                    duration_seconds=surface_report.processing_time_seconds,
                    command_excerpt=surface_report.method,
                )
            )

        exported_surface = export_mesh(
            surface_mesh,
            output_dir.resolve(),
            base_name="surface_mesh",
            formats=("glb", "stl", "ply"),
        )
    except (SurfaceReconstructionError, GeometryProcessingError) as exc:
        failed_report = getattr(exc, "report", None)
        stages.append(
            ProcessingStageRecord(
                stage="surface_mesh_generation",
                status="failed",
                duration_seconds=failed_report.processing_time_seconds if failed_report else None,
                error=exc.message,
            )
        )
        raise MultiViewReconstructionError(
            exc.message,
            code=exc.code,
            diagnostics=diagnostics,
            registered_image_count=registered_count,
            stages=stages,
            artifacts=artifacts,
            point_cloud_report=pc_report,
            surface_mesh_report=failed_report,
        ) from exc

    mesh_cleanup_summary = MeshCleanupReport(
        removed_duplicate_faces=0,
        removed_degenerate_faces=0,
        merged_vertices=0,
        is_watertight=surface_report.is_watertight,
        is_valid_volume=surface_report.is_valid_volume,
    )
    surface_meta = build_geometry_metadata(
        reconstruction_id=reconstruction_id,
        geometry=surface_mesh,
        model_format="glb",
        available_formats=["glb", "stl", "ply"],
        model_units="arbitrary_model_units",
        scale_calibrated=False,
        cleanup_report=mesh_cleanup_summary,
    )
    surface_artifact = ArtifactSummary(
        artifact_kind="surface_mesh",
        label=f"Surface Mesh ({surface_report.method})",
        geometry_type="triangle_mesh",
        model_format="glb",
        available_formats=["glb", "stl", "ply"],
        download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=surface_mesh&format=glb",
        vertex_count=surface_meta.vertex_count,
        face_count=surface_meta.face_count,
        point_count=None,
        bounding_box=surface_meta.bounding_box,
        model_units="arbitrary_model_units",
        scale_calibration_status="uncalibrated",
        is_source_preserved=False,
        notes=[
            f"Watertight: {surface_report.is_watertight} · Components: {surface_report.connected_components}"
        ],
    )
    artifacts.append(surface_artifact)

    intermediates_retained = True
    if not settings.preserve_multiview_intermediates:
        cleanup_multiview_intermediates(output_dir)
        intermediates_retained = False
        diagnostics.append("cleanup: colmap_work removed per configuration")

    return MultiViewReconstructionOutput(
        reconstruction_method=f"COLMAP dense MVS + {surface_report.method}",
        reconstruction_stage="surface_mesh",
        model_format="glb",
        available_formats=["glb", "stl", "ply"],
        exported_files=exported_surface,
        geometry_metadata=surface_meta,
        quality_assessment=(
            f"Dense MVS + surface meshing succeeded ({surface_report.face_count} faces, "
            f"{surface_report.connected_components} component(s), "
            f"{'watertight' if surface_report.is_watertight else 'open shell'}){reg_summary}."
        ),
        confidence_score=None,
        known_limitations=list(
            dict.fromkeys(
                [
                    "Geometry scale is uncalibrated (arbitrary_model_units).",
                    *surface_report.limitations,
                ]
            )
        ),
        source_image_count=source_image_count,
        registered_image_count=registered_count,
        intermediate_artifacts_retained=intermediates_retained,
        colmap_diagnostics=diagnostics,
        stages=stages,
        artifacts=artifacts,
        point_cloud_report=pc_report,
        surface_mesh_report=surface_report,
    )
