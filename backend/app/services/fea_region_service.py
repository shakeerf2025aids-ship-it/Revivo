"""Versioned, hash-bound FEA regions and physical boundary-mapping reviews."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings
from app.schemas.fea import (
    FEABoundaryMappingApprovalRequest,
    FEABoundaryMappingHistoryEntry,
    FEABoundaryMappingHistoryResponse,
    FEABoundaryMappingRequest,
    FEABoundaryMappingResponse,
    FEARegionSelectionHistoryEntry,
    FEARegionSelectionHistoryResponse,
    FEARegionSelectionRequest,
    FEARegionSelectionResponse,
)
from app.services.fea_tetrahedral_service import load_persisted_volume_mesh_report
from app.services.reconstruction_manager import ReconstructionJobError, reconstruction_manager

_DB_FILENAME = "fea_region_selection.sqlite3"
_LEGACY_FILENAME = "fea_region_selection.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _datetime(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _database(job_dir: Path) -> sqlite3.Connection:
    database_path = (job_dir / _DB_FILENAME).resolve()
    if database_path.parent != job_dir.resolve():
        raise ReconstructionJobError("FEA region database path escaped reconstruction storage.", status_code=400, code="unsafe_region_database_path")
    connection = sqlite3.connect(database_path, timeout=30, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS region_selection (
            reconstruction_id TEXT PRIMARY KEY,
            msh_sha256 TEXT NOT NULL,
            source_stl_sha256 TEXT NOT NULL,
            region_revision INTEGER NOT NULL,
            load_node_ids_json TEXT NOT NULL,
            support_node_ids_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            actor_identity TEXT
        );
        CREATE TABLE IF NOT EXISTS region_selection_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reconstruction_id TEXT NOT NULL,
            region_revision INTEGER NOT NULL,
            changed_at TEXT NOT NULL,
            actor_identity TEXT,
            previous_selection_json TEXT,
            new_selection_json TEXT NOT NULL,
            UNIQUE(reconstruction_id, region_revision)
        );
        CREATE TABLE IF NOT EXISTS boundary_mapping (
            reconstruction_id TEXT PRIMARY KEY,
            msh_sha256 TEXT NOT NULL,
            source_stl_sha256 TEXT NOT NULL,
            region_revision INTEGER NOT NULL,
            mapping_revision INTEGER NOT NULL,
            load_mapping_json TEXT NOT NULL,
            support_mapping_json TEXT NOT NULL,
            review_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            approved_at TEXT,
            approver_identity TEXT,
            approval_note TEXT
        );
        CREATE TABLE IF NOT EXISTS boundary_mapping_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reconstruction_id TEXT NOT NULL,
            mapping_revision INTEGER NOT NULL,
            region_revision INTEGER NOT NULL,
            action TEXT NOT NULL,
            changed_at TEXT NOT NULL,
            actor_identity TEXT,
            previous_mapping_json TEXT,
            new_mapping_json TEXT NOT NULL,
            UNIQUE(reconstruction_id, mapping_revision)
        );
        """
    )
    return connection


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


def _region_from_row(row: sqlite3.Row, *, identity_current: bool = True) -> FEARegionSelectionResponse:
    return FEARegionSelectionResponse(
        reconstruction_id=row["reconstruction_id"],
        msh_sha256=row["msh_sha256"],
        source_stl_sha256=row["source_stl_sha256"],
        load_node_ids=json.loads(row["load_node_ids_json"]),
        support_node_ids=json.loads(row["support_node_ids_json"]),
        region_revision=row["region_revision"],
        created_at=_datetime(row["created_at"]),
        updated_at=_datetime(row["updated_at"]),
        mesh_identity_current=identity_current,
    )


def _insert_region(
    connection: sqlite3.Connection,
    response: FEARegionSelectionResponse,
    actor_identity: str | None,
) -> None:
    connection.execute(
        """
        INSERT INTO region_selection (
            reconstruction_id, msh_sha256, source_stl_sha256, region_revision,
            load_node_ids_json, support_node_ids_json, created_at, updated_at, actor_identity
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(reconstruction_id) DO UPDATE SET
            msh_sha256=excluded.msh_sha256,
            source_stl_sha256=excluded.source_stl_sha256,
            region_revision=excluded.region_revision,
            load_node_ids_json=excluded.load_node_ids_json,
            support_node_ids_json=excluded.support_node_ids_json,
            updated_at=excluded.updated_at,
            actor_identity=excluded.actor_identity
        """,
        (
            response.reconstruction_id,
            response.msh_sha256,
            response.source_stl_sha256,
            response.region_revision,
            json.dumps(response.load_node_ids),
            json.dumps(response.support_node_ids),
            response.created_at.isoformat(),
            response.updated_at.isoformat(),
            actor_identity,
        ),
    )


def _migrate_legacy_selection(
    connection: sqlite3.Connection,
    reconstruction_id: str,
    job_dir: Path,
) -> None:
    current = connection.execute(
        "SELECT 1 FROM region_selection WHERE reconstruction_id = ?",
        (reconstruction_id,),
    ).fetchone()
    legacy_path = (job_dir / _LEGACY_FILENAME).resolve()
    if current is not None or legacy_path.parent != job_dir or not legacy_path.is_file():
        return
    try:
        data = json.loads(legacy_path.read_text(encoding="utf-8"))
        if data.get("reconstruction_id") != reconstruction_id:
            raise ValueError("Legacy region record belongs to a different reconstruction.")
        request = FEARegionSelectionRequest(
            expected_revision=0,
            msh_sha256=data["msh_sha256"],
            source_stl_sha256=data["source_stl_sha256"],
            load_node_ids=data["load_node_ids"],
            support_node_ids=data["support_node_ids"],
        )
        created_at = datetime.fromtimestamp(legacy_path.stat().st_mtime, timezone.utc)
        response = FEARegionSelectionResponse(
            reconstruction_id=reconstruction_id,
            msh_sha256=request.msh_sha256,
            source_stl_sha256=request.source_stl_sha256,
            load_node_ids=request.load_node_ids,
            support_node_ids=request.support_node_ids,
            region_revision=1,
            created_at=created_at,
            updated_at=created_at,
        )
        _insert_region(connection, response, actor_identity=None)
        connection.execute(
            """
            INSERT INTO region_selection_history (
                reconstruction_id, region_revision, changed_at, actor_identity,
                previous_selection_json, new_selection_json
            ) VALUES (?, ?, ?, NULL, NULL, ?)
            """,
            (reconstruction_id, 1, created_at.isoformat(), response.model_dump_json()),
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReconstructionJobError(
            f"Legacy region selection could not be migrated safely: {str(exc)[:160]}",
            status_code=409,
            code="fea_legacy_region_selection_invalid",
        ) from exc


def _begin(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")


def _current_region_row(
    connection: sqlite3.Connection,
    reconstruction_id: str,
    job_dir: Path,
) -> sqlite3.Row | None:
    _migrate_legacy_selection(connection, reconstruction_id, job_dir)
    return connection.execute(
        "SELECT * FROM region_selection WHERE reconstruction_id = ?",
        (reconstruction_id,),
    ).fetchone()


def _raise_revision_conflict(expected: int, current: int, resource: str = "region") -> None:
    raise ReconstructionJobError(
        f"{resource.title()} revision conflict: expected revision {expected}, current revision is {current}. Reload the current record before saving.",
        status_code=409,
        code=f"fea_{resource}_revision_conflict",
    )


def save_region_selection(
    reconstruction_id: str,
    request: FEARegionSelectionRequest,
    settings: Settings,
    *,
    actor_identity: str | None = None,
) -> FEARegionSelectionResponse:
    report, stl_sha, job_dir, allowed = _load_current_identity(reconstruction_id, settings)
    _validate_selection(request, report, stl_sha, allowed)
    connection = _database(job_dir)
    try:
        _begin(connection)
        old_row = _current_region_row(connection, reconstruction_id, job_dir)
        current_revision = old_row["region_revision"] if old_row is not None else 0
        if request.expected_revision != current_revision:
            _raise_revision_conflict(request.expected_revision, current_revision)

        latest_report, latest_stl_sha, _, latest_allowed = _load_current_identity(reconstruction_id, settings)
        if latest_report.msh_sha256 != report.msh_sha256 or latest_stl_sha != stl_sha:
            raise ReconstructionJobError(
                "Mesh identity changed during region update. Reload readiness and try again.",
                status_code=409,
                code="fea_region_mesh_changed",
            )
        _validate_selection(request, latest_report, latest_stl_sha, latest_allowed)

        now = _utc_now()
        previous = _region_from_row(old_row) if old_row is not None else None
        response = FEARegionSelectionResponse(
            reconstruction_id=reconstruction_id,
            msh_sha256=report.msh_sha256,
            source_stl_sha256=stl_sha,
            load_node_ids=request.load_node_ids,
            support_node_ids=request.support_node_ids,
            region_revision=current_revision + 1,
            created_at=previous.created_at if previous else now,
            updated_at=now,
        )
        _insert_region(connection, response, actor_identity)
        connection.execute(
            """
            INSERT INTO region_selection_history (
                reconstruction_id, region_revision, changed_at, actor_identity,
                previous_selection_json, new_selection_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                reconstruction_id,
                response.region_revision,
                now.isoformat(),
                actor_identity,
                previous.model_dump_json() if previous else None,
                response.model_dump_json(),
            ),
        )
        connection.commit()
        return response
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_region_selection(reconstruction_id: str, settings: Settings) -> FEARegionSelectionResponse | None:
    report, stl_sha, job_dir, allowed = _load_current_identity(reconstruction_id, settings)
    connection = _database(job_dir)
    try:
        _begin(connection)
        row = _current_region_row(connection, reconstruction_id, job_dir)
        if row is None:
            connection.commit()
            return None
        identity_current = row["msh_sha256"] == report.msh_sha256 and row["source_stl_sha256"] == stl_sha
        response = _region_from_row(row, identity_current=identity_current)
        if identity_current:
            _validate_selection(
                FEARegionSelectionRequest(
                    expected_revision=response.region_revision,
                    msh_sha256=response.msh_sha256,
                    source_stl_sha256=response.source_stl_sha256,
                    load_node_ids=response.load_node_ids,
                    support_node_ids=response.support_node_ids,
                ),
                report,
                stl_sha,
                allowed,
            )
        connection.commit()
        return response
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_region_selection_history(
    reconstruction_id: str,
    settings: Settings,
) -> FEARegionSelectionHistoryResponse:
    reconstruction_manager.get_job(reconstruction_id, settings)
    job_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    connection = _database(job_dir)
    try:
        _begin(connection)
        _migrate_legacy_selection(connection, reconstruction_id, job_dir)
        rows = connection.execute(
            "SELECT * FROM region_selection_history WHERE reconstruction_id = ? ORDER BY region_revision",
            (reconstruction_id,),
        ).fetchall()
        history = [
            FEARegionSelectionHistoryEntry(
                revision=row["region_revision"],
                changed_at=_datetime(row["changed_at"]),
                actor_identity=row["actor_identity"],
                previous_selection=(
                    FEARegionSelectionResponse.model_validate_json(row["previous_selection_json"])
                    if row["previous_selection_json"] else None
                ),
                new_selection=FEARegionSelectionResponse.model_validate_json(row["new_selection_json"]),
            )
            for row in rows
        ]
        connection.commit()
        return FEARegionSelectionHistoryResponse(reconstruction_id=reconstruction_id, history=history)
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def _mapping_from_row(
    row: sqlite3.Row,
    *,
    identity_current: bool,
) -> FEABoundaryMappingResponse:
    return FEABoundaryMappingResponse(
        reconstruction_id=row["reconstruction_id"],
        msh_sha256=row["msh_sha256"],
        source_stl_sha256=row["source_stl_sha256"],
        region_revision=row["region_revision"],
        mapping_revision=row["mapping_revision"],
        load_mapping=json.loads(row["load_mapping_json"]),
        support_mapping=json.loads(row["support_mapping_json"]),
        review_status=row["review_status"] if identity_current else "STALE",
        created_at=_datetime(row["created_at"]),
        updated_at=_datetime(row["updated_at"]),
        approved_at=_datetime(row["approved_at"]) if row["approved_at"] else None,
        approver_identity=row["approver_identity"],
        approval_note=row["approval_note"],
        mesh_identity_current=identity_current,
    )


def _insert_mapping(
    connection: sqlite3.Connection,
    response: FEABoundaryMappingResponse,
) -> None:
    connection.execute(
        """
        INSERT INTO boundary_mapping (
            reconstruction_id, msh_sha256, source_stl_sha256, region_revision,
            mapping_revision, load_mapping_json, support_mapping_json, review_status,
            created_at, updated_at, approved_at, approver_identity, approval_note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(reconstruction_id) DO UPDATE SET
            msh_sha256=excluded.msh_sha256,
            source_stl_sha256=excluded.source_stl_sha256,
            region_revision=excluded.region_revision,
            mapping_revision=excluded.mapping_revision,
            load_mapping_json=excluded.load_mapping_json,
            support_mapping_json=excluded.support_mapping_json,
            review_status=excluded.review_status,
            updated_at=excluded.updated_at,
            approved_at=excluded.approved_at,
            approver_identity=excluded.approver_identity,
            approval_note=excluded.approval_note
        """,
        (
            response.reconstruction_id,
            response.msh_sha256,
            response.source_stl_sha256,
            response.region_revision,
            response.mapping_revision,
            response.load_mapping.model_dump_json(),
            response.support_mapping.model_dump_json(),
            response.review_status,
            response.created_at.isoformat(),
            response.updated_at.isoformat(),
            response.approved_at.isoformat() if response.approved_at else None,
            response.approver_identity,
            response.approval_note,
        ),
    )


def _region_for_mapping(
    connection: sqlite3.Connection,
    reconstruction_id: str,
    job_dir: Path,
    expected_revision: int,
    report,
    stl_sha: str,
    allowed_node_ids: set[int],
) -> sqlite3.Row:
    row = _current_region_row(connection, reconstruction_id, job_dir)
    current_revision = row["region_revision"] if row is not None else 0
    if current_revision != expected_revision:
        _raise_revision_conflict(expected_revision, current_revision)
    if row is None:
        raise ReconstructionJobError(
            "Save a current mesh-node selection before creating a physical boundary mapping.",
            status_code=409,
            code="fea_region_selection_required",
        )
    if row["msh_sha256"] != report.msh_sha256 or row["source_stl_sha256"] != stl_sha:
        raise ReconstructionJobError(
            "The selected mesh identity is stale. Refresh and save regions before mapping physical interfaces.",
            status_code=409,
            code="fea_region_selection_stale",
        )
    try:
        _validate_selection(
            FEARegionSelectionRequest(
                expected_revision=row["region_revision"],
                msh_sha256=row["msh_sha256"],
                source_stl_sha256=row["source_stl_sha256"],
                load_node_ids=json.loads(row["load_node_ids_json"]),
                support_node_ids=json.loads(row["support_node_ids_json"]),
            ),
            report,
            stl_sha,
            allowed_node_ids,
        )
    except (ValueError, TypeError) as exc:
        raise ReconstructionJobError(
            f"Saved mesh-node regions failed validation: {str(exc)[:160]}",
            status_code=409,
            code="fea_region_selection_invalid",
        ) from exc
    return row


def save_boundary_mapping(
    reconstruction_id: str,
    request: FEABoundaryMappingRequest,
    settings: Settings,
    *,
    actor_identity: str | None = None,
) -> FEABoundaryMappingResponse:
    report, stl_sha, job_dir, allowed_node_ids = _load_current_identity(reconstruction_id, settings)
    if request.msh_sha256 != report.msh_sha256 or request.source_stl_sha256 != stl_sha:
        raise ReconstructionJobError(
            "Boundary mapping references a stale mesh or source STL identity.",
            status_code=409,
            code="fea_boundary_mapping_mesh_mismatch",
        )
    connection = _database(job_dir)
    try:
        _begin(connection)
        region_row = _region_for_mapping(
            connection, reconstruction_id, job_dir, request.expected_region_revision, report, stl_sha,
            allowed_node_ids,
        )
        old_row = connection.execute(
            "SELECT * FROM boundary_mapping WHERE reconstruction_id = ?",
            (reconstruction_id,),
        ).fetchone()
        current_mapping_revision = old_row["mapping_revision"] if old_row is not None else 0
        if request.expected_mapping_revision != current_mapping_revision:
            _raise_revision_conflict(request.expected_mapping_revision, current_mapping_revision, "mapping")
        now = _utc_now()
        previous = (
            _mapping_from_row(
                old_row,
                identity_current=bool(
                    old_row["region_revision"] == region_row["region_revision"]
                    and old_row["msh_sha256"] == report.msh_sha256
                    and old_row["source_stl_sha256"] == stl_sha
                ),
            )
            if old_row is not None else None
        )
        response = FEABoundaryMappingResponse(
            reconstruction_id=reconstruction_id,
            msh_sha256=report.msh_sha256,
            source_stl_sha256=stl_sha,
            region_revision=region_row["region_revision"],
            mapping_revision=current_mapping_revision + 1,
            load_mapping=request.load_mapping,
            support_mapping=request.support_mapping,
            review_status="PENDING_REVIEW",
            created_at=previous.created_at if previous else now,
            updated_at=now,
        )
        _insert_mapping(connection, response)
        connection.execute(
            """
            INSERT INTO boundary_mapping_history (
                reconstruction_id, mapping_revision, region_revision, action, changed_at,
                actor_identity, previous_mapping_json, new_mapping_json
            ) VALUES (?, ?, ?, 'SAVED', ?, ?, ?, ?)
            """,
            (
                reconstruction_id, response.mapping_revision, response.region_revision,
                now.isoformat(), actor_identity,
                previous.model_dump_json() if previous else None,
                response.model_dump_json(),
            ),
        )
        connection.commit()
        return response
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def approve_boundary_mapping(
    reconstruction_id: str,
    request: FEABoundaryMappingApprovalRequest,
    settings: Settings,
    *,
    actor_identity: str | None = None,
) -> FEABoundaryMappingResponse:
    report, stl_sha, job_dir, allowed_node_ids = _load_current_identity(reconstruction_id, settings)
    connection = _database(job_dir)
    try:
        _begin(connection)
        region_row = _region_for_mapping(
            connection, reconstruction_id, job_dir, request.expected_region_revision, report, stl_sha,
            allowed_node_ids,
        )
        row = connection.execute(
            "SELECT * FROM boundary_mapping WHERE reconstruction_id = ?",
            (reconstruction_id,),
        ).fetchone()
        current_revision = row["mapping_revision"] if row is not None else 0
        if row is None:
            raise ReconstructionJobError(
                "Save the physical load and support mapping before approving it.",
                status_code=409,
                code="fea_boundary_mapping_required",
            )
        if current_revision != request.expected_mapping_revision:
            _raise_revision_conflict(request.expected_mapping_revision, current_revision, "mapping")
        if row["region_revision"] != region_row["region_revision"] or row["msh_sha256"] != report.msh_sha256 or row["source_stl_sha256"] != stl_sha:
            raise ReconstructionJobError(
                "Boundary mapping is stale relative to the selected regions or current mesh.",
                status_code=409,
                code="fea_boundary_mapping_stale",
            )
        if row["review_status"] != "PENDING_REVIEW":
            raise ReconstructionJobError(
                "Only a pending boundary mapping can be approved.",
                status_code=409,
                code="fea_boundary_mapping_not_pending",
            )
        previous = _mapping_from_row(row, identity_current=True)
        now = _utc_now()
        response = previous.model_copy(
            update={
                "mapping_revision": current_revision + 1,
                "review_status": "APPROVED",
                "updated_at": now,
                "approved_at": now,
                "approver_identity": actor_identity,
                "approval_note": request.approval_note,
            }
        )
        _insert_mapping(connection, response)
        connection.execute(
            """
            INSERT INTO boundary_mapping_history (
                reconstruction_id, mapping_revision, region_revision, action, changed_at,
                actor_identity, previous_mapping_json, new_mapping_json
            ) VALUES (?, ?, ?, 'APPROVED', ?, ?, ?, ?)
            """,
            (
                reconstruction_id, response.mapping_revision, response.region_revision,
                now.isoformat(), actor_identity,
                previous.model_dump_json(), response.model_dump_json(),
            ),
        )
        connection.commit()
        return response
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_boundary_mapping(
    reconstruction_id: str,
    settings: Settings,
) -> FEABoundaryMappingResponse | None:
    report, stl_sha, job_dir, _ = _load_current_identity(reconstruction_id, settings)
    connection = _database(job_dir)
    try:
        _begin(connection)
        region = _current_region_row(connection, reconstruction_id, job_dir)
        row = connection.execute(
            "SELECT * FROM boundary_mapping WHERE reconstruction_id = ?",
            (reconstruction_id,),
        ).fetchone()
        if row is None:
            connection.commit()
            return None
        identity_current = bool(
            region is not None
            and row["region_revision"] == region["region_revision"]
            and row["msh_sha256"] == report.msh_sha256
            and row["source_stl_sha256"] == stl_sha
            and region["msh_sha256"] == report.msh_sha256
            and region["source_stl_sha256"] == stl_sha
        )
        response = _mapping_from_row(row, identity_current=identity_current)
        connection.commit()
        return response
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def get_boundary_mapping_history(
    reconstruction_id: str,
    settings: Settings,
) -> FEABoundaryMappingHistoryResponse:
    reconstruction_manager.get_job(reconstruction_id, settings)
    job_dir = reconstruction_manager._job_dir(settings.models_storage_dir, reconstruction_id).resolve()
    connection = _database(job_dir)
    try:
        _begin(connection)
        rows = connection.execute(
            "SELECT * FROM boundary_mapping_history WHERE reconstruction_id = ? ORDER BY mapping_revision",
            (reconstruction_id,),
        ).fetchall()
        history = [
            FEABoundaryMappingHistoryEntry(
                mapping_revision=row["mapping_revision"],
                region_revision=row["region_revision"],
                action=row["action"],
                changed_at=_datetime(row["changed_at"]),
                actor_identity=row["actor_identity"],
                previous_mapping=(
                    FEABoundaryMappingResponse.model_validate_json(row["previous_mapping_json"])
                    if row["previous_mapping_json"] else None
                ),
                new_mapping=FEABoundaryMappingResponse.model_validate_json(row["new_mapping_json"]),
            )
            for row in rows
        ]
        connection.commit()
        return FEABoundaryMappingHistoryResponse(reconstruction_id=reconstruction_id, history=history)
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()
