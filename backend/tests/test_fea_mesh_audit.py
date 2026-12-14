import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import trimesh

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.services.fea_mesh_audit_service import audit_cad_surface_mesh


class FEASurfaceMeshAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.stl_path = Path(self.temp_dir.name) / "rendered.stl"
        self.settings = Settings()
        self.job = SimpleNamespace(
            cad_report=SimpleNamespace(
                geometry_validation_status="PASS",
                scale_calibrated=True,
                units="millimeters",
            ),
            mode="multi_view_photogrammetry",
            is_synthetic_test_fixture=False,
        )

    def run_audit(self, mesh):
        mesh.export(self.stl_path)
        with (
            patch("app.services.fea_mesh_audit_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_mesh_audit_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
        ):
            return audit_cad_surface_mesh("a" * 32, self.settings)

    def test_closed_surface_is_audited_but_not_fea_ready(self):
        result = self.run_audit(trimesh.creation.box())
        self.assertEqual(result.status, "SURFACE_MESH_AUDITED")
        self.assertTrue(result.watertight)
        self.assertTrue(result.valid_volume)
        self.assertFalse(result.tetrahedral_mesh_generated)
        self.assertFalse(result.solver_run)
        self.assertFalse(result.structural_safety_verified)
        self.assertTrue(any("tetrahedral" in item for item in result.blockers))

    def test_open_surface_is_not_ready(self):
        mesh = trimesh.creation.box()
        unique_mask = mesh.unique_faces()\n        unique_mask[-1] = False\n        mesh.update_faces(unique_mask)
        result = self.run_audit(mesh)
        self.assertEqual(result.status, "NOT_READY")
        self.assertFalse(result.watertight)

    def test_uncalibrated_or_failed_cad_validation_is_not_ready(self):
        self.job.cad_report.scale_calibrated = False
        self.job.cad_report.geometry_validation_status = "WARNING"
        result = self.run_audit(trimesh.creation.box())
        self.assertEqual(result.status, "NOT_READY")
        self.assertTrue(any("physical scale calibration" in item for item in result.blockers))
        self.assertTrue(any("geometry-validation" in item for item in result.blockers))

    def test_disconnected_components_are_not_ready(self):
        mesh = trimesh.util.concatenate([
            trimesh.creation.box(),
            trimesh.creation.box(transform=trimesh.transformations.translation_matrix([3, 0, 0])),
        ])
        result = self.run_audit(mesh)
        self.assertEqual(result.status, "NOT_READY")
        self.assertEqual(result.connected_components, 2)


if __name__ == "__main__":
    unittest.main()
