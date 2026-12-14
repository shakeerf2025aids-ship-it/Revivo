import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings
from app.main import app
from app.schemas.fea import (
    FEABoundaryMappingApprovalRequest,
    FEABoundaryMappingRequest,
    FEAAnalysisRequest,
    FEACapabilitiesResponse,
    FEARegionSelectionRequest,
    SolverCapability,
)
from app.services.fea_region_service import approve_boundary_mapping, save_boundary_mapping, save_region_selection
from app.services.fea_solver_service import run_fea_solver
from app.services.fea_tetrahedral_service import (
    _sha256_file,
    generate_tetrahedral_mesh,
    load_persisted_volume_mesh_report,
)


VALID_MSH2 = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 10 0 0
3 0 10 0
4 0 0 10
$EndNodes
$Elements
1
1 4 0 1 2 3 4
$EndElements
"""


def confirmed_request(**overrides) -> FEAAnalysisRequest:
    base = {
        "material_name": "Mild steel (user confirmed)",
        "elastic_modulus_mpa": 200000.0,
        "poisson_ratio": 0.3,
        "yield_strength_mpa": 250.0,
        "density_kg_m3": 7850.0,
        "force_x_n": 0.0,
        "force_y_n": -500.0,
        "force_z_n": 0.0,
        "load_description": "500 N downward force on top flange",
        "support_description": "Fixed base interface nodes",
        "analysis_type": "linear_static",
        "confirm_material_properties": True,
        "confirm_loads": True,
        "confirm_supports": True,
    }
    base.update(overrides)
    return FEAAnalysisRequest(**base)


class FEASolverServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.job_id = "e" * 32
        self.job_dir = self.root / "models" / self.job_id
        self.job_dir.mkdir(parents=True)
        self.settings = Settings(
            models_storage_dir=self.root / "models",
            freecad_executable="missing-freecad",
            calculix_executable="missing-ccx",
        )
        self.stl_path = self.job_dir / "revivo_parametric_bracket.stl"
        import trimesh

        trimesh.creation.box(extents=[10, 10, 10]).export(self.stl_path)

        self.job = SimpleNamespace(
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

    def _prepare_validated_tet_mesh(self) -> None:
        ok_gmsh = SimpleNamespace(available=True, error=None, version="4.13.1", resolved_executable="gmsh")

        def write_msh(cmd, **kwargs):
            Path(cmd[cmd.index("-o") + 1]).write_text(VALID_MSH2, encoding="utf-8")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with (
            patch("app.services.fea_tetrahedral_service.probe_gmsh", return_value=ok_gmsh),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_mesh_audit_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_mesh_audit_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch("app.services.fea_tetrahedral_service.subprocess.run", side_effect=write_msh),
        ):
            res = generate_tetrahedral_mesh(self.job_id, self.settings)
        self.assertEqual(res.status, "VALIDATED")
        self.assertTrue(res.validation_passed)

    def test_rejects_unconfirmed_inputs_or_missing_validated_mesh_without_running_solver(self):
        unconfirmed = confirmed_request(confirm_material_properties=False, confirm_loads=False)
        with (
            patch("app.services.fea_solver_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=self.job_dir),
        ):
            res = run_fea_solver(self.job_id, unconfirmed, self.settings)
        self.assertEqual(res.status, "NOT_READY")
        self.assertFalse(res.prerequisites_satisfied)
        self.assertFalse(res.solver_run)
        self.assertFalse(res.structural_safety_verified)
        self.assertTrue(any("material properties" in b for b in res.blockers))
        self.assertTrue(any("tetrahedral mesh" in b for b in res.blockers))

    def test_solver_remains_not_ready_until_explicit_boundary_regions_are_mapped(self):
        self._prepare_validated_tet_mesh()
        missing_caps = FEACapabilitiesResponse(
            freecad=SolverCapability(available=False, error="not installed"),
            calculix=SolverCapability(available=False, error="ccx missing"),
            analysis_supported=False,
            status="NOT_AVAILABLE",
        )
        with (
            patch("app.services.fea_solver_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_region_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
            patch("app.services.fea_solver_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch("app.services.fea_solver_service.get_fea_capabilities", return_value=missing_caps),
        ):
            res = run_fea_solver(self.job_id, confirmed_request(), self.settings)
        self.assertEqual(res.status, "NOT_READY")
        self.assertFalse(res.prerequisites_satisfied)
        self.assertFalse(res.solver_run)
        self.assertFalse(res.structural_safety_verified)
        self.assertTrue(any("Explicit load and support regions" in b for b in res.blockers))

    def test_confirmed_descriptions_do_not_bypass_region_mapping_gate_or_start_solver(self):
        self._prepare_validated_tet_mesh()
        ok_caps = FEACapabilitiesResponse(
            freecad=SolverCapability(available=False, error="not installed"),
            calculix=SolverCapability(available=True, executable="/mock/ccx", version="Version 2.21"),
            analysis_supported=True,
            status="PARTIALLY_AVAILABLE",
        )

        dat_output = """
 displacements (vx,vy,vz) for set NALL and time  0.1000000E+01

         1  0.000000E+00  0.000000E+00  0.000000E+00
         2  0.000000E+00  0.000000E+00  0.000000E+00
         3  1.200000E-03 -4.500000E-02  0.000000E+00
         4  0.000000E+00  0.000000E+00  0.000000E+00

 stresses (elem, integ.pnt,sxx,syy,szz,sxy,sxz,syz) for set EALL and time  0.1000000E+01

         1   1  1.500000E+01  2.500000E+01  5.000000E+00  3.000000E+00  1.000000E+00  0.000000E+00
"""

        def fake_ccx(cmd, **kwargs):
            self.assertEqual(cmd, ["/mock/ccx", "-i", "fea_solve"])
            cwd = Path(kwargs["cwd"])
            self.assertTrue((cwd / "fea_solve.inp").is_file())
            (cwd / "fea_solve.dat").write_text(dat_output, encoding="utf-8")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="Job finished", stderr="")

        with (
            patch("app.services.fea_solver_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_region_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
            patch("app.services.fea_solver_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch("app.services.fea_solver_service.get_fea_capabilities", return_value=ok_caps) as get_caps,
            patch("app.services.fea_solver_service.subprocess.run", side_effect=fake_ccx) as run_solver,
        ):
            res = run_fea_solver(self.job_id, confirmed_request(), self.settings)

        self.assertEqual(res.status, "NOT_READY")
        self.assertFalse(res.prerequisites_satisfied)
        self.assertFalse(res.solver_run)
        self.assertFalse(res.structural_safety_verified)
        self.assertFalse(res.manufacturing_ready)
        self.assertTrue(any("Explicit load and support regions" in b for b in res.blockers))
        get_caps.assert_not_called()
        run_solver.assert_not_called()

    def test_solver_stays_blocked_even_after_self_attested_mapping_approval(self):
        self._prepare_validated_tet_mesh()
        with (
            patch("app.services.fea_region_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_region_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
            patch("app.services.fea_region_service.reconstruction_manager._job_dir", return_value=self.job_dir),
        ):
            report = load_persisted_volume_mesh_report(self.job_id, self.settings)
            region = save_region_selection(
                self.job_id,
                FEARegionSelectionRequest(
                    expected_revision=0,
                    msh_sha256=report.msh_sha256,
                    source_stl_sha256=report.source_stl_sha256,
                    load_node_ids=[2],
                    support_node_ids=[1],
                ),
                self.settings,
            )
            mapping = save_boundary_mapping(
                self.job_id,
                FEABoundaryMappingRequest(
                    expected_region_revision=region.region_revision,
                    expected_mapping_revision=0,
                    msh_sha256=report.msh_sha256,
                    source_stl_sha256=report.source_stl_sha256,
                    load_mapping={
                        "physical_interface_description": "Top plate loading interface",
                        "load_type": "force",
                        "direction": [0, -1, 0],
                        "magnitude": 500,
                        "units": "N",
                    },
                    support_mapping={
                        "physical_interface_description": "Base mounting interface",
                        "support_type": "fixed",
                    },
                    confirm_mapping_accuracy=True,
                ),
                self.settings,
            )
            approved = approve_boundary_mapping(
                self.job_id,
                FEABoundaryMappingApprovalRequest(
                    expected_region_revision=region.region_revision,
                    expected_mapping_revision=mapping.mapping_revision,
                    confirm_independent_review=True,
                    approval_note="Physical assumptions reviewed against source documentation.",
                ),
                self.settings,
                actor_identity="test-reviewer",
            )
        self.assertEqual(approved.approver_identity, "test-reviewer")

        with (
            patch("app.services.fea_solver_service.reconstruction_manager.get_job", return_value=self.job),
            patch("app.services.fea_region_service.reconstruction_manager.resolve_cad_stl_file", return_value=self.stl_path),
            patch("app.services.fea_solver_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=self.job_dir),
            patch(
                "app.services.fea_solver_service.get_fea_capabilities",
                return_value=FEACapabilitiesResponse(
                    freecad=SolverCapability(available=False, error="not installed"),
                    calculix=SolverCapability(available=True, executable="/mock/ccx", version="Version 2.21"),
                    analysis_supported=True,
                    status="PARTIALLY_AVAILABLE",
                ),
            ),
            patch("app.services.fea_solver_service.subprocess.run") as run_solver,
        ):
            result = run_fea_solver(self.job_id, confirmed_request(), self.settings)

        self.assertEqual(result.status, "NOT_READY")
        self.assertFalse(result.solver_run)
        self.assertTrue(any("does not yet consume" in blocker for blocker in result.blockers))
        run_solver.assert_not_called()

    def test_solve_endpoint_respects_prerequisites(self):
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.addCleanup(app.dependency_overrides.clear)
        client = TestClient(app)

        with patch(
            "app.api.routes.fea.run_fea_solver",
            side_effect=lambda rec_id, req, cfg: run_fea_solver(rec_id, req, self.settings),
        ), patch("app.services.fea_solver_service.reconstruction_manager.get_job", return_value=self.job), patch(
            "app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=self.job_dir
        ):
            response = client.post(
                f"/api/fea/solve/{self.job_id}",
                json=confirmed_request().model_dump(),
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "NOT_READY")
        self.assertFalse(response.json()["structural_safety_verified"])


if __name__ == "__main__":
    unittest.main()
