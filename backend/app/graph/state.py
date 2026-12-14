from typing import TypedDict

from app.schemas.product import (
    GeminiVisionAnalysisPayload,
    ProductAnalysisRequest,
    ProductAnalysisResponse,
    UploadedImageMetadata,
)


class EngineeringIntelligenceState(TypedDict, total=False):
    """Modular LangGraph workflow state for Phase 4 product understanding (extensible in later phases)."""

    image_bytes: bytes
    image_metadata: UploadedImageMetadata
    request_context: ProductAnalysisRequest
    raw_analysis: GeminiVisionAnalysisPayload
    model_used: str
    validated_response: ProductAnalysisResponse
    workflow_steps: list[str]
