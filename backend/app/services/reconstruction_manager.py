import re
import threading
import time
from pathlib import Path
from uuid import uuid4

from app.agents.reconstruction import ReconstructionAgent
from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.reconstruction import (
    ArtifactSummary,
    CadRenderRequest,
    CadValidationReport,
    EngineeringValidationReport,
    GeometryMetadataResponse,
    GeometryValidationRequest,
    IntermediateCleanupResponse,
    MeshCleanupReport,
    ModelFormat,
    MultiViewOptions,
    ProcessingStageRecord,
    ReconstructionArtifactKind,
    ReconstructionMode,
    ReconstructionResponse,
    ScaleCalibrationRequest,
    SingleViewAssumptions,
    SourceImageReference,
    SurfaceMeshRequest,
)
from app.services.cad_service import (
    build_canonical_bracket_spec,
    render_and_validate_parametric_cad,
)
from app.services.calibration_service import (
    build_reconstruction_quality_report,
    calibrate_reconstruction_geometry,
)
from app.services.geometry_validation_service import validate_reconstruction_geometry
from app.services.report_service import generate_validation_pdf_bytes
from app.services.mesh_service import (
    GeometryProcessingError,
    build_geometry_metadata,
    export_mesh,
    get_geometry_capabilities,
    load_raw_point_cloud,
    probe_colmap_executable,
)
from app.services.multiview_service import cleanup_multiview_intermediates
from app.services.point_cloud_service import (
    filter_and_downsample_point_cloud,
    save_point_cloud_ply,
)
from app.services.surface_mesh_service import (
    SurfaceReconstructionError,
    reconstruct_surface_alpha_shape,
    reconstruct_surface_colmap_poisson,
)


logger = get_logger(__name__)

VALID_JOB_ID_RE = re.compile(r"^[a-f0-9]{12,32}$")


class ReconstructionJobError(Exception):
    """Raised for invalid job IDs, missing jobs, or invalid state transitions."""

    def __init__(self, message: str, status_code: int = 404, code: str = "reconstruction_not_found") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class ReconstructionManager:
    """Thread-safe job coordinator for asynchronous 3D reconstruction workflows."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._agent = ReconstructionAgent()

    @staticmethod
    def new_job_id() -> str:
        return uuid4().hex

    @staticmethod
    def validate_job_id(reconstruction_id: str) -> str:
        if not VALID_JOB_ID_RE.match(reconstruction_id):
            raise ReconstructionJobError(
                "Invalid reconstruction identifier.",
                status_code=400,
                code="invalid_reconstruction_id",
            )
        return reconstruction_id

    @staticmethod
    def _job_dir(base_dir: Path, reconstruction_id: str) -> Path:
        ReconstructionManager.validate_job_id(reconstruction_id)
        resolved_base = base_dir.resolve()
        resolved_base.mkdir(parents=True, exist_ok=True)
        target = (resolved_base / reconstruction_id).resolve()
        if target.parent != resolved_base:
            raise ReconstructionJobError("Unsafe reconstruction directory.", status_code=400, code="unsafe_path")
        return target

    def _metadata_path(self, settings: Settings, reconstruction_id: str) -> Path:
        return self._job_dir(settings.models_storage_dir, reconstruction_id) / "metadata.json"

    def _save_job(self, settings: Settings, response: ReconstructionResponse) -> ReconstructionResponse:
        enriched = response.model_copy(
            update={"quality_report": build_reconstruction_quality_report(response)}
        )
        job_dir = self._job_dir(settings.models_storage_dir, enriched.reconstruction_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        meta_path = job_dir / "metadata.json"
        with self._lock:
            meta_path.write_text(enriched.model_dump_json(indent=2), encoding="utf-8")
        return enriched

    def create_queued_job(
        self,
        reconstruction_id: str,
        mode: ReconstructionMode,
        source_images: list[SourceImageReference],
        settings: Settings,
        assumptions: SingleViewAssumptions | None = None,
        multiview_options: MultiViewOptions | None = None,
    ) -> ReconstructionResponse:
        capabilities = get_geometry_capabilities(settings)
        if mode == "single_image_approx":
            method = "Single-image parameterized visual approximation"
            stage = "single_image_approx"
        else:
            active_mv = multiview_options or MultiViewOptions()
            if active_mv.target == "dense_and_mesh":
                method = "COLMAP sparse + dense MVS + surface mesh generation"
                stage = "surface_mesh"
            elif active_mv.target == "dense_point_cloud":
                method = "COLMAP sparse SfM + dense MVS stereo fusion"
                stage = "dense_point_cloud"
            else:
                method = "COLMAP sparse Structure-from-Motion (SfM) photogrammetry"
                stage = "sparse_point_cloud"
        initial = ReconstructionResponse(
            reconstruction_id=reconstruction_id,
            mode=mode,
            status="queued",
            source_image_count=len(source_images),
            reconstruction_method=method,
            reconstruction_stage=stage,
            source_images=source_images,
            editable_assumptions=assumptions if mode == "single_image_approx" else None,
            capabilities=capabilities,
        )
        return self._save_job(settings, initial)

    def run_job(
        self,
        reconstruction_id: str,
        mode: ReconstructionMode,
        upload_dir: Path,
        image_paths: list[Path],
        source_images: list[SourceImageReference],
        settings: Settings,
        assumptions: SingleViewAssumptions | None = None,
        multiview_options: MultiViewOptions | None = None,
    ) -> ReconstructionResponse:
        try:
            current = self.get_job(reconstruction_id, settings)
            self._save_job(settings, current.model_copy(update={"status": "processing"}))

            output_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
            output_dir.mkdir(parents=True, exist_ok=True)

            result = self._agent.execute(
                reconstruction_id=reconstruction_id,
                mode=mode,
                upload_dir=upload_dir,
                image_paths=image_paths,
                source_images=source_images,
                output_dir=output_dir,
                settings=settings,
                assumptions=assumptions,
                multiview_options=multiview_options,
            )
            return self._save_job(settings, result)
        except Exception as exc:
            logger.exception("Reconstruction job %s failed unexpectedly.", reconstruction_id)
            failed = ReconstructionResponse(
                reconstruction_id=reconstruction_id,
                mode=mode,
                status="failed",
                reconstruction_method="3D reconstruction pipeline",
                source_images=source_images,
                processing_errors=[f"Unexpected reconstruction error: {exc}"],
                editable_assumptions=assumptions if mode == "single_image_approx" else None,
                capabilities=get_geometry_capabilities(settings),
            )
            return self._save_job(settings, failed)

    def get_job(self, reconstruction_id: str, settings: Settings) -> ReconstructionResponse:
        meta_path = self._metadata_path(settings, reconstruction_id)
        if not meta_path.is_file():
            raise ReconstructionJobError(
                f"Reconstruction '{reconstruction_id}' was not found.",
                status_code=404,
                code="reconstruction_not_found",
            )
        with self._lock:
            raw = meta_path.read_text(encoding="utf-8")
        return ReconstructionResponse.model_validate_json(raw)

    def get_geometry_metadata(self, reconstruction_id: str, settings: Settings) -> GeometryMetadataResponse:
        job = self.get_job(reconstruction_id, settings)
        if job.status in ("queued", "processing"):
            raise ReconstructionJobError(
                f"Reconstruction '{reconstruction_id}' is still {job.status}.",
                status_code=409,
                code="reconstruction_in_progress",
            )
        if job.status == "failed" or job.geometry_metadata is None:
            raise ReconstructionJobError(
                job.processing_errors[0] if job.processing_errors else "Geometry metadata is unavailable.",
                status_code=422,
                code="geometry_unavailable",
            )
        return job.geometry_metadata

    def resolve_model_file(
        self,
        reconstruction_id: str,
        requested_format: ModelFormat | None,
        settings: Settings,
        requested_artifact: ReconstructionArtifactKind | None = None,
    ) -> tuple[Path, ModelFormat]:
        job = self.get_job(reconstruction_id, settings)
        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)

        artifact_prefixes: dict[ReconstructionArtifactKind, str] = {
            "approx_mesh": "approx_model",
            "sparse_point_cloud": "sparse_point_cloud",
            "dense_point_cloud_raw": "dense_point_cloud",
            "dense_point_cloud_filtered": "dense_filtered",
            "surface_mesh": "surface_mesh",
            "calibrated_model": "calibrated_model",
            "synthetic_fixture": "synthetic_fixture",
        }

        if requested_artifact is not None:
            matching = next((a for a in job.artifacts if a.artifact_kind == requested_artifact), None)
            if matching is None:
                raise ReconstructionJobError(
                    f"Artifact '{requested_artifact}' is not available for reconstruction '{reconstruction_id}'.",
                    status_code=404,
                    code="artifact_not_available",
                )
            target_format = requested_format or matching.model_format
            if target_format not in matching.available_formats:
                raise ReconstructionJobError(
                    f"Format '{requested_format}' is not available for artifact '{requested_artifact}'.",
                    status_code=404,
                    code="format_not_available",
                )
            candidate_name = f"{artifact_prefixes[requested_artifact]}.{target_format}"
        else:
            if job.status != "completed":
                raise ReconstructionJobError(
                    f"Model file is unavailable because reconstruction status is '{job.status}'.",
                    status_code=409,
                    code="model_not_ready",
                )

            target_format = requested_format or job.model_format
            if not target_format or target_format not in job.available_formats:
                raise ReconstructionJobError(
                    f"Format '{requested_format}' is not available for reconstruction '{reconstruction_id}'.",
                    status_code=404,
                    code="format_not_available",
                )

            if (
                job.scale_calibration_record
                and job.scale_calibration_record.calibrated
                and (model_dir / f"calibrated_model.{target_format}").is_file()
            ):
                candidate_name = f"calibrated_model.{target_format}"
            elif job.mode == "single_image_approx":
                candidate_name = f"approx_model.{target_format}"
            elif job.mode == "synthetic_ply_fixture":
                if job.surface_mesh_report and job.surface_mesh_report.succeeded and target_format in ("glb", "stl"):
                    candidate_name = f"surface_mesh.{target_format}"
                elif job.reconstruction_stage == "surface_mesh" and (model_dir / f"surface_mesh.{target_format}").is_file():
                    candidate_name = f"surface_mesh.{target_format}"
                else:
                    candidate_name = f"synthetic_fixture.{target_format}"
            elif job.reconstruction_stage == "surface_mesh":
                candidate_name = f"surface_mesh.{target_format}"
            elif job.reconstruction_stage == "dense_point_cloud":
                candidate_name = f"dense_filtered.{target_format}"
            else:
                candidate_name = f"sparse_point_cloud.{target_format}"

        candidate = (model_dir / candidate_name).resolve()
        if candidate.parent != model_dir or not candidate.is_file():
            raise ReconstructionJobError(
                "Generated model artifact could not be located on disk.",
                status_code=404,
                code="model_file_missing",
            )
        return candidate, target_format

    def create_synthetic_ply_fixture_job(
        self,
        kind: str,
        ply_bytes: bytes,
        geometry_metadata: GeometryMetadataResponse,
        settings: Settings,
    ) -> ReconstructionResponse:
        reconstruction_id = self.new_job_id()
        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        model_dir.mkdir(parents=True, exist_ok=True)
        target = (model_dir / "synthetic_fixture.ply").resolve()
        if target.parent != model_dir:
            raise ReconstructionJobError("Unsafe fixture output path.", status_code=400, code="unsafe_path")
        target.write_bytes(ply_bytes)

        fixture_artifact = ArtifactSummary(
            artifact_kind="synthetic_fixture",
            label=f"Synthetic PLY Fixture ({kind})",
            geometry_type="triangle_mesh" if (geometry_metadata.face_count or 0) > 0 else "point_cloud",
            model_format="ply",
            available_formats=["ply"],
            download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=synthetic_fixture&format=ply",
            vertex_count=geometry_metadata.vertex_count,
            face_count=geometry_metadata.face_count,
            point_count=geometry_metadata.point_count,
            bounding_box=geometry_metadata.bounding_box,
            model_units="arbitrary_model_units",
            scale_calibration_status="uncalibrated",
            is_source_preserved=True,
            notes=["Synthetic test fixture preserved unmodified; NOT reconstructed product geometry."],
        )

        response = ReconstructionResponse(
            reconstruction_id=reconstruction_id,
            mode="synthetic_ply_fixture",
            status="completed",
            model_file_url=f"/api/reconstructions/{reconstruction_id}/model?format=ply",
            model_format="ply",
            available_formats=["ply"],
            vertex_count=geometry_metadata.vertex_count,
            face_count=geometry_metadata.face_count,
            point_count=geometry_metadata.point_count,
            bounding_box=geometry_metadata.bounding_box,
            model_units="arbitrary_model_units",
            scale_calibration_status="uncalibrated",
            reconstruction_method=f"Synthetic PLY test fixture ({kind}); NOT reconstructed product geometry",
            reconstruction_stage="synthetic_fixture",
            quality_assessment=None,
            confidence_score=None,
            geometry_metadata=geometry_metadata,
            source_images=[],
            known_limitations=[
                "Synthetic PLY test geometry for viewer verification only.",
                "Not generated from any uploaded photograph or COLMAP reconstruction.",
            ],
            processing_errors=[],
            artifacts=[fixture_artifact],
            capabilities=get_geometry_capabilities(settings),
            is_synthetic_test_fixture=True,
        )
        return self._save_job(settings, response)

    def update_single_view_assumptions(
        self,
        reconstruction_id: str,
        assumptions: SingleViewAssumptions,
        settings: Settings,
    ) -> ReconstructionResponse:
        job = self.get_job(reconstruction_id, settings)
        if job.mode != "single_image_approx":
            raise ReconstructionJobError(
                "Editable geometry assumptions apply only to single-image approximate reconstructions.",
                status_code=400,
                code="unsupported_mode_for_assumptions",
            )

        upload_dir = self._job_dir(settings.uploads_storage_dir, reconstruction_id)
        image_paths = sorted(upload_dir.glob("view_*.png"))
        if not image_paths:
            raise ReconstructionJobError(
                "Source view image for this reconstruction is no longer available.",
                status_code=404,
                code="source_image_missing",
            )

        return self.run_job(
            reconstruction_id=reconstruction_id,
            mode="single_image_approx",
            upload_dir=upload_dir,
            image_paths=image_paths,
            source_images=job.source_images,
            settings=settings,
            assumptions=assumptions,
        )

    def cleanup_intermediates(
        self,
        reconstruction_id: str,
        settings: Settings,
    ) -> IntermediateCleanupResponse:
        job = self.get_job(reconstruction_id, settings)
        output_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        removed = cleanup_multiview_intermediates(output_dir)
        updated = job.model_copy(update={"intermediate_artifacts_retained": False})
        self._save_job(settings, updated)
        return IntermediateCleanupResponse(
            reconstruction_id=reconstruction_id,
            intermediate_artifacts_retained=False,
            removed_paths=removed,
        )

    def generate_surface_mesh_for_job(
        self,
        reconstruction_id: str,
        request: SurfaceMeshRequest,
        settings: Settings,
    ) -> ReconstructionResponse:
        job = self.get_job(reconstruction_id, settings)
        if job.status != "completed":
            raise ReconstructionJobError(
                f"Point-cloud meshing requires a completed job (current status: '{job.status}').",
                status_code=409,
                code="job_not_completed",
            )

        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        candidate_sources = [
            model_dir / "dense_point_cloud.ply",
            model_dir / "sparse_point_cloud.ply",
            model_dir / "synthetic_fixture.ply",
        ]
        source_ply = next((path for path in candidate_sources if path.is_file()), None)
        if source_ply is None:
            raise ReconstructionJobError(
                "No source PLY point cloud exists for this reconstruction.",
                status_code=404,
                code="source_point_cloud_missing",
            )

        stages = [
            s
            for s in job.stages
            if s.stage not in ("point_cloud_filtering", "surface_mesh_generation")
        ]
        artifacts = [
            a
            for a in job.artifacts
            if a.artifact_kind not in ("dense_point_cloud_filtered", "surface_mesh", "calibrated_model")
        ]

        filter_started = time.perf_counter()
        try:
            raw_cloud = load_raw_point_cloud(source_ply)
            filtered_cloud, pc_report = filter_and_downsample_point_cloud(
                raw_cloud,
                remove_outliers=request.enable_outlier_filtering,
                outlier_std_ratio=request.outlier_std_ratio,
                voxel_size=request.downsample_voxel_size,
            )
            filtered_ply = save_point_cloud_ply(filtered_cloud, model_dir / "dense_filtered.ply")
        except GeometryProcessingError as exc:
            stages.append(
                ProcessingStageRecord(
                    stage="point_cloud_filtering",
                    status="failed",
                    duration_seconds=round(time.perf_counter() - filter_started, 4),
                    error=exc.message,
                )
            )
            failed_job = job.model_copy(update={"stages": stages})
            self._save_job(settings, failed_job)
            raise ReconstructionJobError(exc.message, status_code=exc.status_code, code=exc.code) from exc

        stages.append(
            ProcessingStageRecord(
                stage="point_cloud_filtering",
                status="completed",
                duration_seconds=round(time.perf_counter() - filter_started, 4),
                command_excerpt=pc_report.filter_method,
            )
        )
        filtered_meta = build_geometry_metadata(
            reconstruction_id=reconstruction_id,
            geometry=filtered_cloud,
            model_format="ply",
            available_formats=["ply"],
            model_units=job.model_units,
            scale_calibrated=job.scale_calibration_status == "calibrated",
        )
        artifacts.append(
            ArtifactSummary(
                artifact_kind="dense_point_cloud_filtered",
                label="Filtered Point Cloud (Derived)",
                geometry_type="point_cloud",
                model_format="ply",
                available_formats=["ply"],
                download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=dense_point_cloud_filtered&format=ply",
                vertex_count=filtered_meta.vertex_count,
                face_count=0,
                point_count=filtered_meta.point_count,
                bounding_box=filtered_meta.bounding_box,
                model_units=job.model_units,
                scale_calibration_status=job.scale_calibration_status,
                is_source_preserved=False,
                notes=[
                    f"Derived via {pc_report.filter_method}; original {source_ply.name} preserved untouched."
                ],
            )
        )

        try:
            if request.surface_method == "colmap_poisson":
                probe = probe_colmap_executable(settings)
                if not probe.operational or not probe.resolved_path:
                    raise SurfaceReconstructionError(
                        probe.error or "COLMAP is not operational on the host for poisson_mesher.",
                        code="colmap_unavailable",
                    )
                poisson_ply = model_dir / "meshed_poisson.ply"
                surface_mesh, surface_report, stage_info = reconstruct_surface_colmap_poisson(
                    colmap_executable=probe.resolved_path,
                    input_ply_path=filtered_ply,
                    output_ply_path=poisson_ply,
                    work_dir=model_dir,
                    timeout_seconds=settings.colmap_timeout_seconds,
                )
                stages.append(
                    ProcessingStageRecord(
                        stage="surface_mesh_generation",
                        status="completed",
                        duration_seconds=float(stage_info["duration_seconds"]),
                        exit_code=int(stage_info["exit_code"]),
                        command_excerpt=stage_info["command_excerpt"],
                    )
                )
            else:
                surface_mesh, surface_report = reconstruct_surface_alpha_shape(filtered_cloud)
                stages.append(
                    ProcessingStageRecord(
                        stage="surface_mesh_generation",
                        status="completed",
                        duration_seconds=surface_report.processing_time_seconds,
                        command_excerpt=surface_report.method,
                    )
                )

            export_mesh(surface_mesh, model_dir, base_name="surface_mesh", formats=("glb", "stl", "ply"))
        except (SurfaceReconstructionError, GeometryProcessingError) as exc:
            failed_report = getattr(exc, "report", None)
            stages.append(
                ProcessingStageRecord(
                    stage="surface_mesh_generation",
                    status="failed",
                    duration_seconds=failed_report.processing_time_seconds if failed_report else None,
                    error=exc.message,
                )
            )
            updated_fail = job.model_copy(
                update={
                    "stages": stages,
                    "artifacts": artifacts,
                    "point_cloud_report": pc_report,
                    "surface_mesh_report": failed_report,
                }
            )
            self._save_job(settings, updated_fail)
            raise ReconstructionJobError(exc.message, status_code=422, code=exc.code) from exc

        mesh_cleanup = MeshCleanupReport(
            removed_duplicate_faces=0,
            removed_degenerate_faces=0,
            merged_vertices=0,
            is_watertight=surface_report.is_watertight,
            is_valid_volume=surface_report.is_valid_volume,
        )
        surface_meta = build_geometry_metadata(
            reconstruction_id=reconstruction_id,
            geometry=surface_mesh,
            model_format="glb",
            available_formats=["glb", "stl", "ply"],
            model_units="arbitrary_model_units",
            scale_calibrated=False,
            cleanup_report=mesh_cleanup,
        )
        artifacts.append(
            ArtifactSummary(
                artifact_kind="surface_mesh",
                label=f"Surface Mesh ({surface_report.method})",
                geometry_type="triangle_mesh",
                model_format="glb",
                available_formats=["glb", "stl", "ply"],
                download_url=f"/api/reconstructions/{reconstruction_id}/model?artifact=surface_mesh&format=glb",
                vertex_count=surface_meta.vertex_count,
                face_count=surface_meta.face_count,
                point_count=None,
                bounding_box=surface_meta.bounding_box,
                model_units="arbitrary_model_units",
                scale_calibration_status="uncalibrated",
                is_source_preserved=False,
                notes=[
                    f"Watertight: {surface_report.is_watertight} · Components: {surface_report.connected_components}"
                ],
            )
        )

        prefix = "Synthetic fixture surface mesh via " if job.is_synthetic_test_fixture else "Multi-view point cloud + "
        updated_job = job.model_copy(
            update={
                "model_file_url": f"/api/reconstructions/{reconstruction_id}/model?artifact=surface_mesh&format=glb",
                "model_format": "glb",
                "available_formats": ["glb", "stl", "ply"],
                "vertex_count": surface_meta.vertex_count,
                "face_count": surface_meta.face_count,
                "point_count": pc_report.downsampled_point_count,
                "bounding_box": surface_meta.bounding_box,
                "model_units": "arbitrary_model_units",
                "scale_calibration_status": "uncalibrated",
                "scale_calibration_record": None,
                "reconstruction_method": f"{prefix}{surface_report.method}",
                "reconstruction_stage": "surface_mesh",
                "geometry_metadata": surface_meta,
                "stages": stages,
                "artifacts": artifacts,
                "point_cloud_report": pc_report,
                "surface_mesh_report": surface_report,
                "validation_report": None,
                "known_limitations": list(
                    dict.fromkeys([*(job.known_limitations or []), *surface_report.limitations])
                ),
            }
        )
        return self._save_job(settings, updated_job)

    def calibrate_job(
        self,
        reconstruction_id: str,
        request: ScaleCalibrationRequest,
        settings: Settings,
    ) -> ReconstructionResponse:
        job = self.get_job(reconstruction_id, settings)
        if job.status != "completed":
            raise ReconstructionJobError(
                f"Scale calibration requires a completed reconstruction (current status: '{job.status}').",
                status_code=409,
                code="job_not_completed",
            )
        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        try:
            calibrated = calibrate_reconstruction_geometry(
                job=job,
                request=request,
                model_dir=model_dir,
            )
        except GeometryProcessingError as exc:
            raise ReconstructionJobError(exc.message, status_code=exc.status_code, code=exc.code) from exc
        for stale_fea in (
            model_dir / "fea_volume_mesh.msh",
            model_dir / "fea_volume_mesh.geo",
            model_dir / "fea_volume_mesh_report.json",
            model_dir / "fea_solve_result.json",
        ):
            stale_fea.unlink(missing_ok=True)
        cad_spec = (
            build_canonical_bracket_spec(
                calibrated.editable_assumptions,
                apply_calibration=calibrated.editable_assumptions.calibrated_base_length_mm is not None,
            )
            if calibrated.editable_assumptions and calibrated.editable_assumptions.profile_type == "l_bracket"
            else calibrated.cad_geometry_spec
        )
        return self._save_job(
            settings,
            calibrated.model_copy(
                update={
                    "validation_report": None,
                    "cad_report": None,
                    "cad_geometry_spec": cad_spec,
                }
            ),
        )

    def validate_job(
        self,
        reconstruction_id: str,
        request: GeometryValidationRequest,
        settings: Settings,
    ) -> ReconstructionResponse:
        job = self.get_job(reconstruction_id, settings)
        if job.status != "completed":
            raise ReconstructionJobError(
                f"Geometry validation requires a completed reconstruction (current status: '{job.status}').",
                status_code=409,
                code="job_not_completed",
            )
        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        try:
            report = validate_reconstruction_geometry(
                job=job,
                model_dir=model_dir,
                artifact_kind=request.artifact_kind,
                measurements=request.measurements,
            )
        except GeometryProcessingError as exc:
            raise ReconstructionJobError(exc.message, status_code=exc.status_code, code=exc.code) from exc

        report_path = (model_dir / "validation_report.json").resolve()
        if report_path.parent == model_dir:
            with self._lock:
                report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

        updated = job.model_copy(update={"validation_report": report})
        return self._save_job(settings, updated)

    def get_validation_report(
        self,
        reconstruction_id: str,
        settings: Settings,
    ) -> EngineeringValidationReport:
        job = self.get_job(reconstruction_id, settings)
        if job.validation_report is None:
            raise ReconstructionJobError(
                "No geometry validation report has been generated for this reconstruction yet.",
                status_code=404,
                code="validation_report_not_found",
            )
        return job.validation_report

    def generate_validation_pdf(
        self,
        reconstruction_id: str,
        settings: Settings,
    ) -> bytes:
        report = self.get_validation_report(reconstruction_id, settings)
        return generate_validation_pdf_bytes(report)

    def render_cad_for_job(
        self,
        reconstruction_id: str,
        request: CadRenderRequest,
        settings: Settings,
    ) -> ReconstructionResponse:
        job = self.get_job(reconstruction_id, settings)
        if job.status != "completed":
            raise ReconstructionJobError(
                f"CAD rendering requires a completed reconstruction (current status: '{job.status}').",
                status_code=409,
                code="job_not_completed",
            )
        if job.editable_assumptions is None or job.editable_assumptions.profile_type != "l_bracket":
            raise ReconstructionJobError(
                "Parametric OpenSCAD rendering is currently implemented only for completed L-bracket concepts.",
                status_code=422,
                code="cad_assumptions_unavailable",
            )

        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        for stale_fea in (
            model_dir / "fea_volume_mesh.msh",
            model_dir / "fea_volume_mesh.geo",
            model_dir / "fea_volume_mesh_report.json",
            model_dir / "fea_solve_result.json",
        ):
            stale_fea.unlink(missing_ok=True)
        try:
            has_calibration = job.editable_assumptions.calibrated_base_length_mm is not None
            apply_cal = bool(
                request.apply_calibration
                if request.apply_calibration is not None
                else has_calibration
            )
            if apply_cal and not has_calibration:
                raise ReconstructionJobError(
                    "Cannot apply physical calibration to CAD render because no calibrated base length is set.",
                    status_code=422,
                    code="calibration_not_set",
                )
            spec = build_canonical_bracket_spec(
                job.editable_assumptions,
                apply_calibration=apply_cal,
            )
            report = render_and_validate_parametric_cad(
                reconstruction_id=reconstruction_id,
                assumptions=job.editable_assumptions,
                job_dir=model_dir,
                settings=settings,
                apply_calibration=apply_cal,
                dimension_tolerance=request.dimension_tolerance,
            )
        except ValueError as exc:
            raise ReconstructionJobError(
                str(exc),
                status_code=422,
                code="invalid_cad_assumptions",
            ) from exc

        updated = job.model_copy(
            update={
                "cad_geometry_spec": spec,
                "cad_report": report,
            }
        )
        return self._save_job(settings, updated)

    def resolve_cad_stl_file(
        self,
        reconstruction_id: str,
        settings: Settings,
    ) -> Path:
        job = self.get_job(reconstruction_id, settings)
        if job.cad_report is None:
            raise ReconstructionJobError(
                "No rendered OpenSCAD STL exists yet for this reconstruction. Run CAD rendering first.",
                status_code=404,
                code="cad_stl_not_rendered",
            )
        if job.cad_report.stl_export_status != "PASS":
            raise ReconstructionJobError(
                "OpenSCAD STL export did not succeed for the latest CAD render.",
                status_code=409,
                code="cad_stl_export_unavailable",
            )

        job_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        stl_path = (job_dir / "revivo_parametric_bracket.stl").resolve()
        if stl_path.parent != job_dir or not stl_path.is_file():
            raise ReconstructionJobError(
                "Rendered CAD STL file was not found inside the reconstruction storage directory.",
                status_code=404,
                code="cad_stl_missing",
            )
        return stl_path


reconstruction_manager = ReconstructionManager()
