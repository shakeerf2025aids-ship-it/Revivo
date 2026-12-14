from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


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
    analysis_supported: Literal[False] = False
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


from typing import Literal

from pydantic import BaseModel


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


class FEATetrahedralMeshResponse(BaseModel):
    status: Literal["GENERATED", "NOT_READY", "NOT_AVAILABLE"]
    reconstruction_id: str
    mesher: Literal["gmsh"] = "gmsh"
    mesher_version: str | None = None
    mesh_file: str | None = None
    node_count: int = 0
    tetrahedron_count: int = 0
    inverted_or_degenerate_count: int = 0
    minimum_signed_volume_edge_ratio: float | None = None
    mean_signed_volume_edge_ratio: float | None = None
    model_units: str
    source_scale_calibrated: bool
    blockers: list[str]
    warnings: list[str]
    solver_run: Literal[False] = False
    structural_safety_verified: Literal[False] = False
    manufacturing_ready: Literal[False] = False
