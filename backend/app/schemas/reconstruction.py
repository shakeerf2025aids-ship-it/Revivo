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
PlyFixtureKind = Literal["point_cloud", "mesh", "dense_point_cloud"]
MultiViewTarget = Literal["sparse_only", "dense_point_cloud", "dense_and_mesh"]
SurfaceMeshMethod = Literal["auto", "scipy_alpha_shape", "colmap_poisson"]
ReconstructionArtifactKind = Literal[
    "approx_mesh",
    "sparse_point_cloud",
    "dense_point_cloud_raw",
    "dense_point_cloud_filtered",
    "surface_mesh",
    "calibrated_model",
    "synthetic_fixture",
]
CalibrationAxis = Literal["bbox_max_extent", "bbox_x", "bbox_y", "bbox_z"]
CalibrationUnits = Literal["millimeters", "meters"]


class SingleViewAssumptions(BaseModel):
    """User-editable assumed proportions in arbitrary model units unless calibrated."""

    profile_type: SingleViewProfileType = "l_bracket"
    base_length_units: float = Field(default=1.6, gt=0.1, le=20.0)
    flange_height_units: float = Field(default=1.0, gt=0.1, le=20.0)
    width_units: float = Field(default=0.9, gt=0.1, le=20.0)
    thickness_units: float = Field(default=0.14, gt=0.02, le=5.0)
    mount_hole_diameter_units: float = Field(default=0.12, gt=0.02, le=2.0)
    mount_hole_edge_offset_units: float = Field(default=0.22, gt=0.02, le=5.0)
    calibrated_base_length_mm: float | None = Field(default=None, gt=1.0, le=5000.0)


class MultiViewOptions(BaseModel):
    """Execution options for multi-view sparse, dense, and surface-mesh pipelines."""

    target: MultiViewTarget = "sparse_only"
    enable_outlier_filtering: bool = True
    outlier_std_ratio: float = Field(default=2.5, ge=0.5, le=10.0)
    downsample_voxel_size: float | None = Field(default=None, gt=0.0, le=10.0)
    surface_method: SurfaceMeshMethod = "auto"


class SurfaceMeshRequest(BaseModel):
    """Request parameters for filtering and meshing an existing point cloud reconstruction."""

    enable_outlier_filtering: bool = True
    outlier_std_ratio: float = Field(default=2.5, ge=0.5, le=10.0)
    downsample_voxel_size: float | None = Field(default=None, gt=0.0, le=10.0)
    surface_method: SurfaceMeshMethod = "scipy_alpha_shape"


class ScaleCalibrationRequest(BaseModel):
    """User-supplied physical reference measurement to calibrate arbitrary model units."""

    reference_length: float = Field(..., gt=0.0, le=100000.0)
    units: CalibrationUnits = "millimeters"
    axis: CalibrationAxis = "bbox_max_extent"
    notes: str | None = Field(default=None, max_length=240)


class ScaleCalibrationRecord(BaseModel):
    calibrated: bool = True
    reference_value: float = Field(..., gt=0.0)
    reference_units: CalibrationUnits = "millimeters"
    reference_axis: CalibrationAxis = "bbox_max_extent"
    uncalibrated_span: float = Field(..., gt=0.0)
    scale_factor: float = Field(..., gt=0.0)
    method: str
    provenance: Literal["user_provided"] = "user_provided"
    applied_to_artifact: str
    calibrated_dimensions: list[float] = Field(..., min_length=3, max_length=3)
    notes: str | None = None


class ReconstructionQualityReport(BaseModel):
    data_origin: Literal["real_photogrammetry", "single_image_approximation", "synthetic_test_fixture"]
    is_real_photogrammetry: bool = False
    input_image_count: int = Field(default=0, ge=0)
    registered_image_count: int | None = Field(default=None, ge=0)
    sparse_point_count: int | None = Field(default=None, ge=0)
    dense_point_count: int | None = Field(default=None, ge=0)
    surface_mesh_vertex_count: int | None = Field(default=None, ge=0)
    surface_mesh_face_count: int | None = Field(default=None, ge=0)
    connected_components: int | None = Field(default=None, ge=0)
    valid_normals: bool | None = None
    watertight: bool | None = None
    scale_calibrated: bool = False
    warnings: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)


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


class ProcessingStageRecord(BaseModel):
    stage: str = Field(..., min_length=1)
    status: Literal["completed", "failed", "skipped"]
    duration_seconds: float | None = Field(default=None, ge=0.0)
    exit_code: int | None = None
    command_excerpt: str | None = None
    error: str | None = None


class ArtifactSummary(BaseModel):
    artifact_kind: ReconstructionArtifactKind
    label: str
    geometry_type: Literal["point_cloud", "triangle_mesh"]
    model_format: ModelFormat
    available_formats: list[ModelFormat] = Field(default_factory=list)
    download_url: str
    vertex_count: int | None = Field(default=None, ge=0)
    face_count: int | None = Field(default=None, ge=0)
    point_count: int | None = Field(default=None, ge=0)
    bounding_box: BoundingBox3D | None = None
    model_units: ModelUnits = "arbitrary_model_units"
    scale_calibration_status: ScaleCalibrationStatus = "uncalibrated"
    is_source_preserved: bool = False
    notes: list[str] = Field(default_factory=list)


class PointCloudProcessingReport(BaseModel):
    raw_point_count: int = Field(..., ge=0)
    valid_point_count: int = Field(..., ge=0)
    removed_invalid_points: int = Field(default=0, ge=0)
    removed_outlier_points: int = Field(default=0, ge=0)
    downsampled_point_count: int = Field(..., ge=0)
    filter_method: str
    downsample_voxel_size: float | None = Field(default=None, gt=0.0)
    source_preserved: bool = True


class SurfaceMeshReport(BaseModel):
    method: str
    attempted: bool = True
    succeeded: bool = False
    vertex_count: int | None = Field(default=None, ge=0)
    face_count: int | None = Field(default=None, ge=0)
    valid_normals: bool = False
    consistent_winding: bool = False
    connected_components: int | None = Field(default=None, ge=0)
    is_watertight: bool = False
    is_valid_volume: bool = False
    processing_time_seconds: float | None = Field(default=None, ge=0.0)
    failure_reason: str | None = None
    limitations: list[str] = Field(default_factory=list)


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
    scipy_surface_meshing_available: bool = True
    colmap_available: bool
    colmap_executable_configured: str | None = None
    colmap_version: str | None = None
    colmap_error: str | None = None
    colmap_cpu_only_default: bool = True
    cuda_available: bool = False
    cuda_device_name: str | None = None
    colmap_dense_stereo_supported: bool = False
    colmap_dense_stereo_reason: str | None = None
    colmap_commands_verified: list[str] = Field(default_factory=list)
    openscad_available: bool = False
    openscad_executable_configured: str | None = None
    openscad_version: str | None = None
    openscad_error: str | None = None
    openscad_install_hint: str | None = None
    supported_export_formats: list[ModelFormat] = Field(default_factory=list)
    supported_surface_methods: list[SurfaceMeshMethod] = Field(default_factory=list)


CadCheckStatus = Literal["PASS", "WARNING", "FAILED", "NOT_AVAILABLE"]


class CanonicalBracketSpec(BaseModel):
    profile_type: Literal["l_bracket"] = "l_bracket"
    base_length: float
    flange_height: float
    width: float
    thickness: float
    hole_diameter: float
    hole_edge_offset: float
    base_hole_centers: list[list[float]]
    upright_hole_center: list[float]
    expected_bounding_box: list[float]
    expected_volume: float
    expected_surface_area: float
    expected_hole_count: int = 3
    units: ModelUnits = "arbitrary_model_units"
    scale_factor: float = 1.0
    scale_calibrated: bool = False
    spec_warnings: list[str] = Field(default_factory=list)


class CadAxisDeviation(BaseModel):
    axis: Literal["X (Base Length)", "Y (Flange Height)", "Z (Width)"]
    expected_value: float
    actual_value: float
    absolute_deviation: float
    percentage_deviation: float
    within_tolerance: bool
    units: ModelUnits = "arbitrary_model_units"


class CadHoleMeasurement(BaseModel):
    hole_name: str
    expected_center: list[float]
    expected_diameter: float
    measured_diameter: float | None = None
    clear_through: bool
    within_tolerance: bool


class CadRenderRequest(BaseModel):
    apply_calibration: bool | None = None
    dimension_tolerance: float = Field(default=0.05, gt=0.0001, le=50.0)


class CadValidationReport(BaseModel):
    openscad_available: bool
    openscad_version: str | None = None
    openscad_install_hint: str | None = None
    rendering_status: CadCheckStatus
    stl_export_status: CadCheckStatus
    geometry_validation_status: CadCheckStatus
    rendering_time_seconds: float | None = None
    command_exit_code: int | None = None
    command_stdout_excerpt: str | None = None
    command_stderr_excerpt: str | None = None
    scad_download_url: str | None = None
    stl_download_url: str | None = None
    stl_size_bytes: int | None = None
    units: ModelUnits = "arbitrary_model_units"
    scale_calibrated: bool = False
    dimension_tolerance: float = 0.05
    expected_bounding_box: list[float] = Field(default_factory=list)
    actual_bounding_box: list[float] = Field(default_factory=list)
    dimension_deviations: list[CadAxisDeviation] = Field(default_factory=list)
    vertex_count: int | None = None
    face_count: int | None = None
    surface_area: float | None = None
    expected_surface_area: float | None = None
    volume: float | None = None
    expected_volume: float | None = None
    watertight: bool | None = None
    valid_volume: bool | None = None
    degenerate_face_count: int | None = None
    connected_components: int | None = None
    normals_consistent: bool | None = None
    euler_number: int | None = None
    measured_hole_genus: int | None = None
    hole_measurements: list[CadHoleMeasurement] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    manufacturing_ready: Literal[False] = False
    structural_safety_verified: Literal[False] = False


class IntermediateCleanupResponse(BaseModel):
    reconstruction_id: str
    intermediate_artifacts_retained: bool
    removed_paths: list[str] = Field(default_factory=list)


ValidationCheckStatus = Literal["passed", "warning", "failed", "not_applicable", "skipped"]


class ValidationCheckResult(BaseModel):
    check_id: str
    name: str
    status: ValidationCheckStatus
    details: str
    metric_value: str | int | float | bool | None = None


class DimensionalMeasurementInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    axis: CalibrationAxis = "bbox_max_extent"
    measured_value: float = Field(..., gt=0.0, le=100000.0)
    units: CalibrationUnits = "millimeters"
    tolerance_percent: float = Field(default=5.0, gt=0.0, le=100.0)


class DimensionalComparisonEntry(BaseModel):
    name: str
    axis: CalibrationAxis
    model_value: float
    model_units: ModelUnits
    model_value_provenance: Literal["user_provided", "estimated", "calculated", "assumed"]
    measured_value: float
    measured_units: CalibrationUnits
    measured_provenance: Literal["measured"] = "measured"
    absolute_deviation: float | None = None
    percentage_deviation: float | None = None
    deviation_provenance: Literal["calculated"] = "calculated"
    tolerance_percent: float
    status: Literal[
        "within_tolerance",
        "deviation_exceeds_tolerance",
        "uncalibrated_model",
    ]
    note: str


class GeometryValidationRequest(BaseModel):
    artifact_kind: ReconstructionArtifactKind | None = None
    measurements: list[DimensionalMeasurementInput] = Field(default_factory=list)


class GeometryStatisticsSummary(BaseModel):
    geometry_type: Literal["triangle_mesh", "point_cloud"]
    vertex_count: int = Field(..., ge=0)
    face_count: int = Field(default=0, ge=0)
    point_count: int | None = Field(default=None, ge=0)
    degenerate_face_count: int = Field(default=0, ge=0)
    duplicate_vertex_count: int = Field(default=0, ge=0)
    duplicate_face_count: int = Field(default=0, ge=0)
    connected_components: int | None = Field(default=None, ge=0)
    valid_normals: bool | None = None
    consistent_winding: bool | None = None
    is_watertight: bool | None = None
    is_valid_volume: bool | None = None
    self_intersection_count: int | None = Field(default=None, ge=0)
    bounding_box: BoundingBox3D | None = None
    model_units: ModelUnits = "arbitrary_model_units"
    surface_area: float | None = None
    volume: float | None = None


class EngineeringValidationReport(BaseModel):
    report_id: str
    generated_at_utc: str
    reconstruction_id: str
    artifact_kind: ReconstructionArtifactKind
    data_origin: Literal["real_photogrammetry", "single_image_approximation", "synthetic_test_fixture"]
    is_synthetic_test_fixture: bool = False
    overall_status: Literal["passed", "passed_with_warnings", "failed", "incomplete"]
    ready_for_cad_stage: bool = False
    manufacturing_ready: Literal[False] = False
    structural_safety_verified: Literal[False] = False
    calibration_status: ScaleCalibrationStatus = "uncalibrated"
    model_units: ModelUnits = "arbitrary_model_units"
    scale_calibration_record: ScaleCalibrationRecord | None = None
    geometry_stats: GeometryStatisticsSummary | None = None
    checks: list[ValidationCheckResult] = Field(default_factory=list)
    dimensional_comparisons: list[DimensionalComparisonEntry] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    unverified_properties: list[str] = Field(default_factory=list)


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
    reconstruction_stage: Literal[
        "single_image_approx",
        "sparse_point_cloud",
        "dense_point_cloud",
        "surface_mesh",
        "synthetic_fixture",
    ] = "sparse_point_cloud"
    quality_assessment: str | None = None
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    geometry_metadata: GeometryMetadataResponse | None = None
    source_images: list[SourceImageReference] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    processing_errors: list[str] = Field(default_factory=list)
    colmap_diagnostics: list[str] = Field(default_factory=list)
    stages: list[ProcessingStageRecord] = Field(default_factory=list)
    artifacts: list[ArtifactSummary] = Field(default_factory=list)
    point_cloud_report: PointCloudProcessingReport | None = None
    surface_mesh_report: SurfaceMeshReport | None = None
    scale_calibration_record: ScaleCalibrationRecord | None = None
    quality_report: ReconstructionQualityReport | None = None
    validation_report: EngineeringValidationReport | None = None
    cad_geometry_spec: CanonicalBracketSpec | None = None
    cad_report: CadValidationReport | None = None
    intermediate_artifacts_retained: bool = False
    editable_assumptions: SingleViewAssumptions | None = None
    capabilities: ReconstructionCapabilities | None = None
    is_synthetic_test_fixture: bool = False
    manufacturing_ready: Literal[False] = False
    is_parametric_cad: Literal[False] = False
    structural_safety_verified: Literal[False] = False
