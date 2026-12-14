import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.schemas.reconstruction import SingleViewAssumptions
from app.services.cad_service import (
    build_parameterized_bracket_scad,
    write_parameterized_bracket_scad,
)


class ParameterizedCadSourceTests(unittest.TestCase):
    def test_builds_editable_l_bracket_source_with_explicit_units_warning(self) -> None:
        assumptions = SingleViewAssumptions(
            profile_type="l_bracket",
            base_length_units=100.0,
            flange_height_units=50.0,
            width_units=30.0,
            thickness_units=4.0,
        )
        source = build_parameterized_bracket_scad(assumptions)
        self.assertIn("base_length = 100;", source)
        self.assertIn("flange_height = 50;", source)
        self.assertIn("cube([base_length, thickness, width]", source)
        self.assertIn("Dimensions use supplied model units", source)
        self.assertIn("l_bracket();", source)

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
