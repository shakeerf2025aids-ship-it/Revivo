import re
import threading
from pathlib import Path
from uuid import uuid4

from app.agents.reconstruction import ReconstructionAgent
from app.core.config import Settings
from app.core.logging import get_logger
from app.schemas.reconstruction import (
    GeometryMetadataResponse,
    IntermediateCleanupResponse,
    ModelFormat,
    ReconstructionMode,
    ReconstructionResponse,
    SingleViewAssumptions,
    SourceImageReference,
)
from app.services.mesh_service import get_geometry_capabilities
from app.services.multiview_service import cleanup_multiview_intermediates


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

    def _save_job(self, settings: Settings, response: ReconstructionResponse) -> None:
        job_dir = self._job_dir(settings.models_storage_dir, response.reconstruction_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        meta_path = job_dir / "metadata.json"
        with self._lock:
            meta_path.write_text(response.model_dump_json(indent=2), encoding="utf-8")

    def create_queued_job(
        self,
        reconstruction_id: str,
        mode: ReconstructionMode,
        source_images: list[SourceImageReference],
        settings: Settings,
        assumptions: SingleViewAssumptions | None = None,
    ) -> ReconstructionResponse:
        capabilities = get_geometry_capabilities(settings)
        method = (
            "Single-image parameterized visual approximation"
            if mode == "single_image_approx"
            else "COLMAP sparse Structure-from-Motion (SfM) photogrammetry"
        )
        initial = ReconstructionResponse(
            reconstruction_id=reconstruction_id,
            mode=mode,
            status="queued",
            source_image_count=len(source_images),
            reconstruction_method=method,
            source_images=source_images,
            editable_assumptions=assumptions if mode == "single_image_approx" else None,
            capabilities=capabilities,
        )
        self._save_job(settings, initial)
        return initial

    def run_job(
        self,
        reconstruction_id: str,
        mode: ReconstructionMode,
        upload_dir: Path,
        image_paths: list[Path],
        source_images: list[SourceImageReference],
        settings: Settings,
        assumptions: SingleViewAssumptions | None = None,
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
            )
            self._save_job(settings, result)
            return result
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
            self._save_job(settings, failed)
            return failed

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
    ) -> tuple[Path, ModelFormat]:
        job = self.get_job(reconstruction_id, settings)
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

        model_dir = self._job_dir(settings.models_storage_dir, reconstruction_id)
        if job.mode == "single_image_approx":
            candidate_name = f"approx_model.{target_format}"
        elif job.mode == "synthetic_ply_fixture":
            candidate_name = f"synthetic_fixture.{target_format}"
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
            quality_assessment=None,
            confidence_score=None,
            geometry_metadata=geometry_metadata,
            source_images=[],
            known_limitations=[
                "Synthetic PLY test geometry for viewer verification only.",
                "Not generated from any uploaded photograph or COLMAP reconstruction.",
            ],
            processing_errors=[],
            capabilities=get_geometry_capabilities(settings),
            is_synthetic_test_fixture=True,
        )
        self._save_job(settings, response)
        return response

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


reconstruction_manager = ReconstructionManager()
