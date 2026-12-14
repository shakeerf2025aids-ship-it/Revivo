from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.geometry import ProvenanceLabel


class MaterialObservation(BaseModel):
    visual_appearance: str = Field(
        ...,
        min_length=1,
        description="Visual appearance observation only; does not verify exact material grade.",
    )
    visual_provenance: Literal["image_observation"] = "image_observation"
    exact_grade_verified: Literal[False] = False
    user_provided_material: str | None = None
    user_material_provenance: Literal["user_provided"] | None = None
    note: str = Field(..., min_length=1)


class ApplicationContext(BaseModel):
    likely_function: str = Field(..., min_length=1)
    function_uncertainty: str = Field(..., min_length=1)
    function_provenance: ProvenanceLabel = "estimated"
    user_provided_application: str | None = None
    user_application_provenance: Literal["user_provided"] | None = None


class EngineeringObservation(BaseModel):
    category: Literal["observation", "engineering_consideration"]
    statement: str = Field(..., min_length=1)
    basis: str = Field(..., min_length=1)
    provenance: ProvenanceLabel


class ConfidenceAndLimitations(BaseModel):
    confidence_level: Literal["low", "medium", "high"]
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    uncertainty_summary: str = Field(..., min_length=1)
    image_analysis_limitations: list[str] = Field(default_factory=list, min_length=1)
    manufacturing_ready: Literal[False] = False
    structural_safety_verified: Literal[False] = False
