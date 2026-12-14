import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.core.config import Settings
from app.schemas.reconstruction import (
    GeometryMetadataResponse,
    ModelFormat,
)
from app.services.mesh_service import (
    build_geometry_metadata,
    is_colmap_available,
    load_point_cloud,
)


class MultiViewReconstructionError(Exception):
    """Raised when COLMAP is unavailable or photogrammetric reconstruction fails."""

    def __init__(self, message: str, code: str = "multiview_failed") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class MultiViewReconstructionOutput:
    reconstruction_method: str
    model_format: ModelFormat
    available_formats: list[ModelFormat]
    exported_files: dict[ModelFormat, Path]
    geometry_metadata: GeometryMetadataResponse
    quality_assessment: str
    confidence_score: float | None
    known_limitations: list[str]


def _default_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def run_multiview_reconstruction(
    reconstruction_id: str,
    image_dir: Path,
    output_dir: Path,
    settings: Settings,
    command_runner: Callable[[list[str], Path], subprocess.CompletedProcess[str]] | None = None,
    colmap_available_override: bool | None = None,
) -> MultiViewReconstructionOutput:
    """
    Execute a COLMAP-based photogrammetry workflow for an ordered set of images.

    Never fabricates reconstruction output when COLMAP is unavailable or reconstruction fails.
    """
    has_colmap = (
        colmap_available_override
        if colmap_available_override is not None
        else is_colmap_available(settings)
    )
    if not has_colmap:
        raise MultiViewReconstructionError(
            "COLMAP binary is not installed or unavailable on PATH. "
            "Multi-view photogrammetry cannot run until COLMAP is installed.",
            code="colmap_unavailable",
        )

    colmap_exe = (settings.colmap_executable or "colmap").strip()
    runner = command_runner or _default_runner

    ordered_views = sorted(image_dir.glob("view_*.png"))
    if len(ordered_views) < 2:
        raise MultiViewReconstructionError(
            "Multi-view reconstruction requires at least 2 ordered preprocessed views.",
            code="insufficient_views",
        )

    work_dir = output_dir.resolve() / "colmap_work"
    sparse_dir = work_dir / "sparse"
    db_path = work_dir / "database.db"
    work_dir.mkdir(parents=True, exist_ok=True)
    sparse_dir.mkdir(parents=True, exist_ok=True)

    steps = [
        (
            "feature_extraction",
            [
                colmap_exe,
                "feature_extractor",
                "--database_path",
                str(db_path),
                "--image_path",
                str(image_dir),
            ],
        ),
        (
            "feature_matching",
            [
                colmap_exe,
                "exhaustive_matcher",
                "--database_path",
                str(db_path),
            ],
        ),
        (
            "sparse_mapping",
            [
                colmap_exe,
                "mapper",
                "--database_path",
                str(db_path),
                "--image_path",
                str(image_dir),
                "--output_path",
                str(sparse_dir),
            ],
        ),
    ]

    for step_name, cmd in steps:
        proc = runner(cmd, work_dir)
        if proc.returncode != 0:
            err_excerpt = (proc.stderr or proc.stdout or "").strip()[:300]
            raise MultiViewReconstructionError(
                f"COLMAP {step_name} failed (exit code {proc.returncode}). {err_excerpt}".strip(),
                code=f"colmap_{step_name}_failed",
            )

    sparse_model_dir = sparse_dir / "0"
    if not sparse_model_dir.exists():
        raise MultiViewReconstructionError(
            "COLMAP sparse mapper did not produce a reconstructed camera/point model. "
            "Verify image overlap, lighting consistency, and textured visual features.",
            code="colmap_no_sparse_model",
        )

    ply_path = (output_dir.resolve() / "sparse_point_cloud.ply").resolve()
    convert_proc = runner(
        [
            colmap_exe,
            "model_converter",
            "--input_path",
            str(sparse_model_dir),
            "--output_path",
            str(ply_path),
            "--output_type",
            "PLY",
        ],
        work_dir,
    )
    if convert_proc.returncode != 0 or not ply_path.is_file():
        raise MultiViewReconstructionError(
            "COLMAP failed to export the reconstructed sparse point cloud to PLY.",
            code="colmap_export_failed",
        )

    point_cloud = load_point_cloud(ply_path)
    point_count = int(len(point_cloud.vertices))
    if point_count < 10:
        raise MultiViewReconstructionError(
            f"Reconstructed point cloud contains too few 3D points ({point_count}) to represent geometry.",
            code="insufficient_reconstructed_points",
        )

    geometry_metadata = build_geometry_metadata(
        reconstruction_id=reconstruction_id,
        geometry=point_cloud,
        model_format="ply",
        available_formats=["ply"],
        model_units="arbitrary_model_units",
        scale_calibrated=False,
        measured_values=[],
        estimated_values=[],
        assumed_values=[],
        cleanup_report=None,
    )

    return MultiViewReconstructionOutput(
        reconstruction_method="COLMAP sparse Structure-from-Motion (SfM) photogrammetry",
        model_format="ply",
        available_formats=["ply"],
        exported_files={"ply": ply_path},
        geometry_metadata=geometry_metadata,
        quality_assessment=f"COLMAP sparse SfM succeeded with {point_count} reconstructed 3D points.",
        confidence_score=None,
        known_limitations=[
            "Sparse photogrammetric point cloud is uncalibrated; scale is in arbitrary_model_units.",
            "Dense surface meshing requires additional MVS/meshing steps and calibrated scale.",
            "Occluded surfaces not visible across overlapping photographs are absent from the point cloud.",
        ],
    )
