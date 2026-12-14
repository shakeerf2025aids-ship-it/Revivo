from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.schemas.reconstruction import (
    EngineeringValidationReport,
    GeometryMetadataResponse,
    GeometryValidationRequest,
    IntermediateCleanupResponse,
    ModelFormat,
    MultiViewOptions,
    MultiViewTarget,
    PlyFixtureKind,
    ReconstructionArtifactKind,
    ReconstructionCapabilities,
    ReconstructionMode,
    ReconstructionResponse,
    ScaleCalibrationRequest,
    CadRenderRequest,
    CanonicalBracketSpec,
    SingleViewAssumptions,
    SingleViewProfileType,
    SurfaceMeshMethod,
    SurfaceMeshRequest,
)
from app.services.mesh_service import (
    build_geometry_metadata,
    create_synthetic_ply_fixture,
    get_geometry_capabilities,
)
from app.services.cad_service import (
    build_canonical_bracket_spec,
    write_parameterized_bracket_scad,
)
from app.services.preprocessing_service import preprocess_reconstruction_images
from app.services.reconstruction_manager import ReconstructionJobError, reconstruction_manager
from app.utils.file_validation import FileValidationError


router = APIRouter(prefix="/api/reconstructions", tags=["reconstructions"])

MEDIA_TYPES: dict[ModelFormat, str] = {
    "glb": "model/gltf-binary",
    "stl": "model/stl",
    "ply": "application/octet-stream",
}


@router.get("/capabilities", response_model=ReconstructionCapabilities)
def read_reconstruction_capabilities(
    settings: Settings = Depends(get_settings),
) -> ReconstructionCapabilities:
    return get_geometry_capabilities(settings)


@router.post("/fixtures/ply", response_model=ReconstructionResponse)
def create_ply_test_fixture(
    kind: PlyFixtureKind = Query(default="point_cloud"),
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    """Create a clearly labeled synthetic PLY point-cloud or mesh fixture for viewer testing."""
    ply_bytes, geometry = create_synthetic_ply_fixture(kind)
    metadata = build_geometry_metadata(
        reconstruction_id="fixture-pending",
        geometry=geometry,
        model_format="ply",
        available_formats=["ply"],
        model_units="arbitrary_model_units",
        scale_calibrated=False,
    )
    job = reconstruction_manager.create_synthetic_ply_fixture_job(
        kind=kind,
        ply_bytes=ply_bytes,
        geometry_metadata=metadata,
        settings=settings,
    )
    updated_meta = job.geometry_metadata.model_copy(update={"reconstruction_id": job.reconstruction_id})
    updated_job = job.model_copy(update={"geometry_metadata": updated_meta})
    return reconstruction_manager._save_job(settings, updated_job)


@router.post("", response_model=ReconstructionResponse, status_code=202)
async def create_reconstruction(
    background_tasks: BackgroundTasks,
    mode: ReconstructionMode = Form(default="single_image_approx"),
    images: list[UploadFile] = File(..., description="One JPG/JPEG/PNG image (single-view) or ordered set (multi-view)."),
    profile_type: SingleViewProfileType = Form(default="l_bracket"),
    base_length_units: float = Form(default=1.6),
    flange_height_units: float = Form(default=1.0),
    width_units: float = Form(default=0.9),
    thickness_units: float = Form(default=0.14),
    calibrated_base_length_mm: float | None = Form(default=None),
    multiview_target: MultiViewTarget = Form(default="sparse_only"),
    enable_outlier_filtering: bool = Form(default=True),
    outlier_std_ratio: float = Form(default=2.5),
    downsample_voxel_size: float | None = Form(default=None),
    surface_method: SurfaceMeshMethod = Form(default="auto"),
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    assumptions: SingleViewAssumptions | None = None
    multiview_options: MultiViewOptions | None = None
    if mode == "single_image_approx":
        try:
            assumptions = SingleViewAssumptions(
                profile_type=profile_type,
                base_length_units=base_length_units,
                flange_height_units=flange_height_units,
                width_units=width_units,
                thickness_units=thickness_units,
                calibrated_base_length_mm=calibrated_base_length_mm,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_assumptions",
                    "message": "Assumed single-image dimensions are out of valid bounds.",
                },
            ) from exc
    elif mode == "multi_view_photogrammetry":
        try:
            multiview_options = MultiViewOptions(
                target=multiview_target,
                enable_outlier_filtering=enable_outlier_filtering,
                outlier_std_ratio=outlier_std_ratio,
                downsample_voxel_size=downsample_voxel_size,
                surface_method=surface_method,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "invalid_multiview_options",
                    "message": "Multi-view dense/meshing options are out of valid bounds.",
                },
            ) from exc

    reconstruction_id = reconstruction_manager.new_job_id()
    try:
        upload_dir, preprocessed_views = await preprocess_reconstruction_images(
            upload_files=images,
            mode=mode,
            reconstruction_id=reconstruction_id,
            settings=settings,
        )
    except FileValidationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    source_images = [view.source_ref for view in preprocessed_views]
    image_paths = [view.image_path for view in preprocessed_views]

    queued = reconstruction_manager.create_queued_job(
        reconstruction_id=reconstruction_id,
        mode=mode,
        source_images=source_images,
        settings=settings,
        assumptions=assumptions,
        multiview_options=multiview_options,
    )

    background_tasks.add_task(
        reconstruction_manager.run_job,
        reconstruction_id=reconstruction_id,
        mode=mode,
        upload_dir=upload_dir,
        image_paths=image_paths,
        source_images=source_images,
        settings=settings,
        assumptions=assumptions,
        multiview_options=multiview_options,
    )
    return queued


@router.get("/{reconstruction_id}", response_model=ReconstructionResponse)
def get_reconstruction_status(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    try:
        return reconstruction_manager.get_job(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/{reconstruction_id}/cad-source")
def download_parameterized_cad_source(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Download editable OpenSCAD concept source for a completed single-image bracket job."""
    try:
        job = reconstruction_manager.get_job(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    if job.status != "completed":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "reconstruction_not_completed",
                "message": "CAD source is available only after reconstruction has completed.",
            },
        )
    if job.mode != "single_image_approx" or job.editable_assumptions is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "cad_assumptions_unavailable",
                "message": "This reconstruction does not contain editable single-image bracket assumptions.",
            },
        )

    job_dir = (settings.models_storage_dir.resolve() / job.reconstruction_id).resolve()
    if job_dir.parent != settings.models_storage_dir.resolve():
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_reconstruction_id", "message": "Invalid reconstruction ID path."},
        )
    output_path = (job_dir / "revivo_parametric_bracket.scad").resolve()
    if output_path.parent != job_dir:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_output_path", "message": "Invalid CAD output path."},
        )
    try:
        cad_path = write_parameterized_bracket_scad(
            job.editable_assumptions,
            output_path,
            apply_calibration=job.editable_assumptions.calibrated_base_length_mm is not None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_cad_assumptions", "message": str(exc)},
        ) from exc

    return FileResponse(
        path=cad_path,
        media_type="application/x-openscad",
        filename=f"revivo_bracket_{reconstruction_id[:8]}.scad",
    )


@router.post("/cad-spec", response_model=CanonicalBracketSpec)
def compute_canonical_cad_spec(
    assumptions: SingleViewAssumptions,
    apply_calibration: bool = False,
) -> CanonicalBracketSpec:
    """Compute the single canonical L-bracket specification shared by OpenSCAD and the 3D viewer."""
    try:
        return build_canonical_bracket_spec(
            assumptions,
            apply_calibration=bool(apply_calibration and assumptions.calibrated_base_length_mm is not None),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_cad_assumptions", "message": str(exc)},
        ) from exc


@router.post("/{reconstruction_id}/cad-render", response_model=ReconstructionResponse)
def render_parameterized_cad(
    reconstruction_id: str,
    payload: CadRenderRequest | None = None,
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    """Render parametric OpenSCAD source to STL via OpenSCAD CLI and validate geometry via Trimesh."""
    try:
        return reconstruction_manager.render_cad_for_job(
            reconstruction_id=reconstruction_id,
            request=payload or CadRenderRequest(),
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/{reconstruction_id}/cad-stl")
def download_rendered_cad_stl(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """Download the OpenSCAD-rendered STL geometry for a completed reconstruction."""
    try:
        stl_path = reconstruction_manager.resolve_cad_stl_file(
            reconstruction_id=reconstruction_id,
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    return FileResponse(
        path=stl_path,
        media_type="model/stl",
        filename=f"revivo_bracket_{reconstruction_id[:8]}.stl",
    )


@router.get("/{reconstruction_id}/geometry", response_model=GeometryMetadataResponse)
def get_reconstruction_geometry(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> GeometryMetadataResponse:
    try:
        return reconstruction_manager.get_geometry_metadata(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/{reconstruction_id}/model")
def download_reconstruction_model(
    reconstruction_id: str,
    format: ModelFormat | None = Query(default=None),
    artifact: ReconstructionArtifactKind | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    try:
        file_path, resolved_format = reconstruction_manager.resolve_model_file(
            reconstruction_id=reconstruction_id,
            requested_format=format,
            settings=settings,
            requested_artifact=artifact,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    return FileResponse(
        path=file_path,
        media_type=MEDIA_TYPES[resolved_format],
        filename=f"rivivo_{reconstruction_id[:8]}.{resolved_format}",
    )


@router.post("/{reconstruction_id}/surface-mesh", response_model=ReconstructionResponse)
async def generate_reconstruction_surface_mesh(
    reconstruction_id: str,
    request: SurfaceMeshRequest,
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    try:
        return await run_in_threadpool(
            reconstruction_manager.generate_surface_mesh_for_job,
            reconstruction_id=reconstruction_id,
            request=request,
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/{reconstruction_id}/calibrate", response_model=ReconstructionResponse)
async def calibrate_reconstruction(
    reconstruction_id: str,
    request: ScaleCalibrationRequest,
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    try:
        return await run_in_threadpool(
            reconstruction_manager.calibrate_job,
            reconstruction_id=reconstruction_id,
            request=request,
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/{reconstruction_id}/validate", response_model=ReconstructionResponse)
async def validate_reconstruction(
    reconstruction_id: str,
    request: GeometryValidationRequest,
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    try:
        return await run_in_threadpool(
            reconstruction_manager.validate_job,
            reconstruction_id=reconstruction_id,
            request=request,
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/{reconstruction_id}/validation-report", response_model=EngineeringValidationReport)
def get_validation_report(
    reconstruction_id: str,
    download: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        report = reconstruction_manager.get_validation_report(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    if download:
        return Response(
            content=report.model_dump_json(indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="rivivo_validation_{reconstruction_id[:8]}.json"'
            },
        )
    return report


@router.get("/{reconstruction_id}/validation-report.pdf")
async def download_validation_report_pdf(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        pdf_bytes = await run_in_threadpool(
            reconstruction_manager.generate_validation_pdf,
            reconstruction_id=reconstruction_id,
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="rivivo_validation_{reconstruction_id[:8]}.pdf"'
        },
    )


@router.patch("/{reconstruction_id}/assumptions", response_model=ReconstructionResponse)
async def update_reconstruction_assumptions(
    reconstruction_id: str,
    assumptions: SingleViewAssumptions,
    settings: Settings = Depends(get_settings),
) -> ReconstructionResponse:
    try:
        return await run_in_threadpool(
            reconstruction_manager.update_single_view_assumptions,
            reconstruction_id=reconstruction_id,
            assumptions=assumptions,
            settings=settings,
        )
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.delete("/{reconstruction_id}/intermediates", response_model=IntermediateCleanupResponse)
def cleanup_reconstruction_intermediates(
    reconstruction_id: str,
    settings: Settings = Depends(get_settings),
) -> IntermediateCleanupResponse:
    try:
        return reconstruction_manager.cleanup_intermediates(reconstruction_id, settings)
    except ReconstructionJobError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
