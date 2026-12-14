"""External tetrahedral mesher capability checks.

This module never installs software or bypasses host security controls.
"""
import os
import shutil
import subprocess
from pathlib import Path

from app.schemas.fea import FEAVolumeMesherCapabilityResponse


def probe_gmsh() -> FEAVolumeMesherCapabilityResponse:
    configured = (os.environ.get("REVIVO_GMSH_EXECUTABLE") or "gmsh").strip() or "gmsh"
    candidate = Path(configured)
    resolved = str(candidate.resolve()) if candidate.is_file() else shutil.which(configured)
    if not resolved:
        return FEAVolumeMesherCapabilityResponse(
            configured_executable=configured,
            available=False,
            error=f"Gmsh executable '{configured}' was not found on PATH or at the configured path.",
        )
    try:
        result = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return FEAVolumeMesherCapabilityResponse(
            configured_executable=configured,
            resolved_executable=resolved,
            available=False,
            error="Gmsh version probe timed out after 8 seconds.",
        )
    except OSError as exc:
        return FEAVolumeMesherCapabilityResponse(
            configured_executable=configured,
            resolved_executable=resolved,
            available=False,
            error=f"Gmsh could not be started: {str(exc)[:240]}",
        )
    output = (result.stdout or result.stderr or "").strip()
    if result.returncode != 0 or not output:
        return FEAVolumeMesherCapabilityResponse(
            configured_executable=configured,
            resolved_executable=resolved,
            available=False,
            error=f"Gmsh version probe failed (exit code {result.returncode}).",
        )
    return FEAVolumeMesherCapabilityResponse(
        configured_executable=configured,
        resolved_executable=resolved,
        available=True,
        version=output.splitlines()[0][:120],
        tetrahedral_meshing_supported=True,
    )
