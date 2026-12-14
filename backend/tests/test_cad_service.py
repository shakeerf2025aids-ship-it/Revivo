import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.schemas.reconstruction import SingleViewAssumptions
from app.services.cad_service import (
    build_bracket_geometry_spec,
    build_parameterized_bracket_scad,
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


if __name__ == "__main__":
    unittest.main()
