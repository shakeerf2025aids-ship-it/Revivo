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
    build_fea_engineering_readiness,
    generate_tetrahedral_mesh,
    load_tetrahedral_mesh_preview,
    validate_tetrahedral_mesh,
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

    def test_preserves_sparse_original_gmsh_node_ids(self):
        content = """$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$Nodes\n4\n10 0 0 0\n30 1 0 0\n50 0 1 0\n90 0 0 1\n$EndNodes\n$Elements\n1\n7 4 0 10 30 50 90\n$EndElements\n"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sparse.msh"
            path.write_text(content, encoding="utf-8")
            points, cells, node_ids = _read_msh2_tetrahedra(path, include_node_ids=True)
        self.assertEqual(node_ids, [10, 30, 50, 90])
        self.assertEqual(points.shape, (4, 3))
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
        self.assertEqual(result.status, "VALIDATED")
        self.assertTrue(result.validation_passed)
        self.assertEqual(result.node_count, 4)
        self.assertEqual(result.tetrahedron_count, 1)
        self.assertEqual(result.connected_volume_regions, 1)
        self.assertIsNotNone(result.quality_distribution)
        self.assertIn("signed_volume_edge_ratio", result.quality_distribution.metric_name)
        self.assertFalse(result.solver_run)
        self.assertFalse(result.structural_safety_verified)
        self.assertTrue((mesh_dir / "fea_volume_mesh.geo").is_file())
        self.assertTrue((mesh_dir / "fea_volume_mesh_report.json").is_file())
        self.assertTrue((mesh_dir / "fea_volume_mesh_node_ids.json").is_file())
        self.assertIsNotNone(result.mesh_node_ids_sha256)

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

    def test_service_handles_missing_output_despite_zero_exit(self):
        def fake_run(command, **kwargs):
            return Mock(returncode=0, stdout="finished without writing", stderr="")

        result, mesh_dir = self._run_service(fake_run)
        self.assertEqual(result.status, "NOT_READY")
        self.assertIn("failed", result.blockers[0])
        self.assertFalse((mesh_dir / "fea_volume_mesh.msh").exists())

    def test_service_rejects_and_removes_disconnected_volume_mesh(self):
        disconnected_msh = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
8
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
5 5 0 0
6 6 0 0
7 5 1 0
8 5 0 1
$EndNodes
$Elements
2
1 4 0 1 2 3 4
2 4 0 5 6 7 8
$EndElements
"""

        def fake_run(command, **kwargs):
            output = Path(command[command.index("-o") + 1])
            output.write_text(disconnected_msh, encoding="utf-8")
            return Mock(returncode=0, stdout="ok", stderr="")

        result, mesh_dir = self._run_service(fake_run)
        self.assertEqual(result.status, "NOT_READY")
        self.assertEqual(result.connected_volume_regions, 2)
        self.assertFalse((mesh_dir / "fea_volume_mesh.msh").exists())
        self.assertTrue(any("disconnected" in b for b in result.blockers))


class TetrahedralMeshPreviewTests(unittest.TestCase):
    def test_preview_preserves_original_node_ids_and_connectivity(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        msh = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
10 0 0 0
30 1 0 0
50 0 1 0
90 0 0 1
$EndNodes
$Elements
1
7 4 0 10 30 50 90
$EndElements
"""
        with tempfile.TemporaryDirectory() as folder:
            mesh_dir = Path(folder)
            mesh_path = mesh_dir / "fea_volume_mesh.msh"
            mesh_path.write_text(msh, encoding="utf-8")
            import hashlib
            digest = hashlib.sha256(mesh_path.read_bytes()).hexdigest()
            report = SimpleNamespace(
                status="VALIDATED",
                validation_passed=True,
                msh_sha256=digest,
                source_stl_sha256="a" * 64,
                node_count=4,
                tetrahedron_count=1,
                model_units="mm",
            )
            with patch("app.services.fea_tetrahedral_service.load_persisted_volume_mesh_report", return_value=report), patch(
                "app.services.fea_tetrahedral_service.reconstruction_manager._job_dir",
                return_value=mesh_dir,
            ):
                result = load_tetrahedral_mesh_preview("c" * 32, Settings())
        self.assertEqual(result.node_ids, [10, 30, 50, 90])
        self.assertEqual(result.tetrahedra, [[10, 30, 50, 90]])
        self.assertEqual(result.model_units, "mm")
        self.assertFalse(result.solver_run)

    def test_preview_rejects_unvalidated_mesh(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from app.services.reconstruction_manager import ReconstructionJobError

        report = SimpleNamespace(status="NOT_READY", validation_passed=False)
        with patch("app.services.fea_tetrahedral_service.load_persisted_volume_mesh_report", return_value=report):
            with self.assertRaises(ReconstructionJobError) as context:
                load_tetrahedral_mesh_preview("d" * 32, Settings())
        self.assertEqual(context.exception.status_code, 409)

    def test_preview_enforces_response_size_limits(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from app.services.reconstruction_manager import ReconstructionJobError

        report = SimpleNamespace(
            status="VALIDATED",
            validation_passed=True,
            node_count=50001,
            tetrahedron_count=1,
        )
        with patch("app.services.fea_tetrahedral_service.load_persisted_volume_mesh_report", return_value=report):
            with self.assertRaises(ReconstructionJobError) as context:
                load_tetrahedral_mesh_preview("e" * 32, Settings())
        self.assertEqual(context.exception.status_code, 413)


class TetrahedralMeshValidationAndReadinessTests(unittest.TestCase):
    def test_regular_tetrahedron_radius_ratio_and_distribution(self):
        points = np.asarray(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.5, np.sqrt(3.0) / 2.0, 0.0],
                [0.5, np.sqrt(3.0) / 6.0, np.sqrt(2.0 / 3.0)],
            ],
            dtype=float,
        )
        cells = np.asarray([[0, 1, 2, 3]], dtype=int)
        res = validate_tetrahedral_mesh(points, cells)
        self.assertEqual(res.status, "VALIDATED")
        self.assertTrue(res.validation_passed)
        self.assertAlmostEqual(res.minimum_radius_ratio, 1.0, places=6)
        self.assertEqual(res.connected_volume_regions, 1)
        self.assertEqual(res.quality_distribution.good_count, 1)

    def test_detects_zero_volume_inverted_duplicate_and_unused_nodes(self):
        points = np.asarray(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, 1.0],
                [0.5, 0.5, 0.0],  # coplanar -> zero volume with 0,1,2
                [9.0, 9.0, 9.0],  # unused orphan node
            ],
            dtype=float,
        )
        cells = np.asarray(
            [
                [0, 1, 2, 3],  # positive
                [0, 2, 1, 3],  # duplicate sorted tuple + inverted!
                [0, 1, 2, 4],  # zero volume
            ],
            dtype=int,
        )
        res = validate_tetrahedral_mesh(points, cells)
        self.assertEqual(res.status, "NOT_READY")
        self.assertEqual(res.inverted_count, 1)
        self.assertEqual(res.zero_volume_count, 1)
        self.assertEqual(res.duplicate_element_count, 1)
        self.assertEqual(res.unused_node_count, 1)

    def test_detects_non_finite_missing_duplicate_node_refs_and_extreme_dimensions(self):
        bad_pts = np.asarray([[0, 0, 0], [np.nan, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        res1 = validate_tetrahedral_mesh(bad_pts, np.asarray([[0, 1, 2, 3]]))
        self.assertEqual(res1.status, "NOT_READY")
        self.assertEqual(res1.non_finite_coordinate_count, 1)

        ok_pts = np.asarray([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        res2 = validate_tetrahedral_mesh(ok_pts, np.asarray([[0, 1, 2, 99]]))
        self.assertEqual(res2.status, "NOT_READY")
        self.assertEqual(res2.missing_node_reference_count, 1)

        res3 = validate_tetrahedral_mesh(ok_pts, np.asarray([[0, 1, 1, 3]]))
        self.assertEqual(res3.status, "NOT_READY")
        self.assertEqual(res3.duplicate_node_reference_count, 1)

        tiny_pts = np.asarray([[0, 0, 0], [1e-12, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        res4 = validate_tetrahedral_mesh(tiny_pts, np.asarray([[0, 1, 2, 3]]))
        self.assertEqual(res4.status, "NOT_READY")
        self.assertEqual(res4.extreme_dimension_count, 1)

    def test_unused_node_returns_generated_status_until_clean(self):
        points = np.asarray(
            [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [2, 2, 2]],
            dtype=float,
        )
        res = validate_tetrahedral_mesh(points, np.asarray([[0, 1, 2, 3]]))
        self.assertEqual(res.status, "GENERATED")
        self.assertFalse(res.validation_passed)
        self.assertEqual(res.unused_node_count, 1)

    def test_readiness_reporting_lifecycle_from_not_available_to_validated(self):
        from types import SimpleNamespace
        import trimesh

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_dir = root / "models" / ("c" * 32)
            job_dir.mkdir(parents=True)
            stl_path = job_dir / "revivo_parametric_bracket.stl"
            trimesh.creation.box(extents=[10, 10, 10]).export(stl_path)
            settings = Settings(models_storage_dir=root / "models")
            job = SimpleNamespace(
                cad_report=SimpleNamespace(
                    geometry_validation_status="PASS",
                    stl_export_status="PASS",
                    scale_calibrated=True,
                    units="millimeters",
                ),
                mode="multi_view_photogrammetry",
                model_units="millimeters",
                is_synthetic_test_fixture=False,
            )
            with (
                patch("app.services.fea_tetrahedral_service.reconstruction_manager.get_job", return_value=job),
                patch("app.services.fea_mesh_audit_service.reconstruction_manager.get_job", return_value=job),
                patch("app.services.fea_mesh_audit_service.reconstruction_manager.resolve_cad_stl_file", return_value=stl_path),
                patch("app.services.fea_tetrahedral_service.reconstruction_manager.resolve_cad_stl_file", return_value=stl_path),
                patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=job_dir),
            ):
                missing_gmsh = Mock(available=False, error="Gmsh missing", version=None)
                with patch("app.services.fea_tetrahedral_service.probe_gmsh", return_value=missing_gmsh):
                    r_unavail = build_fea_engineering_readiness("c" * 32, settings)
                self.assertEqual(r_unavail.status, "NOT_AVAILABLE")
                self.assertFalse(r_unavail.structural_safety_verified)

                ok_gmsh = Mock(available=True, error=None, version="4.13.1", resolved_executable="gmsh")
                with patch("app.services.fea_tetrahedral_service.probe_gmsh", return_value=ok_gmsh):
                    r_not_ready = build_fea_engineering_readiness("c" * 32, settings)
                    self.assertEqual(r_not_ready.status, "NOT_READY")

                    def write_ok_msh(cmd, **kwargs):
                        Path(cmd[cmd.index("-o") + 1]).write_text(
                            TetrahedralMeshServiceOrchestrationTests.MSH2,
                            encoding="utf-8",
                        )
                        return Mock(returncode=0, stdout="ok", stderr="")

                    with patch("app.services.fea_tetrahedral_service.subprocess.run", side_effect=write_ok_msh):
                        gen = generate_tetrahedral_mesh("c" * 32, settings)
                    self.assertEqual(gen.status, "VALIDATED")
                    r_validated = build_fea_engineering_readiness("c" * 32, settings)
                    self.assertEqual(r_validated.status, "VALIDATED")
                    self.assertEqual(r_validated.tetrahedron_count, 1)
                    self.assertFalse(r_validated.structural_safety_verified)
