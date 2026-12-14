import io
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings
from app.main import app
from app.schemas.reconstruction import ReconstructionCapabilities, ReconstructionResponse
from app.services.mesh_service import get_geometry_capabilities


def make_photo_png(width: int = 160, height: int = 120) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), (20, 28, 34))
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 20, 80, 100], fill=(165, 175, 185))
    img.save(buf, format="PNG")
    return buf.getvalue()


class ValidationCalibrationAndQualityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_root = tempfile.TemporaryDirectory()
        base = Path(self.temp_root.name)
        self.test_settings = Settings(
            google_api_key="",
            gemini_model="gemini-3.5-flash-lite",
            max_upload_size_bytes=10 * 1024 * 1024,
            temp_storage_dir=base / "temp",
            uploads_storage_dir=base / "uploads",
            models_storage_dir=base / "models",
            colmap_executable="colmap-missing",
            colmap_use_gpu=False,
        )
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_root.cleanup()

    def test_colmap_runtime_cuda_and_command_capability_reporting(self) -> None:
        fake_bat = Path(self.temp_root.name) / "COLMAP.bat"
        fake_bat.write_text("@echo off\n", encoding="utf-8")
        bat_settings = self.test_settings.model_copy(update={"colmap_executable": str(fake_bat)})

        help_stdout = (
            "COLMAP 3.11\n"
            "Commands: feature_extractor exhaustive_matcher mapper model_converter "
            "image_undistorter patch_match_stereo stereo_fusion poisson_mesher\n"
        )
        with (
            patch(
                "app.services.mesh_service.probe_cuda_device",
                return_value=(True, "NVIDIA GeForce RTX 3050"),
            ),
            patch(
                "app.services.mesh_service.subprocess.run",
                return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout=help_stdout, stderr=""),
            ),
        ):
            caps = get_geometry_capabilities(bat_settings)
            self.assertTrue(caps.colmap_available)
            self.assertTrue(caps.cuda_available)
            self.assertEqual(caps.cuda_device_name, "NVIDIA GeForce RTX 3050")
            self.assertTrue(caps.colmap_dense_stereo_supported)
            self.assertIn("patch_match_stereo", caps.colmap_commands_verified)

        # Without CUDA, dense stereo compatibility is explicitly False even when COLMAP CLI runs
        with (
            patch("app.services.mesh_service.probe_cuda_device", return_value=(False, None)),
            patch(
                "app.services.mesh_service.subprocess.run",
                return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout=help_stdout, stderr=""),
            ),
        ):
            caps_nocuda = get_geometry_capabilities(bat_settings)
            self.assertTrue(caps_nocuda.colmap_available)
            self.assertFalse(caps_nocuda.cuda_available)
            self.assertFalse(caps_nocuda.colmap_dense_stereo_supported)
            self.assertIn("No CUDA GPU detected", caps_nocuda.colmap_dense_stereo_reason or "")

    def test_scale_calibration_preserves_source_and_distinguishes_provenance(self) -> None:
        fix_res = self.client.post("/api/reconstructions/fixtures/ply?kind=dense_point_cloud")
        self.assertEqual(fix_res.status_code, 200)
        fixture = ReconstructionResponse.model_validate(fix_res.json())
        self.assertIsNotNone(fixture.quality_report)
        self.assertEqual(fixture.quality_report.data_origin, "synthetic_test_fixture")
        self.assertFalse(fixture.quality_report.is_real_photogrammetry)
        self.assertFalse(fixture.quality_report.scale_calibrated)

        # Capture unmodified synthetic source PLY bytes before calibration
        orig_bytes = self.client.get(
            f"/api/reconstructions/{fixture.reconstruction_id}/model?artifact=synthetic_fixture&format=ply"
        ).content

        # Generate CPU surface mesh first
        mesh_res = self.client.post(
            f"/api/reconstructions/{fixture.reconstruction_id}/surface-mesh",
            json={
                "enable_outlier_filtering": True,
                "outlier_std_ratio": 2.5,
                "downsample_voxel_size": 0.1,
                "surface_method": "scipy_alpha_shape",
            },
        )
        self.assertEqual(mesh_res.status_code, 200)

        # Invalid calibration reference values must be rejected (422)
        self.assertEqual(
            self.client.post(
                f"/api/reconstructions/{fixture.reconstruction_id}/calibrate",
                json={"reference_length": 0, "units": "millimeters", "axis": "bbox_max_extent"},
            ).status_code,
            422,
        )

        # Valid physical reference calibration (e.g. 160 mm along max extent = X length 1.6 -> scale 100)
        cal_res = self.client.post(
            f"/api/reconstructions/{fixture.reconstruction_id}/calibrate",
            json={
                "reference_length": 160.0,
                "units": "millimeters",
                "axis": "bbox_max_extent",
                "notes": "Caliper reference across longest bracket flange",
            },
        )
        self.assertEqual(cal_res.status_code, 200, cal_res.text)
        calibrated = ReconstructionResponse.model_validate(cal_res.json())
        self.assertTrue(calibrated.is_synthetic_test_fixture)
        self.assertEqual(calibrated.scale_calibration_status, "calibrated")
        self.assertEqual(calibrated.model_units, "millimeters")
        self.assertIsNotNone(calibrated.scale_calibration_record)
        self.assertEqual(calibrated.scale_calibration_record.reference_value, 160.0)
        self.assertEqual(calibrated.scale_calibration_record.provenance, "user_provided")
        self.assertAlmostEqual(calibrated.scale_calibration_record.scale_factor, 100.0, delta=1.0)
        self.assertEqual(calibrated.geometry_metadata.measured_values[0].provenance, "user_provided")
        self.assertEqual(len(calibrated.geometry_metadata.estimated_values), 3)
        self.assertTrue(
            all(e.provenance == "estimated" for e in calibrated.geometry_metadata.estimated_values)
        )
        self.assertEqual(calibrated.quality_report.data_origin, "synthetic_test_fixture")
        self.assertTrue(calibrated.quality_report.scale_calibrated)
        self.assertGreater(calibrated.quality_report.surface_mesh_face_count or 0, 10)

        # Source unmodified artifact bytes must still be byte-for-byte intact
        after_bytes = self.client.get(
            f"/api/reconstructions/{fixture.reconstruction_id}/model?artifact=synthetic_fixture&format=ply"
        ).content
        self.assertEqual(orig_bytes, after_bytes)

        # Calibrated GLB download succeeds cleanly
        cal_glb = self.client.get(
            f"/api/reconstructions/{fixture.reconstruction_id}/model?artifact=calibrated_model&format=glb"
        )
        self.assertEqual(cal_glb.status_code, 200)
        self.assertGreater(len(cal_glb.content), 100)

    def test_calibration_rejects_flat_axis_unsupported_by_geometry(self) -> None:
        fix_res = self.client.post("/api/reconstructions/fixtures/ply?kind=point_cloud")
        job_id = fix_res.json()["reconstruction_id"]
        # Overwrite synthetic_fixture.ply with a strictly 2D planar XY cloud (zero Z extent)
        pts = np.column_stack([np.linspace(0, 2, 16), np.linspace(0, 1, 16), np.zeros(16)])
        ply_path = self.test_settings.models_storage_dir / job_id / "synthetic_fixture.ply"
        raw = trimesh.PointCloud(pts).export(file_type="ply")
        ply_path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))

        bad_axis_res = self.client.post(
            f"/api/reconstructions/{job_id}/calibrate",
            json={"reference_length": 50.0, "units": "millimeters", "axis": "bbox_z"},
        )
        self.assertEqual(bad_axis_res.status_code, 422)
        self.assertEqual(bad_axis_res.json()["detail"]["code"], "unsupported_reference_axis")

    def test_real_photogrammetry_quality_report_vs_synthetic_provenance(self) -> None:
        fake_bat = Path(self.temp_root.name) / "COLMAP.bat"
        fake_bat.write_text("@echo off\n", encoding="utf-8")
        bat_settings = self.test_settings.model_copy(update={"colmap_executable": str(fake_bat)})
        app.dependency_overrides[get_settings] = lambda: bat_settings

        def fake_subprocess_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
            subcmd = cmd[3] if cmd[:2] == ["cmd.exe", "/c"] else cmd[1]
            if subcmd in ("-h", "help"):
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout="COLMAP 3.11\nfeature_extractor mapper stereo_fusion\n",
                    stderr="",
                )
            if subcmd == "mapper":
                sz = Path(kwargs["cwd"]) / "sparse" / "0"
                sz.mkdir(parents=True, exist_ok=True)
                # Report 2 of 3 input images registered to test honest registration warnings
                (sz / "images.bin").write_bytes(struct.pack("<Q", 2) + b"\x00" * 8)
            elif subcmd == "model_converter":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                raw = trimesh.PointCloud([[float(i), float(i % 4), 0.2] for i in range(18)]).export(
                    file_type="ply"
                )
                out_path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with (
            patch("app.services.mesh_service.subprocess.run", side_effect=fake_subprocess_run),
            patch("app.services.multiview_service.subprocess.run", side_effect=fake_subprocess_run),
        ):
            res = self.client.post(
                "/api/reconstructions",
                data={"mode": "multi_view_photogrammetry", "multiview_target": "sparse_only"},
                files=[
                    ("images", ("img1.png", make_photo_png(), "image/png")),
                    ("images", ("img2.png", make_photo_png(), "image/png")),
                    ("images", ("img3.png", make_photo_png(), "image/png")),
                ],
            )
            self.assertEqual(res.status_code, 202)
            job = ReconstructionResponse.model_validate(
                self.client.get(f"/api/reconstructions/{res.json()['reconstruction_id']}").json()
            )
            self.assertEqual(job.status, "completed")
            self.assertFalse(job.is_synthetic_test_fixture)
            self.assertIsNotNone(job.quality_report)
            self.assertEqual(job.quality_report.data_origin, "real_photogrammetry")
            self.assertTrue(job.quality_report.is_real_photogrammetry)
            self.assertEqual(job.quality_report.input_image_count, 3)
            self.assertEqual(job.quality_report.registered_image_count, 2)
            self.assertEqual(job.quality_report.sparse_point_count, 18)
            self.assertIsNone(job.quality_report.dense_point_count)
            self.assertFalse(job.quality_report.scale_calibrated)
            self.assertTrue(
                any("Only 2 of 3" in w for w in job.quality_report.warnings)
            )
            self.assertTrue(
                any("uncalibrated" in w.lower() for w in job.quality_report.warnings)
            )


if __name__ == "__main__":
    unittest.main()
