import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import trimesh

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings
from app.schemas.reconstruction import SingleViewAssumptions
from app.services.cad_service import (
    OpenScadProbeResult,
    build_bracket_geometry_spec,
    build_canonical_bracket_spec,
    build_parameterized_bracket_scad,
    probe_openscad_executable,
    render_and_validate_parametric_cad,
    validate_stl_against_spec,
    write_parameterized_bracket_scad,
)


class ParameterizedCadSourceTests(unittest.TestCase):
    def test_builds_editable_l_bracket_source_with_explicit_units_warning(self) -> None:
        assumptions = SingleViewAssumptions(
            profile_type="l_bracket",
            base_length_units=10.0,
            flange_height_units=5.0,
            width_units=3.0,
            thickness_units=1.5,
            mount_hole_diameter_units=0.8,
            mount_hole_edge_offset_units=1.2,
        )
        source = build_parameterized_bracket_scad(assumptions)
        self.assertIn("base_length = 10;", source)
        self.assertIn("flange_height = 5;", source)
        self.assertIn("cube([base_length, thickness, width]", source)
        self.assertIn("Dimensions use supplied model units", source)
        self.assertIn("l_bracket();", source)
        self.assertIn("mount_hole_diameter = 0.8;", source)
        self.assertIn("translate([1.6, thickness / 2, 1.5])", source)
        self.assertIn("translate([8.4, thickness / 2, 1.5])", source)
        self.assertIn("translate([5, 3.67, thickness / 2])", source)
        self.assertEqual(source.count("cylinder(h = thickness + 1"), 3)

    def test_geometry_spec_and_scad_share_exact_hole_centers(self) -> None:
        assumptions = SingleViewAssumptions(profile_type="l_bracket", base_length_units=10, flange_height_units=5, width_units=3, thickness_units=1.5, mount_hole_diameter_units=0.8, mount_hole_edge_offset_units=1.2)
        spec = build_bracket_geometry_spec(assumptions)
        self.assertEqual(spec["base_hole_centers"], [[1.6, 1.5], [8.4, 1.5]])
        self.assertEqual(spec["upright_hole_center"], [5.0, 3.67])
        source = build_parameterized_bracket_scad(assumptions)
        self.assertIn("translate([1.6, thickness / 2, 1.5])", source)
        self.assertIn("translate([8.4, thickness / 2, 1.5])", source)
        self.assertIn("translate([5, 3.67, thickness / 2])", source)

    def test_rejects_upright_hole_with_insufficient_top_edge_clearance(self) -> None:
        assumptions = SingleViewAssumptions(
            profile_type="l_bracket",
            base_length_units=10.0,
            flange_height_units=2.0,
            width_units=3.0,
            thickness_units=0.5,
            mount_hole_diameter_units=1.2,
            mount_hole_edge_offset_units=1.0,
        )
        with self.assertRaisesRegex(ValueError, "edge clearance"):
            build_parameterized_bracket_scad(assumptions)

    def test_rejects_mounting_holes_that_do_not_fit_base_length(self) -> None:
        assumptions = SingleViewAssumptions(profile_type="l_bracket", base_length_units=1.0, mount_hole_diameter_units=0.8, mount_hole_edge_offset_units=0.2)
        with self.assertRaisesRegex(ValueError, "Base length"):
            build_parameterized_bracket_scad(assumptions)

    def test_rejects_non_bracket_profile(self) -> None:
        assumptions = SingleViewAssumptions(profile_type="plate")
        with self.assertRaisesRegex(ValueError, "l_bracket"):
            build_parameterized_bracket_scad(assumptions)

    def test_rejects_flange_height_not_greater_than_thickness(self) -> None:
        assumptions = SingleViewAssumptions(
            profile_type="l_bracket",
            flange_height_units=0.14,
            thickness_units=0.14,
        )
        with self.assertRaisesRegex(ValueError, "must exceed"):
            build_parameterized_bracket_scad(assumptions)

    def test_writes_scad_file_and_rejects_wrong_extension(self) -> None:
        assumptions = SingleViewAssumptions(profile_type="l_bracket")
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "bracket.scad"
            written = write_parameterized_bracket_scad(assumptions, target)
            self.assertTrue(written.is_file())
            self.assertIn("l_bracket();", written.read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ValueError, ".scad"):
                write_parameterized_bracket_scad(assumptions, Path(temp_dir) / "bracket.stl")

    def test_openscad_probe_detects_missing_and_mocked_executable(self) -> None:
        with patch("app.services.cad_service.shutil.which", return_value=None):
            missing = probe_openscad_executable(Settings(openscad_executable="openscad-missing"))
        self.assertFalse(missing.operational)
        self.assertIsNotNone(missing.install_hint)

        fake_proc = subprocess.CompletedProcess(
            args=["openscad", "--version"],
            returncode=0,
            stdout="",
            stderr="OpenSCAD version 2021.01\n",
        )
        with (
            patch("app.services.cad_service.shutil.which", return_value="/usr/bin/openscad"),
            patch("app.services.cad_service.subprocess.run", return_value=fake_proc),
        ):
            found = probe_openscad_executable(Settings(openscad_executable="openscad"))
        self.assertTrue(found.operational)
        self.assertEqual(found.version, "OpenSCAD version 2021.01")

    def test_render_returns_not_available_without_openscad(self) -> None:
        assumptions = SingleViewAssumptions(profile_type="l_bracket")
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            job_dir = root / "models" / "job123"
            job_dir.mkdir(parents=True)
            settings = Settings(models_storage_dir=root / "models", openscad_executable="missing")
            probe = OpenScadProbeResult(
                configured_executable="missing",
                resolved_path=None,
                operational=False,
                version=None,
                error="OpenSCAD missing.",
                install_hint="Install OpenSCAD.",
            )
            report = render_and_validate_parametric_cad(
                reconstruction_id="job123",
                assumptions=assumptions,
                job_dir=job_dir,
                settings=settings,
                openscad_probe_override=probe,
            )
            self.assertFalse(report.openscad_available)
            self.assertEqual(report.rendering_status, "NOT_AVAILABLE")
            self.assertEqual(report.stl_export_status, "NOT_AVAILABLE")
            self.assertEqual(report.geometry_validation_status, "NOT_AVAILABLE")
            self.assertFalse((job_dir / "revivo_parametric_bracket.stl").exists())

    def test_render_and_validate_mocked_openscad_success_and_calibrated_scale(self) -> None:
        assumptions = SingleViewAssumptions(
            profile_type="l_bracket",
            base_length_units=16.0,
            flange_height_units=10.0,
            width_units=9.0,
            thickness_units=1.5,
            mount_hole_diameter_units=1.2,
            mount_hole_edge_offset_units=2.2,
            calibrated_base_length_mm=160.0,
        )
        spec = build_canonical_bracket_spec(assumptions, apply_calibration=True)
        self.assertEqual(spec.units, "millimeters")
        self.assertEqual(spec.expected_bounding_box, [160.0, 100.0, 90.0])

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            job_dir = root / "models" / "job_ok"
            job_dir.mkdir(parents=True)
            settings = Settings(models_storage_dir=root / "models")
            probe = OpenScadProbeResult(
                configured_executable="openscad",
                resolved_path="/mock/openscad",
                operational=True,
                version="OpenSCAD version 2021.01",
                error=None,
                install_hint=None,
            )

            def fake_runner(cmd: list[str], cwd: Path, timeout_s: int) -> subprocess.CompletedProcess[str]:
                self.assertEqual(cmd[0], "/mock/openscad")
                out_stl = Path(cmd[cmd.index("-o") + 1])
                box = trimesh.creation.box(extents=spec.expected_bounding_box)
                box.apply_translation(np.array(spec.expected_bounding_box) / 2.0)
                box.export(out_stl)
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="Rendered OK")

            report = render_and_validate_parametric_cad(
                reconstruction_id="job_ok",
                assumptions=assumptions,
                job_dir=job_dir,
                settings=settings,
                apply_calibration=True,
                dimension_tolerance=0.1,
                command_runner=fake_runner,
                openscad_probe_override=probe,
            )
            self.assertEqual(report.rendering_status, "PASS")
            self.assertEqual(report.stl_export_status, "PASS")
            self.assertIn(report.geometry_validation_status, ("PASS", "WARNING"))
            self.assertEqual(report.units, "millimeters")
            self.assertEqual(report.expected_bounding_box, [160.0, 100.0, 90.0])
            self.assertEqual(report.actual_bounding_box, [160.0, 100.0, 90.0])
            self.assertTrue(all(d.within_tolerance for d in report.dimension_deviations))
            self.assertTrue(report.watertight)
            self.assertEqual(report.connected_components, 1)
            self.assertFalse(report.manufacturing_ready)
            self.assertFalse(report.structural_safety_verified)
            self.assertTrue((job_dir / "revivo_parametric_bracket.stl").is_file())
            self.assertEqual([p.name for p in job_dir.iterdir() if p.name.startswith(".tmp_")], [])

    def test_validate_stl_detects_bbox_mismatch_corrupt_stl_timeout_and_failures(self) -> None:
        assumptions = SingleViewAssumptions(profile_type="l_bracket")
        spec = build_canonical_bracket_spec(assumptions)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bad_stl = root / "bad.stl"
            bad_stl.write_text("not a valid stl", encoding="utf-8")
            _, warnings, errors = validate_stl_against_spec(bad_stl, spec)
            self.assertTrue(errors)

            wrong_stl = root / "wrong_size.stl"
            wrong_box = trimesh.creation.box(extents=[5.0, 5.0, 5.0])
            wrong_box.export(wrong_stl)
            metrics, warnings2, errors2 = validate_stl_against_spec(wrong_stl, spec, tolerance=0.01)
            self.assertEqual(errors2, [])
            self.assertTrue(warnings2)
            self.assertTrue(any(not d.within_tolerance for d in metrics["dimension_deviations"]))

            job_dir = root / "models" / "job_fail"
            job_dir.mkdir(parents=True)
            settings = Settings(models_storage_dir=root / "models", openscad_timeout_seconds=5)
            probe = OpenScadProbeResult(
                configured_executable="openscad",
                resolved_path="/mock/openscad",
                operational=True,
                version="OpenSCAD version 2021.01",
                error=None,
                install_hint=None,
            )

            def fail_runner(cmd: list[str], cwd: Path, timeout_s: int) -> subprocess.CompletedProcess[str]:
                return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="ERROR: syntax error")

            fail_report = render_and_validate_parametric_cad(
                reconstruction_id="job_fail",
                assumptions=assumptions,
                job_dir=job_dir,
                settings=settings,
                command_runner=fail_runner,
                openscad_probe_override=probe,
            )
            self.assertEqual(fail_report.rendering_status, "FAILED")
            self.assertEqual(fail_report.stl_export_status, "FAILED")
            self.assertEqual(fail_report.geometry_validation_status, "NOT_AVAILABLE")
            self.assertEqual(fail_report.command_exit_code, 1)

            def timeout_runner(cmd: list[str], cwd: Path, timeout_s: int) -> subprocess.CompletedProcess[str]:
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout_s)

            timeout_report = render_and_validate_parametric_cad(
                reconstruction_id="job_fail",
                assumptions=assumptions,
                job_dir=job_dir,
                settings=settings,
                command_runner=timeout_runner,
                openscad_probe_override=probe,
            )
            self.assertEqual(timeout_report.rendering_status, "FAILED")
            self.assertTrue(any("timed out" in err.lower() for err in timeout_report.errors))


if __name__ == "__main__":
    unittest.main()
