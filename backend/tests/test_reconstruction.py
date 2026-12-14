import io
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
    build_colmap_command,
    cleanup_mesh,
    compute_bounding_box,
    export_mesh,
    load_mesh,
    load_point_cloud,
    probe_colmap_executable,
)
from app.services.multiview_service import (
    MultiViewReconstructionError,
    parse_registered_image_count,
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
        self.assertEqual(result.source_image_count, 2)
        self.assertIsNone(result.registered_image_count)

    def test_windows_colmap_launcher_and_operational_probe(self) -> None:
        fake_bat = Path(self.temp_root.name) / "COLMAP.bat"
        fake_bat.write_text("@echo off\necho fake", encoding="utf-8")
        fake_exe = Path(self.temp_root.name) / "colmap.exe"
        fake_exe.write_bytes(b"not-a-real-binary")

        bat_cmd = build_colmap_command(str(fake_bat), ["-h"], platform_name="nt")
        self.assertEqual(bat_cmd[:2], ["cmd.exe", "/c"])
        self.assertEqual(bat_cmd[2:], [str(fake_bat.resolve()), "-h"])

        exe_cmd = build_colmap_command(str(fake_exe), ["mapper"], platform_name="nt")
        self.assertEqual(exe_cmd, [str(fake_exe.resolve()), "mapper"])

        bat_settings = self.test_settings.model_copy(update={"colmap_executable": str(fake_bat)})

        # File exists, but execution fails -> MUST NOT be marked operational
        with patch("app.services.mesh_service.subprocess.run", side_effect=OSError("Blocked by policy")):
            probe = probe_colmap_executable(bat_settings)
            self.assertFalse(probe.operational)
            self.assertIn("failed to start", probe.error or "")

        # Non-zero exit code -> not operational
        with patch(
            "app.services.mesh_service.subprocess.run",
            return_value=subprocess.CompletedProcess(args=bat_cmd, returncode=1, stdout="", stderr="Missing CUDA"),
        ):
            probe = probe_colmap_executable(bat_settings)
            self.assertFalse(probe.operational)
            self.assertIn("exited with code 1", probe.error or "")

        # Zero exit code -> operational with version
        with patch(
            "app.services.mesh_service.subprocess.run",
            return_value=subprocess.CompletedProcess(args=bat_cmd, returncode=0, stdout="COLMAP 3.11\nUsage", stderr=""),
        ):
            probe = probe_colmap_executable(bat_settings)
            self.assertTrue(probe.operational)
            self.assertEqual(probe.version, "COLMAP 3.11")

    def test_multiview_colmap_errors_timeout_and_zero_registered_images(self) -> None:
        img_dir = Path(self.temp_root.name) / "mv_err_imgs"
        out_dir = Path(self.temp_root.name) / "mv_err_out"
        img_dir.mkdir()
        out_dir.mkdir()
        (img_dir / "view_001.png").write_bytes(make_bracket_png())
        (img_dir / "view_002.png").write_bytes(make_bracket_png())

        # Launcher OSError
        def failing_launcher(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            raise OSError("Windows launcher error")

        with self.assertRaises(MultiViewReconstructionError) as os_ctx:
            run_multiview_reconstruction("0123456789abcdef", img_dir, out_dir, self.test_settings, failing_launcher, True)
        self.assertEqual(os_ctx.exception.code, "colmap_feature_extraction_launcher_error")

        # Non-zero exit code during matching (e.g. matching failure)
        def failing_matcher(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            if cmd[1] == "exhaustive_matcher":
                return subprocess.CompletedProcess(args=cmd, returncode=2, stdout="", stderr="No matching image pairs")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as match_ctx:
            run_multiview_reconstruction("0123456789abcdef", img_dir, out_dir, self.test_settings, failing_matcher, True)
        self.assertEqual(match_ctx.exception.code, "colmap_feature_matching_failed")
        self.assertIn("No matching image pairs", match_ctx.exception.message)

        # TimeoutExpired
        def timing_out_mapper(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            if cmd[1] == "mapper":
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=300)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as to_ctx:
            run_multiview_reconstruction("0123456789abcdef", img_dir, out_dir, self.test_settings, timing_out_mapper, True)
        self.assertEqual(to_ctx.exception.code, "colmap_sparse_mapping_timeout")

        # Zero registered images reported in sparse/0/images.txt
        def zero_registered_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            if cmd[1] == "mapper":
                sparse_zero = cwd / "sparse" / "0"
                sparse_zero.mkdir(parents=True, exist_ok=True)
                (sparse_zero / "images.txt").write_text("# Number of images: 0, mean observations per image: 0\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as zero_ctx:
            run_multiview_reconstruction("0123456789abcdef", img_dir, out_dir, self.test_settings, zero_registered_runner, True)
        self.assertEqual(zero_ctx.exception.code, "colmap_zero_registered_images")
        self.assertEqual(zero_ctx.exception.registered_image_count, 0)

        # Binary images.bin parsing check
        bin_dir = Path(self.temp_root.name) / "bin_parse"
        bin_dir.mkdir()
        (bin_dir / "images.bin").write_bytes(struct.pack("<Q", 4) + b"\x00" * 16)
        self.assertEqual(parse_registered_image_count(bin_dir), 4)

    def test_multiview_api_with_registered_counts_and_intermediate_cleanup(self) -> None:
        fake_bat = Path(self.temp_root.name) / "COLMAP.bat"
        fake_bat.write_text("@echo off\n", encoding="utf-8")
        bat_settings = self.test_settings.model_copy(update={"colmap_executable": str(fake_bat)})
        app.dependency_overrides[get_settings] = lambda: bat_settings

        def fake_subprocess_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
            subcmd = cmd[3] if cmd[:2] == ["cmd.exe", "/c"] else cmd[1]
            if subcmd == "-h":
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="COLMAP 3.11\n", stderr="")
            if subcmd == "mapper":
                cwd = Path(kwargs["cwd"])
                sparse_zero = cwd / "sparse" / "0"
                sparse_zero.mkdir(parents=True, exist_ok=True)
                (sparse_zero / "images.bin").write_bytes(struct.pack("<Q", 3) + b"\x00" * 8)
            elif subcmd == "model_converter":
                out_idx = cmd.index("--output_path") + 1
                ply_target = Path(cmd[out_idx])
                pts = [[float(i), float(i % 4), 0.25] for i in range(24)]
                ply_bytes = trimesh.PointCloud(pts).export(file_type="ply")
                ply_target.write_bytes(ply_bytes if isinstance(ply_bytes, bytes) else ply_bytes.encode("utf-8"))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with (
            patch("app.services.mesh_service.subprocess.run", side_effect=fake_subprocess_run),
            patch("app.services.multiview_service.subprocess.run", side_effect=fake_subprocess_run),
        ):
            res = self.client.post(
                "/api/reconstructions",
                data={"mode": "multi_view_photogrammetry"},
                files=[
                    ("images", ("a.png", make_bracket_png(), "image/png")),
                    ("images", ("b.png", make_bracket_png(220, 160), "image/png")),
                    ("images", ("c.png", make_bracket_png(200, 150), "image/png")),
                ],
            )
            self.assertEqual(res.status_code, 202, res.text)
            created = ReconstructionResponse.model_validate(res.json())

            status_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}")
            self.assertEqual(status_res.status_code, 200)
            job = ReconstructionResponse.model_validate(status_res.json())
            self.assertEqual(job.status, "completed")
            self.assertEqual(job.source_image_count, 3)
            self.assertEqual(job.registered_image_count, 3)
            self.assertTrue(job.intermediate_artifacts_retained)
            self.assertEqual(job.model_units, "arbitrary_model_units")
            self.assertEqual(job.scale_calibration_status, "uncalibrated")

            # Cleanup intermediates endpoint removes colmap_work while keeping final PLY intact
            clean_res = self.client.delete(f"/api/reconstructions/{created.reconstruction_id}/intermediates")
            self.assertEqual(clean_res.status_code, 200)
            self.assertEqual(clean_res.json()["removed_paths"], ["colmap_work"])
            self.assertFalse(clean_res.json()["intermediate_artifacts_retained"])

            model_res = self.client.get(f"/api/reconstructions/{created.reconstruction_id}/model?format=ply")
            self.assertEqual(model_res.status_code, 200)
            self.assertGreater(len(model_res.content), 50)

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
