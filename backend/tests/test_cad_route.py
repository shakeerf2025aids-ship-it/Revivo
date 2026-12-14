import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings
from app.main import app
from app.schemas.reconstruction import ReconstructionResponse, SingleViewAssumptions
from app.services.reconstruction_manager import reconstruction_manager


class ParameterizedCadRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.settings = Settings(
            google_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            max_upload_size_bytes=10 * 1024 * 1024,
            temp_storage_dir=root / "temp",
            uploads_storage_dir=root / "uploads",
            models_storage_dir=root / "models",
            colmap_executable="colmap-missing",
            openscad_executable="openscad-missing",
        )
        app.dependency_overrides[get_settings] = lambda: self.settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.client.close()
        self.temp_dir.cleanup()

    def _save_job(self, status: str = "completed", mode: str = "single_image_approx") -> str:
        reconstruction_id = reconstruction_manager.new_job_id()
        response = ReconstructionResponse(
            reconstruction_id=reconstruction_id,
            mode=mode,
            status=status,
            reconstruction_method="test fixture",
            editable_assumptions=(
                SingleViewAssumptions(profile_type="l_bracket")
                if mode == "single_image_approx"
                else None
            ),
        )
        reconstruction_manager._save_job(self.settings, response)
        return reconstruction_id

    def test_downloads_scad_source_for_completed_single_view_job(self) -> None:
        reconstruction_id = self._save_job()
        response = self.client.get(
            f"/api/reconstructions/{reconstruction_id}/cad-source"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/x-openscad", response.headers["content-type"])
        self.assertIn("l_bracket();", response.text)

    def test_rejects_cad_source_while_reconstruction_is_processing(self) -> None:
        reconstruction_id = self._save_job(status="processing")
        response = self.client.get(
            f"/api/reconstructions/{reconstruction_id}/cad-source"
        )
        self.assertEqual(response.status_code, 409)

    def test_rejects_cad_source_for_multiview_job(self) -> None:
        reconstruction_id = self._save_job(mode="multi_view_photogrammetry")
        response = self.client.get(
            f"/api/reconstructions/{reconstruction_id}/cad-source"
        )
        self.assertEqual(response.status_code, 422)

    def test_cad_spec_endpoint_computes_canonical_holes_and_rejects_invalid(self) -> None:
        valid_res = self.client.post(
            "/api/reconstructions/cad-spec",
            json=SingleViewAssumptions(profile_type="l_bracket").model_dump(),
        )
        self.assertEqual(valid_res.status_code, 200)
        body = valid_res.json()
        self.assertEqual(body["expected_hole_count"], 3)
        self.assertEqual(len(body["base_hole_centers"]), 2)
        self.assertEqual(len(body["upright_hole_center"]), 2)

        invalid_res = self.client.post(
            "/api/reconstructions/cad-spec",
            json=SingleViewAssumptions(
                profile_type="l_bracket",
                base_length_units=1.0,
                mount_hole_diameter_units=0.6,
                mount_hole_edge_offset_units=0.3,
            ).model_dump(),
        )
        self.assertEqual(invalid_res.status_code, 422)

    def test_cad_render_reports_not_available_when_openscad_missing(self) -> None:
        reconstruction_id = self._save_job()
        with patch("app.services.cad_service.shutil.which", return_value=None):
            render_res = self.client.post(
                f"/api/reconstructions/{reconstruction_id}/cad-render",
                json={"dimension_tolerance": 0.05},
            )
        self.assertEqual(render_res.status_code, 200)
        report = render_res.json()["cad_report"]
        self.assertFalse(report["openscad_available"])
        self.assertEqual(report["rendering_status"], "NOT_AVAILABLE")

        stl_res = self.client.get(f"/api/reconstructions/{reconstruction_id}/cad-stl")
        self.assertEqual(stl_res.status_code, 409)

    def test_cad_render_and_stl_download_with_mocked_openscad(self) -> None:
        reconstruction_id = self._save_job()

        def fake_subprocess_run(cmd, **kwargs):
            if "--version" in cmd:
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout="",
                    stderr="OpenSCAD version 2021.01",
                )
            out_stl = Path(cmd[cmd.index("-o") + 1])
            box = trimesh.creation.box(extents=[1.6, 1.0, 0.9])
            box.apply_translation(np.array([0.8, 0.5, 0.45]))
            box.export(out_stl)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="Done")

        with (
            patch("app.services.cad_service.shutil.which", return_value="/mock/openscad"),
            patch("app.services.cad_service.subprocess.run", side_effect=fake_subprocess_run),
        ):
            render_res = self.client.post(
                f"/api/reconstructions/{reconstruction_id}/cad-render",
                json={"dimension_tolerance": 0.05},
            )
        self.assertEqual(render_res.status_code, 200)
        payload = render_res.json()
        self.assertEqual(payload["cad_report"]["rendering_status"], "PASS")
        self.assertEqual(payload["cad_report"]["stl_export_status"], "PASS")
        self.assertEqual(payload["cad_report"]["actual_bounding_box"], [1.6, 1.0, 0.9])

        stl_res = self.client.get(f"/api/reconstructions/{reconstruction_id}/cad-stl")
        self.assertEqual(stl_res.status_code, 200)
        self.assertIn("attachment;", stl_res.headers.get("content-disposition", ""))
        self.assertGreater(len(stl_res.content), 84)


if __name__ == "__main__":
    unittest.main()
