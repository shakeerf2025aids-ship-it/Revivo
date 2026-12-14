import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError
from app.core.config import Settings
from app.schemas.fea import FEARegionSelectionRequest
from app.services.fea_region_service import (
    get_region_selection,
    get_region_selection_history,
    save_region_selection,
)
from app.services.reconstruction_manager import ReconstructionJobError


class RegionSelectionValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job_dir = self.root / ("d" * 32)
        self.job_dir.mkdir()
        self.stl = self.job_dir / "revivo_parametric_bracket.stl"
        self.stl.write_bytes(b"verified test STL bytes")
        self.manifest = self.job_dir / "fea_volume_mesh_node_ids.json"
        self.msh_sha = "a" * 64
        self.report = SimpleNamespace(
            status="VALIDATED", validation_passed=True, msh_sha256=self.msh_sha,
            source_stl_sha256=hashlib.sha256(self.stl.read_bytes()).hexdigest(),
            mesh_node_ids_file=self.manifest.name,
            mesh_node_ids_sha256=None, node_count=4,
        )
        self.manifest.write_text(json.dumps({"format_version": 1, "msh_sha256": self.msh_sha, "node_ids": [10, 30, 50, 90]}))
        self.report.mesh_node_ids_sha256 = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.settings = Settings(models_storage_dir=self.root)
        self.job = SimpleNamespace(cad_report=SimpleNamespace(stl_export_status="PASS"))
        self.patches = [
            patch("app.services.fea_region_service.load_persisted_volume_mesh_report", return_value=self.report),
            patch("app.services.fea_region_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_region_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl),
            patch("app.services.fea_region_service.reconstruction_manager._job_dir", return_value=self.job_dir),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def _request(self, **changes):
        data = {"expected_revision": 0, "msh_sha256": self.msh_sha, "source_stl_sha256": self.report.source_stl_sha256,
                "load_node_ids": [50], "support_node_ids": [10, 30]}
        data.update(changes)
        return FEARegionSelectionRequest(**data)

    def test_persists_and_reads_explicit_sparse_node_regions(self):
        saved = save_region_selection("d" * 32, self._request(), self.settings)
        self.assertEqual(saved.load_node_ids, [50])
        self.assertEqual(saved.region_revision, 1)
        self.assertLessEqual(saved.created_at, saved.updated_at)
        loaded = get_region_selection("d" * 32, self.settings)
        self.assertEqual(loaded.support_node_ids, [10, 30])
        self.assertTrue(loaded.mesh_identity_current)

    def test_rejects_unknown_node_ids(self):
        with self.assertRaisesRegex(ReconstructionJobError, "not present"):
            save_region_selection("d" * 32, self._request(load_node_ids=[999]), self.settings)

    def test_rejects_overlapping_load_and_support_sets(self):
        with self.assertRaisesRegex(ReconstructionJobError, "overlap"):
            save_region_selection("d" * 32, self._request(support_node_ids=[10, 50]), self.settings)

    def test_rejects_stale_mesh_identity(self):
        with self.assertRaisesRegex(ReconstructionJobError, "different MSH2"):
            save_region_selection("d" * 32, self._request(msh_sha256="b" * 64), self.settings)

    def test_rejects_changed_source_stl(self):
        self.stl.write_bytes(b"changed source")
        with self.assertRaisesRegex(ReconstructionJobError, "changed after"):
            save_region_selection("d" * 32, self._request(), self.settings)

    def test_rejects_empty_duplicate_and_non_integer_node_ids(self):
        for invalid_load_ids in ([], [10, 10], [True], ["10"], [10.0]):
            with self.subTest(load_node_ids=invalid_load_ids):
                with self.assertRaises(ValidationError):
                    self._request(load_node_ids=invalid_load_ids)

    def test_persistence_uses_sqlite_and_creates_no_temporary_files(self):
        save_region_selection("d" * 32, self._request(), self.settings)
        self.assertTrue((self.job_dir / "fea_region_selection.sqlite3").is_file())
        self.assertEqual(list(self.job_dir.glob("*.tmp")), [])

    def test_concurrent_saves_leave_a_valid_complete_selection(self):
        requests = [
            self._request(load_node_ids=[load_id], support_node_ids=[support_id])
            for load_id, support_id in ((10, 30), (30, 50), (50, 90), (90, 10))
        ]
        with ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(self._save_or_return_error, requests))
        loaded = get_region_selection("d" * 32, self.settings)
        self.assertIn(loaded.load_node_ids, [[node_id] for node_id in (10, 30, 50, 90)])
        self.assertEqual(loaded.region_revision, 1)
        self.assertEqual(sum(isinstance(item, ReconstructionJobError) for item in outcomes), 3)

    def _save_or_return_error(self, request):
        try:
            return save_region_selection("d" * 32, request, self.settings)
        except ReconstructionJobError as exc:
            return exc

    def test_outdated_revision_is_rejected_without_overwriting_current_data(self):
        save_region_selection("d" * 32, self._request(), self.settings)
        with self.assertRaisesRegex(ReconstructionJobError, "revision conflict") as context:
            save_region_selection(
                "d" * 32,
                self._request(load_node_ids=[90]),
                self.settings,
            )
        self.assertEqual(context.exception.status_code, 409)
        self.assertEqual(context.exception.code, "fea_region_revision_conflict")
        current = get_region_selection("d" * 32, self.settings)
        self.assertEqual(current.load_node_ids, [50])
        self.assertEqual(current.region_revision, 1)

    def test_region_history_records_previous_and_new_selection_with_timestamps(self):
        first = save_region_selection("d" * 32, self._request(), self.settings)
        second = save_region_selection(
            "d" * 32,
            self._request(expected_revision=first.region_revision, load_node_ids=[90]),
            self.settings,
        )
        history = get_region_selection_history("d" * 32, self.settings).history
        self.assertEqual([entry.revision for entry in history], [1, 2])
        self.assertIsNone(history[0].previous_selection)
        self.assertEqual(history[0].new_selection.load_node_ids, [50])
        self.assertEqual(history[1].previous_selection.load_node_ids, [50])
        self.assertEqual(history[1].new_selection.load_node_ids, [90])
        self.assertIsNone(history[1].actor_identity)
        self.assertLessEqual(first.updated_at, second.updated_at)

    def test_stale_mesh_record_is_not_marked_current_or_restored(self):
        save_region_selection("d" * 32, self._request(), self.settings)
        self.report.msh_sha256 = "b" * 64
        manifest_data = json.loads(self.manifest.read_text())
        manifest_data["msh_sha256"] = self.report.msh_sha256
        self.manifest.write_text(json.dumps(manifest_data))
        self.report.mesh_node_ids_sha256 = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        loaded = get_region_selection("d" * 32, self.settings)
        self.assertFalse(loaded.mesh_identity_current)
        self.assertEqual(loaded.region_revision, 1)

    def test_migrates_legacy_region_file_into_revision_history(self):
        legacy = {
            "reconstruction_id": "d" * 32,
            "msh_sha256": self.msh_sha,
            "source_stl_sha256": self.report.source_stl_sha256,
            "load_node_ids": [50],
            "support_node_ids": [10, 30],
        }
        (self.job_dir / "fea_region_selection.json").write_text(json.dumps(legacy))
        loaded = get_region_selection("d" * 32, self.settings)
        history = get_region_selection_history("d" * 32, self.settings).history
        self.assertEqual(loaded.region_revision, 1)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].new_selection.load_node_ids, [50])

    def test_rejects_invalid_original_node_id_manifest(self):
        manifest_data = {"format_version": 1, "msh_sha256": self.msh_sha, "node_ids": [10, True, 50, 90]}
        self.manifest.write_text(json.dumps(manifest_data))
        self.report.mesh_node_ids_sha256 = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ReconstructionJobError, "manifest failed validation"):
            get_region_selection("d" * 32, self.settings)


if __name__ == "__main__":
    unittest.main()
