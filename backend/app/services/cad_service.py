from pathlib import Path

from app.schemas.reconstruction import SingleViewAssumptions


def build_parameterized_bracket_scad(assumptions: SingleViewAssumptions) -> str:
    """Create editable OpenSCAD source from explicitly supplied bracket assumptions.

    Values are emitted in the user's model units. This is a parametric concept
    model, not verified manufacturing geometry or a structural-safety result.
    """
    if assumptions.profile_type != "l_bracket":
        raise ValueError("OpenSCAD bracket export currently supports profile_type='l_bracket' only.")

    base_length = float(assumptions.base_length_units)
    flange_height = float(assumptions.flange_height_units)
    width = float(assumptions.width_units)
    thickness = float(assumptions.thickness_units)
    hole_diameter = float(assumptions.mount_hole_diameter_units)
    hole_offset = float(assumptions.mount_hole_edge_offset_units)
    if flange_height <= thickness:
        raise ValueError("Flange height must exceed thickness.")

    if base_length <= (2 * hole_offset + hole_diameter):
        raise ValueError("Base length must exceed two edge offsets plus the mounting-hole diameter.")
    if width <= hole_diameter or flange_height <= hole_diameter:
        raise ValueError("Mounting-hole diameter must be smaller than bracket width and flange height.")

    return "\n".join(
        [
            "// REVIVO parametric concept model",
            "// Dimensions use supplied model units; no unit conversion is applied.",
            "// Assumptions are user-provided and require engineering verification.",
            f"base_length = {base_length:.8g};",
            f"flange_height = {flange_height:.8g};",
            f"width = {width:.8g};",
            f"thickness = {thickness:.8g};",
            f"mount_hole_diameter = {hole_diameter:.8g};",
            f"mount_hole_edge_offset = {hole_offset:.8g};",
            "",
            "module l_bracket() {",
            "    difference() {",
            "      union() {",
            "        cube([base_length, thickness, width], center=false);",
            "        translate([0, thickness, 0])",
            "            cube([base_length, flange_height - thickness, thickness], center=false);",
            "      }",
            "      // Two through-holes in the base flange (axis Y).",
            "      for (x = [mount_hole_edge_offset + mount_hole_diameter / 2, base_length - mount_hole_edge_offset - mount_hole_diameter / 2])",
            "        translate([x, thickness / 2, width / 2]) rotate([90, 0, 0]) cylinder(h = thickness + 1, d = mount_hole_diameter, center = true, $fn = 48);",
            "      // One through-hole in the upright flange (axis Z).",
            "      translate([base_length / 2, thickness + (flange_height - thickness) * 0.62, thickness / 2]) cylinder(h = thickness + 1, d = mount_hole_diameter, center = true, $fn = 48);",
            "    }",
            "}",
            "",
            "l_bracket();",
            "",
        ]
    )


def write_parameterized_bracket_scad(
    assumptions: SingleViewAssumptions,
    output_path: Path,
) -> Path:
    """Write editable OpenSCAD source and return its resolved path."""
    resolved_path = output_path.resolve()
    if resolved_path.suffix.lower() != ".scad":
        raise ValueError("OpenSCAD output path must use the .scad extension.")
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_path.write_text(
        build_parameterized_bracket_scad(assumptions),
        encoding="utf-8",
    )
    return resolved_path
