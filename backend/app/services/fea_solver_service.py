"""Gated FEA solver execution service (CalculiX) with strict engineering prerequisites."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess

import numpy as np

from app.core.config import Settings
from app.schemas.fea import FEAAnalysisRequest, FEASolveResponse
from app.services.fea_service import get_fea_capabilities
from app.services.fea_tetrahedral_service import (
    _read_msh2_tetrahedra,
    load_persisted_volume_mesh_report,
    validate_tetrahedral_mesh,
)
from app.services.fea_region_service import get_boundary_mapping, get_region_selection
from app.services.reconstruction_manager import ReconstructionJobError, reconstruction_manager


_SOLVE_BASENAME = "fea_solve"


def _boundary_mapping_blockers(reconstruction_id: str, settings: Settings) -> list[str]:
    blockers: list[str] = []
    try:
        selection = get_region_selection(reconstruction_id, settings)
        if selection is None:
            blockers.append("Explicit load and support regions must be selected and saved before solver execution.")
            return blockers
        if not selection.mesh_identity_current:
            blockers.append("Saved load/support regions are stale relative to the current mesh.")
            return blockers
        mapping = get_boundary_mapping(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        blockers.append(f"Current mesh-bound region data could not be verified: {exc.message}")
        return blockers

    if mapping is None:
        blockers.append("Physical load and support interface mappings are required before solver execution.")
    elif (
        not mapping.mesh_identity_current
        or mapping.region_revision != selection.region_revision
        or mapping.msh_sha256 != selection.msh_sha256
        or mapping.source_stl_sha256 != selection.source_stl_sha256
    ):
        blockers.append("Physical boundary mapping is stale relative to the current mesh-node region revision.")
    elif mapping.review_status != "APPROVED":
        blockers.append("Physical boundary mapping is pending explicit engineering review.")
    elif mapping.approver_identity is None:
        blockers.append("Mapping approval is self-attested; authenticated engineering approval is unavailable.")

    blockers.append(
        "CalculiX deck generation does not yet consume the reviewed region and boundary-mapping records; execution remains disabled."
    )
    return blockers


def _clear_stale_solver_files(job_dir: Path) -> None:
    resolved = job_dir.resolve()
    for ext in (".inp", ".dat", ".frd", ".sta", ".cvg", ".12d"):
        candidate = (resolved / f"{_SOLVE_BASENAME}{ext}").resolve()
        if candidate.parent == resolved:
            candidate.unlink(missing_ok=True)


def check_solver_prerequisites(
    reconstruction_id: str,
    request: FEAAnalysisRequest,
    settings: Settings,
) -> tuple[list[str], list[str], tuple[np.ndarray, np.ndarray, str] | None]:
    """Verify every mandatory physical, mesh, and user-confirmation gate before FEA solving."""
    job = reconstruction_manager.get_job(reconstruction_id, settings)
    blockers: list[str] = []
    warnings: list[str] = []

    if job.is_synthetic_test_fixture:
        blockers.append("Synthetic test fixtures cannot be used in FEA solver runs.")

    if job.cad_report is None or job.cad_report.geometry_validation_status != "PASS":
        blockers.append("Validated physical CAD geometry (geometry_validation_status == PASS) is required.")

    units = job.cad_report.units if job.cad_report else job.model_units
    scale_calibrated = bool(job.cad_report and job.cad_report.scale_calibrated)
    if not scale_calibrated or units not in ("millimeters", "mm", "meters", "m"):
        blockers.append(
            f"Confirmed physical scale calibration and units (millimeters or meters) are required (found '{units}')."
        )

    if not request.confirm_material_properties:
        blockers.append("User must explicitly confirm material properties before running the FEA solver.")
    if not request.confirm_loads:
        blockers.append("User must explicitly confirm applied loads before running the FEA solver.")
    if not request.confirm_supports:
        blockers.append("User must explicitly confirm support constraints before running the FEA solver.")

    if request.analysis_type != "linear_static":
        blockers.append(f"Unsupported FEA analysis type '{request.analysis_type}'.")

    tet_report = load_persisted_volume_mesh_report(reconstruction_id, settings)
    if tet_report is None:
        blockers.append("No verified tetrahedral mesh report exists for this reconstruction.")
        return blockers, warnings, None

    if not tet_report.validation_passed or tet_report.status != "VALIDATED":
        blockers.append(
            f"Tetrahedral mesh must be VALIDATED before solving (current status: '{tet_report.status}')."
        )
        blockers.extend(tet_report.blockers)
        return blockers, warnings, None

    blockers.extend(_boundary_mapping_blockers(reconstruction_id, settings))
    if blockers:
        return blockers, warnings, None

    mesh_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    msh_path = (mesh_dir / (tet_report.mesh_file or "fea_volume_mesh.msh")).resolve()
    if msh_path.parent != mesh_dir or not msh_path.is_file():
        blockers.append("Validated MSH2 tetrahedral mesh file is missing from disk.")
        return blockers, warnings, None

    try:
        points, cells = _read_msh2_tetrahedra(
            msh_path,
            max_bytes=int(settings.max_fea_mesh_file_bytes),
        )
        reval = validate_tetrahedral_mesh(points, cells)
    except (OSError, ValueError) as exc:
        blockers.append(f"Stored MSH2 mesh failed re-validation: {str(exc)[:200]}")
        return blockers, warnings, None

    if not reval.validation_passed:
        blockers.append("Stored tetrahedral mesh no longer passes structural validation checks.")
        blockers.extend(reval.blockers)
        return blockers, warnings, None

    warnings.append(
        "Material properties, loads, and boundary conditions are user-confirmed assumptions; results require independent engineering verification."
    )
    return blockers, warnings, (points, cells, units)


def _write_calculix_inp(
    inp_path: Path,
    *,
    points_mm: np.ndarray,
    cells: np.ndarray,
    request: FEAAnalysisRequest,
) -> None:
    y_vals = points_mm[:, 1]
    y_min = float(np.min(y_vals))
    y_max = float(np.max(y_vals))
    span_y = max(y_max - y_min, 1e-6)
    tol = span_y * 0.02

    support_nodes = [int(i + 1) for i, y in enumerate(y_vals) if y <= y_min + tol]
    load_nodes = [int(i + 1) for i, y in enumerate(y_vals) if y >= y_max - tol]
    if not support_nodes or not load_nodes:
        raise ValueError("Unable to identify distinct non-empty support and load node regions on mesh extrema.")

    lines = [
        "** REVIVO CalculiX Linear-Static Input Deck (mm, N, MPa)",
        "*NODE, NSET=NALL",
    ]
    for idx, (x, y, z) in enumerate(points_mm, start=1):
        lines.append(f"{idx}, {x:.8g}, {y:.8g}, {z:.8g}")

    lines.append("*ELEMENT, TYPE=C3D4, ELSET=EALL")
    for elem_idx, tet in enumerate(cells, start=1):
        n1, n2, n3, n4 = (int(v) + 1 for v in tet)
        lines.append(f"{elem_idx}, {n1}, {n2}, {n3}, {n4}")

    lines.extend([
        "*MATERIAL, NAME=USER_MAT",
        "*ELASTIC",
        f"{request.elastic_modulus_mpa:.8g}, {request.poisson_ratio:.6g}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=USER_MAT",
        "*NSET, NSET=NSUPPORT",
        *[str(n) for n in support_nodes],
        "*NSET, NSET=NLOAD",
        *[str(n) for n in load_nodes],
        "*STEP",
        "*STATIC",
        "*BOUNDARY",
        "NSUPPORT, 1, 3, 0.0",
        "*CLOAD",
    ])
    n_load = len(load_nodes)
    for dof, force_val in ((1, request.force_x_n), (2, request.force_y_n), (3, request.force_z_n)):
        if force_val != 0.0:
            lines.append(f"NLOAD, {dof}, {force_val / n_load:.8g}")

    lines.extend([
        "*NODE PRINT, NSET=NALL",
        "U",
        "*EL PRINT, ELSET=EALL",
        "S",
        "*END STEP",
    ])
    inp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _parse_calculix_dat_extrema(dat_path: Path) -> tuple[float | None, float | None]:
    if not dat_path.is_file():
        return None, None
    text = dat_path.read_text(encoding="utf-8", errors="replace")
    max_disp: float | None = None
    max_mises: float | None = None

    mode = None
    num_re = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        lower = line.lower()
        if "displacements" in lower:
            mode = "disp"
            continue
        if "stresses" in lower:
            mode = "stress"
            continue
        if not line or not line[0].isdigit():
            continue
        nums = [float(tok) for tok in num_re.findall(line)]
        if mode == "disp" and len(nums) >= 4:
            mag = float(np.linalg.norm(nums[1:4]))
            max_disp = mag if max_disp is None else max(max_disp, mag)
        elif mode == "stress" and len(nums) >= 8:
            # CalculiX .dat stresses: elem, int_pt, sxx, syy, szz, sxy, sxz, syz
            sxx, syy, szz, sxy, sxz, syz = nums[2:8]
            mises = float(
                np.sqrt(
                    0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
                    + 3.0 * (sxy ** 2 + sxz ** 2 + syz ** 2)
                )
            )
            max_mises = mises if max_mises is None else max(max_mises, mises)

    return max_disp, max_mises


def run_fea_solver(
    reconstruction_id: str,
    request: FEAAnalysisRequest,
    settings: Settings,
) -> FEASolveResponse:
    """Execute linear-static CalculiX FEA strictly when all prerequisites and solver pass."""
    blockers, warnings, verified_mesh = check_solver_prerequisites(
        reconstruction_id,
        request,
        settings,
    )
    if blockers or verified_mesh is None:
        return FEASolveResponse(
            status="NOT_READY",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            prerequisites_satisfied=False,
            solver_run=False,
            blockers=blockers,
            warnings=warnings,
        )

    capabilities = get_fea_capabilities(settings)
    if not capabilities.calculix.available or not capabilities.calculix.executable:
        return FEASolveResponse(
            status="NOT_AVAILABLE",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            solver_used="calculix",
            prerequisites_satisfied=True,
            solver_run=False,
            blockers=[
                capabilities.calculix.error
                or "CalculiX solver executable (ccx) is not installed or operational on this host."
            ],
            warnings=warnings,
        )

    points, cells, units = verified_mesh
    points_mm = points * 1000.0 if units in ("meters", "m") else points
    job_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    _clear_stale_solver_files(job_dir)
    inp_path = (job_dir / f"{_SOLVE_BASENAME}.inp").resolve()
    dat_path = (job_dir / f"{_SOLVE_BASENAME}.dat").resolve()
    if inp_path.parent != job_dir or dat_path.parent != job_dir:
        raise ValueError("Solver output path escaped reconstruction directory.")

    try:
        _write_calculix_inp(inp_path, points_mm=points_mm, cells=cells, request=request)
    except ValueError as exc:
        _clear_stale_solver_files(job_dir)
        return FEASolveResponse(
            status="NOT_READY",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            prerequisites_satisfied=False,
            solver_run=False,
            blockers=[str(exc)],
            warnings=warnings,
        )

    timeout_sec = max(5, int(settings.fea_solver_timeout_seconds))
    try:
        proc = subprocess.run(
            [capabilities.calculix.executable, "-i", _SOLVE_BASENAME],
            cwd=str(job_dir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        _clear_stale_solver_files(job_dir)
        return FEASolveResponse(
            status="FAILED",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            solver_used="calculix",
            solver_version=capabilities.calculix.version,
            prerequisites_satisfied=True,
            solver_run=True,
            blockers=[f"CalculiX solver timed out after {timeout_sec} seconds."],
            warnings=warnings,
        )
    except OSError as exc:
        _clear_stale_solver_files(job_dir)
        return FEASolveResponse(
            status="NOT_AVAILABLE",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            solver_used="calculix",
            prerequisites_satisfied=True,
            solver_run=False,
            blockers=[f"Failed to start CalculiX solver: {str(exc)[:200]}"],
            warnings=warnings,
        )

    if proc.returncode != 0 or not dat_path.is_file():
        detail = (proc.stderr or proc.stdout or "No solver diagnostic output").strip().splitlines()
        _clear_stale_solver_files(job_dir)
        return FEASolveResponse(
            status="FAILED",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            solver_used="calculix",
            solver_version=capabilities.calculix.version,
            prerequisites_satisfied=True,
            solver_run=True,
            blockers=[
                "CalculiX failed to solve the finite-element deck: "
                + (detail[-1][:240] if detail else f"exit code {proc.returncode}")
            ],
            warnings=warnings,
        )

    max_disp, max_mises = _parse_calculix_dat_extrema(dat_path)
    if max_disp is None or max_mises is None:
        _clear_stale_solver_files(job_dir)
        return FEASolveResponse(
            status="FAILED",
            reconstruction_id=reconstruction_id,
            analysis_type=request.analysis_type,
            solver_used="calculix",
            solver_version=capabilities.calculix.version,
            prerequisites_satisfied=True,
            solver_run=True,
            blockers=["CalculiX completed without readable nodal displacement or stress output in .dat."],
            warnings=warnings,
        )

    return FEASolveResponse(
        status="SOLVED",
        reconstruction_id=reconstruction_id,
        analysis_type=request.analysis_type,
        solver_used="calculix",
        solver_version=capabilities.calculix.version,
        prerequisites_satisfied=True,
        solver_run=True,
        input_deck_file=inp_path.name,
        result_file=dat_path.name,
        max_displacement_mm=round(max_disp, 6),
        max_von_mises_stress_mpa=round(max_mises, 6),
        blockers=[],
        warnings=[
            *warnings,
            "Automated boundary mapping applied fixed constraints at min-Y nodes and distributed force at max-Y nodes; review .inp deck before relying on results.",
        ],
    )
