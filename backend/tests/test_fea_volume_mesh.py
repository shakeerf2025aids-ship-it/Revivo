import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.fea_volume_mesh_service import probe_gmsh


class FEAVolumeMesherCapabilityTests(unittest.TestCase):
    def test_missing_gmsh_is_reported_without_claiming_mesh_generation(self):
        with patch.dict(os.environ, {"REVIVO_GMSH_EXECUTABLE": "gmsh"}), patch(
            "app.services.fea_volume_mesh_service.shutil.which", return_value=None
        ):
            result = probe_gmsh()
        self.assertFalse(result.available)
        self.assertFalse(result.mesh_generated)
        self.assertFalse(result.solver_run)
        self.assertIsNone(result.version)

    def test_operational_gmsh_is_detected(self):
        completed = Mock(returncode=0, stdout="4.13.1\n", stderr="")
        with patch.dict(os.environ, {"REVIVO_GMSH_EXECUTABLE": "gmsh"}), patch(
            "app.services.fea_volume_mesh_service.shutil.which", return_value="/usr/bin/gmsh"
        ), patch("app.services.fea_volume_mesh_service.subprocess.run", return_value=completed) as run:
            result = probe_gmsh()
        self.assertTrue(result.available)
        self.assertTrue(result.tetrahedral_meshing_supported)
        self.assertEqual(result.version, "4.13.1")
        self.assertFalse(result.mesh_generated)
        run.assert_called_once()

    def test_timeout_is_reported_as_unavailable(self):
        import subprocess
        with patch.dict(os.environ, {"REVIVO_GMSH_EXECUTABLE": "gmsh"}), patch(
            "app.services.fea_volume_mesh_service.shutil.which", return_value="/usr/bin/gmsh"
        ), patch(
            "app.services.fea_volume_mesh_service.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="gmsh", timeout=8),
        ):
            result = probe_gmsh()
        self.assertFalse(result.available)
        self.assertIn("timed out", result.error)


if __name__ == "__main__":
    unittest.main()
