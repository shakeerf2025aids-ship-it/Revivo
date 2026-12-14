import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
