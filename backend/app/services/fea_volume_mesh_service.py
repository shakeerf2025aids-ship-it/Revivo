"""External tetrahedral mesher capability checks.

This module never installs software or bypasses host security controls.
"""
import os
import shutil
import subprocess
from pathlib import Path

from app.core.config import Settings, get_settings
from app.schemas.fea import FEAVolumeMesherCapabilityResponse

DEFAULT_WINDOWS_GMSH_PATHS: tuple[Path, ...] = (
    Path(r"C:\Program Files\Gmsh\gmsh.exe"),
    Path(r"C:\Program Files (x86)\Gmsh\gmsh.exe"),
)


def _resolve_gmsh_executable(configured: str) -> str | None:
    candidate = Path(configured)
    if candidate.is_file():
        return str(candidate.resolve())

    on_path = shutil.which(configured)
    if on_path:
        return on_path

    if os.name == "nt" and configured.lower() in {"gmsh", "gmsh.exe"}:
        for default_path in DEFAULT_WINDOWS_GMSH_PATHS:
            if default_path.is_file():
                return str(default_path)
    return None


def probe_gmsh(settings: Settings | None = None) -> FEAVolumeMesherCapabilityResponse:
    active = settings or get_settings()
    env_override = os.environ.get("REVIVO_GMSH_EXECUTABLE")
    configured = (env_override if env_override is not None else active.gmsh_executable).strip() or "gmsh"
    resolved = _resolve_gmsh_executable(configured)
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
