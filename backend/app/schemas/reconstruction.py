from typing import Literal

from pydantic import BaseModel, Field


ReconstructionMode = Literal[
    "single_image_approx",
    "multi_view_photogrammetry",
    "synthetic_ply_fixture",
]
ReconstructionStatus = Literal["queued", "processing", "completed", "failed"]
ModelFormat = Literal["glb", "stl", "ply"]
ModelUnits = Literal["arbitrary_model_units", "millimeters", "meters"]
ScaleCalibrationStatus = Literal["uncalibrated", "calibrated"]
SingleViewProfileType = Literal["l_bracket", "plate", "block"]
PlyFixtureKind = Literal["point_cloud", "mesh"]


class SingleViewAssumptions(BaseModel):
    """User-editable assumed proportions in arbitrary model units unless calibrated."""

    profile_type: SingleViewProfileType = "l_bracket"
    base_length_units: float = Field(default=1.6, gt=0.1, le=20.0)
    flange_height_units: float = Field(default=1.0, gt=0.1, le=20.0)
    width_units: float = Field(default=0.9, gt=0.1, le=20.0)
    thickness_units: float = Field(default=0.14, gt=0.02, le=5.0)
    calibrated_base_length_mm: float | None = Field(default=None, gt=1.0, le=5000.0)


class BoundingBox3D(BaseModel):
    min_corner: list[float] = Field(..., min_length=3, max_length=3)
    max_corner: list[float] = Field(..., min_length=3, max_length=3)
    dimensions: list[float] = Field(..., min_length=3, max_length=3)
    units: ModelUnits = "arbitrary_model_units"
    provenance: Literal["calculated"] = "calculated"


class GeometryDimensionEntry(BaseModel):
    name: str = Field(..., min_length=1)
    value: float
    units: ModelUnits = "arbitrary_model_units"
    provenance: Literal["user_provided", "measured", "estimated", "assumed"]
    editable: bool = False
    note: str | None = None


class SourceImageReference(BaseModel):
    order_index: int = Field(..., ge=0)
    original_filename_sanitized: str = Field(..., min_length=1)
    image_format: Literal["JPEG", "PNG"]
    width_px: int = Field(..., gt=0)
    height_px: int = Field(..., gt=0)
    size_bytes: int = Field(..., gt=0)


class MeshCleanupReport(BaseModel):
    removed_duplicate_faces: int = Field(default=0, ge=0)
    removed_degenerate_faces: int = Field(default=0, ge=0)
    merged_vertices: int = Field(default=0, ge=0)
    is_watertight: bool = False
    is_valid_volume: bool = False


class GeometryMetadataResponse(BaseModel):
    reconstruction_id: str
    model_format: ModelFormat | None = None
    available_formats: list[ModelFormat] = Field(default_factory=list)
    vertex_count: int | None = Field(default=None, ge=0)
    face_count: int | None = Field(default=None, ge=0)
    point_count: int | None = Field(default=None, ge=0)
    bounding_box: BoundingBox3D | None = None
    mesh_dimensions: list[float] | None = None
    model_units: ModelUnits = "arbitrary_model_units"
    scale_calibrated: bool = False
    scale_calibration_status: ScaleCalibrationStatus = "uncalibrated"
    measured_values: list[GeometryDimensionEntry] = Field(default_factory=list)
    estimated_values: list[GeometryDimensionEntry] = Field(default_factory=list)
    assumed_values: list[GeometryDimensionEntry] = Field(default_factory=list)
    cleanup_report: MeshCleanupReport | None = None


class ReconstructionCapabilities(BaseModel):
    trimesh_available: bool
    open3d_available: bool
    colmap_available: bool
    colmap_executable_configured: str | None = None
    colmap_version: str | None = None
    colmap_error: str | None = None
    supported_export_formats: list[ModelFormat] = Field(default_factory=list)


class IntermediateCleanupResponse(BaseModel):
    reconstruction_id: str
    intermediate_artifacts_retained: bool
    removed_paths: list[str] = Field(default_factory=list)


class ReconstructionResponse(BaseModel):
    reconstruction_id: str
    mode: ReconstructionMode
    status: ReconstructionStatus
    model_file_url: str | None = None
    model_format: ModelFormat | None = None
    available_formats: list[ModelFormat] = Field(default_factory=list)
    vertex_count: int | None = Field(default=None, ge=0)
    face_count: int | None = Field(default=None, ge=0)
    point_count: int | None = Field(default=None, ge=0)
    source_image_count: int | None = Field(default=None, ge=0)
    registered_image_count: int | None = Field(default=None, ge=0)
    bounding_box: BoundingBox3D | None = None
    model_units: ModelUnits = "arbitrary_model_units"
    scale_calibration_status: ScaleCalibrationStatus = "uncalibrated"
    reconstruction_method: str
    quality_assessment: str | None = None
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    geometry_metadata: GeometryMetadataResponse | None = None
    source_images: list[SourceImageReference] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    processing_errors: list[str] = Field(default_factory=list)
    colmap_diagnostics: list[str] = Field(default_factory=list)
    intermediate_artifacts_retained: bool = False
    editable_assumptions: SingleViewAssumptions | None = None
    capabilities: ReconstructionCapabilities | None = None
    is_synthetic_test_fixture: bool = False
    manufacturing_ready: Literal[False] = False
    is_parametric_cad: Literal[False] = False
    structural_safety_verified: Literal[False] = False
