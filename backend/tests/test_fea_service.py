import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.schemas.fea import FEAAnalysisRequest
from app.services.fea_service import build_fea_preflight, get_fea_capabilities


def valid_request(**overrides):
    values = {
        "material_name": "User-specified steel",
        "elastic_modulus_mpa": 200000,
        "poisson_ratio": 0.3,
        "yield_strength_mpa": 250,
        "density_kg_m3": 7850,
        "force_x_n": 0,
        "force_y_n": 0,
        "force_z_n": -500,
        "load_description": "500 N downward force at the mounting face",
        "support_description": "Fixed support at the two base mounting interfaces",
    }
    values.update(overrides)
    return FEAAnalysisRequest(**values)


class FEASchemaTests(unittest.TestCase):
    def test_accepts_explicit_material_and_load_inputs(self):
        request = valid_request()
        self.assertEqual(request.elastic_modulus_mpa, 200000)
        self.assertEqual(request.force_z_n, -500)

    def test_trims_required_text_fields(self):
        request = valid_request(
            material_name="  Steel grade supplied by user  ",
            load_description="  500 N downward force at the mounting face  ",
            support_description="  Fixed support at the two base mounting interfaces  ",
        )
        self.assertEqual(request.material_name, "Steel grade supplied by user")
        self.assertFalse(request.load_description.startswith(" "))
        self.assertFalse(request.support_description.endswith(" "))

    def test_rejects_whitespace_only_required_text(self):
        for field in ("material_name", "load_description", "support_description"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                valid_request(**{field: "   "})

    def test_rejects_zero_resultant_force(self):
        with self.assertRaises(ValueError):
            valid_request(force_z_n=0)

    def test_rejects_invalid_poisson_ratio(self):
        with self.assertRaises(ValueError):
            valid_request(poisson_ratio=0.5)

    def test_rejects_missing_load_description(self):
        with self.assertRaises(ValueError):
            valid_request(load_description="bad")


class FEAServiceTests(unittest.TestCase):
    def test_reports_missing_solvers_without_crashing(self):
        settings = Settings(freecad_executable="missing-freecad", calculix_executable="missing-ccx")
        with patch("app.services.fea_service.shutil.which", return_value=None):
            result = get_fea_capabilities(settings)
        self.assertEqual(result.status, "NOT_AVAILABLE")
        self.assertFalse(result.freecad.available)
        self.assertFalse(result.calculix.available)
        self.assertFalse(result.analysis_supported)

    def test_preflight_never_claims_solver_results(self):
        settings = Settings(freecad_executable="missing-freecad", calculix_executable="missing-ccx")
        with patch("app.services.fea_service.shutil.which", return_value=None):
            result = build_fea_preflight(valid_request(), settings)
        self.assertEqual(result.status, "NOT_RUN")
        self.assertTrue(result.inputs_validated)
        self.assertFalse(result.structural_safety_verified)
        self.assertFalse(result.manufacturing_ready)
        self.assertGreaterEqual(len(result.blockers), 5)
        self.assertIn("yield_strength_mpa", result.material_inputs)

    def test_solver_probe_handles_timeout(self):
        settings = Settings(freecad_executable="freecad-test", calculix_executable="ccx-test")
        with (
            patch("app.services.fea_service.shutil.which", side_effect=["/fake/freecad", "/fake/ccx"]),
            patch("app.services.fea_service.subprocess.run", side_effect=subprocess.TimeoutExpired("solver", 8)),
        ):
            result = get_fea_capabilities(settings)
        self.assertEqual(result.status, "NOT_AVAILABLE")
        self.assertIn("TimeoutExpired", result.freecad.error)


if __name__ == "__main__":
    unittest.main()
