import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app
from app.schemas.fea import FEACapabilitiesResponse, SolverCapability


class FEARouteTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.capabilities = FEACapabilitiesResponse(
            freecad=SolverCapability(available=False, error="not installed"),
            calculix=SolverCapability(available=False, error="not installed"),
            status="NOT_AVAILABLE",
        )

    def test_capabilities_endpoint(self):
        with patch("app.api.routes.fea.get_fea_capabilities", return_value=self.capabilities):
            response = self.client.get("/api/fea/capabilities")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "NOT_AVAILABLE")
        self.assertFalse(response.json()["analysis_supported"])

    def test_preflight_endpoint_is_explicitly_not_run(self):
        payload = {
            "material_name": "User-specified steel",
            "elastic_modulus_mpa": 200000,
            "poisson_ratio": 0.3,
            "yield_strength_mpa": 250,
            "force_z_n": -500,
            "load_description": "500 N downward force at the mounting face",
            "support_description": "Fixed support at both base mounting interfaces",
        }
        with patch("app.api.routes.fea.build_fea_preflight") as preflight:
            from app.schemas.fea import FEAPreflightResponse
            preflight.return_value = FEAPreflightResponse(
                material_inputs={"material_name": "User-specified steel"},
                load_inputs={"load_description": "500 N downward force", "support_description": "Fixed base"},
                solver_capabilities=self.capabilities,
                blockers=["Mesh and boundary mapping are not connected."],
                warnings=["No solver was executed."],
            )
            response = self.client.post("/api/fea/preflight", json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "NOT_RUN")
        self.assertFalse(response.json()["structural_safety_verified"])

    def test_invalid_material_input_returns_422(self):
        payload = {
            "material_name": "Steel",
            "elastic_modulus_mpa": 200000,
            "poisson_ratio": 0.5,
            "yield_strength_mpa": 250,
            "force_z_n": -500,
            "load_description": "Downward force",
            "support_description": "Fixed base supports",
        }
        response = self.client.post("/api/fea/preflight", json=payload)
        self.assertEqual(response.status_code, 422)

    def test_readiness_endpoint_returns_structured_status(self):
        from app.schemas.fea import FEAEngineeringReadinessResponse

        mock_readiness = FEAEngineeringReadinessResponse(
            status="NOT_AVAILABLE",
            reconstruction_id="a" * 32,
            source_geometry_validation_status="PASS",
            scale_calibrated=True,
            model_units="millimeters",
            surface_mesh_audit_status="SURFACE_MESH_AUDITED",
            tetrahedral_mesh_generation_status="NOT_AVAILABLE",
            tetrahedral_mesh_validation_status="NOT_AVAILABLE",
            mesher_available=False,
            blockers=["Gmsh unavailable"],
            warnings=[],
        )
        with patch("app.api.routes.fea.build_fea_engineering_readiness", return_value=mock_readiness):
            response = self.client.get(f"/api/fea/readiness/{'a' * 32}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "NOT_AVAILABLE")
        self.assertFalse(response.json()["structural_safety_verified"])


if __name__ == "__main__":
    unittest.main()
