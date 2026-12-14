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
from app.services.fea_region_service import save_region_selection, get_region_selection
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
        data = {"msh_sha256": self.msh_sha, "source_stl_sha256": self.report.source_stl_sha256,
                "load_node_ids": [50], "support_node_ids": [10, 30]}
        data.update(changes)
        return FEARegionSelectionRequest(**data)

    def test_persists_and_reads_explicit_sparse_node_regions(self):
        saved = save_region_selection("d" * 32, self._request(), self.settings)
        self.assertEqual(saved.load_node_ids, [50])
        loaded = get_region_selection("d" * 32, self.settings)
        self.assertEqual(loaded.support_node_ids, [10, 30])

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

    def test_persistence_uses_atomic_temporary_file_and_cleans_it_up(self):
        save_region_selection("d" * 32, self._request(), self.settings)
        self.assertTrue((self.job_dir / "fea_region_selection.json").is_file())
        self.assertEqual(list(self.job_dir.glob(".fea_region_selection.json.*.tmp")), [])

    def test_concurrent_saves_leave_a_valid_complete_selection(self):
        requests = [
            self._request(load_node_ids=[load_id], support_node_ids=[support_id])
            for load_id, support_id in ((10, 30), (30, 50), (50, 90), (90, 10))
        ]
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(
                lambda request: save_region_selection("d" * 32, request, self.settings),
                requests,
            ))
        loaded = get_region_selection("d" * 32, self.settings)
        self.assertIn(loaded.load_node_ids, [[node_id] for node_id in (10, 30, 50, 90)])
        self.assertEqual(list(self.job_dir.glob(".fea_region_selection.json.*.tmp")), [])

    def test_rejects_invalid_original_node_id_manifest(self):
        manifest_data = {"format_version": 1, "msh_sha256": self.msh_sha, "node_ids": [10, True, 50, 90]}
        self.manifest.write_text(json.dumps(manifest_data))
        self.report.mesh_node_ids_sha256 = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ReconstructionJobError, "manifest failed validation"):
            get_region_selection("d" * 32, self.settings)


if __name__ == "__main__":
    unittest.main()
