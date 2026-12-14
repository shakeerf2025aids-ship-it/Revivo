import shutil
import subprocess
from pathlib import Path

from app.core.config import Settings
from app.schemas.fea import (
    FEACapabilitiesResponse,
    FEAAnalysisRequest,
    FEAPreflightResponse,
    SolverCapability,
)


def _probe_executable(configured: str, candidates: tuple[str, ...]) -> SolverCapability:
    configured = configured.strip()
    resolved = shutil.which(configured) if configured else None
    executable = resolved or (configured if configured and Path(configured).is_file() else None)
    if executable is None:
        for candidate in candidates:
            executable = shutil.which(candidate)
            if executable:
                break
    if not executable:
        return SolverCapability(available=False, error="Executable not found on PATH or configured path.")

    try:
        output = ""
        last_code = 0
        for flag in ("--version", "-v"):
            result = subprocess.run(
                [executable, flag],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            last_code = result.returncode
            output = (result.stdout or result.stderr or "").strip()
            if result.returncode == 0:
                break
        if last_code != 0:
            return SolverCapability(
                available=False,
                executable=executable,
                error=f"Version probe exited with code {last_code}.",
            )
        return SolverCapability(
            available=True,
            executable=executable,
            version=output.splitlines()[0][:200] if output else "Version output unavailable",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return SolverCapability(
            available=False,
            executable=executable,
            error=f"Executable probe failed: {type(exc).__name__}.",
        )


def get_fea_capabilities(settings: Settings) -> FEACapabilitiesResponse:
    freecad = _probe_executable(
        settings.freecad_executable,
        ("FreeCADCmd", "freecadcmd", "freecad"),
    )
    calculix = _probe_executable(
        settings.calculix_executable,
        ("ccx", "calculix"),
    )
    count = int(freecad.available) + int(calculix.available)
    status = "AVAILABLE" if count == 2 else "PARTIALLY_AVAILABLE" if count else "NOT_AVAILABLE"
    return FEACapabilitiesResponse(
        freecad=freecad,
        calculix=calculix,
        # Executable availability alone does not establish engineering readiness.
        analysis_supported=False,
        status=status,
    )


def build_fea_preflight(
    request: FEAAnalysisRequest,
    settings: Settings,
) -> FEAPreflightResponse:
    capabilities = get_fea_capabilities(settings)
    blockers = [
        "No verified tetrahedral finite-element mesh and element-quality report is connected to this request.",
        "Load and support descriptions have not been mapped to specific mesh node or element sets.",
        "No solver run has been executed; stress, displacement, and safety factor are unavailable.",
    ]
    if not capabilities.freecad.available:
        blockers.append("FreeCAD command-line executable is unavailable.")
    if not capabilities.calculix.available:
        blockers.append("CalculiX executable is unavailable.")

    return FEAPreflightResponse(
        material_inputs={
            "material_name": request.material_name,
            "elastic_modulus_mpa": request.elastic_modulus_mpa,
            "poisson_ratio": request.poisson_ratio,
            "yield_strength_mpa": request.yield_strength_mpa,
            "density_kg_m3": request.density_kg_m3,
        },
        load_inputs={
            "force_x_n": request.force_x_n,
            "force_y_n": request.force_y_n,
            "force_z_n": request.force_z_n,
            "load_description": request.load_description,
            "support_description": request.support_description,
        },
        solver_capabilities=capabilities,
        blockers=blockers,
        warnings=[
            "Material properties and boundary conditions are user-provided and have not been independently verified.",
            "This endpoint performs input preflight only. It does not run FEA or calculate structural safety.",
        ],
    )
