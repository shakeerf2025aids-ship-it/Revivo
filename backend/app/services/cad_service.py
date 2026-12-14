import math
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import trimesh
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from app.core.config import Settings, get_settings
from app.schemas.reconstruction import (
    CadAxisDeviation,
    CadHoleMeasurement,
    CadValidationReport,
    CanonicalBracketSpec,
    SingleViewAssumptions,
)

OPENSCAD_INSTALL_HINT = (
    "Install OpenSCAD (https://openscad.org/downloads.html) and ensure 'openscad' is on PATH "
    "or set OPENSCAD_EXECUTABLE in backend/.env (e.g. C:\\Program Files\\OpenSCAD\\openscad.com)."
)

DEFAULT_WINDOWS_OPENSCAD_PATHS = (
    Path(r"C:\Program Files\OpenSCAD\openscad.com"),
    Path(r"C:\Program Files\OpenSCAD\openscad.exe"),
    Path(r"C:\Program Files (x86)\OpenSCAD\openscad.com"),
    Path(r"C:\Program Files (x86)\OpenSCAD\openscad.exe"),
)


@dataclass(frozen=True)
class OpenScadProbeResult:
    configured_executable: str
    resolved_path: str | None
    operational: bool
    version: str | None
    error: str | None
    install_hint: str = OPENSCAD_INSTALL_HINT


def resolve_openscad_executable(executable: str) -> str | None:
    candidate = (executable or "openscad").strip() or "openscad"
    cand_path = Path(candidate)
    if cand_path.is_file():
        return str(cand_path.resolve())
    which = shutil.which(candidate)
    if which:
        return which
    if candidate.lower() in {"openscad", "openscad.exe", "openscad.com"} and os.name == "nt":
        for std_path in DEFAULT_WINDOWS_OPENSCAD_PATHS:
            if std_path.is_file():
                return str(std_path.resolve())
    return None


def probe_openscad_executable(settings: Settings | None = None) -> OpenScadProbeResult:
    """Detect and verify OpenSCAD CLI execution without bypassing OS security policies."""
    active = settings or get_settings()
    configured = (active.openscad_executable or "openscad").strip() or "openscad"
    resolved = resolve_openscad_executable(configured)
    if resolved is None:
        return OpenScadProbeResult(
            configured_executable=configured,
            resolved_path=None,
            operational=False,
            version=None,
            error=f"OpenSCAD executable '{configured}' was not found.",
        )

    try:
        proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return OpenScadProbeResult(
            configured_executable=configured,
            resolved_path=resolved,
            operational=False,
            version=None,
            error="OpenSCAD verification timed out.",
        )
    except OSError as exc:
        return OpenScadProbeResult(
            configured_executable=configured,
            resolved_path=resolved,
            operational=False,
            version=None,
            error=f"OpenSCAD could not be launched: {exc}",
        )

    combined = (proc.stdout or proc.stderr or "").strip()
    first_line = combined.splitlines()[0].strip()[:120] if combined else ""
    if proc.returncode != 0:
        return OpenScadProbeResult(
            configured_executable=configured,
            resolved_path=resolved,
            operational=False,
            version=None,
            error=f"OpenSCAD --version exited with code {proc.returncode}: {first_line}",
        )

    return OpenScadProbeResult(
        configured_executable=configured,
        resolved_path=resolved,
        operational=True,
        version=first_line or "OpenSCAD CLI operational",
        error=None,
    )


def build_canonical_bracket_spec(
    assumptions: SingleViewAssumptions,
    *,
    apply_calibration: bool = False,
) -> CanonicalBracketSpec:
    """
    Single canonical source of truth for L-bracket geometry dimensions,
    mounting-hole coordinates, and analytical solid metrics.
    """
    if assumptions.profile_type != "l_bracket":
        raise ValueError("Geometry spec currently supports profile_type='l_bracket' only.")

    raw_base = float(assumptions.base_length_units)
    raw_height = float(assumptions.flange_height_units)
    raw_width = float(assumptions.width_units)
    raw_thickness = float(assumptions.thickness_units)
    raw_diameter = float(assumptions.mount_hole_diameter_units)
    raw_offset = float(assumptions.mount_hole_edge_offset_units)

    if raw_height <= raw_thickness:
        raise ValueError("Flange height must exceed thickness.")
    if raw_base <= 2 * raw_offset + raw_diameter:
        raise ValueError("Base length must exceed two edge offsets plus the mounting-hole diameter.")
    if raw_base <= 2 * raw_offset + 2 * raw_diameter:
        raise ValueError("Base length leaves insufficient spacing between the two base mounting holes.")
    if raw_width <= raw_diameter:
        raise ValueError("Mounting-hole diameter must be smaller than bracket width.")
    # Upright hole is centered at 62% of the usable flange height, so its
    # top-side clearance is the limiting edge condition (38% of usable height).
    if raw_diameter >= 0.76 * (raw_height - raw_thickness):
        raise ValueError("Mounting-hole diameter leaves insufficient edge clearance on the upright flange.")

    is_calibrated = apply_calibration and assumptions.calibrated_base_length_mm is not None
    scale_factor = float(assumptions.calibrated_base_length_mm) / raw_base if is_calibrated else 1.0
    units = "millimeters" if is_calibrated else "arbitrary_model_units"

    base = raw_base * scale_factor
    height = raw_height * scale_factor
    width = raw_width * scale_factor
    thickness = raw_thickness * scale_factor
    diameter = raw_diameter * scale_factor
    offset = raw_offset * scale_factor

    spec_warnings: list[str] = []
    if (width / 2.0) - (diameter / 2.0) <= thickness:
        spec_warnings.append(
            "Base mounting holes approach or overlap the upright flange thickness boundary (width/2 - d/2 <= thickness)."
        )

    radius = diameter / 2.0
    hole_cyl_vol = math.pi * (radius**2) * thickness
    base_plate_vol = base * thickness * width
    upright_flange_vol = base * (height - thickness) * thickness
    expected_volume = max(0.0, base_plate_vol + upright_flange_vol - 3.0 * hole_cyl_vol)

    # Exterior surface area minus 6 circular caps + 3 internal bore walls (exact when holes do not overlap walls).
    raw_box_area = (
        2.0 * (base * width + base * thickness + width * thickness)
        + 2.0 * (base * (height - thickness) + base * thickness + (height - thickness) * thickness)
        - 2.0 * (base * thickness)
    )
    hole_wall_area = math.pi * diameter * thickness
    hole_cap_area = math.pi * (radius**2)
    expected_surface_area = max(0.0, raw_box_area + 3.0 * hole_wall_area - 6.0 * hole_cap_area)

    return CanonicalBracketSpec(
        profile_type="l_bracket",
        base_length=round(base, 6),
        flange_height=round(height, 6),
        width=round(width, 6),
        thickness=round(thickness, 6),
        hole_diameter=round(diameter, 6),
        hole_edge_offset=round(offset, 6),
        base_hole_centers=[
            [round(offset + diameter / 2.0, 6), round(width / 2.0, 6)],
            [round(base - offset - diameter / 2.0, 6), round(width / 2.0, 6)],
        ],
        upright_hole_center=[
            round(base / 2.0, 6),
            round(thickness + (height - thickness) * 0.62, 6),
        ],
        expected_bounding_box=[round(base, 6), round(height, 6), round(width, 6)],
        expected_volume=round(expected_volume, 6),
        expected_surface_area=round(expected_surface_area, 6),
        expected_hole_count=3,
        units=units,
        scale_factor=round(scale_factor, 6),
        scale_calibrated=is_calibrated,
        spec_warnings=spec_warnings,
    )


def build_bracket_geometry_spec(
    assumptions: SingleViewAssumptions,
    *,
    apply_calibration: bool = False,
) -> dict:
    """Return canonical dimensions and mounting-hole centers as a plain dictionary."""
    return build_canonical_bracket_spec(assumptions, apply_calibration=apply_calibration).model_dump()


def build_parameterized_bracket_scad(
    assumptions: SingleViewAssumptions,
    *,
    apply_calibration: bool = False,
) -> str:
    """Create editable OpenSCAD source from the canonical geometry specification."""
    spec = build_canonical_bracket_spec(assumptions, apply_calibration=apply_calibration)
    unit_comment = (
        f"// Dimensions scaled using user calibration ({assumptions.calibrated_base_length_mm:g} mm reference): units = {spec.units}."
        if spec.scale_calibrated
        else "// Dimensions use supplied model units; no unit conversion is applied."
    )
    return "\n".join([
        "// REVIVO parametric concept model",
        unit_comment,
        "// Assumptions are user-provided and require engineering verification.",
        f"base_length = {spec.base_length:.8g};",
        f"flange_height = {spec.flange_height:.8g};",
        f"width = {spec.width:.8g};",
        f"thickness = {spec.thickness:.8g};",
        f"mount_hole_diameter = {spec.hole_diameter:.8g};",
        f"mount_hole_edge_offset = {spec.hole_edge_offset:.8g};",
        "",
        "module l_bracket() {",
        "    difference() {",
        "      union() {",
        "        cube([base_length, thickness, width], center=false);",
        "        translate([0, thickness, 0])",
        "            cube([base_length, flange_height - thickness, thickness], center=false);",
        "      }",
        "      // Base-flange hole centers from the canonical geometry spec.",
        *[
            f"      translate([{x:.8g}, thickness / 2, {z:.8g}]) rotate([90, 0, 0]) cylinder(h = thickness + 1, d = mount_hole_diameter, center = true, $fn = 48);"
            for x, z in spec.base_hole_centers
        ],
        "      // Upright-flange hole center from the canonical geometry spec.",
        f"      translate([{spec.upright_hole_center[0]:.8g}, {spec.upright_hole_center[1]:.8g}, thickness / 2]) cylinder(h = thickness + 1, d = mount_hole_diameter, center = true, $fn = 48);",
        "    }",
        "}",
        "",
        "l_bracket();",
        "",
    ])


def write_parameterized_bracket_scad(
    assumptions: SingleViewAssumptions,
    output_path: Path,
    *,
    apply_calibration: bool = False,
) -> Path:
    """Write editable OpenSCAD source and return its resolved path."""
    resolved_path = output_path.resolve()
    if resolved_path.suffix.lower() != ".scad":
        raise ValueError("OpenSCAD output path must use the .scad extension.")
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_path.write_text(
        build_parameterized_bracket_scad(assumptions, apply_calibration=apply_calibration),
        encoding="utf-8",
    )
    return resolved_path


def _ray_triangle_hits_numpy(mesh: trimesh.Trimesh, origin: np.ndarray, direction: np.ndarray) -> np.ndarray:
    """Pure-NumPy vectorized Möller–Trumbore ray-mesh intersection distances (no rtree dependency)."""
    tris = mesh.triangles
    if len(tris) == 0:
        return np.array([], dtype=np.float64)

    a = tris[:, 0, :]
    b = tris[:, 1, :]
    c = tris[:, 2, :]
    e1 = b - a
    e2 = c - a
    h = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, h)
    valid = np.abs(det) > 1e-10
    if not np.any(valid):
        return np.array([], dtype=np.float64)

    inv_det = np.zeros_like(det)
    inv_det[valid] = 1.0 / det[valid]
    s = origin - a
    u = inv_det * np.einsum("ij,ij->i", s, h)
    valid &= (u >= -1e-6) & (u <= 1.0 + 1e-6)
    if not np.any(valid):
        return np.array([], dtype=np.float64)

    q = np.cross(s, e1)
    v = inv_det * np.einsum("j,ij->i", direction, q)
    valid &= (v >= -1e-6) & ((u + v) <= 1.0 + 1e-6)
    if not np.any(valid):
        return np.array([], dtype=np.float64)

    t = inv_det * np.einsum("ij,ij->i", e2, q)
    valid &= t > 1e-5
    return t[valid]


def _measure_holes_on_stl(
    mesh: trimesh.Trimesh,
    spec: CanonicalBracketSpec,
    tolerance: float,
) -> tuple[list[CadHoleMeasurement], list[str]]:
    """Measure clear-through rays and radial bore diameters for the 3 canonical mounting holes."""
    hole_specs = [
        (
            "Base Hole 1",
            [spec.base_hole_centers[0][0], spec.thickness / 2.0, spec.base_hole_centers[0][1]],
            np.array([spec.base_hole_centers[0][0], -1.0, spec.base_hole_centers[0][1]], dtype=np.float64),
            np.array([0.0, 1.0, 0.0], dtype=np.float64),
            [
                np.array([1.0, 0.0, 0.0]),
                np.array([-1.0, 0.0, 0.0]),
                np.array([0.0, 0.0, 1.0]),
                np.array([0.0, 0.0, -1.0]),
            ],
        ),
        (
            "Base Hole 2",
            [spec.base_hole_centers[1][0], spec.thickness / 2.0, spec.base_hole_centers[1][1]],
            np.array([spec.base_hole_centers[1][0], -1.0, spec.base_hole_centers[1][1]], dtype=np.float64),
            np.array([0.0, 1.0, 0.0], dtype=np.float64),
            [
                np.array([1.0, 0.0, 0.0]),
                np.array([-1.0, 0.0, 0.0]),
                np.array([0.0, 0.0, 1.0]),
                np.array([0.0, 0.0, -1.0]),
            ],
        ),
        (
            "Upright Hole",
            [spec.upright_hole_center[0], spec.upright_hole_center[1], spec.thickness / 2.0],
            np.array([spec.upright_hole_center[0], spec.upright_hole_center[1], -1.0], dtype=np.float64),
            np.array([0.0, 0.0, 1.0], dtype=np.float64),
            [
                np.array([1.0, 0.0, 0.0]),
                np.array([-1.0, 0.0, 0.0]),
                np.array([0.0, 1.0, 0.0]),
                np.array([0.0, -1.0, 0.0]),
            ],
        ),
    ]

    measurements: list[CadHoleMeasurement] = []
    warnings: list[str] = []
    radial_tol = max(tolerance, spec.hole_diameter * 0.08)

    for hole_name, center, ray_orig, ray_dir, radial_dirs in hole_specs:
        axial_hits = _ray_triangle_hits_numpy(mesh, ray_orig, ray_dir)
        clear_through = len(axial_hits) == 0

        center_arr = np.array(center, dtype=np.float64)
        radii: list[float] = []
        for rdir in radial_dirs:
            hits = _ray_triangle_hits_numpy(mesh, center_arr, rdir)
            if len(hits) > 0:
                radii.append(float(np.min(hits)))

        measured_diameter = round(float(2.0 * np.median(radii)), 5) if len(radii) == 4 else None
        within_tol = bool(
            clear_through
            and measured_diameter is not None
            and abs(measured_diameter - spec.hole_diameter) <= radial_tol
        )
        if not clear_through:
            warnings.append(f"{hole_name}: axial ray intersected solid material; through-hole may be obstructed.")
        elif measured_diameter is None:
            warnings.append(f"{hole_name}: radial bore diameter could not be measured cleanly across all 4 quadrants.")
        elif not within_tol:
            warnings.append(
                f"{hole_name}: measured diameter {measured_diameter} deviates from expected {spec.hole_diameter}."
            )

        measurements.append(
            CadHoleMeasurement(
                hole_name=hole_name,
                expected_center=[round(float(v), 5) for v in center],
                expected_diameter=spec.hole_diameter,
                measured_diameter=measured_diameter,
                clear_through=clear_through,
                within_tolerance=within_tol,
            )
        )

    return measurements, warnings


def validate_stl_against_spec(
    stl_path: Path,
    spec: CanonicalBracketSpec,
    *,
    tolerance: float = 0.05,
    max_stl_size_bytes: int = 50 * 1024 * 1024,
) -> tuple[dict[str, object], list[str], list[str]]:
    """
    Load rendered STL with Trimesh and validate geometry and bounding box against canonical spec.

    Never mutates the exported STL file on disk.
    """
    warnings = list(spec.spec_warnings)
    errors: list[str] = []

    if not stl_path.is_file():
        errors.append("Rendered STL artifact does not exist on disk.")
        return {}, warnings, errors

    stl_size = stl_path.stat().st_size
    if stl_size == 0:
        errors.append("Rendered STL file is empty (0 bytes).")
        return {}, warnings, errors
    if stl_size > max_stl_size_bytes:
        errors.append(f"Rendered STL file ({stl_size} bytes) exceeds maximum limit ({max_stl_size_bytes} bytes).")
        return {}, warnings, errors

    try:
        loaded = trimesh.load(stl_path, force="mesh")
    except Exception as exc:
        errors.append(f"Malformed or unreadable STL file: {exc}")
        return {}, warnings, errors

    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.vertices) == 0 or len(loaded.faces) == 0:
        errors.append("STL file contains no valid triangle mesh faces.")
        return {}, warnings, errors

    if not np.all(np.isfinite(loaded.vertices)):
        errors.append("STL mesh contains non-finite (NaN or Inf) coordinates.")
        return {}, warnings, errors

    mesh = loaded.copy()
    mesh.merge_vertices()
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        errors.append("STL mesh collapsed to empty geometry after vertex indexing.")
        return {}, warnings, errors

    bounds = mesh.bounds
    actual_dims = [round(float(b_max - b_min), 6) for b_min, b_max in zip(bounds[0], bounds[1])]
    expected_dims = list(spec.expected_bounding_box)

    axis_labels = ("X (Base Length)", "Y (Flange Height)", "Z (Width)")
    deviations: list[CadAxisDeviation] = []
    for axis_name, exp_val, act_val in zip(axis_labels, expected_dims, actual_dims):
        abs_dev = round(abs(act_val - exp_val), 6)
        pct_dev = round((abs_dev / exp_val) * 100.0, 4) if exp_val > 0 else 0.0
        within = abs_dev <= tolerance
        if not within:
            warnings.append(
                f"{axis_name} deviation {abs_dev} ({spec.units}) exceeds tolerance {tolerance}."
            )
        deviations.append(
            CadAxisDeviation(
                axis=axis_name,
                expected_value=exp_val,
                actual_value=act_val,
                absolute_deviation=abs_dev,
                percentage_deviation=pct_dev,
                within_tolerance=within,
                units=spec.units,
            )
        )

    degenerate_count = int(np.count_nonzero(~mesh.nondegenerate_faces()))
    if degenerate_count > 0:
        warnings.append(f"STL contains {degenerate_count} degenerate triangles.")

    face_count = int(len(mesh.faces))
    adj = mesh.face_adjacency
    if adj is not None and len(adj) > 0:
        mat = csr_matrix(
            (np.ones(len(adj), dtype=np.int8), (adj[:, 0], adj[:, 1])),
            shape=(face_count, face_count),
        )
        connected_comp, _ = connected_components(mat, directed=False)
        connected_comp = int(connected_comp)
    else:
        connected_comp = face_count
    if connected_comp != 1:
        warnings.append(f"STL mesh has {connected_comp} connected component(s); expected 1 solid body.")

    watertight = bool(mesh.is_watertight)
    valid_volume = bool(mesh.is_volume)
    normals_consistent = bool(mesh.is_winding_consistent)
    if not watertight:
        warnings.append("STL mesh is not watertight.")
    if not normals_consistent:
        warnings.append("STL mesh normals/winding are inconsistent.")

    euler_num = int(mesh.euler_number)
    measured_genus = int((2 - euler_num) // 2) if (watertight and connected_comp == 1) else None
    if measured_genus is not None and measured_genus != spec.expected_hole_count:
        warnings.append(
            f"Topological hole genus {measured_genus} does not match expected {spec.expected_hole_count} through-holes."
        )

    hole_measurements, hole_warnings = _measure_holes_on_stl(mesh, spec, tolerance)
    warnings.extend(hole_warnings)

    surface_area = round(float(mesh.area), 5)
    volume = round(float(mesh.volume), 5) if valid_volume else None

    return (
        {
            "stl_size_bytes": stl_size,
            "actual_bounding_box": actual_dims,
            "dimension_deviations": deviations,
            "vertex_count": int(len(loaded.vertices)),
            "face_count": int(len(loaded.faces)),
            "surface_area": surface_area,
            "expected_surface_area": spec.expected_surface_area,
            "volume": volume,
            "expected_volume": spec.expected_volume,
            "watertight": watertight,
            "valid_volume": valid_volume,
            "degenerate_face_count": degenerate_count,
            "connected_components": connected_comp,
            "normals_consistent": normals_consistent,
            "euler_number": euler_num,
            "measured_hole_genus": measured_genus,
            "hole_measurements": hole_measurements,
        },
        list(dict.fromkeys(warnings)),
        errors,
    )


def render_and_validate_parametric_cad(
    *,
    reconstruction_id: str,
    assumptions: SingleViewAssumptions,
    job_dir: Path,
    settings: Settings,
    apply_calibration: bool = False,
    dimension_tolerance: float = 0.05,
    command_runner: Callable[[list[str], Path, int], subprocess.CompletedProcess[str]] | None = None,
    openscad_probe_override: OpenScadProbeResult | None = None,
) -> CadValidationReport:
    """
    Generate canonical SCAD source, safely invoke OpenSCAD CLI if available to export STL,
    and validate the rendered STL against the canonical geometry specification.
    """
    spec = build_canonical_bracket_spec(assumptions, apply_calibration=apply_calibration)

    resolved_job_dir = job_dir.resolve()
    resolved_job_dir.mkdir(parents=True, exist_ok=True)
    scad_path = (resolved_job_dir / "revivo_parametric_bracket.scad").resolve()
    stl_path = (resolved_job_dir / "revivo_parametric_bracket.stl").resolve()
    temp_stl_path = (resolved_job_dir / "revivo_parametric_bracket.tmp.stl").resolve()

    if scad_path.parent != resolved_job_dir or stl_path.parent != resolved_job_dir or temp_stl_path.parent != resolved_job_dir:
        raise ValueError("CAD output paths escaped reconstruction storage directory.")

    write_parameterized_bracket_scad(assumptions, scad_path, apply_calibration=apply_calibration)
    scad_url = f"/api/reconstructions/{reconstruction_id}/cad-source"

    probe = openscad_probe_override or probe_openscad_executable(settings)
    if not probe.operational or not probe.resolved_path:
        # Remove any stale rendered STL if OpenSCAD is unavailable so we never serve outdated files.
        stl_path.unlink(missing_ok=True)
        return CadValidationReport(
            openscad_available=False,
            openscad_version=None,
            openscad_install_hint=probe.install_hint,
            rendering_status="NOT_AVAILABLE",
            stl_export_status="NOT_AVAILABLE",
            geometry_validation_status="NOT_AVAILABLE",
            scad_download_url=scad_url,
            stl_download_url=None,
            units=spec.units,
            scale_calibrated=spec.scale_calibrated,
            dimension_tolerance=dimension_tolerance,
            expected_bounding_box=list(spec.expected_bounding_box),
            expected_surface_area=spec.expected_surface_area,
            expected_volume=spec.expected_volume,
            warnings=[
                probe.error or "OpenSCAD CLI is unavailable on the backend host.",
                "Editable .scad source was generated, but no STL was rendered.",
                *spec.spec_warnings,
            ],
            errors=[],
        )

    cmd = [probe.resolved_path, "-o", str(temp_stl_path), str(scad_path)]
    timeout_sec = max(5, int(settings.openscad_timeout_seconds))
    started = time.perf_counter()

    try:
        if command_runner is not None:
            proc = command_runner(cmd, resolved_job_dir, timeout_sec)
        else:
            proc = subprocess.run(
                cmd,
                cwd=str(resolved_job_dir),
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
    except subprocess.TimeoutExpired:
        elapsed = round(time.perf_counter() - started, 4)
        temp_stl_path.unlink(missing_ok=True)
        stl_path.unlink(missing_ok=True)
        return CadValidationReport(
            openscad_available=True,
            openscad_version=probe.version,
            openscad_install_hint=probe.install_hint,
            rendering_status="FAILED",
            stl_export_status="FAILED",
            geometry_validation_status="NOT_AVAILABLE",
            rendering_time_seconds=elapsed,
            scad_download_url=scad_url,
            stl_download_url=None,
            units=spec.units,
            scale_calibrated=spec.scale_calibrated,
            dimension_tolerance=dimension_tolerance,
            expected_bounding_box=list(spec.expected_bounding_box),
            expected_surface_area=spec.expected_surface_area,
            expected_volume=spec.expected_volume,
            errors=[f"OpenSCAD rendering timed out after {timeout_sec} seconds."],
        )
    except OSError as exc:
        elapsed = round(time.perf_counter() - started, 4)
        temp_stl_path.unlink(missing_ok=True)
        stl_path.unlink(missing_ok=True)
        return CadValidationReport(
            openscad_available=True,
            openscad_version=probe.version,
            openscad_install_hint=probe.install_hint,
            rendering_status="FAILED",
            stl_export_status="FAILED",
            geometry_validation_status="NOT_AVAILABLE",
            rendering_time_seconds=elapsed,
            scad_download_url=scad_url,
            stl_download_url=None,
            units=spec.units,
            scale_calibrated=spec.scale_calibrated,
            dimension_tolerance=dimension_tolerance,
            expected_bounding_box=list(spec.expected_bounding_box),
            expected_surface_area=spec.expected_surface_area,
            expected_volume=spec.expected_volume,
            errors=[f"Failed to execute OpenSCAD subprocess: {exc}"],
        )

    elapsed = round(time.perf_counter() - started, 4)
    stdout_ex = (proc.stdout or "").strip()[:500] or None
    stderr_ex = (proc.stderr or "").strip()[:500] or None

    if proc.returncode != 0 or not temp_stl_path.is_file():
        temp_stl_path.unlink(missing_ok=True)
        stl_path.unlink(missing_ok=True)
        detail = stderr_ex or stdout_ex or "No STL file was produced."
        return CadValidationReport(
            openscad_available=True,
            openscad_version=probe.version,
            openscad_install_hint=probe.install_hint,
            rendering_status="FAILED",
            stl_export_status="FAILED",
            geometry_validation_status="NOT_AVAILABLE",
            rendering_time_seconds=elapsed,
            command_exit_code=int(proc.returncode),
            command_stdout_excerpt=stdout_ex,
            command_stderr_excerpt=stderr_ex,
            scad_download_url=scad_url,
            stl_download_url=None,
            units=spec.units,
            scale_calibrated=spec.scale_calibrated,
            dimension_tolerance=dimension_tolerance,
            expected_bounding_box=list(spec.expected_bounding_box),
            expected_surface_area=spec.expected_surface_area,
            expected_volume=spec.expected_volume,
            errors=[f"OpenSCAD rendering failed (exit code {proc.returncode}): {detail}"],
        )

    metrics, val_warnings, val_errors = validate_stl_against_spec(
        temp_stl_path,
        spec,
        tolerance=dimension_tolerance,
        max_stl_size_bytes=settings.max_cad_stl_size_bytes,
    )

    if val_errors:
        temp_stl_path.unlink(missing_ok=True)
        stl_path.unlink(missing_ok=True)
        return CadValidationReport(
            openscad_available=True,
            openscad_version=probe.version,
            openscad_install_hint=probe.install_hint,
            rendering_status="PASS",
            stl_export_status="FAILED",
            geometry_validation_status="FAILED",
            rendering_time_seconds=elapsed,
            command_exit_code=int(proc.returncode),
            command_stdout_excerpt=stdout_ex,
            command_stderr_excerpt=stderr_ex,
            scad_download_url=scad_url,
            stl_download_url=None,
            units=spec.units,
            scale_calibrated=spec.scale_calibrated,
            dimension_tolerance=dimension_tolerance,
            expected_bounding_box=list(spec.expected_bounding_box),
            expected_surface_area=spec.expected_surface_area,
            expected_volume=spec.expected_volume,
            warnings=val_warnings,
            errors=val_errors,
        )

    # Atomically promote validated temp STL to final artifact path.
    temp_stl_path.replace(stl_path)

    geom_status = "WARNING" if val_warnings else "PASS"
    return CadValidationReport(
        openscad_available=True,
        openscad_version=probe.version,
        openscad_install_hint=probe.install_hint,
        rendering_status="PASS",
        stl_export_status="PASS",
        geometry_validation_status=geom_status,
        rendering_time_seconds=elapsed,
        command_exit_code=int(proc.returncode),
        command_stdout_excerpt=stdout_ex,
        command_stderr_excerpt=stderr_ex,
        scad_download_url=scad_url,
        stl_download_url=f"/api/reconstructions/{reconstruction_id}/cad-stl",
        stl_size_bytes=int(metrics["stl_size_bytes"]),
        units=spec.units,
        scale_calibrated=spec.scale_calibrated,
        dimension_tolerance=dimension_tolerance,
        expected_bounding_box=list(spec.expected_bounding_box),
        actual_bounding_box=list(metrics["actual_bounding_box"]),
        dimension_deviations=list(metrics["dimension_deviations"]),
        vertex_count=int(metrics["vertex_count"]),
        face_count=int(metrics["face_count"]),
        surface_area=float(metrics["surface_area"]),
        expected_surface_area=float(metrics["expected_surface_area"]),
        volume=metrics["volume"],
        expected_volume=float(metrics["expected_volume"]),
        watertight=bool(metrics["watertight"]),
        valid_volume=bool(metrics["valid_volume"]),
        degenerate_face_count=int(metrics["degenerate_face_count"]),
        connected_components=int(metrics["connected_components"]),
        normals_consistent=bool(metrics["normals_consistent"]),
        euler_number=int(metrics["euler_number"]),
        measured_hole_genus=metrics["measured_hole_genus"],
        hole_measurements=list(metrics["hole_measurements"]),
        warnings=val_warnings,
        errors=[],
    )
