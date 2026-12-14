import hashlib
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError

from app.core.config import Settings
from app.schemas.fea import (
    FEABoundaryMappingApprovalRequest,
    FEABoundaryMappingRequest,
    FEABoundaryMappingResponse,
    FEARegionSelectionRequest,
)
from app.services.fea_region_service import (
    approve_boundary_mapping,
    get_boundary_mapping,
    get_boundary_mapping_history,
    save_boundary_mapping,
    save_region_selection,
)
from app.services.reconstruction_manager import ReconstructionJobError


class FEABoundaryMappingServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reconstruction_id = "f" * 32
        self.job_dir = self.root / self.reconstruction_id
        self.job_dir.mkdir()
        self.stl = self.job_dir / "revivo_parametric_bracket.stl"
        self.stl.write_bytes(b"mapping test STL")
        self.msh_sha = "a" * 64
        self.report = SimpleNamespace(
            status="VALIDATED",
            validation_passed=True,
            msh_sha256=self.msh_sha,
            source_stl_sha256=hashlib.sha256(self.stl.read_bytes()).hexdigest(),
            mesh_node_ids_file="fea_volume_mesh_node_ids.json",
            mesh_node_ids_sha256=None,
            node_count=4,
        )
        self.manifest = self.job_dir / self.report.mesh_node_ids_file
        self.manifest.write_text(json.dumps({
            "format_version": 1,
            "msh_sha256": self.msh_sha,
            "node_ids": [10, 30, 50, 90],
        }))
        self.report.mesh_node_ids_sha256 = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.settings = Settings(models_storage_dir=self.root)
        self.job = SimpleNamespace(cad_report=SimpleNamespace(stl_export_status="PASS"))
        patches = (
            patch("app.services.fea_region_service.load_persisted_volume_mesh_report", return_value=self.report),
            patch("app.services.fea_region_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_region_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl),
            patch("app.services.fea_region_service.reconstruction_manager._job_dir", return_value=self.job_dir),
        )
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def _save_region(self):
        return save_region_selection(
            self.reconstruction_id,
            FEARegionSelectionRequest(
                expected_revision=0,
                msh_sha256=self.msh_sha,
                source_stl_sha256=self.report.source_stl_sha256,
                load_node_ids=[50],
                support_node_ids=[10, 30],
            ),
            self.settings,
        )

    def _mapping_request(self, **overrides):
        payload = {
            "expected_region_revision": 1,
            "expected_mapping_revision": 0,
            "msh_sha256": self.msh_sha,
            "source_stl_sha256": self.report.source_stl_sha256,
            "load_mapping": {
                "physical_interface_description": "Top plate force application interface",
                "load_type": "force",
                "direction": [0, -2, 0],
                "magnitude": 500,
                "units": "N",
            },
            "support_mapping": {
                "physical_interface_description": "Base mounting bolt interfaces",
                "support_type": "fixed",
            },
            "confirm_mapping_accuracy": True,
        }
        payload.update(overrides)
        return FEABoundaryMappingRequest(**payload)

    def test_saves_versioned_pending_mapping_separate_from_node_selection(self):
        region = self._save_region()
        mapping = save_boundary_mapping(
            self.reconstruction_id, self._mapping_request(), self.settings
        )
        self.assertEqual(mapping.region_revision, region.region_revision)
        self.assertEqual(mapping.mapping_revision, 1)
        self.assertEqual(mapping.review_status, "PENDING_REVIEW")
        self.assertEqual(mapping.load_mapping.physical_interface_description, "Top plate force application interface")
        self.assertEqual(mapping.load_mapping.direction, (0, -1, 0))
        self.assertEqual(mapping.support_mapping.support_type, "fixed")
        self.assertFalse(mapping.solver_enabled)

    def test_stale_mapping_revision_is_rejected(self):
        self._save_region()
        saved = save_boundary_mapping(
            self.reconstruction_id, self._mapping_request(), self.settings
        )
        with self.assertRaisesRegex(ReconstructionJobError, "revision conflict") as context:
            save_boundary_mapping(
                self.reconstruction_id, self._mapping_request(), self.settings
            )
        self.assertEqual(context.exception.code, "fea_mapping_revision_conflict")
        self.assertEqual(get_boundary_mapping(self.reconstruction_id, self.settings).mapping_revision, saved.mapping_revision)

    def test_concurrent_mapping_writes_cannot_overwrite_the_same_revision(self):
        self._save_region()
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(self._save_or_return_error, range(2)))
        self.assertEqual(sum(isinstance(item, FEABoundaryMappingResponse) for item in outcomes), 1)
        self.assertEqual(sum(isinstance(item, ReconstructionJobError) for item in outcomes), 1)
        self.assertEqual(get_boundary_mapping(self.reconstruction_id, self.settings).mapping_revision, 1)

    def _save_or_return_error(self, _):
        try:
            return save_boundary_mapping(
                self.reconstruction_id,
                self._mapping_request(),
                self.settings,
            )
        except ReconstructionJobError as error:
            return error

    def test_explicit_self_attested_approval_and_history_are_recorded(self):
        self._save_region()
        save_boundary_mapping(
            self.reconstruction_id, self._mapping_request(), self.settings
        )
        approved = approve_boundary_mapping(
            self.reconstruction_id,
            FEABoundaryMappingApprovalRequest(
                expected_region_revision=1,
                expected_mapping_revision=1,
                confirm_independent_review=True,
                approval_note="Interfaces and direction checked against the assembly drawing.",
            ),
            self.settings,
        )
        self.assertEqual(approved.mapping_revision, 2)
        self.assertEqual(approved.review_status, "APPROVED")
        self.assertIsNone(approved.approver_identity)
        self.assertIsNotNone(approved.approved_at)
        history = get_boundary_mapping_history(self.reconstruction_id, self.settings).history
        self.assertEqual([entry.action for entry in history], ["SAVED", "APPROVED"])
        self.assertEqual(history[1].previous_mapping.review_status, "PENDING_REVIEW")
        self.assertEqual(history[1].new_mapping.approval_note, "Interfaces and direction checked against the assembly drawing.")

    def test_region_revision_change_marks_physical_mapping_stale(self):
        self._save_region()
        save_boundary_mapping(
            self.reconstruction_id, self._mapping_request(), self.settings
        )
        save_region_selection(
            self.reconstruction_id,
            FEARegionSelectionRequest(
                expected_revision=1,
                msh_sha256=self.msh_sha,
                source_stl_sha256=self.report.source_stl_sha256,
                load_node_ids=[90],
                support_node_ids=[10, 30],
            ),
            self.settings,
        )
        mapping = get_boundary_mapping(self.reconstruction_id, self.settings)
        self.assertEqual(mapping.review_status, "STALE")
        self.assertFalse(mapping.mesh_identity_current)

    def test_mapping_rejects_saved_regions_with_node_ids_outside_current_mesh(self):
        self._save_region()
        database = sqlite3.connect(self.job_dir / "fea_region_selection.sqlite3")
        try:
            database.execute(
                "UPDATE region_selection SET load_node_ids_json = ? WHERE reconstruction_id = ?",
                (json.dumps([999]), self.reconstruction_id),
            )
            database.commit()
        finally:
            database.close()

        with self.assertRaisesRegex(ReconstructionJobError, "not present"):
            save_boundary_mapping(
                self.reconstruction_id,
                self._mapping_request(),
                self.settings,
            )

    def test_mapping_rejects_stale_mesh_hashes(self):
        self._save_region()
        with self.assertRaisesRegex(ReconstructionJobError, "stale mesh"):
            save_boundary_mapping(
                self.reconstruction_id,
                self._mapping_request(msh_sha256="b" * 64),
                self.settings,
            )

    def test_rejects_invalid_load_support_and_approval_inputs(self):
        self._save_region()
        with self.assertRaises(ValidationError):
            self._mapping_request(confirm_mapping_accuracy=False)
        with self.assertRaises(ValidationError):
            self._mapping_request(load_mapping={
                "physical_interface_description": "Top plate force application interface",
                "load_type": "pressure",
                "direction": [0, -1, 0],
                "magnitude": 500,
                "units": "N",
            })
        with self.assertRaises(ValidationError):
            self._mapping_request(load_mapping={
                "physical_interface_description": "Top plate force application interface",
                "load_type": "force",
                "direction": [0, 0, 0],
                "magnitude": 500,
                "units": "N",
            })
        with self.assertRaises(ValidationError):
            self._mapping_request(support_mapping={
                "physical_interface_description": "Base mounting bolt interfaces",
                "support_type": "roller",
            })
        with self.assertRaises(ValidationError):
            FEABoundaryMappingApprovalRequest(
                expected_region_revision=1,
                expected_mapping_revision=1,
                confirm_independent_review=False,
                approval_note="Not independently reviewed.",
            )

    def test_approval_is_rejected_when_mapping_is_missing(self):
        self._save_region()
        with self.assertRaisesRegex(ReconstructionJobError, "Save the physical"):
            approve_boundary_mapping(
                self.reconstruction_id,
                FEABoundaryMappingApprovalRequest(
                    expected_region_revision=1,
                    expected_mapping_revision=1,
                    confirm_independent_review=True,
                    approval_note="Checked against the approved assembly drawing.",
                ),
                self.settings,
            )


if __name__ == "__main__":
    unittest.main()
