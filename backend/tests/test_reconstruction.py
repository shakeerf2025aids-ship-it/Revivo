import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import trimesh

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings
from app.main import app
from app.schemas.reconstruction import (
    GeometryMetadataResponse,
    ReconstructionResponse,
)
from app.services.mesh_service import (
    GeometryProcessingError,
    cleanup_mesh,
    compute_bounding_box,
    export_mesh,
    load_mesh,
    load_point_cloud,
)
from app.services.multiview_service import (
    MultiViewReconstructionError,
    run_multiview_reconstruction,
)


def make_bracket_png(width: int = 240, height: int = 180) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), (20, 28, 34))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 30, 85, 145], fill=(165, 175, 185))
    draw.rectangle([40, 110, 195, 145], fill=(155, 165, 175))
    img.save(buf, format="PNG")
    return buf.getvalue()


class GeometryAndReconstructionTests(unittest.TestCase):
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
            colmap_executable="colmap-nonexistent-binary",
        )
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_root.cleanup()

    def test_capabilities_endpoint(self) -> None:
        res = self.client.get("/api/reconstructions/capabilities")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["trimesh_available"])
        self.assertFalse(body["colmap_available"])
        self.assertIn("glb", body["supported_export_formats"])
        self.assertIn("stl", body["supported_export_formats"])

    def test_bounding_box_cleanup_and_export(self) -> None:
        mesh = trimesh.creation.box(extents=[2.0, 1.5, 0.5])
        cleaned, report = cleanup_mesh(mesh)
        self.assertTrue(report.is_watertight)
        bbox = compute_bounding_box(cleaned, units="arbitrary_model_units")
        self.assertEqual(bbox.units, "arbitrary_model_units")
        self.assertEqual(bbox.dimensions, [2.0, 1.5, 0.5])

        out_dir = Path(self.temp_root.name) / "mesh_export"
        exported = export_mesh(cleaned, out_dir, base_name="test_box", formats=("glb", "stl"))
        self.assertTrue(exported["glb"].is_file())
        self.assertTrue(exported["stl"].is_file())

        reloaded_glb = load_mesh(exported["glb"])
        reloaded_stl = load_mesh(exported["stl"])
        self.assertGreater(len(reloaded_glb.vertices), 0)
        self.assertGreater(len(reloaded_stl.faces), 0)

    def test_point_cloud_loading_and_validation(self) -> None:
        ply_path = Path(self.temp_root.name) / "sample.ply"
        cloud = trimesh.PointCloud([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 2.0, 3.0]])
        ply_path.write_bytes(cloud.export(file_type="ply"))

        loaded = load_point_cloud(ply_path)
        self.assertEqual(len(loaded.vertices), 3)
        bbox = compute_bounding_box(loaded)
        self.assertEqual(bbox.dimensions, [1.0, 2.0, 3.0])

        with self.assertRaises(GeometryProcessingError):
            load_mesh(Path(self.temp_root.name) / "missing.glb")

    def test_single_image_reconstruction_api_geometry_and_model_export(self) -> None:
        png_bytes = make_bracket_png()
        create_res = self.client.post(
            "/api/reconstructions",
            data={
                "mode": "single_image_approx",
                "profile_type": "l_bracket",
                "base_length_units": "2.4",
                "flange_height_units": "1.2",
                "width_units": "1.0",
                "thickness_units": "0.2",
            },
            files=[("images", ("../evil/bracket.png", png_bytes, "image/png"))],
        )
        self.assertEqual(create_res.status_code, 202, create_res.text)
        created = ReconstructionResponse.model_validate(create_res.json())
        self.assertEqual(created.mode, "single_image_approx")
        self.assertEqual(len(created.source_images), 1)
        self.assertEqual(created.source_images[0].original_filename_sanitized, "bracket.png")

        # TestClient runs BackgroundTasks synchronously before returning response, so status is completed.
        status_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}")
        self.assertEqual(status_res.status_code, 200)
        job = ReconstructionResponse.model_validate(status_res.json())
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.model_units, "arbitrary_model_units")
        self.assertEqual(job.scale_calibration_status, "uncalibrated")
        self.assertIsNone(job.quality_assessment)
        self.assertIsNone(job.confidence_score)
        self.assertFalse(job.manufacturing_ready)
        self.assertFalse(job.is_parametric_cad)
        self.assertFalse(job.structural_safety_verified)
        self.assertGreater(job.vertex_count or 0, 0)
        self.assertGreater(job.face_count or 0, 0)
        self.assertEqual(job.bounding_box.dimensions, [2.4, 1.2, 1.0])

        geo_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}/geometry")
        self.assertEqual(geo_res.status_code, 200)
        geo = GeometryMetadataResponse.model_validate(geo_res.json())
        self.assertEqual(geo.measured_values, [])
        self.assertGreater(len(geo.assumed_values), 0)
        self.assertEqual(geo.model_units, "arbitrary_model_units")

        glb_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}/model?format=glb")
        self.assertEqual(glb_res.status_code, 200)
        self.assertEqual(glb_res.headers["content-type"], "model/gltf-binary")
        self.assertGreater(len(glb_res.content), 100)

        stl_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}/model?format=stl")
        self.assertEqual(stl_res.status_code, 200)
        self.assertGreater(len(stl_res.content), 84)

        # Edit assumptions and regenerate mesh
        patch_res = self.client.patch(
            f"/api/reconstructions/{created.reconstruction_id}/assumptions",
            json={
                "profile_type": "plate",
                "base_length_units": 3.0,
                "flange_height_units": 1.0,
                "width_units": 1.5,
                "thickness_units": 0.25,
            },
        )
        self.assertEqual(patch_res.status_code, 200)
        patched = ReconstructionResponse.model_validate(patch_res.json())
        self.assertEqual(patched.bounding_box.dimensions, [3.0, 0.25, 1.5])
        self.assertEqual(patched.model_units, "arbitrary_model_units")
        self.assertEqual(patched.scale_calibration_status, "uncalibrated")

        # Optional user-provided scale calibration converts model units to millimeters cleanly
        cal_res = self.client.patch(
            f"/api/reconstructions/{created.reconstruction_id}/assumptions",
            json={
                "profile_type": "plate",
                "base_length_units": 2.0,
                "flange_height_units": 1.0,
                "width_units": 1.0,
                "thickness_units": 0.2,
                "calibrated_base_length_mm": 100.0,
            },
        )
        self.assertEqual(cal_res.status_code, 200)
        calibrated = ReconstructionResponse.model_validate(cal_res.json())
        self.assertEqual(calibrated.model_units, "millimeters")
        self.assertEqual(calibrated.scale_calibration_status, "calibrated")
        self.assertEqual(calibrated.bounding_box.dimensions, [100.0, 10.0, 50.0])
        self.assertEqual(calibrated.geometry_metadata.measured_values[0].provenance, "user_provided")

    def test_multiview_validation_and_missing_colmap_failure(self) -> None:
        png1 = make_bracket_png()
        png2 = make_bracket_png(220, 160)

        # Unsupported format in multi-view image set
        bad_format = self.client.post(
            "/api/reconstructions",
            data={"mode": "multi_view_photogrammetry"},
            files=[
                ("images", ("view1.png", png1, "image/png")),
                ("images", ("view2.webp", b"RIFF0000WEBP", "image/webp")),
            ],
        )
        self.assertEqual(bad_format.status_code, 415)

        # Corrupted image in multi-view set cleans up partial uploads
        bad_corrupt = self.client.post(
            "/api/reconstructions",
            data={"mode": "multi_view_photogrammetry"},
            files=[
                ("images", ("view1.png", png1, "image/png")),
                ("images", ("view2.png", b"corrupt-bytes", "image/png")),
            ],
        )
        self.assertEqual(bad_corrupt.status_code, 400)
        self.assertEqual(list(self.test_settings.uploads_storage_dir.iterdir()), [])

        # Valid 2-image multi-view upload fails honestly because COLMAP is unavailable
        res = self.client.post(
            "/api/reconstructions",
            data={"mode": "multi_view_photogrammetry"},
            files=[
                ("images", ("view_a.png", png1, "image/png")),
                ("images", ("view_b.png", png2, "image/png")),
            ],
        )
        self.assertEqual(res.status_code, 202)
        created = ReconstructionResponse.model_validate(res.json())

        status_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}")
        self.assertEqual(status_res.status_code, 200)
        job = ReconstructionResponse.model_validate(status_res.json())
        self.assertEqual(job.status, "failed")
        self.assertEqual([s.order_index for s in job.source_images], [0, 1])
        self.assertEqual(
            [s.original_filename_sanitized for s in job.source_images],
            ["view_a.png", "view_b.png"],
        )
        self.assertTrue(any("COLMAP" in msg for msg in job.processing_errors))

        # Geometry and model endpoints refuse failed reconstruction
        self.assertEqual(
            self.client.get(f"/api/reconstructions/{created.reconstruction_id}/geometry").status_code,
            422,
        )
        self.assertEqual(
            self.client.get(f"/api/reconstructions/{created.reconstruction_id}/model").status_code,
            409,
        )

    def test_multiview_colmap_failure_when_no_sparse_model(self) -> None:
        img_dir = Path(self.temp_root.name) / "mv_imgs"
        out_dir = Path(self.temp_root.name) / "mv_out"
        img_dir.mkdir()
        out_dir.mkdir()
        (img_dir / "view_001.png").write_bytes(make_bracket_png())
        (img_dir / "view_002.png").write_bytes(make_bracket_png())

        def fake_colmap_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            # Simulate feature extraction / matcher / mapper succeeding with exit 0 but producing no sparse/0.
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as ctx:
            run_multiview_reconstruction(
                reconstruction_id="0123456789abcdef",
                image_dir=img_dir,
                output_dir=out_dir,
                settings=self.test_settings,
                command_runner=fake_colmap_runner,
                colmap_available_override=True,
            )
        self.assertEqual(ctx.exception.code, "colmap_no_sparse_model")

    def test_multiview_colmap_success_with_mocked_ply_output(self) -> None:
        img_dir = Path(self.temp_root.name) / "mv_imgs_ok"
        out_dir = Path(self.temp_root.name) / "mv_out_ok"
        img_dir.mkdir()
        out_dir.mkdir()
        (img_dir / "view_001.png").write_bytes(make_bracket_png())
        (img_dir / "view_002.png").write_bytes(make_bracket_png())

        executed_commands: list[list[str]] = []

        def fake_colmap_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            executed_commands.append(cmd)
            subcommand = cmd[1]
            if subcommand == "mapper":
                (cwd / "sparse" / "0").mkdir(parents=True, exist_ok=True)
            elif subcommand == "model_converter":
                out_idx = cmd.index("--output_path") + 1
                ply_target = Path(cmd[out_idx])
                pts = [[float(i), float(i % 3), 0.5] for i in range(15)]
                ply_bytes = trimesh.PointCloud(pts).export(file_type="ply")
                ply_target.write_bytes(ply_bytes if isinstance(ply_bytes, bytes) else ply_bytes.encode("utf-8"))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        result = run_multiview_reconstruction(
            reconstruction_id="0123456789abcdef",
            image_dir=img_dir,
            output_dir=out_dir,
            settings=self.test_settings,
            command_runner=fake_colmap_runner,
            colmap_available_override=True,
        )
        self.assertEqual([c[1] for c in executed_commands], ["feature_extractor", "exhaustive_matcher", "mapper", "model_converter"])
        self.assertEqual(result.model_format, "ply")
        self.assertEqual(result.geometry_metadata.point_count, 15)
        self.assertEqual(result.geometry_metadata.model_units, "arbitrary_model_units")
        self.assertFalse(result.geometry_metadata.scale_calibrated)

    def test_synthetic_ply_fixtures_api_for_point_cloud_and_mesh(self) -> None:
        for kind, expect_faces in [("point_cloud", False), ("mesh", True)]:
            res = self.client.post(f"/api/reconstructions/fixtures/ply?kind={kind}")
            self.assertEqual(res.status_code, 200, res.text)
            job = ReconstructionResponse.model_validate(res.json())
            self.assertTrue(job.is_synthetic_test_fixture)
            self.assertEqual(job.mode, "synthetic_ply_fixture")
            self.assertEqual(job.model_format, "ply")
            self.assertEqual(job.model_units, "arbitrary_model_units")
            self.assertEqual(job.scale_calibration_status, "uncalibrated")

            ply_res = self.client.get(f"/api/reconstructions/{job.reconstruction_id}/model?format=ply")
            self.assertEqual(ply_res.status_code, 200)
            self.assertGreater(len(ply_res.content), 50)
            if expect_faces:
                self.assertGreater(job.face_count or 0, 0)
            else:
                self.assertEqual(job.face_count, 0)
                self.assertGreater(job.point_count or 0, 0)

    def test_invalid_and_missing_reconstruction_ids(self) -> None:
        self.assertEqual(self.client.get("/api/reconstructions/../../etc").status_code, 404)
        self.assertEqual(self.client.get("/api/reconstructions/bad-id!").status_code, 400)
        self.assertEqual(self.client.get("/api/reconstructions/abcdef0123456789").status_code, 404)


if __name__ == "__main__":
    unittest.main()
