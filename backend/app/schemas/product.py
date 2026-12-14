from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.engineering import (
    ApplicationContext,
    ConfidenceAndLimitations,
    EngineeringObservation,
    MaterialObservation,
)
from app.schemas.geometry import (
    GeometryFeature,
    KnownDimension,
    ProvenanceLabel,
    UnknownDimension,
    VisibleGeometryObservations,
)


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


class ProductAnalysisRequest(BaseModel):
    product_name: str | None = Field(default=None, max_length=160)
    material: str | None = Field(default=None, max_length=160)
    application: str | None = Field(default=None, max_length=300)

    @field_validator("product_name", "material", "application", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class ComponentIdentification(BaseModel):
    likely_component_name: str = Field(..., min_length=1)
    component_type: str = Field(..., min_length=1)
    provenance: ProvenanceLabel = "image_observation"
    user_provided_name: str | None = None
    user_name_provenance: Literal["user_provided"] | None = None


class UploadedImageMetadata(BaseModel):
    content_type: str
    image_format: Literal["JPEG", "PNG"]
    width_px: int = Field(..., gt=0)
    height_px: int = Field(..., gt=0)
    size_bytes: int = Field(..., gt=0)


class AnalysisWorkflowMetadata(BaseModel):
    agent_name: str = "EngineeringIntelligenceAgent"
    model_used: str
    workflow_steps: list[str] = Field(default_factory=list)
    multi_agent_complete: Literal[False] = False


class GeminiVisionAnalysisPayload(BaseModel):
    """Structured output schema requested from Gemini Vision before deterministic guardrail enrichment."""

    likely_component_name: str = Field(..., min_length=1)
    component_type: str = Field(..., min_length=1)
    likely_function: str = Field(..., min_length=1)
    function_uncertainty: str = Field(..., min_length=1)
    geometry_summary: str = Field(..., min_length=1)
    visible_features: list[GeometryFeature] = Field(default_factory=list)
    visible_hole_count: int | None = Field(default=None, ge=0)
    hole_count_determinable: bool = False
    hole_count_note: str = Field(..., min_length=1)
    visible_bends: list[GeometryFeature] = Field(default_factory=list)
    visible_flanges: list[GeometryFeature] = Field(default_factory=list)
    visible_edges: list[GeometryFeature] = Field(default_factory=list)
    visible_cutouts: list[GeometryFeature] = Field(default_factory=list)
    material_visual_appearance: str = Field(..., min_length=1)
    material_note: str = Field(..., min_length=1)
    unknown_dimensions: list[UnknownDimension] = Field(default_factory=list)
    engineering_observations: list[EngineeringObservation] = Field(default_factory=list)
    image_analysis_limitations: list[str] = Field(default_factory=list)
    confidence_level: Literal["low", "medium", "high"]
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    uncertainty_summary: str = Field(..., min_length=1)


class ProductAnalysisResponse(BaseModel):
    status: Literal["completed"] = "completed"
    image_metadata: UploadedImageMetadata
    component_identification: ComponentIdentification
    visible_geometry: VisibleGeometryObservations
    material_observations: MaterialObservation
    application_context: ApplicationContext
    known_dimensions: list[KnownDimension] = Field(default_factory=list)
    unknown_dimensions: list[UnknownDimension] = Field(default_factory=list)
    engineering_observations: list[EngineeringObservation] = Field(default_factory=list)
    confidence_and_limitations: ConfidenceAndLimitations
    workflow_metadata: AnalysisWorkflowMetadata
