from fastapi import APIRouter, Depends, HTTPException

from app.core.config import Settings, get_settings
from app.schemas.fea import (
    FEAAnalysisRequest,
    FEACapabilitiesResponse,
    FEAEngineeringReadinessResponse,
    FEAPreflightResponse,
    FEASurfaceMeshAuditResponse,
    FEASolveResponse,
    FEAVolumeMesherCapabilityResponse,
    FEATetrahedralMeshResponse,
)
from app.services.fea_service import build_fea_preflight, get_fea_capabilities
from app.services.fea_solver_service import run_fea_solver
from app.services.fea_mesh_audit_service import audit_cad_surface_mesh
from app.services.fea_volume_mesh_service import probe_gmsh
from app.services.fea_tetrahedral_service import (
    build_fea_engineering_readiness,
    generate_tetrahedral_mesh,
)
from app.services.reconstruction_manager import ReconstructionJobError

router = APIRouter(prefix="/api/fea", tags=["finite-element-analysis"])


@router.get("/capabilities", response_model=FEACapabilitiesResponse)
def read_fea_capabilities(settings: Settings = Depends(get_settings)) -> FEACapabilitiesResponse:
    return get_fea_capabilities(settings)


@router.post("/preflight", response_model=FEAPreflightResponse)
def validate_fea_inputs(
    request: FEAAnalysisRequest,
    settings: Settings = Depends(get_settings),
) -> FEAPreflightResponse:
    """Validate user-supplied material/load inputs without claiming to run a solver."""
    return build_fea_preflight(request, settings)


@router.post("/mesh-audit/{reconstruction_id}", response_model=FEASurfaceMeshAuditResponse)
def audit_fea_surface_mesh(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEASurfaceMeshAuditResponse:
    """Inspect the rendered CAD STL surface; this does not create a tetrahedral mesh or run FEA."""
    try:
        return audit_cad_surface_mesh(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/volume-mesh/capabilities", response_model=FEAVolumeMesherCapabilityResponse)
def read_volume_mesher_capabilities(
    settings: Settings = Depends(get_settings),
) -> FEAVolumeMesherCapabilityResponse:
    """Report whether an external Gmsh executable is operational; does not generate a mesh."""
    return probe_gmsh(settings)


@router.get("/readiness/{reconstruction_id}", response_model=FEAEngineeringReadinessResponse)
def read_fea_engineering_readiness(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEAEngineeringReadinessResponse:
    """Report source CAD validation, scale, surface audit, and tetrahedral mesh readiness."""
    try:
        return build_fea_engineering_readiness(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.post("/volume-mesh/{reconstruction_id}", response_model=FEATetrahedralMeshResponse)
def create_tetrahedral_volume_mesh(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEATetrahedralMeshResponse:
    """Generate and audit a Gmsh tetrahedral mesh when the source CAD passes strict gates."""
    try:
        return generate_tetrahedral_mesh(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.post("/solve/{reconstruction_id}", response_model=FEASolveResponse)
def execute_fea_solver(
    reconstruction_id: str,
    request: FEAAnalysisRequest,
    settings: Settings = Depends(get_settings),
) -> FEASolveResponse:
    """Execute linear-static FEA only when all physical geometry, mesh, confirmation, and solver prerequisites pass."""
    try:
        return run_fea_solver(reconstruction_id, request, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
