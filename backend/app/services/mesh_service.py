import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal, Sequence

import numpy as np
import trimesh

from app.core.config import Settings, get_settings
from app.schemas.reconstruction import (
    BoundingBox3D,
    GeometryDimensionEntry,
    GeometryMetadataResponse,
    MeshCleanupReport,
    ModelFormat,
    ModelUnits,
    ReconstructionCapabilities,
    ScaleCalibrationStatus,
)


class GeometryProcessingError(Exception):
    """Raised when geometry loading, validation, cleanup, or export fails."""

    def __init__(self, message: str, status_code: int = 422, code: str = "geometry_error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def is_open3d_available() -> bool:
    try:
        import open3d  # noqa: F401
        return True
    except Exception:
        return False


KNOWN_COLMAP_COMMANDS = (
    "feature_extractor",
    "exhaustive_matcher",
    "mapper",
    "model_converter",
    "image_undistorter",
    "patch_match_stereo",
    "stereo_fusion",
    "poisson_mesher",
)


@dataclass(frozen=True)
class ColmapProbeResult:
    configured_executable: str
    resolved_path: str | None
    operational: bool
    version: str | None
    error: str | None
    commands_verified: tuple[str, ...] = ()
    cuda_available: bool = False
    cuda_device_name: str | None = None
    dense_stereo_supported: bool = False
    dense_stereo_reason: str | None = None


def probe_cuda_device() -> tuple[bool, str | None]:
    """Detect whether an NVIDIA CUDA GPU is visible via nvidia-smi without modifying security settings."""
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return False, None
    try:
        proc = subprocess.run(
            [nvsmi, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first_gpu = proc.stdout.strip().splitlines()[0].strip()[:120]
            return True, first_gpu
    except (subprocess.TimeoutExpired, OSError):
        pass
    return False, None


def resolve_colmap_executable(executable: str) -> str | None:
    candidate = (executable or "colmap").strip() or "colmap"
    cand_path = Path(candidate)
    if cand_path.is_file():
        return str(cand_path.resolve())
    return shutil.which(candidate)


def build_colmap_command(
    executable: str,
    args: Sequence[str],
    *,
    platform_name: str | None = None,
) -> list[str]:
    resolved = resolve_colmap_executable(executable) or executable
    active_os = platform_name or os.name
    if active_os == "nt" and Path(resolved).suffix.lower() in {".bat", ".cmd"}:
        return ["cmd.exe", "/c", resolved, *args]
    return [resolved, *args]


def probe_colmap_executable(settings: Settings | None = None) -> ColmapProbeResult:
    """
    Verify both presence and execution of the configured COLMAP binary or launcher,
    inspect available command capabilities, and check CUDA/dense stereo compatibility.

    Never reports COLMAP as operational merely because a file path exists.
    """
    active = settings or get_settings()
    cuda_ok, cuda_name = probe_cuda_device()
    configured = (active.colmap_executable or "colmap").strip() or "colmap"
    resolved = resolve_colmap_executable(configured)
    if resolved is None:
        return ColmapProbeResult(
            configured_executable=configured,
            resolved_path=None,
            operational=False,
            version=None,
            error=f"Configured COLMAP executable '{configured}' was not found.",
            cuda_available=cuda_ok,
            cuda_device_name=cuda_name,
            dense_stereo_supported=False,
            dense_stereo_reason=(
                "COLMAP CLI is not installed on the host, so dense stereo cannot run."
            ),
        )

    cmd = build_colmap_command(resolved, ["-h"])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=min(15, max(5, int(active.colmap_timeout_seconds))),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ColmapProbeResult(
            configured_executable=configured,
            resolved_path=resolved,
            operational=False,
            version=None,
            error="COLMAP verification probe timed out.",
            cuda_available=cuda_ok,
            cuda_device_name=cuda_name,
            dense_stereo_supported=False,
            dense_stereo_reason="COLMAP verification probe timed out.",
        )
    except OSError as exc:
        return ColmapProbeResult(
            configured_executable=configured,
            resolved_path=resolved,
            operational=False,
            version=None,
            error=f"COLMAP launcher failed to start: {exc}",
            cuda_available=cuda_ok,
            cuda_device_name=cuda_name,
            dense_stereo_supported=False,
            dense_stereo_reason=f"COLMAP launcher failed to start: {exc}",
        )

    combined = (proc.stdout or proc.stderr or "").strip()
    first_line = combined.splitlines()[0].strip()[:120] if combined else ""
    if proc.returncode != 0:
        detail = first_line or f"exit code {proc.returncode}"
        return ColmapProbeResult(
            configured_executable=configured,
            resolved_path=resolved,
            operational=False,
            version=None,
            error=f"COLMAP probe exited with code {proc.returncode}: {detail}",
            cuda_available=cuda_ok,
            cuda_device_name=cuda_name,
            dense_stereo_supported=False,
            dense_stereo_reason=f"COLMAP probe failed (exit code {proc.returncode}).",
        )

    # Optionally inspect `colmap help` output for command subcommands if `-h` did not list them.
    help_text = combined
    if "feature_extractor" not in help_text:
        try:
            help_proc = subprocess.run(
                build_colmap_command(resolved, ["help"]),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            help_text = f"{help_text}\n{help_proc.stdout or ''}\n{help_proc.stderr or ''}"
        except (subprocess.TimeoutExpired, OSError):
            pass

    lower_help = help_text.lower()
    verified_cmds = tuple(cmd_name for cmd_name in KNOWN_COLMAP_COMMANDS if cmd_name in lower_help)
    without_cuda = "without cuda" in lower_help or "no cuda" in lower_help
    has_patch_match = ("patch_match_stereo" in verified_cmds) or (len(verified_cmds) == 0)
    dense_supported = bool(cuda_ok and not without_cuda and has_patch_match)
    if without_cuda:
        dense_reason = "COLMAP build reports CUDA disabled; patch_match_stereo requires CUDA."
    elif not cuda_ok:
        dense_reason = "No CUDA GPU detected via nvidia-smi; COLMAP patch_match_stereo requires CUDA."
    elif not has_patch_match:
        dense_reason = "COLMAP help output did not report patch_match_stereo command support."
    else:
        dense_reason = f"CUDA GPU available ({cuda_name}); COLMAP patch_match_stereo candidate compatible."

    return ColmapProbeResult(
        configured_executable=configured,
        resolved_path=resolved,
        operational=True,
        version=first_line or "COLMAP CLI operational",
        error=None,
        commands_verified=verified_cmds,
        cuda_available=cuda_ok,
        cuda_device_name=cuda_name,
        dense_stereo_supported=dense_supported,
        dense_stereo_reason=dense_reason,
    )


def is_colmap_available(settings: Settings | None = None) -> bool:
    return probe_colmap_executable(settings).operational


def get_colmap_version(settings: Settings | None = None) -> str | None:
    return probe_colmap_executable(settings).version


def get_geometry_capabilities(settings: Settings | None = None) -> ReconstructionCapabilities:
    from app.services.cad_service import probe_openscad_executable

    active = settings or get_settings()
    probe = probe_colmap_executable(active)
    openscad_probe = probe_openscad_executable(active)
    surface_methods: list[str] = ["auto", "scipy_alpha_shape"]
    if probe.operational:
        surface_methods.append("colmap_poisson")
    return ReconstructionCapabilities(
        trimesh_available=True,
        open3d_available=is_open3d_available(),
        scipy_surface_meshing_available=True,
        colmap_available=probe.operational,
        colmap_executable_configured=probe.configured_executable,
        colmap_version=probe.version if probe.operational else None,
        colmap_error=probe.error,
        colmap_cpu_only_default=not active.colmap_use_gpu,
        cuda_available=probe.cuda_available,
        cuda_device_name=probe.cuda_device_name,
        colmap_dense_stereo_supported=probe.dense_stereo_supported,
        colmap_dense_stereo_reason=probe.dense_stereo_reason,
        colmap_commands_verified=list(probe.commands_verified),
        openscad_available=openscad_probe.operational,
        openscad_executable_configured=openscad_probe.configured_executable,
        openscad_version=openscad_probe.version if openscad_probe.operational else None,
        openscad_error=openscad_probe.error,
        openscad_install_hint=openscad_probe.install_hint,
        supported_export_formats=["glb", "stl", "ply"],
        supported_surface_methods=surface_methods,
    )


def create_synthetic_ply_fixture(
    kind: Literal["point_cloud", "mesh", "dense_point_cloud"],
) -> tuple[bytes, trimesh.PointCloud | trimesh.Trimesh]:
    """
    Create a deterministic synthetic PLY fixture for viewer and geometry-pipeline testing.

    Strictly labeled as synthetic test geometry, never as a reconstructed product.
    """
    if kind == "mesh":
        base = trimesh.creation.box(
            extents=[1.6, 0.16, 0.9],
            transform=trimesh.transformations.translation_matrix([0.0, 0.08, 0.0]),
        )
        upright = trimesh.creation.box(
            extents=[1.6, 0.84, 0.16],
            transform=trimesh.transformations.translation_matrix([0.0, 0.58, -0.37]),
        )
        geom: trimesh.PointCloud | trimesh.Trimesh = trimesh.util.concatenate([base, upright])
        geom.merge_vertices()
        raw = geom.export(file_type="ply")
        ply_bytes = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        return ply_bytes, geom

    if kind == "dense_point_cloud":
        base = trimesh.creation.box(
            extents=[1.6, 0.16, 0.9],
            transform=trimesh.transformations.translation_matrix([0.0, 0.08, 0.0]),
        )
        upright = trimesh.creation.box(
            extents=[1.6, 0.84, 0.16],
            transform=trimesh.transformations.translation_matrix([0.0, 0.58, -0.37]),
        )
        solid = trimesh.util.concatenate([base, upright])
        solid.merge_vertices()
        sampled, _ = trimesh.sample.sample_surface_even(solid, count=750, seed=42)
        cloud = trimesh.PointCloud(np.asarray(sampled, dtype=np.float64))
        raw = cloud.export(file_type="ply")
        ply_bytes = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        return ply_bytes, cloud

    # Deterministic L-profile 3D point cloud fixture (72 points across base and upright surfaces).
    xs = np.linspace(-0.8, 0.8, 6)
    zs = np.linspace(-0.45, 0.45, 6)
    ys = np.linspace(0.16, 1.0, 6)
    pts: list[list[float]] = []
    for x in xs:
        for z in zs:
            pts.append([float(x), 0.16, float(z)])
        for y in ys:
            pts.append([float(x), float(y), -0.37])
    cloud = trimesh.PointCloud(np.array(pts, dtype=np.float64))
    raw = cloud.export(file_type="ply")
    ply_bytes = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
    return ply_bytes, cloud


def validate_geometry(geometry: trimesh.Trimesh | trimesh.PointCloud) -> None:
    """Validate that loaded mesh or point-cloud geometry is non-empty and finite."""
    vertices = getattr(geometry, "vertices", None)
    if vertices is None or len(vertices) == 0:
        raise GeometryProcessingError("Geometry contains no vertices.", code="empty_geometry")

    if not np.all(np.isfinite(vertices)):
        raise GeometryProcessingError(
            "Geometry contains non-finite (NaN or Inf) vertex coordinates.",
            code="non_finite_geometry",
        )

    if isinstance(geometry, trimesh.Trimesh):
        if geometry.faces is None or len(geometry.faces) == 0:
            raise GeometryProcessingError("Mesh contains no triangular faces.", code="empty_faces")
        if int(np.max(geometry.faces)) >= len(geometry.vertices) or int(np.min(geometry.faces)) < 0:
            raise GeometryProcessingError(
                "Mesh contains out-of-range face vertex indices.",
                code="invalid_face_indices",
            )


def load_mesh(mesh_path: Path) -> trimesh.Trimesh:
    """Load and validate a triangle mesh from disk."""
    if not mesh_path.is_file():
        raise GeometryProcessingError(
            f"Mesh file not found: {mesh_path.name}",
            status_code=404,
            code="mesh_not_found",
        )
    try:
        loaded = trimesh.load(mesh_path, force="mesh")
    except Exception as exc:
        raise GeometryProcessingError(
            f"Unable to load mesh file '{mesh_path.name}': {exc}",
            code="mesh_load_failed",
        ) from exc

    if isinstance(loaded, trimesh.Scene):
        geometries = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if not geometries:
            raise GeometryProcessingError("Loaded scene contains no triangle mesh.", code="empty_mesh")
        mesh = trimesh.util.concatenate(geometries)
    elif isinstance(loaded, trimesh.Trimesh):
        mesh = loaded
    else:
        raise GeometryProcessingError("Loaded file is not a valid triangle mesh.", code="invalid_mesh")

    validate_geometry(mesh)
    return mesh


def load_raw_point_cloud(point_cloud_path: Path) -> trimesh.PointCloud:
    """
    Load a point cloud from disk without rejecting NaN/Inf vertices yet,
    so invalid-point cleanup can count and remove corrupted rows cleanly.
    """
    if not point_cloud_path.is_file():
        raise GeometryProcessingError(
            f"Point cloud file not found: {point_cloud_path.name}",
            status_code=404,
            code="point_cloud_not_found",
        )
    try:
        loaded = trimesh.load(point_cloud_path, process=False)
    except Exception as exc:
        raise GeometryProcessingError(
            f"Unable to load point cloud '{point_cloud_path.name}': {exc}",
            code="point_cloud_load_failed",
        ) from exc

    if isinstance(loaded, trimesh.PointCloud):
        cloud = loaded
    elif isinstance(loaded, trimesh.Trimesh):
        cloud = trimesh.PointCloud(vertices=loaded.vertices)
    else:
        raise GeometryProcessingError(
            "Loaded file could not be interpreted as a point cloud.",
            code="invalid_point_cloud",
        )

    if cloud.vertices is None or len(cloud.vertices) == 0:
        raise GeometryProcessingError("Loaded point cloud is empty.", code="empty_point_cloud")
    return cloud


def load_point_cloud(point_cloud_path: Path) -> trimesh.PointCloud:
    """Load and validate a point cloud (via Open3D when available, else Trimesh)."""
    if not point_cloud_path.is_file():
        raise GeometryProcessingError(
            f"Point cloud file not found: {point_cloud_path.name}",
            status_code=404,
            code="point_cloud_not_found",
        )

    if is_open3d_available():
        import open3d as o3d

        pcd = o3d.io.read_point_cloud(str(point_cloud_path))
        points = np.asarray(pcd.points)
        if points.size == 0:
            raise GeometryProcessingError("Loaded Open3D point cloud is empty.", code="empty_point_cloud")
        colors = np.asarray(pcd.colors) if pcd.has_colors() else None
        cloud = trimesh.PointCloud(vertices=points, colors=colors)
        validate_geometry(cloud)
        return cloud

    try:
        loaded = trimesh.load(point_cloud_path, process=False)
    except Exception as exc:
        raise GeometryProcessingError(
            f"Unable to load point cloud '{point_cloud_path.name}': {exc}",
            code="point_cloud_load_failed",
        ) from exc

    if isinstance(loaded, trimesh.PointCloud):
        cloud = loaded
    elif isinstance(loaded, trimesh.Trimesh):
        cloud = trimesh.PointCloud(vertices=loaded.vertices)
    else:
        raise GeometryProcessingError(
            "Loaded file could not be interpreted as a point cloud.",
            code="invalid_point_cloud",
        )

    validate_geometry(cloud)
    return cloud


def cleanup_mesh(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, MeshCleanupReport]:
    """Perform safe mesh cleanup without distorting deliberate geometry."""
    cleaned = mesh.copy()
    initial_vertices = int(len(cleaned.vertices))
    initial_faces = int(len(cleaned.faces))

    cleaned.remove_infinite_values()

    unique_mask = cleaned.unique_faces()
    removed_duplicates = int(np.count_nonzero(~unique_mask))
    if removed_duplicates > 0:
        cleaned.update_faces(unique_mask)

    nondegenerate_mask = cleaned.nondegenerate_faces()
    removed_degenerate = int(np.count_nonzero(~nondegenerate_mask))
    if removed_degenerate > 0:
        cleaned.update_faces(nondegenerate_mask)

    cleaned.merge_vertices()
    cleaned.remove_unreferenced_vertices()
    try:
        cleaned.fix_normals()
    except ModuleNotFoundError:
        # trimesh.repair.fix_winding falls back to networkx when winding is inconsistent;
        # avoid crashing if optional networkx is absent and report honest winding/normals separately.
        pass

    validate_geometry(cleaned)

    merged_vertices = max(0, initial_vertices - int(len(cleaned.vertices)))
    # Ensure face loss accounting stays non-negative if faces collapsed during vertex merge.
    if len(cleaned.faces) < initial_faces and (removed_duplicates + removed_degenerate) == 0:
        removed_degenerate = initial_faces - int(len(cleaned.faces))

    report = MeshCleanupReport(
        removed_duplicate_faces=removed_duplicates,
        removed_degenerate_faces=removed_degenerate,
        merged_vertices=merged_vertices,
        is_watertight=bool(cleaned.is_watertight),
        is_valid_volume=bool(cleaned.is_volume),
    )
    return cleaned, report


def compute_bounding_box(
    geometry: trimesh.Trimesh | trimesh.PointCloud,
    units: ModelUnits = "arbitrary_model_units",
) -> BoundingBox3D:
    """Compute axis-aligned bounding box in explicit model units (never converting uncalibrated units to mm)."""
    validate_geometry(geometry)
    bounds = geometry.bounds
    if bounds is None or bounds.shape != (2, 3):
        raise GeometryProcessingError("Failed to compute geometry bounding box.", code="bbox_failed")

    min_corner = [round(float(v), 6) for v in bounds[0]]
    max_corner = [round(float(v), 6) for v in bounds[1]]
    dimensions = [round(float(max_c - min_c), 6) for min_c, max_c in zip(min_corner, max_corner)]

    return BoundingBox3D(
        min_corner=min_corner,
        max_corner=max_corner,
        dimensions=dimensions,
        units=units,
        provenance="calculated",
    )


def export_mesh(
    mesh: trimesh.Trimesh,
    output_dir: Path,
    base_name: str = "model",
    formats: Iterable[ModelFormat] = ("glb", "stl"),
) -> dict[ModelFormat, Path]:
    """Export validated triangle mesh safely inside output_dir."""
    validate_geometry(mesh)
    resolved_dir = output_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)

    exported: dict[ModelFormat, Path] = {}
    for fmt in formats:
        if fmt not in ("glb", "stl", "ply"):
            raise GeometryProcessingError(f"Unsupported export format: {fmt}", code="unsupported_export_format")
        target = (resolved_dir / f"{base_name}.{fmt}").resolve()
        if target.parent != resolved_dir:
            raise GeometryProcessingError("Export path escaped target model directory.", code="unsafe_export_path")

        raw = mesh.export(file_type=fmt)
        data = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
        if not data:
            raise GeometryProcessingError(f"Exported {fmt.upper()} output was empty.", code="empty_export")
        target.write_bytes(data)
        exported[fmt] = target

    return exported


def build_geometry_metadata(
    reconstruction_id: str,
    geometry: trimesh.Trimesh | trimesh.PointCloud,
    model_format: ModelFormat | None,
    available_formats: list[ModelFormat],
    model_units: ModelUnits = "arbitrary_model_units",
    scale_calibrated: bool = False,
    measured_values: list[GeometryDimensionEntry] | None = None,
    estimated_values: list[GeometryDimensionEntry] | None = None,
    assumed_values: list[GeometryDimensionEntry] | None = None,
    cleanup_report: MeshCleanupReport | None = None,
) -> GeometryMetadataResponse:
    """Build structured geometry metadata separating measured, estimated, and assumed values."""
    bbox = compute_bounding_box(geometry, units=model_units)
    calibration_status: ScaleCalibrationStatus = "calibrated" if scale_calibrated else "uncalibrated"

    if isinstance(geometry, trimesh.Trimesh):
        vertex_count = int(len(geometry.vertices))
        face_count = int(len(geometry.faces))
        point_count = None
    else:
        vertex_count = int(len(geometry.vertices))
        face_count = 0
        point_count = int(len(geometry.vertices))

    return GeometryMetadataResponse(
        reconstruction_id=reconstruction_id,
        model_format=model_format,
        available_formats=available_formats,
        vertex_count=vertex_count,
        face_count=face_count,
        point_count=point_count,
        bounding_box=bbox,
        mesh_dimensions=bbox.dimensions,
        model_units=model_units,
        scale_calibrated=scale_calibrated,
        scale_calibration_status=calibration_status,
        measured_values=measured_values or [],
        estimated_values=estimated_values or [],
        assumed_values=assumed_values or [],
        cleanup_report=cleanup_report,
    )
