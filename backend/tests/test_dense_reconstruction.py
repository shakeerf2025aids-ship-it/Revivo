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
from app.schemas.reconstruction import MultiViewOptions, ReconstructionResponse
from app.services.mesh_service import GeometryProcessingError, load_raw_point_cloud
from app.services.multiview_service import MultiViewReconstructionError, run_multiview_reconstruction
from app.services.point_cloud_service import filter_and_downsample_point_cloud
from app.services.surface_mesh_service import (
    SurfaceReconstructionError,
    inspect_mesh_topology,
    reconstruct_surface_alpha_shape,
)


def make_test_png(width: int = 160, height: int = 120) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), (20, 28, 34))
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 20, 70, 100], fill=(165, 175, 185))
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_l_bracket_cloud(count: int = 400) -> trimesh.PointCloud:
    base = trimesh.creation.box(
        extents=[1.6, 0.16, 0.9],
        transform=trimesh.transformations.translation_matrix([0.0, 0.08, 0.0]),
    )
    upright = trimesh.creation.box(
        extents=[1.6, 0.84, 0.16],
        transform=trimesh.transformations.translation_matrix([0.0, 0.58, -0.37]),
    )
    solid = trimesh.util.concatenate([base, upright])
    sampled, _ = trimesh.sample.sample_surface_even(solid, count=count, seed=7)
    return trimesh.PointCloud(np.asarray(sampled, dtype=np.float64))


def write_ply_with_nan_and_outlier(path: Path) -> None:
    pts = make_l_bracket_cloud(300).vertices
    header = (
        "ply\n"
        "format ascii 1.0\n"
        f"element vertex {len(pts) + 2}\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "end_header\n"
    )
    lines = [f"{p[0]:.6f} {p[1]:.6f} {p[2]:.6f}\n" for p in pts]
    lines.append("nan 0.0 0.0\n")
    lines.append("99.0 99.0 99.0\n")
    path.write_text(header + "".join(lines), encoding="utf-8")


class DenseAndSurfaceMeshTests(unittest.TestCase):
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
            colmap_executable="colmap-mock",
            colmap_use_gpu=False,
        )
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_root.cleanup()

    def test_point_cloud_invalid_removal_outlier_filter_and_voxel_downsample(self) -> None:
        raw_path = Path(self.temp_root.name) / "raw_dense.ply"
        write_ply_with_nan_and_outlier(raw_path)

        raw_cloud = load_raw_point_cloud(raw_path)
        filtered, report = filter_and_downsample_point_cloud(
            raw_cloud,
            remove_outliers=True,
            outlier_std_ratio=2.0,
            voxel_size=0.25,
        )
        self.assertEqual(report.removed_invalid_points, 1)
        self.assertGreaterEqual(report.removed_outlier_points, 1)
        self.assertLess(report.downsampled_point_count, report.valid_point_count)
        self.assertTrue(report.source_preserved)
        self.assertTrue(np.all(np.isfinite(filtered.vertices)))
        self.assertEqual(report.downsample_voxel_size, 0.25)

    def test_surface_alpha_shape_and_failure_on_coplanar_or_insufficient_points(self) -> None:
        cloud = make_l_bracket_cloud(450)
        mesh, report = reconstruct_surface_alpha_shape(cloud)
        self.assertTrue(report.succeeded)
        self.assertGreater(report.face_count or 0, 100)
        self.assertTrue(report.valid_normals)
        self.assertEqual(report.connected_components, 1)
        self.assertTrue(report.is_watertight)

        topo = inspect_mesh_topology(mesh)
        self.assertEqual(topo["connected_components"], 1)

        # Coplanar points cannot form 3D tetrahedra -> fails honestly
        xs, ys = np.meshgrid(np.linspace(0, 1, 5), np.linspace(0, 1, 5))
        planar = np.column_stack([xs.ravel(), ys.ravel(), np.zeros(25)])
        with self.assertRaises(SurfaceReconstructionError) as planar_ctx:
            reconstruct_surface_alpha_shape(trimesh.PointCloud(planar))
        self.assertEqual(planar_ctx.exception.code, "coplanar_or_degenerate_points")
        self.assertIsNotNone(planar_ctx.exception.report)
        self.assertFalse(planar_ctx.exception.report.succeeded)

        # Too few points (< 8)
        with self.assertRaises(SurfaceReconstructionError) as small_ctx:
            reconstruct_surface_alpha_shape(trimesh.PointCloud(np.eye(3)))
        self.assertEqual(small_ctx.exception.code, "insufficient_points_for_mesh")

    def test_mocked_full_dense_and_surface_pipeline_preserves_sparse_and_raw_artifacts(self) -> None:
        img_dir = Path(self.temp_root.name) / "mv_dense_imgs"
        out_dir = Path(self.temp_root.name) / "mv_dense_out"
        img_dir.mkdir()
        out_dir.mkdir()
        (img_dir / "view_001.png").write_bytes(make_test_png())
        (img_dir / "view_002.png").write_bytes(make_test_png())

        executed: list[list[str]] = []

        def fake_dense_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            executed.append(cmd)
            subcmd = cmd[1]
            if subcmd == "mapper":
                sparse_zero = cwd / "sparse" / "0"
                sparse_zero.mkdir(parents=True, exist_ok=True)
                (sparse_zero / "images.bin").write_bytes(struct.pack("<Q", 2) + b"\x00" * 8)
            elif subcmd == "model_converter":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                pts = [[float(i), float(i % 4), 0.1] for i in range(25)]
                raw = trimesh.PointCloud(pts).export(file_type="ply")
                out_path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
            elif subcmd == "stereo_fusion":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                write_ply_with_nan_and_outlier(out_path)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        result = run_multiview_reconstruction(
            reconstruction_id="fedcba9876543210",
            image_dir=img_dir,
            output_dir=out_dir,
            settings=self.test_settings,
            command_runner=fake_dense_runner,
            colmap_available_override=True,
            options=MultiViewOptions(
                target="dense_and_mesh",
                enable_outlier_filtering=True,
                downsample_voxel_size=0.15,
                surface_method="scipy_alpha_shape",
            ),
        )

        # Verify CPU-only SIFT flags were passed on feature_extractor & exhaustive_matcher
        self.assertIn("--SiftExtraction.use_gpu", executed[0])
        self.assertIn("--SiftMatching.use_gpu", executed[1])

        subcommands = [c[1] for c in executed]
        self.assertEqual(
            subcommands,
            [
                "feature_extractor",
                "exhaustive_matcher",
                "mapper",
                "model_converter",
                "image_undistorter",
                "patch_match_stereo",
                "stereo_fusion",
            ],
        )

        self.assertEqual(result.reconstruction_stage, "surface_mesh")
        artifact_kinds = [a.artifact_kind for a in result.artifacts]
        self.assertEqual(
            artifact_kinds,
            ["sparse_point_cloud", "dense_point_cloud_raw", "dense_point_cloud_filtered", "surface_mesh"],
        )
        self.assertTrue((out_dir / "sparse_point_cloud.ply").is_file())
        self.assertTrue((out_dir / "dense_point_cloud.ply").is_file())
        self.assertTrue((out_dir / "dense_filtered.ply").is_file())
        self.assertTrue((out_dir / "surface_mesh.glb").is_file())
        self.assertIsNotNone(result.point_cloud_report)
        self.assertEqual(result.point_cloud_report.removed_invalid_points, 1)
        self.assertIsNotNone(result.surface_mesh_report)
        self.assertTrue(result.surface_mesh_report.succeeded)

    def test_dense_stage_failures_do_not_fabricate_dense_outputs(self) -> None:
        img_dir = Path(self.temp_root.name) / "mv_fail_imgs"
        out_dir = Path(self.temp_root.name) / "mv_fail_out"
        img_dir.mkdir()
        out_dir.mkdir()
        (img_dir / "view_001.png").write_bytes(make_test_png())
        (img_dir / "view_002.png").write_bytes(make_test_png())

        # Case 1: patch_match_stereo fails (e.g. no CUDA GPU in CPU-only host)
        def stereo_fail_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            subcmd = cmd[1]
            if subcmd == "mapper":
                sz = cwd / "sparse" / "0"
                sz.mkdir(parents=True, exist_ok=True)
                (sz / "images.bin").write_bytes(struct.pack("<Q", 2) + b"\x00" * 8)
            elif subcmd == "model_converter":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                raw = trimesh.PointCloud([[float(i), 0.1 * i, 0.2] for i in range(20)]).export(file_type="ply")
                out_path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
            elif subcmd == "patch_match_stereo":
                return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="CUDA device required")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as stereo_ctx:
            run_multiview_reconstruction(
                "fedcba9876543211",
                img_dir,
                out_dir,
                self.test_settings,
                stereo_fail_runner,
                True,
                MultiViewOptions(target="dense_point_cloud"),
            )
        self.assertEqual(stereo_ctx.exception.code, "colmap_dense_stereo_failed")
        # Verified sparse cloud was still recorded without inventing dense output
        self.assertEqual([a.artifact_kind for a in stereo_ctx.exception.artifacts], ["sparse_point_cloud"])
        self.assertFalse((out_dir / "dense_point_cloud.ply").exists())

        # Case 2: stereo_fusion exits 0 without writing fused PLY
        def missing_fusion_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            subcmd = cmd[1]
            if subcmd == "mapper":
                sz = cwd / "sparse" / "0"
                sz.mkdir(parents=True, exist_ok=True)
                (sz / "images.bin").write_bytes(struct.pack("<Q", 2) + b"\x00" * 8)
            elif subcmd == "model_converter":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                raw = trimesh.PointCloud([[float(i), 0.1 * i, 0.2] for i in range(20)]).export(file_type="ply")
                out_path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as missing_ctx:
            run_multiview_reconstruction(
                "fedcba9876543212",
                img_dir,
                out_dir,
                self.test_settings,
                missing_fusion_runner,
                True,
                MultiViewOptions(target="dense_point_cloud"),
            )
        self.assertEqual(missing_ctx.exception.code, "colmap_dense_fusion_missing_output")

        # Case 3: dense stereo timeout
        def timeout_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            if cmd[1] == "image_undistorter":
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=300)
            return missing_fusion_runner(cmd, cwd)

        with self.assertRaises(MultiViewReconstructionError) as to_ctx:
            run_multiview_reconstruction(
                "fedcba9876543213",
                img_dir,
                out_dir,
                self.test_settings,
                timeout_runner,
                True,
                MultiViewOptions(target="dense_point_cloud"),
            )
        self.assertEqual(to_ctx.exception.code, "colmap_image_undistortion_timeout")

    def test_colmap_poisson_mesher_failure_and_success_with_mocked_cli(self) -> None:
        img_dir = Path(self.temp_root.name) / "mv_poi_imgs"
        out_dir = Path(self.temp_root.name) / "mv_poi_out"
        img_dir.mkdir()
        out_dir.mkdir()
        (img_dir / "view_001.png").write_bytes(make_test_png())
        (img_dir / "view_002.png").write_bytes(make_test_png())

        def poisson_fail_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            subcmd = cmd[1]
            if subcmd == "mapper":
                sz = cwd / "sparse" / "0"
                sz.mkdir(parents=True, exist_ok=True)
                (sz / "images.bin").write_bytes(struct.pack("<Q", 2) + b"\x00" * 8)
            elif subcmd == "model_converter":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                raw = trimesh.PointCloud([[float(i), 0.1 * i, 0.2] for i in range(20)]).export(file_type="ply")
                out_path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
            elif subcmd == "stereo_fusion":
                out_path = Path(cmd[cmd.index("--output_path") + 1])
                write_ply_with_nan_and_outlier(out_path)
            elif subcmd == "poisson_mesher":
                return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="Missing normals")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

        with self.assertRaises(MultiViewReconstructionError) as poi_ctx:
            run_multiview_reconstruction(
                "fedcba9876543214",
                img_dir,
                out_dir,
                self.test_settings,
                poisson_fail_runner,
                True,
                MultiViewOptions(target="dense_and_mesh", surface_method="colmap_poisson"),
            )
        self.assertEqual(poi_ctx.exception.code, "colmap_poisson_mesher_failed")
        self.assertIsNotNone(poi_ctx.exception.surface_mesh_report)
        self.assertFalse(poi_ctx.exception.surface_mesh_report.succeeded)

    def test_synthetic_dense_fixture_and_surface_mesh_endpoint(self) -> None:
        fix_res = self.client.post("/api/reconstructions/fixtures/ply?kind=dense_point_cloud")
        self.assertEqual(fix_res.status_code, 200, fix_res.text)
        fixture = ReconstructionResponse.model_validate(fix_res.json())
        self.assertTrue(fixture.is_synthetic_test_fixture)
        self.assertGreater(fixture.point_count or 0, 500)

        mesh_res = self.client.post(
            f"/api/reconstructions/{fixture.reconstruction_id}/surface-mesh",
            json={
                "enable_outlier_filtering": True,
                "outlier_std_ratio": 2.5,
                "downsample_voxel_size": 0.12,
                "surface_method": "scipy_alpha_shape",
            },
        )
        self.assertEqual(mesh_res.status_code, 200, mesh_res.text)
        meshed = ReconstructionResponse.model_validate(mesh_res.json())
        self.assertTrue(meshed.is_synthetic_test_fixture)
        self.assertEqual(meshed.reconstruction_stage, "surface_mesh")
        self.assertTrue(meshed.surface_mesh_report.succeeded)
        self.assertGreater(meshed.surface_mesh_report.face_count or 0, 10)
        self.assertEqual(
            [a.artifact_kind for a in meshed.artifacts],
            ["synthetic_fixture", "dense_point_cloud_filtered", "surface_mesh"],
        )

        # Original unmodified synthetic source and derived mesh remain separately downloadable
        src_ply = self.client.get(
            f"/api/reconstructions/{fixture.reconstruction_id}/model?artifact=synthetic_fixture&format=ply"
        )
        self.assertEqual(src_ply.status_code, 200)
        mesh_glb = self.client.get(
            f"/api/reconstructions/{fixture.reconstruction_id}/model?artifact=surface_mesh&format=glb"
        )
        self.assertEqual(mesh_glb.status_code, 200)
        self.assertEqual(mesh_glb.headers["content-type"], "model/gltf-binary")


if __name__ == "__main__":
    unittest.main()
