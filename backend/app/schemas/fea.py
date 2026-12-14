from datetime import datetime
from math import sqrt
from typing import Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt, field_validator, model_validator


FEAReadinessStatus = Literal["NOT_AVAILABLE", "NOT_READY", "GENERATED", "VALIDATED"]


class FEAAnalysisRequest(BaseModel):
    """User-supplied inputs for a future linear-static FEA run.

    Values are deliberately explicit; this API does not infer material properties,
    loads, or supports from a product photograph.
    """

    material_name: str = Field(min_length=1, max_length=100)
    elastic_modulus_mpa: float = Field(gt=0, le=1_000_000)
    poisson_ratio: float = Field(gt=-0.99, lt=0.5)
    yield_strength_mpa: float = Field(gt=0, le=100_000)
    density_kg_m3: float | None = Field(default=None, gt=0, le=100_000)
    force_x_n: float = Field(default=0, ge=-1_000_000, le=1_000_000)
    force_y_n: float = Field(default=0, ge=-1_000_000, le=1_000_000)
    force_z_n: float = Field(default=0, ge=-1_000_000, le=1_000_000)
    load_description: str = Field(min_length=5, max_length=500)
    support_description: str = Field(min_length=5, max_length=500)
    analysis_type: Literal["linear_static"] = "linear_static"
    confirm_material_properties: bool = False
    confirm_loads: bool = False
    confirm_supports: bool = False

    @field_validator("material_name", "load_description", "support_description", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value

    @model_validator(mode="after")
    def require_nonzero_force(self):
        if self.force_x_n == self.force_y_n == self.force_z_n == 0:
            raise ValueError("At least one force component must be non-zero.")
        return self


class SolverCapability(BaseModel):
    available: bool
    executable: str | None = None
    version: str | None = None
    error: str | None = None


class FEACapabilitiesResponse(BaseModel):
    freecad: SolverCapability
    calculix: SolverCapability
    analysis_supported: bool = False
    status: Literal["AVAILABLE", "PARTIALLY_AVAILABLE", "NOT_AVAILABLE"]


class FEAPreflightResponse(BaseModel):
    status: Literal["NOT_RUN"] = "NOT_RUN"
    inputs_validated: Literal[True] = True
    material_inputs: dict[str, float | str | None]
    load_inputs: dict[str, float | str]
    solver_capabilities: FEACapabilitiesResponse
    blockers: list[str]
    warnings: list[str]
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False


class FEASurfaceMeshAuditResponse(BaseModel):
    status: Literal["SURFACE_MESH_AUDITED", "NOT_READY"]
    reconstruction_id: str
    mesh_format: Literal["stl"] = "stl"
    vertex_count: int
    face_count: int
    degenerate_face_count: int
    connected_components: int
    watertight: bool
    winding_consistent: bool
    valid_volume: bool
    volume_model_units_cubed: float | None = None
    model_units: str
    scale_calibrated: bool
    blockers: list[str]
    warnings: list[str]
    tetrahedral_mesh_generated: Literal[False] = False
    solver_run: Literal[False] = False
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False


class FEAVolumeMesherCapabilityResponse(BaseModel):
    """Operational Gmsh capability only; availability does not imply a mesh was generated."""

    mesher: Literal["gmsh"] = "gmsh"
    configured_executable: str
    resolved_executable: str | None = None
    available: bool
    version: str | None = None
    error: str | None = None
    tetrahedral_meshing_supported: bool = False
    mesh_generated: Literal[False] = False
    solver_run: Literal[False] = False
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False


class TetrahedralQualityDistribution(BaseModel):
    """Distribution of element quality using signed volume-to-edge ratio and radius ratio.

    Signed volume-to-edge ratio (det(J) / max_edge^3) is an element screening ratio,
    not a standard scaled Jacobian metric.
    """

    metric_name: str = "signed_volume_edge_ratio (det(J)/max_edge^3)"
    min: float | None = None
    p10: float | None = None
    median: float | None = None
    mean: float | None = None
    max: float | None = None
    radius_ratio_min: float | None = None
    radius_ratio_mean: float | None = None
    inverted_count: int = 0
    zero_volume_count: int = 0
    poor_count: int = 0
    acceptable_count: int = 0
    good_count: int = 0


class FEATetrahedralMeshResponse(BaseModel):
    status: FEAReadinessStatus
    reconstruction_id: str
    mesher: Literal["gmsh"] = "gmsh"
    mesher_version: str | None = None
    mesh_file: str | None = None
    mesh_node_ids_file: str | None = None
    mesh_node_ids_sha256: str | None = None
    node_count: int = 0
    tetrahedron_count: int = 0
    inverted_or_degenerate_count: int = 0
    inverted_count: int = 0
    zero_volume_count: int = 0
    duplicate_element_count: int = 0
    duplicate_node_reference_count: int = 0
    missing_node_reference_count: int = 0
    non_finite_coordinate_count: int = 0
    extreme_dimension_count: int = 0
    connected_volume_regions: int = 0
    unused_node_count: int = 0
    min_edge_length: float | None = None
    max_edge_length: float | None = None
    max_edge_aspect_ratio: float | None = None
    minimum_signed_volume_edge_ratio: float | None = None
    mean_signed_volume_edge_ratio: float | None = None
    minimum_radius_ratio: float | None = None
    mean_radius_ratio: float | None = None
    quality_distribution: TetrahedralQualityDistribution | None = None
    source_stl_sha256: str | None = None
    msh_sha256: str | None = None
    validation_passed: bool = False
    model_units: str
    source_scale_calibrated: bool
    blockers: list[str]
    warnings: list[str]
    solver_run: Literal[False] = False
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False


class FEAEngineeringReadinessResponse(BaseModel):
    status: FEAReadinessStatus
    reconstruction_id: str
    source_geometry_validation_status: str
    scale_calibrated: bool
    model_units: str
    surface_mesh_audit_status: str
    surface_mesh_audit: FEASurfaceMeshAuditResponse | None = None
    tetrahedral_mesh_generation_status: FEAReadinessStatus
    tetrahedral_mesh_validation_status: Literal["NOT_AVAILABLE", "NOT_READY", "VALIDATED"]
    mesher_available: bool
    mesher_version: str | None = None
    msh_sha256: str | None = None
    source_stl_sha256: str | None = None
    node_count: int = 0
    tetrahedron_count: int = 0
    connected_volume_regions: int = 0
    minimum_signed_volume_edge_ratio: float | None = None
    mean_signed_volume_edge_ratio: float | None = None
    minimum_radius_ratio: float | None = None
    mean_radius_ratio: float | None = None
    quality_distribution: TetrahedralQualityDistribution | None = None
    blockers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False


class FEASolveResponse(BaseModel):
    status: Literal["NOT_AVAILABLE", "NOT_READY", "SOLVED", "FAILED"]
    reconstruction_id: str
    analysis_type: Literal["linear_static"] = "linear_static"
    solver_used: str | None = None
    solver_version: str | None = None
    prerequisites_satisfied: bool = False
    solver_run: bool = False
    input_deck_file: str | None = None
    result_file: str | None = None
    max_displacement_mm: float | None = None
    max_von_mises_stress_mpa: float | None = None
    blockers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False


class FEARegionSelectionRequest(BaseModel):
    """Explicit user-selected mesh node regions, bound to exact source and mesh hashes."""

    expected_revision: StrictInt = Field(ge=0)
    msh_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_stl_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    load_node_ids: list[StrictInt] = Field(min_length=1, max_length=2_000_000)
    support_node_ids: list[StrictInt] = Field(min_length=1, max_length=2_000_000)

    @field_validator("load_node_ids", "support_node_ids")
    @classmethod
    def validate_node_id_list(cls, values):
        if any(value <= 0 for value in values):
            raise ValueError("Mesh node IDs must be positive integers.")
        if len(values) != len(set(values)):
            raise ValueError("Mesh node ID lists must not contain duplicates.")
        return values


class FEARegionSelectionResponse(BaseModel):
    reconstruction_id: str
    msh_sha256: str
    source_stl_sha256: str
    load_node_ids: list[StrictInt]
    support_node_ids: list[StrictInt]
    region_revision: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    mesh_identity_current: bool = True
    solver_enabled: Literal[False] = False
    structural_safety_verified: Literal[False] = False


class FEARegionSelectionHistoryEntry(BaseModel):
    revision: int = Field(ge=1)
    changed_at: datetime
    actor_identity: str | None = None
    previous_selection: FEARegionSelectionResponse | None = None
    new_selection: FEARegionSelectionResponse


class FEARegionSelectionHistoryResponse(BaseModel):
    reconstruction_id: str
    history: list[FEARegionSelectionHistoryEntry]


class FEALoadBoundaryMapping(BaseModel):
    physical_interface_description: str = Field(min_length=5, max_length=500)
    load_type: Literal["force", "pressure", "moment"]
    direction: tuple[float, float, float]
    magnitude: float = Field(gt=0, allow_inf_nan=False)
    units: Literal["N", "kN", "Pa", "kPa", "MPa", "N*m", "N*mm"]

    @field_validator("physical_interface_description", mode="before")
    @classmethod
    def trim_interface_description(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("direction")
    @classmethod
    def normalize_direction(cls, value):
        if any(not (-1_000_000 <= component <= 1_000_000) for component in value):
            raise ValueError("Direction components must be finite and within the supported range.")
        magnitude = sqrt(sum(component * component for component in value))
        if magnitude <= 1e-12:
            raise ValueError("Load direction must be a non-zero vector.")
        return tuple(component / magnitude for component in value)

    @model_validator(mode="after")
    def validate_load_units(self):
        valid_units = {
            "force": {"N", "kN"},
            "pressure": {"Pa", "kPa", "MPa"},
            "moment": {"N*m", "N*mm"},
        }
        if self.units not in valid_units[self.load_type]:
            raise ValueError(f"Units '{self.units}' are invalid for load type '{self.load_type}'.")
        return self


class FEASupportBoundaryMapping(BaseModel):
    physical_interface_description: str = Field(min_length=5, max_length=500)
    support_type: Literal["fixed", "pinned", "roller"]
    constraint_direction: tuple[float, float, float] | None = None

    @field_validator("physical_interface_description", mode="before")
    @classmethod
    def trim_interface_description(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("constraint_direction")
    @classmethod
    def normalize_constraint_direction(cls, value):
        if value is None:
            return value
        if any(not (-1_000_000 <= component <= 1_000_000) for component in value):
            raise ValueError("Constraint direction components must be finite and within the supported range.")
        magnitude = sqrt(sum(component * component for component in value))
        if magnitude <= 1e-12:
            raise ValueError("Constraint direction must be a non-zero vector.")
        return tuple(component / magnitude for component in value)

    @model_validator(mode="after")
    def validate_support_direction(self):
        if (self.support_type == "roller") != (self.constraint_direction is not None):
            raise ValueError("Roller support requires a constraint direction; other support types must omit it.")
        return self


class FEABoundaryMappingRequest(BaseModel):
    expected_region_revision: StrictInt = Field(ge=1)
    expected_mapping_revision: StrictInt = Field(ge=0)
    msh_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_stl_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    load_mapping: FEALoadBoundaryMapping
    support_mapping: FEASupportBoundaryMapping
    confirm_mapping_accuracy: StrictBool

    @model_validator(mode="after")
    def require_mapping_confirmation(self):
        if not self.confirm_mapping_accuracy:
            raise ValueError("Explicit confirmation of the physical boundary mapping is required.")
        return self


class FEABoundaryMappingApprovalRequest(BaseModel):
    expected_region_revision: StrictInt = Field(ge=1)
    expected_mapping_revision: StrictInt = Field(ge=1)
    confirm_independent_review: StrictBool
    approval_note: str = Field(min_length=10, max_length=1000)

    @field_validator("approval_note", mode="before")
    @classmethod
    def trim_approval_note(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_explicit_review_confirmation(self):
        if not self.confirm_independent_review:
            raise ValueError("Explicit engineering review confirmation is required.")
        return self


class FEABoundaryMappingResponse(BaseModel):
    reconstruction_id: str
    msh_sha256: str
    source_stl_sha256: str
    region_revision: int = Field(ge=1)
    mapping_revision: int = Field(ge=1)
    load_mapping: FEALoadBoundaryMapping
    support_mapping: FEASupportBoundaryMapping
    review_status: Literal["PENDING_REVIEW", "APPROVED", "STALE"]
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None = None
    approver_identity: str | None = None
    approval_note: str | None = None
    mesh_identity_current: bool = True
    solver_enabled: Literal[False] = False


class FEABoundaryMappingHistoryEntry(BaseModel):
    mapping_revision: int = Field(ge=1)
    region_revision: int = Field(ge=1)
    action: Literal["SAVED", "APPROVED"]
    changed_at: datetime
    actor_identity: str | None = None
    previous_mapping: FEABoundaryMappingResponse | None = None
    new_mapping: FEABoundaryMappingResponse


class FEABoundaryMappingHistoryResponse(BaseModel):
    reconstruction_id: str
    history: list[FEABoundaryMappingHistoryEntry]


class FEAMeshPreviewResponse(BaseModel):
    """Bounded preview of the exact validated tetrahedral mesh; IDs remain original Gmsh IDs."""

    reconstruction_id: str
    msh_sha256: str
    source_stl_sha256: str
    model_units: str
    node_ids: list[int]
    coordinates: list[list[float]]
    tetrahedra: list[list[int]]
    truncated: Literal[False] = False
    solver_run: Literal[False] = False
    structural_safety_verified: Literal[False] = False
