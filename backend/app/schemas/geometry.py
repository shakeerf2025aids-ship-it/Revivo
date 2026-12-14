from typing import Literal

from pydantic import BaseModel, Field


ProvenanceLabel = Literal[
    "image_observation",
    "user_provided",
    "measured",
    "estimated",
    "calculated",
    "simulated",
]


class GeometryFeature(BaseModel):
    feature: str = Field(..., min_length=1, description="Short name of the observed feature.")
    description: str = Field(..., min_length=1, description="Visual description of the feature.")
    provenance: ProvenanceLabel = "image_observation"


class VisibleGeometryObservations(BaseModel):
    summary: str = Field(..., min_length=1)
    features: list[GeometryFeature] = Field(default_factory=list)
    visible_hole_count: int | None = Field(
        default=None,
        ge=0,
        description="Count of clearly visible holes, or null if it cannot be reliably determined.",
    )
    hole_count_determinable: bool = False
    hole_count_note: str = Field(..., min_length=1)
    visible_bends: list[GeometryFeature] = Field(default_factory=list)
    visible_flanges: list[GeometryFeature] = Field(default_factory=list)
    visible_edges: list[GeometryFeature] = Field(default_factory=list)
    visible_cutouts: list[GeometryFeature] = Field(default_factory=list)
    hidden_geometry_unknown: bool = True
    provenance: ProvenanceLabel = "image_observation"


class KnownDimension(BaseModel):
    name: str = Field(..., min_length=1)
    value: str = Field(..., min_length=1)
    unit: str | None = None
    provenance: Literal["user_provided", "measured"]


class UnknownDimension(BaseModel):
    name: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    required_measurement: str = Field(..., min_length=1)
