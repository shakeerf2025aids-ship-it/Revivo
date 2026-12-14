import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.services.fea_tetrahedral_service import (
    _read_msh2_tetrahedra,
    _signed_volume_edge_ratios,
    generate_tetrahedral_mesh,
)
from unittest.mock import patch, Mock


class TetrahedralMeshParserTests(unittest.TestCase):
    def test_reads_linear_tetrahedra_and_ignores_surface_elements(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
2
1 2 0 1 2 3
2 4 0 1 2 3 4
$EndElements
"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.msh"
            path.write_text(content, encoding="utf-8")
            points, cells = _read_msh2_tetrahedra(path)
        self.assertEqual(points.shape, (4, 3))
        self.assertEqual(cells.shape, (1, 4))
        self.assertEqual(set(cells[0]), {0, 1, 2, 3})


    def test_rejects_binary_msh2_format(self):
        content = """$MeshFormat
2.2 1 8
$EndMeshFormat
$Nodes
0
$EndNodes
$Elements
0
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "ASCII"):
            self._parse(content)

    def test_rejects_invalid_msh2_data_size(self):
        content = """$MeshFormat
2.2 0 4
$EndMeshFormat
$Nodes
0
$EndNodes
$Elements
0
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "8-byte"):
            self._parse(content)

    def test_rejects_duplicate_element_ids(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
2
7 4 0 1 2 3 4
7 4 0 1 3 2 4
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "unique"):
            self._parse(content)

    def test_rejects_element_tag_count_overrun(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
1
1 4 8 99 1 2 3 4
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "tag count"):
            self._parse(content)

    def test_unavailable_gmsh_returns_explicit_not_available_response(self):
        capability = Mock(available=False, error="Gmsh missing", version=None)
        with patch("app.services.fea_tetrahedral_service.probe_gmsh", return_value=capability):
            result = generate_tetrahedral_mesh("a" * 32, Settings())
        self.assertEqual(result.status, "NOT_AVAILABLE")
        self.assertEqual(result.blockers, ["Gmsh missing"])
        self.assertEqual(result.node_count, 0)
        self.assertFalse(result.solver_run)
        self.assertFalse(result.structural_safety_verified)

    def _parse(self, content):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.msh"
            path.write_text(content, encoding="utf-8")
            return _read_msh2_tetrahedra(path)

    def test_rejects_duplicate_node_ids(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
1 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
1
1 4 0 1 3 4 1
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "unique"):
            self._parse(content)

    def test_rejects_non_finite_coordinates(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 nan 1 0
4 0 0 1
$EndNodes
$Elements
1
1 4 0 1 2 3 4
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "finite"):
            self._parse(content)

    def test_rejects_missing_node_reference(self):
        content = """$MeshFormat
2.2 0 8
$EndNodes
$Elements
1
1 4 0 1 2 3 99
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "missing required"):
            self._parse(content)

    def test_rejects_repeated_tetrahedron_node(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
1
1 4 0 1 2 2 4
$EndElements
"""
        with self.assertRaisesRegex(ValueError, "repeated"):
            self._parse(content)

    def test_signed_volume_edge_ratio_flags_inverted_tetrahedron(self):
        points = np.asarray([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        positive = _signed_volume_edge_ratios(points, np.asarray([[0, 1, 2, 3]]))
        inverted = _signed_volume_edge_ratios(points, np.asarray([[0, 2, 1, 3]]))
        self.assertGreater(positive[0], 0)
        self.assertLess(inverted[0], 0)


if __name__ == "__main__":
    unittest.main()


class TetrahedralMeshServiceOrchestrationTests(unittest.TestCase):
    MSH2 = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
1
1 4 0 1 2 3 4
$EndElements
"""

    def _run_service(self, subprocess_side_effect, preexisting_output=False):
        from types import SimpleNamespace

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        mesh_dir = Path(temp.name)
        cad_report = SimpleNamespace(
            geometry_validation_status="PASS",
            scale_calibrated=True,
            units="mm",
        )
        job = SimpleNamespace(cad_report=cad_report, is_synthetic_test_fixture=False)
        capability = Mock(
            available=True,
            error=None,
            version="Gmsh test version",
            resolved_executable="gmsh",
        )
        audit = Mock(status="SURFACE_MESH_AUDITED", warnings=[])
        if preexisting_output:
            (mesh_dir / "fea_volume_mesh.msh").write_text("stale mesh", encoding="utf-8")
        patches = [
            patch("app.services.fea_tetrahedral_service.probe_gmsh", return_value=capability),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager.get_job", return_value=job),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager.resolve_cad_stl_file", return_value=mesh_dir / "source.stl"),
            patch("app.services.fea_tetrahedral_service.audit_cad_surface_mesh", return_value=audit),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=mesh_dir),
            patch("app.services.fea_tetrahedral_service.subprocess.run", side_effect=subprocess_side_effect),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        result = generate_tetrahedral_mesh("b" * 32, Settings())
        return result, mesh_dir

    def test_service_orchestrates_successful_mocked_gmsh_output(self):
        def fake_run(command, **kwargs):
            output = Path(command[command.index("-o") + 1])
            output.write_text(self.MSH2, encoding="utf-8")
            self.assertIn("-format", command)
            self.assertIn("msh2", command)
            geo = Path(command[2]).read_text(encoding="utf-8")
            self.assertIn("Mesh 3;", geo)
            self.assertNotIn("Save ", geo)
            self.assertEqual(command[command.index("-o") + 1], str(output))
            return Mock(returncode=0, stdout="mesh complete", stderr="")

        result, mesh_dir = self._run_service(fake_run)
        self.assertEqual(result.status, "GENERATED")
        self.assertEqual(result.node_count, 4)
        self.assertEqual(result.tetrahedron_count, 1)
        self.assertFalse(result.solver_run)
        self.assertFalse(result.structural_safety_verified)
        self.assertTrue((mesh_dir / "fea_volume_mesh.geo").is_file())

    def test_service_reports_gmsh_nonzero_exit(self):
        def fake_run(command, **kwargs):
            return Mock(returncode=2, stdout="", stderr="synthetic Gmsh failure")

        result, _ = self._run_service(fake_run)
        self.assertEqual(result.status, "NOT_READY")
        self.assertIn("Gmsh failed", result.blockers[0])

    def test_service_reports_gmsh_timeout(self):
        def fake_run(command, **kwargs):
            raise __import__("subprocess").TimeoutExpired(command, 180)

        result, _ = self._run_service(fake_run)
        self.assertEqual(result.status, "NOT_READY")
        self.assertIn("timed out", result.blockers[0])


    def test_service_rejects_success_exit_with_malformed_msh2(self):
        def fake_run(command, **kwargs):
            output = Path(command[command.index("-o") + 1])
            output.write_text("not an MSH2 file", encoding="utf-8")
            return Mock(returncode=0, stdout="done", stderr="")

        result, _ = self._run_service(fake_run)
        self.assertEqual(result.status, "NOT_READY")
        self.assertIn("failed validation", result.blockers[0])

    def test_service_removes_stale_output_before_invoking_gmsh(self):
        def fake_run(command, **kwargs):
            output = Path(command[command.index("-o") + 1])
            self.assertFalse(output.exists(), "stale mesh must be removed before Gmsh starts")
            return Mock(returncode=2, stdout="", stderr="Gmsh failed")

        result, _ = self._run_service(fake_run, preexisting_output=True)
        self.assertEqual(result.status, "NOT_READY")
        self.assertIn("Gmsh failed", result.blockers[0])
