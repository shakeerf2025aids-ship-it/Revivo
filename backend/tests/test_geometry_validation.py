import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import trimesh
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings
from app.main import app
from app.schemas.reconstruction import (
    DimensionalMeasurementInput,
    EngineeringValidationReport,
    ReconstructionResponse,
)
from app.services.geometry_validation_service import _coplanar_triangles_overlap, _segment_intersects_triangle, detect_self_intersections, validate_reconstruction_geometry
from app.services.report_service import generate_validation_pdf_bytes


def _write_mesh_ply(mesh: trimesh.Trimesh, path: Path) -> None:
    raw = mesh.export(file_type="ply")
    path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))


class EngineeringGeometryValidationTests(unittest.TestCase):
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
        )
        app.dependency_overrides[get_settings] = lambda: self.test_settings
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.temp_root.cleanup()

    def test_valid_mesh_and_degenerate_duplicate_disconnected_and_self_intersecting_checks(self) -> None:
        # Prepare a dummy completed job directory for direct service-level geometry inspection
        job = ReconstructionResponse(
            reconstruction_id="0123456789abcdef",
            mode="multi_view_photogrammetry",
            status="completed",
            reconstruction_method="Unit test mesh fixture",
            reconstruction_stage="surface_mesh",
            model_units="arbitrary_model_units",
            scale_calibration_status="uncalibrated",
        )
        model_dir = Path(self.temp_root.name) / "val_meshes"
        model_dir.mkdir(parents=True, exist_ok=True)

        # 1. Valid closed box mesh
        box = trimesh.creation.box(extents=[2.0, 1.0, 0.5])
        _write_mesh_ply(box, model_dir / "surface_mesh.ply")
        report_clean = validate_reconstruction_geometry(
            job=job,
            model_dir=model_dir,
            artifact_kind="surface_mesh",
        )
        checks_clean = {c.check_id: c for c in report_clean.checks}
        self.assertEqual(checks_clean["vertices_validity"].status, "passed")
        self.assertEqual(checks_clean["degenerate_triangles"].metric_value, 0)
        self.assertEqual(checks_clean["duplicate_geometry"].metric_value, 0)
        self.assertEqual(checks_clean["connected_components"].metric_value, 1)
        self.assertEqual(checks_clean["watertight_and_volume"].status, "passed")
        self.assertEqual(checks_clean["self_intersections"].metric_value, 0)
        self.assertEqual(checks_clean["self_intersections"].status, "warning")
        self.assertIn("inconclusive", checks_clean["self_intersections"].details)
        self.assertEqual(report_clean.overall_status, "passed_with_warnings")  # uncalibrated scale warning

        # Even if the model scale is calibrated, an inconclusive intersection
        # check must prevent CAD readiness.
        calibrated_job = job.model_copy(
            update={"scale_calibration_status": "calibrated", "model_units": "millimeters"}
        )
        report_calibrated_limited = validate_reconstruction_geometry(
            job=calibrated_job,
            model_dir=model_dir,
            artifact_kind="surface_mesh",
        )
        self.assertFalse(report_calibrated_limited.ready_for_cad_stage)
        self.assertFalse(report_clean.ready_for_cad_stage)  # not calibrated yet

        # 2. Disconnected components (2 boxes separated cleanly)
        box2 = trimesh.creation.box(
            extents=[1.0, 1.0, 1.0],
            transform=trimesh.transformations.translation_matrix([5.0, 0.0, 0.0]),
        )
        two_comp = trimesh.util.concatenate([box, box2])
        _write_mesh_ply(two_comp, model_dir / "surface_mesh.ply")
        report_comp = validate_reconstruction_geometry(
            job=job,
            model_dir=model_dir,
            artifact_kind="surface_mesh",
        )
        checks_comp = {c.check_id: c for c in report_comp.checks}
        self.assertEqual(checks_comp["connected_components"].status, "warning")
        self.assertEqual(checks_comp["connected_components"].metric_value, 2)

        # 3. Self-intersecting non-adjacent boxes
        box_overlap = trimesh.creation.box(
            extents=[1.5, 1.5, 1.5],
            transform=trimesh.transformations.translation_matrix([0.4, 0.2, 0.1]),
        )
        self_int_mesh = trimesh.util.concatenate([box, box_overlap])
        _write_mesh_ply(self_int_mesh, model_dir / "surface_mesh.ply")
        report_si = validate_reconstruction_geometry(
            job=job,
            model_dir=model_dir,
            artifact_kind="surface_mesh",
        )
        checks_si = {c.check_id: c for c in report_si.checks}
        self.assertEqual(checks_si["self_intersections"].status, "warning")
        self.assertGreater(checks_si["self_intersections"].metric_value or 0, 0)

        # 4. Degenerate + duplicate triangle & duplicate vertex (unprocessed raw PLY)
        verts = np.array(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [2.0, 0.0, 0.0],  # collinear with 0 and 1
                [0.0, 0.0, 0.0],  # duplicate vertex
            ]
        )
        faces = np.array(
            [
                [0, 1, 2],
                [0, 1, 2],  # duplicate face
                [0, 1, 3],  # zero-area degenerate face
            ]
        )
        degen_mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        _write_mesh_ply(degen_mesh, model_dir / "surface_mesh.ply")
        report_degen = validate_reconstruction_geometry(
            job=job,
            model_dir=model_dir,
            artifact_kind="surface_mesh",
        )
        checks_degen = {c.check_id: c for c in report_degen.checks}
        self.assertGreaterEqual(checks_degen["degenerate_triangles"].metric_value, 1)
        self.assertGreaterEqual(report_degen.geometry_stats.duplicate_face_count, 1)
        self.assertGreaterEqual(report_degen.geometry_stats.duplicate_vertex_count, 1)

        # 5. Invalid NaN vertex in PLY
        nan_ply = (
            "ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\nproperty float z\n"
            "end_header\n0 0 0\nnan 1 0\n0 1 0\n"
        )
        (model_dir / "sparse_point_cloud.ply").write_text(nan_ply, encoding="utf-8")
        report_nan = validate_reconstruction_geometry(
            job=job,
            model_dir=model_dir,
            artifact_kind="sparse_point_cloud",
        )
        self.assertEqual(report_nan.overall_status, "failed")
        self.assertEqual(report_nan.checks[0].status, "failed")

    def test_dimensional_validation_uncalibrated_calibrated_and_pdf_export_end_to_end(self) -> None:
        fix_res = self.client.post("/api/reconstructions/fixtures/ply?kind=dense_point_cloud")
        self.assertEqual(fix_res.status_code, 200)
        job_id = fix_res.json()["reconstruction_id"]

        # PDF before validation returns 404
        self.assertEqual(self.client.get(f"/api/reconstructions/{job_id}/validation-report.pdf").status_code, 404)

        # Generate CPU surface mesh
        mesh_res = self.client.post(
            f"/api/reconstructions/{job_id}/surface-mesh",
            json={
                "enable_outlier_filtering": True,
                "outlier_std_ratio": 2.5,
                "downsample_voxel_size": 0.1,
                "surface_method": "scipy_alpha_shape",
            },
        )
        self.assertEqual(mesh_res.status_code, 200)

        # 1. Validate uncalibrated model with a caliper reference -> must NOT convert arbitrary units to mm
        val_uncal = self.client.post(
            f"/api/reconstructions/{job_id}/validate",
            json={
                "measurements": [
                    {
                        "name": "Base length (caliper)",
                        "axis": "bbox_x",
                        "measured_value": 160.0,
                        "units": "millimeters",
                        "tolerance_percent": 5.0,
                    }
                ]
            },
        )
        self.assertEqual(val_uncal.status_code, 200, val_uncal.text)
        rep_uncal = ReconstructionResponse.model_validate(val_uncal.json()).validation_report
        self.assertIsNotNone(rep_uncal)
        self.assertTrue(rep_uncal.is_synthetic_test_fixture)
        self.assertEqual(rep_uncal.data_origin, "synthetic_test_fixture")
        self.assertEqual(rep_uncal.calibration_status, "uncalibrated")
        self.assertEqual(rep_uncal.dimensional_comparisons[0].status, "uncalibrated_model")
        self.assertIsNone(rep_uncal.dimensional_comparisons[0].absolute_deviation)
        self.assertFalse(rep_uncal.ready_for_cad_stage)

        # 2. Apply physical calibration (160 mm on max extent)
        cal_res = self.client.post(
            f"/api/reconstructions/{job_id}/calibrate",
            json={"reference_length": 160.0, "units": "millimeters", "axis": "bbox_max_extent"},
        )
        self.assertEqual(cal_res.status_code, 200)

        # Capture calibrated model bytes to ensure validation does not mutate geometry
        cal_glb_before = self.client.get(
            f"/api/reconstructions/{job_id}/model?artifact=calibrated_model&format=glb"
        ).content

        # 3. Validate calibrated model against matching X (160 mm) and skewed Y (80 mm vs ~100 mm)
        val_cal = self.client.post(
            f"/api/reconstructions/{job_id}/validate",
            json={
                "measurements": [
                    {
                        "name": "Reference length",
                        "axis": "bbox_max_extent",
                        "measured_value": 160.0,
                        "units": "millimeters",
                        "tolerance_percent": 2.0,
                    },
                    {
                        "name": "Flange height in meters",
                        "axis": "bbox_y",
                        "measured_value": 0.08,
                        "units": "meters",
                        "tolerance_percent": 5.0,
                    },
                ]
            },
        )
        self.assertEqual(val_cal.status_code, 200, val_cal.text)
        rep_cal = ReconstructionResponse.model_validate(val_cal.json()).validation_report
        self.assertIsNotNone(rep_cal)
        self.assertEqual(rep_cal.calibration_status, "calibrated")
        self.assertEqual(rep_cal.dimensional_comparisons[0].status, "within_tolerance")
        self.assertEqual(rep_cal.dimensional_comparisons[0].model_value_provenance, "user_provided")
        self.assertEqual(rep_cal.dimensional_comparisons[0].measured_provenance, "measured")
        self.assertEqual(rep_cal.dimensional_comparisons[0].deviation_provenance, "calculated")
        self.assertEqual(rep_cal.dimensional_comparisons[1].status, "deviation_exceeds_tolerance")
        self.assertEqual(rep_cal.dimensional_comparisons[1].model_value_provenance, "estimated")
        self.assertGreater(rep_cal.dimensional_comparisons[1].percentage_deviation or 0, 15.0)
        self.assertFalse(rep_cal.ready_for_cad_stage)
        self.assertFalse(rep_cal.manufacturing_ready)
        self.assertFalse(rep_cal.structural_safety_verified)

        # Source/calibrated geometry on disk remained completely untouched
        cal_glb_after = self.client.get(
            f"/api/reconstructions/{job_id}/model?artifact=calibrated_model&format=glb"
        ).content
        self.assertEqual(cal_glb_before, cal_glb_after)

        # 4. Fetch JSON validation report and ReportLab PDF validation report
        json_res = self.client.get(f"/api/reconstructions/{job_id}/validation-report")
        self.assertEqual(json_res.status_code, 200)
        parsed = EngineeringValidationReport.model_validate(json_res.json())
        self.assertEqual(parsed.report_id, rep_cal.report_id)

        pdf_res = self.client.get(f"/api/reconstructions/{job_id}/validation-report.pdf")
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res.headers["content-type"], "application/pdf")
        self.assertTrue(pdf_res.content.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_res.content), 1500)

        # Direct PDF helper test
        pdf_bytes = generate_validation_pdf_bytes(parsed)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))


    def test_self_intersection_sweep_handles_many_spatially_separated_faces(self) -> None:
        # 1,200 triangles have disjoint AABBs along X. The sweep should inspect
        # zero candidate pairs without allocating a quadratic overlap matrix.
        vertices = []
        faces = []
        for index in range(1200):
            x = float(index * 3)
            base = len(vertices)
            vertices.extend([[x, 0.0, 0.0], [x + 1.0, 0.0, 0.0], [x, 1.0, 0.0]])
            faces.append([base, base + 1, base + 2])
        mesh = trimesh.Trimesh(
            vertices=np.asarray(vertices, dtype=np.float64),
            faces=np.asarray(faces, dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 0)
        self.assertIn("No overlapping AABB pairs", details)

    def test_self_intersection_limit_reports_skipped_check(self) -> None:
        vertices = []
        faces = []
        for index in range(4001):
            x = float(index * 3)
            base = len(vertices)
            vertices.extend([[x, 0.0, 0.0], [x + 1.0, 0.0, 0.0], [x, 1.0, 0.0]])
            faces.append([base, base + 1, base + 2])
        mesh = trimesh.Trimesh(
            vertices=np.asarray(vertices, dtype=np.float64),
            faces=np.asarray(faces, dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertIsNone(count)
        self.assertIn("exceeds 4000-face CPU limit", details)


    def test_coplanar_overlap_is_reported_as_inconclusive(self) -> None:
        mesh = trimesh.Trimesh(
            vertices=np.asarray(
                [
                    [0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0],
                    [0.5, 0.5, 0.0], [2.5, 0.5, 0.0], [0.5, 2.5, 0.0],
                ],
                dtype=np.float64,
            ),
            faces=np.asarray([[0, 1, 2], [3, 4, 5]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 1)
        self.assertIn("Detected 1 non-adjacent self-intersecting triangle pair", details)
        self.assertNotIn("LIMITED_CHECK", details)

    def test_coincident_coplanar_triangles_are_detected(self) -> None:
        # Separate vertex indices represent the same triangle in the same plane.
        # Every vertex is on the other triangle's boundary, so centroid checks
        # are needed in addition to strict vertex and edge-crossing checks.
        mesh = trimesh.Trimesh(
            vertices=np.asarray(
                [
                    [0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0],
                    [0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0],
                ],
                dtype=np.float64,
            ),
            faces=np.asarray([[0, 1, 2], [3, 4, 5]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 1)
        self.assertIn("Detected 1 non-adjacent self-intersecting triangle pair", details)

    def test_coplanar_non_overlapping_triangles_are_not_intersections(self) -> None:
        mesh = trimesh.Trimesh(
            vertices=np.asarray(
                [
                    [0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0],
                    [1.5, 1.5, 0.0], [2.0, 1.5, 0.0], [1.5, 2.0, 0.0],
                ],
                dtype=np.float64,
            ),
            faces=np.asarray([[0, 1, 2], [3, 4, 5]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 0)
        self.assertNotIn("LIMITED_CHECK", details)

    def test_separated_triangle_bounds_are_a_clean_negative(self) -> None:
        mesh = trimesh.Trimesh(
            vertices=np.asarray(
                [
                    [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
                    [3.0, 0.0, 0.0], [4.0, 0.0, 0.0], [3.0, 1.0, 0.0],
                ],
                dtype=np.float64,
            ),
            faces=np.asarray([[0, 1, 2], [3, 4, 5]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 0)
        self.assertNotIn("LIMITED_CHECK", details)
        self.assertIn("No overlapping AABB pairs", details)


    def test_shared_vertex_candidate_is_screened_and_reported_as_limited(self) -> None:
        # Two non-coplanar triangles share one indexed vertex but occupy
        # opposite sides of their common point. They should not be skipped.
        mesh = trimesh.Trimesh(
            vertices=np.asarray(
                [
                    [0.0, 0.0, 0.0],
                    [1.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0],
                    [0.0, 0.0, 1.0],
                    [0.0, -1.0, 0.0],
                ],
                dtype=np.float64,
            ),
            faces=np.asarray([[0, 1, 2], [0, 3, 4]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 0)
        self.assertIn("LIMITED_CHECK", details)
        self.assertIn("shared indexed vertices and were screened", details)
        self.assertIn("inconclusive", details)


    def test_overlapping_coplanar_triangles_sharing_vertex_are_detected(self) -> None:
        mesh = trimesh.Trimesh(
            vertices=np.asarray(
                [
                    [0.0, 0.0, 0.0],
                    [2.0, 0.0, 0.0],
                    [0.0, 2.0, 0.0],
                    [2.0, 2.0, 0.0],
                ],
                dtype=np.float64,
            ),
            faces=np.asarray([[0, 1, 2], [0, 1, 3]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 1)
        self.assertIn("Detected 1 non-adjacent self-intersecting triangle pair", details)

    def test_coplanar_triangles_touching_only_along_shared_edge_are_not_area_overlap(self) -> None:
        tri_a = np.asarray(
            [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        tri_b = np.asarray(
            [[2.0, 0.0, 0.0], [2.0, 2.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        self.assertFalse(_coplanar_triangles_overlap(tri_a, tri_b))

        # Shared mesh edges remain conservatively inconclusive at the full
        # self-intersection screening layer rather than being called a hit.
        mesh = trimesh.Trimesh(
            vertices=np.vstack([tri_a, [2.0, 2.0, 0.0]]),
            faces=np.asarray([[0, 1, 2], [1, 3, 2]], dtype=np.int64),
            process=False,
        )
        count, details = detect_self_intersections(mesh)
        self.assertEqual(count, 0)
        self.assertIn("LIMITED_CHECK", details)

    def test_coplanar_near_degenerate_positive_area_overlap_is_detected(self) -> None:
        tri_a = np.asarray(
            [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1e-10, 0.0]],
            dtype=np.float64,
        )
        tri_b = np.asarray(
            [[0.5, -1e-11, 0.0], [1.5, -1e-11, 0.0], [0.5, 1e-10, 0.0]],
            dtype=np.float64,
        )
        self.assertTrue(_coplanar_triangles_overlap(tri_a, tri_b))

    def test_degenerate_triangle_is_not_classified_as_coplanar(self) -> None:
        degenerate = np.asarray(
            [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]],
            dtype=np.float64,
        )
        regular = np.asarray(
            [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
            dtype=np.float64,
        )
        self.assertIsNone(_coplanar_triangles_overlap(degenerate, regular))

    def test_coplanar_overlap_predicate_is_stable_across_geometry_scales(self) -> None:
        base_a = np.asarray(
            [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        base_b = np.asarray(
            [[0.5, 0.5, 0.0], [2.5, 0.5, 0.0], [0.5, 2.5, 0.0]],
            dtype=np.float64,
        )
        for scale in (1e-9, 1.0, 1e9):
            with self.subTest(scale=scale):
                self.assertTrue(
                    _coplanar_triangles_overlap(base_a * scale, base_b * scale)
                )

    def test_coplanar_overlap_predicate_accepts_reversed_winding(self) -> None:
        tri_a = np.asarray(
            [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        tri_b = np.asarray(
            [[0.5, 0.5, 0.0], [0.5, 2.5, 0.0], [2.5, 0.5, 0.0]],
            dtype=np.float64,
        )
        self.assertTrue(_coplanar_triangles_overlap(tri_a, tri_b))

    def test_parallel_triangles_on_distinct_planes_are_not_coplanar(self) -> None:
        tri_a = np.asarray(
            [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        tri_b = np.asarray(
            [[0.5, 0.5, 1e-6], [2.5, 0.5, 1e-6], [0.5, 2.5, 1e-6]],
            dtype=np.float64,
        )
        self.assertIsNone(_coplanar_triangles_overlap(tri_a, tri_b))

    def test_segment_triangle_predicate_is_stable_across_coordinate_scales(self) -> None:
        # Segment pierces the interior of a triangle at every tested scale.
        for scale in (1e-6, 1.0, 1e6):
            with self.subTest(scale=scale):
                a = np.asarray([0.0, 0.0, 0.0]) * scale
                b = np.asarray([2.0, 0.0, 0.0]) * scale
                c = np.asarray([0.0, 2.0, 0.0]) * scale
                p = np.asarray([0.5, 0.5, -1.0]) * scale
                q = np.asarray([0.5, 0.5, 1.0]) * scale
                self.assertTrue(_segment_intersects_triangle(p, q, a, b, c))

    def test_segment_triangle_predicate_rejects_parallel_segment(self) -> None:
        a = np.asarray([0.0, 0.0, 0.0])
        b = np.asarray([2.0, 0.0, 0.0])
        c = np.asarray([0.0, 2.0, 0.0])
        p = np.asarray([0.2, 0.2, 1.0])
        q = np.asarray([1.2, 0.2, 1.0])
        self.assertFalse(_segment_intersects_triangle(p, q, a, b, c))


    def test_coplanar_overlap_is_stable_under_large_coordinate_translation(self) -> None:
        tri_a = np.asarray(
            [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        tri_b = np.asarray(
            [[0.5, 0.5, 0.0], [2.5, 0.5, 0.0], [0.5, 2.5, 0.0]],
            dtype=np.float64,
        )
        for offset in (
            np.asarray([1e6, -1e6, 1e6]),
            np.asarray([1e9, -1e9, 1e9]),
        ):
            with self.subTest(offset=offset.tolist()):
                self.assertTrue(
                    _coplanar_triangles_overlap(tri_a + offset, tri_b + offset)
                )

    def test_small_but_resolvable_plane_separation_is_not_coplanar(self) -> None:
        tri_a = np.asarray(
            [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.0, 2.0, 0.0]],
            dtype=np.float64,
        )
        tri_b = np.asarray(
            [[0.5, 0.5, 1e-10], [2.5, 0.5, 1e-10], [0.5, 2.5, 1e-10]],
            dtype=np.float64,
        )
        self.assertIsNone(_coplanar_triangles_overlap(tri_a, tri_b))


if __name__ == "__main__":
    unittest.main()
