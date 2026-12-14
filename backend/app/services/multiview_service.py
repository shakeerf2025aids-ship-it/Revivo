import subprocess
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.core.config import Settings
from app.schemas.reconstruction import (
    GeometryMetadataResponse,
    ModelFormat,
)
from app.services.mesh_service import (
    build_colmap_command,
    build_geometry_metadata,
    is_colmap_available,
    load_point_cloud,
    probe_colmap_executable,
)


class MultiViewReconstructionError(Exception):
    """Raised when COLMAP is unavailable or photogrammetric reconstruction fails."""

    def __init__(
        self,
        message: str,
        code: str = "multiview_failed",
        diagnostics: list[str] | None = None,
        registered_image_count: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.diagnostics = diagnostics or []
        self.registered_image_count = registered_image_count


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
    source_image_count: int
    registered_image_count: int | None = None
    intermediate_artifacts_retained: bool = True
    colmap_diagnostics: list[str] = field(default_factory=list)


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
) -> subprocess.CompletedProcess[str]:
    try:
        if command_runner is not None:
            proc = command_runner(cmd, work_dir)
        else:
            proc = _default_runner(cmd, work_dir, timeout_seconds=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        diagnostics.append(f"{step_name}: timed out after {timeout_seconds}s")
        raise MultiViewReconstructionError(
            f"COLMAP {step_name} timed out after {timeout_seconds} seconds.",
            code=f"colmap_{step_name}_timeout",
            diagnostics=list(diagnostics),
        ) from exc
    except OSError as exc:
        diagnostics.append(f"{step_name}: launcher error ({exc})")
        raise MultiViewReconstructionError(
            f"COLMAP {step_name} launcher execution failed: {exc}",
            code=f"colmap_{step_name}_launcher_error",
            diagnostics=list(diagnostics),
        ) from exc

    excerpt = _summarize_process_output(proc)
    diagnostics.append(
        f"{step_name}: exit={proc.returncode}" + (f" ({excerpt[:160]})" if excerpt else "")
    )
    if proc.returncode != 0:
        raise MultiViewReconstructionError(
            f"COLMAP {step_name} failed (exit code {proc.returncode}). {excerpt}".strip(),
            code=f"colmap_{step_name}_failed",
            diagnostics=list(diagnostics),
        )
    return proc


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
    diagnostics: list[str] = []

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
    db_path = work_dir / "database.db"
    work_dir.mkdir(parents=True, exist_ok=True)
    sparse_dir.mkdir(parents=True, exist_ok=True)

    timeout_seconds = max(5, int(settings.colmap_timeout_seconds))
    steps = [
        (
            "feature_extraction",
            build_colmap_command(
                colmap_exe,
                [
                    "feature_extractor",
                    "--database_path",
                    str(db_path),
                    "--image_path",
                    str(image_dir),
                ],
            ),
        ),
        (
            "feature_matching",
            build_colmap_command(
                colmap_exe,
                [
                    "exhaustive_matcher",
                    "--database_path",
                    str(db_path),
                ],
            ),
        ),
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

    for step_name, cmd in steps:
        _run_colmap_stage(
            step_name=step_name,
            cmd=cmd,
            work_dir=work_dir,
            timeout_seconds=timeout_seconds,
            command_runner=command_runner,
            diagnostics=diagnostics,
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
            )
        if registered_count < 2:
            raise MultiViewReconstructionError(
                f"COLMAP sparse mapper registered only {registered_count} of {source_image_count} images; "
                "at least 2 registered overlapping views are required.",
                code="colmap_insufficient_registered_images",
                diagnostics=diagnostics,
                registered_image_count=registered_count,
            )
    else:
        diagnostics.append("sparse_validation: images.txt/images.bin not present; registered_image_count=unknown")

    ply_path = (output_dir.resolve() / "sparse_point_cloud.ply").resolve()
    convert_cmd = build_colmap_command(
        colmap_exe,
        [
            "model_converter",
            "--input_path",
            str(sparse_model_dir),
            "--output_path",
            str(ply_path),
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
    )
    if not ply_path.is_file():
        raise MultiViewReconstructionError(
            "COLMAP failed to export the reconstructed sparse point cloud to PLY.",
            code="colmap_export_failed",
            diagnostics=diagnostics,
            registered_image_count=registered_count,
        )

    point_cloud = load_point_cloud(ply_path)
    point_count = int(len(point_cloud.vertices))
    if point_count < 10:
        raise MultiViewReconstructionError(
            f"Reconstructed point cloud contains too few 3D points ({point_count}) to represent geometry.",
            code="insufficient_reconstructed_points",
            diagnostics=diagnostics,
            registered_image_count=registered_count,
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

    intermediates_retained = True
    if not settings.preserve_multiview_intermediates:
        cleanup_multiview_intermediates(output_dir)
        intermediates_retained = False
        diagnostics.append("cleanup: colmap_work removed per configuration")
    else:
        diagnostics.append("cleanup: colmap_work retained for inspection")

    reg_summary = (
        f" across {registered_count}/{source_image_count} registered views"
        if registered_count is not None
        else f" from {source_image_count} source views"
    )

    return MultiViewReconstructionOutput(
        reconstruction_method="COLMAP sparse Structure-from-Motion (SfM) photogrammetry",
        model_format="ply",
        available_formats=["ply"],
        exported_files={"ply": ply_path},
        geometry_metadata=geometry_metadata,
        quality_assessment=f"COLMAP sparse SfM succeeded with {point_count} reconstructed 3D points{reg_summary}.",
        confidence_score=None,
        known_limitations=[
            "Sparse photogrammetric point cloud is uncalibrated; scale is in arbitrary_model_units.",
            "Dense surface meshing requires additional MVS/meshing steps and calibrated scale.",
            "Occluded surfaces not visible across overlapping photographs are absent from the point cloud.",
        ],
        source_image_count=source_image_count,
        registered_image_count=registered_count,
        intermediate_artifacts_retained=intermediates_retained,
        colmap_diagnostics=diagnostics,
    )
