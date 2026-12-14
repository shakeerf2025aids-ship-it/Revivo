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
    FEARegionSelectionRequest,
    FEARegionSelectionResponse,
    FEAMeshPreviewResponse,
    FEARegionSelectionHistoryResponse,
    FEABoundaryMappingRequest,
    FEABoundaryMappingResponse,
    FEABoundaryMappingApprovalRequest,
    FEABoundaryMappingHistoryResponse,
)
from app.services.fea_service import build_fea_preflight, get_fea_capabilities
from app.services.fea_solver_service import run_fea_solver
from app.services.fea_region_service import (
    approve_boundary_mapping,
    get_boundary_mapping,
    get_boundary_mapping_history,
    get_region_selection,
    get_region_selection_history,
    save_boundary_mapping,
    save_region_selection,
)
from app.services.fea_mesh_audit_service import audit_cad_surface_mesh
from app.services.fea_volume_mesh_service import probe_gmsh
from app.services.fea_tetrahedral_service import (
    build_fea_engineering_readiness,
    generate_tetrahedral_mesh,
    load_tetrahedral_mesh_preview,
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


@router.get("/regions/{reconstruction_id}", response_model=FEARegionSelectionResponse)
def read_fea_region_selection(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEARegionSelectionResponse:
    """Return explicit load/support node selections only when they match the current mesh and CAD STL."""
    try:
        result = get_region_selection(reconstruction_id, settings)
        if result is None:
            raise HTTPException(status_code=404, detail={"code": "fea_region_selection_not_found", "message": "No current mesh-bound load/support region selection exists."})
        return result
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.put("/regions/{reconstruction_id}", response_model=FEARegionSelectionResponse)
def write_fea_region_selection(
    reconstruction_id: str,
    request: FEARegionSelectionRequest,
    settings: Settings = Depends(get_settings),
) -> FEARegionSelectionResponse:
    """Persist explicit mesh node sets after verifying exact mesh and source geometry identity."""
    try:
        return save_region_selection(reconstruction_id, request, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/regions/{reconstruction_id}/history", response_model=FEARegionSelectionHistoryResponse)
def read_fea_region_selection_history(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEARegionSelectionHistoryResponse:
    """Return append-only revision snapshots for mesh-node region changes."""
    try:
        return get_region_selection_history(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/boundary-mapping/{reconstruction_id}", response_model=FEABoundaryMappingResponse)
def read_fea_boundary_mapping(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEABoundaryMappingResponse:
    """Return the physical boundary mapping without treating node selection as physical meaning."""
    try:
        result = get_boundary_mapping(reconstruction_id, settings)
        if result is None:
            raise HTTPException(status_code=404, detail={"code": "fea_boundary_mapping_not_found", "message": "No physical boundary mapping exists for the current region revision."})
        return result
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.put("/boundary-mapping/{reconstruction_id}", response_model=FEABoundaryMappingResponse)
def write_fea_boundary_mapping(
    reconstruction_id: str,
    request: FEABoundaryMappingRequest,
    settings: Settings = Depends(get_settings),
) -> FEABoundaryMappingResponse:
    """Save explicit physical interfaces and assumptions as pending engineering review."""
    try:
        return save_boundary_mapping(reconstruction_id, request, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.post("/boundary-mapping/{reconstruction_id}/approve", response_model=FEABoundaryMappingResponse)
def approve_fea_boundary_mapping(
    reconstruction_id: str,
    request: FEABoundaryMappingApprovalRequest,
    settings: Settings = Depends(get_settings),
) -> FEABoundaryMappingResponse:
    """Record an explicit, self-attested engineering review; authentication is not configured."""
    try:
        return approve_boundary_mapping(reconstruction_id, request, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/boundary-mapping/{reconstruction_id}/history", response_model=FEABoundaryMappingHistoryResponse)
def read_fea_boundary_mapping_history(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEABoundaryMappingHistoryResponse:
    """Return append-only drafts and approval events for physical boundary mappings."""
    try:
        return get_boundary_mapping_history(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc



@router.get("/mesh-preview/{reconstruction_id}", response_model=FEAMeshPreviewResponse)
def read_fea_mesh_preview(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FEAMeshPreviewResponse:
    """Return bounded node coordinates and tetrahedral connectivity from the verified MSH2 file."""
    try:
        return load_tetrahedral_mesh_preview(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
