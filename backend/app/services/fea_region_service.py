"""Explicit, hash-bound FEA load/support node-region selection persistence."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from threading import RLock

from app.core.config import Settings
from app.schemas.fea import FEARegionSelectionRequest, FEARegionSelectionResponse
from app.services.fea_tetrahedral_service import load_persisted_volume_mesh_report
from app.services.reconstruction_manager import ReconstructionJobError, reconstruction_manager

_FILENAME = "fea_region_selection.json"
_LOCK = RLock()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_current_identity(reconstruction_id: str, settings: Settings):
    report = load_persisted_volume_mesh_report(reconstruction_id, settings)
    if report is None or report.status != "VALIDATED" or not report.validation_passed:
        raise ReconstructionJobError(
            "A hash-verified VALIDATED tetrahedral mesh and node identity manifest are required.",
            status_code=409,
            code="fea_mesh_identity_unavailable",
        )
    job = reconstruction_manager.get_job(reconstruction_id, settings)
    if job.cad_report is None or job.cad_report.stl_export_status != "PASS":
        raise ReconstructionJobError(
            "A successfully rendered source CAD STL is required.",
            status_code=409,
            code="fea_source_stl_unavailable",
        )
    stl_path = reconstruction_manager.resolve_cad_stl_file(reconstruction_id, settings).resolve()
    job_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    if stl_path.parent != job_dir:
        raise ReconstructionJobError("Source STL path is outside the reconstruction directory.", status_code=400, code="unsafe_stl_path")
    stl_sha = _sha256(stl_path)
    if report.source_stl_sha256 != stl_sha:
        raise ReconstructionJobError(
            "The source CAD STL changed after the tetrahedral mesh was generated. Regenerate and validate the mesh.",
            status_code=409,
            code="fea_mesh_source_stale",
        )
    manifest = (job_dir / (report.mesh_node_ids_file or "fea_volume_mesh_node_ids.json")).resolve()
    if manifest.parent != job_dir or not manifest.is_file():
        raise ReconstructionJobError("Verified mesh node identity manifest is missing.", status_code=409, code="fea_node_manifest_missing")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if _sha256(manifest) != report.mesh_node_ids_sha256 or data.get("msh_sha256") != report.msh_sha256:
            raise ValueError("Manifest digest or mesh identity mismatch.")
        node_ids = data["node_ids"]
        if (
            not isinstance(node_ids, list)
            or len(node_ids) != report.node_count
            or any(not isinstance(node_id, int) or isinstance(node_id, bool) or node_id <= 0 for node_id in node_ids)
            or len(set(node_ids)) != len(node_ids)
        ):
            raise ValueError("Invalid node identity manifest.")
        allowed = set(node_ids)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReconstructionJobError(f"Mesh node identity manifest failed validation: {str(exc)[:160]}", status_code=409, code="fea_node_manifest_invalid") from exc
    return report, stl_sha, job_dir, allowed


def _validate_selection(request: FEARegionSelectionRequest, report, stl_sha: str, allowed: set[int]) -> None:
    if request.msh_sha256 != report.msh_sha256:
        raise ReconstructionJobError("Selection references a different MSH2 mesh. Refresh the mesh before selecting regions.", status_code=409, code="fea_selection_mesh_mismatch")
    if request.source_stl_sha256 != stl_sha:
        raise ReconstructionJobError("Selection references a different source CAD STL.", status_code=409, code="fea_selection_source_mismatch")
    load, support = set(request.load_node_ids), set(request.support_node_ids)
    unknown = (load | support) - allowed
    if unknown:
        raise ReconstructionJobError(f"Selection contains {len(unknown)} node ID(s) not present in the current mesh.", status_code=422, code="fea_selection_unknown_nodes")
    overlap = load & support
    if overlap:
        raise ReconstructionJobError(f"Load and support regions overlap at {len(overlap)} node(s).", status_code=422, code="fea_selection_overlap")


def save_region_selection(reconstruction_id: str, request: FEARegionSelectionRequest, settings: Settings) -> FEARegionSelectionResponse:
    report, stl_sha, job_dir, allowed = _load_current_identity(reconstruction_id, settings)
    _validate_selection(request, report, stl_sha, allowed)
    response = FEARegionSelectionResponse(
        reconstruction_id=reconstruction_id,
        msh_sha256=report.msh_sha256,
        source_stl_sha256=stl_sha,
        load_node_ids=request.load_node_ids,
        support_node_ids=request.support_node_ids,
    )
    target = (job_dir / _FILENAME).resolve()
    if target.parent != job_dir:
        raise ReconstructionJobError("Region selection path escaped reconstruction storage.", status_code=400, code="unsafe_selection_path")
    with _LOCK:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=job_dir,
                prefix=f".{_FILENAME}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                handle.write(response.model_dump_json(indent=2))
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return response


def get_region_selection(reconstruction_id: str, settings: Settings) -> FEARegionSelectionResponse | None:
    report, stl_sha, job_dir, allowed = _load_current_identity(reconstruction_id, settings)
    target = (job_dir / _FILENAME).resolve()
    if target.parent != job_dir or not target.is_file():
        return None
    try:
        stored = FEARegionSelectionResponse.model_validate_json(target.read_text(encoding="utf-8"))
        request = FEARegionSelectionRequest(
            msh_sha256=stored.msh_sha256,
            source_stl_sha256=stored.source_stl_sha256,
            load_node_ids=stored.load_node_ids,
            support_node_ids=stored.support_node_ids,
        )
        _validate_selection(request, report, stl_sha, allowed)
        return stored
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ReconstructionJobError(f"Persisted region selection is stale or invalid: {str(exc)[:160]}", status_code=409, code="fea_region_selection_stale") from exc
