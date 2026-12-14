from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.fea import FEAAnalysisRequest, FEACapabilitiesResponse, FEAPreflightResponse
from app.services.fea_service import build_fea_preflight, get_fea_capabilities

router = APIRouter(prefix="/api/fea", tags=["finite-element-analysis"])


@router.get("/capabilities", response_model=FEACapabilitiesResponse)
def read_fea_capabilities(
    settings: Settings = Depends(get_settings),
) -> FEACapabilitiesResponse:
    return get_fea_capabilities(settings)


@router.post("/preflight", response_model=FEAPreflightResponse)
def validate_fea_inputs(
    request: FEAAnalysisRequest,
    settings: Settings = Depends(get_settings),
) -> FEAPreflightResponse:
    """Validate user-supplied material/load inputs without claiming to run a solver."""
    return build_fea_preflight(request, settings)
