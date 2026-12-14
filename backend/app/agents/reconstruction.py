from pathlib import Path

from app.core.config import Settings
from app.schemas.reconstruction import (
    ArtifactSummary,
    MultiViewOptions,
    ReconstructionMode,
    ReconstructionResponse,
    SingleViewAssumptions,
    SourceImageReference,
)
from app.services.cad_service import build_canonical_bracket_spec
from app.services.mesh_service import GeometryProcessingError, get_geometry_capabilities
from app.services.multiview_service import MultiViewReconstructionError, run_multiview_reconstruction
from app.services.single_view_service import run_single_image_reconstruction


class ReconstructionAgent:
    """Coordinates single-image visual approximation or multi-view COLMAP reconstruction."""

    def execute(
        self,
        reconstruction_id: str,
        mode: ReconstructionMode,
        upload_dir: Path,
        image_paths: list[Path],
        source_images: list[SourceImageReference],
        output_dir: Path,
        settings: Settings,
        assumptions: SingleViewAssumptions | None = None,
        multiview_options: MultiViewOptions | None = None,
    ) -> ReconstructionResponse:
        capabilities = get_geometry_capabilities(settings)

        if mode == "single_image_approx":
            try:
                result = run_single_image_reconstruction(
                    reconstruction_id=reconstruction_id,
                    view_image_path=image_paths[0],
                    source_ref=source_images[0],
                    output_dir=output_dir,
                    assumptions=assumptions,
                )
            except GeometryProcessingError as exc:
                return ReconstructionResponse(
                    reconstruction_id=reconstruction_id,
                    mode=mode,
                    status="failed",
                    reconstruction_method="Single-image parameterized visual approximation",
                    reconstruction_stage="single_image_approx",
                    source_images=source_images,
                    processing_errors=[exc.message],
                    editable_assumptions=assumptions,
                    capabilities=capabilities,
                )

            approx_artifact = ArtifactSummary(
                artifact_kind="approx_mesh",
                label="Single-Image Approximate Mesh",
                geometry_type="triangle_mesh",
                model_format=result.model_format,
                available_formats=result.available_formats,
                download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=approx_mesh&format={result.model_format}",
                vertex_count=result.geometry_metadata.vertex_count,
                face_count=result.geometry_metadata.face_count,
                point_count=result.geometry_metadata.point_count,
                bounding_box=result.geometry_metadata.bounding_box,
                model_units=result.geometry_metadata.model_units,
                scale_calibration_status=result.geometry_metadata.scale_calibration_status,
                is_source_preserved=False,
            )

            capabilities = get_geometry_capabilities(settings)
            cad_spec = (
                build_canonical_bracket_spec(
                    result.assumptions,
                    apply_calibration=result.assumptions.calibrated_base_length_mm is not None,
                )
                if result.assumptions.profile_type == "l_bracket"
                else None
            )
            return ReconstructionResponse(
                reconstruction_id=reconstruction_id,
                mode=mode,
                status="completed",
                model_file_url=f"/api/reconstructions/{reconstruction_id}/model?format={result.model_format}",
                model_format=result.model_format,
                available_formats=result.available_formats,
                vertex_count=result.geometry_metadata.vertex_count,
                face_count=result.geometry_metadata.face_count,
                point_count=result.geometry_metadata.point_count,
                source_image_count=len(source_images),
                bounding_box=result.geometry_metadata.bounding_box,
                model_units=result.geometry_metadata.model_units,
                scale_calibration_status=result.geometry_metadata.scale_calibration_status,
                reconstruction_method=result.reconstruction_method,
                reconstruction_stage="single_image_approx",
                quality_assessment=None,
                confidence_score=None,
                geometry_metadata=result.geometry_metadata,
                source_images=source_images,
                known_limitations=result.known_limitations,
                processing_errors=[],
                artifacts=[approx_artifact],
                editable_assumptions=result.assumptions,
                cad_geometry_spec=cad_spec,
                cad_report=None,
                capabilities=capabilities,
            )

        # Mode B: multi-view photogrammetry (COLMAP sparse -> optional dense -> optional surface mesh)
        active_mv = multiview_options or MultiViewOptions()
        try:
            mv_result = run_multiview_reconstruction(
                reconstruction_id=reconstruction_id,
                image_dir=upload_dir,
                output_dir=output_dir,
                settings=settings,
                options=active_mv,
            )
        except MultiViewReconstructionError as exc:
            return ReconstructionResponse(
                reconstruction_id=reconstruction_id,
                mode=mode,
                status="failed",
                source_image_count=len(source_images),
                registered_image_count=exc.registered_image_count,
                reconstruction_method="COLMAP multi-view photogrammetry",
                reconstruction_stage=(
                    "dense_point_cloud"
                    if active_mv.target == "dense_point_cloud"
                    else "surface_mesh"
                    if active_mv.target == "dense_and_mesh"
                    else "sparse_point_cloud"
                ),
                source_images=source_images,
                known_limitations=[
                    "Multi-view photogrammetry requires COLMAP installed and operational on the backend host and overlapping textured views."
                ],
                processing_errors=[exc.message],
                colmap_diagnostics=exc.diagnostics,
                stages=exc.stages,
                artifacts=exc.artifacts,
                point_cloud_report=exc.point_cloud_report,
                surface_mesh_report=exc.surface_mesh_report,
                intermediate_artifacts_retained=(output_dir.resolve() / "colmap_work").exists(),
                capabilities=capabilities,
            )
        except GeometryProcessingError as exc:
            return ReconstructionResponse(
                reconstruction_id=reconstruction_id,
                mode=mode,
                status="failed",
                source_image_count=len(source_images),
                reconstruction_method="COLMAP multi-view photogrammetry",
                source_images=source_images,
                known_limitations=[
                    "Multi-view photogrammetry requires COLMAP installed and operational on the backend host and overlapping textured views."
                ],
                processing_errors=[exc.message],
                intermediate_artifacts_retained=(output_dir.resolve() / "colmap_work").exists(),
                capabilities=capabilities,
            )

        return ReconstructionResponse(
            reconstruction_id=reconstruction_id,
            mode=mode,
            status="completed",
            model_file_url=f"/api/reconstructions/{reconstruction_id}/model?format={mv_result.model_format}",
            model_format=mv_result.model_format,
            available_formats=mv_result.available_formats,
            vertex_count=mv_result.geometry_metadata.vertex_count,
            face_count=mv_result.geometry_metadata.face_count,
            point_count=mv_result.geometry_metadata.point_count,
            source_image_count=mv_result.source_image_count,
            registered_image_count=mv_result.registered_image_count,
            bounding_box=mv_result.geometry_metadata.bounding_box,
            model_units=mv_result.geometry_metadata.model_units,
            scale_calibration_status=mv_result.geometry_metadata.scale_calibration_status,
            reconstruction_method=mv_result.reconstruction_method,
            reconstruction_stage=mv_result.reconstruction_stage,
            quality_assessment=mv_result.quality_assessment,
            confidence_score=mv_result.confidence_score,
            geometry_metadata=mv_result.geometry_metadata,
            source_images=source_images,
            known_limitations=mv_result.known_limitations,
            processing_errors=[],
            colmap_diagnostics=mv_result.colmap_diagnostics,
            stages=mv_result.stages,
            artifacts=mv_result.artifacts,
            point_cloud_report=mv_result.point_cloud_report,
            surface_mesh_report=mv_result.surface_mesh_report,
            intermediate_artifacts_retained=mv_result.intermediate_artifacts_retained,
            capabilities=capabilities,
        )
