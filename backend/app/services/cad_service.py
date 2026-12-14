from pathlib import Path

from app.schemas.reconstruction import SingleViewAssumptions


def build_bracket_geometry_spec(assumptions: SingleViewAssumptions) -> dict:
    """Return canonical dimensions and mounting-hole centers for the L-bracket concept."""
    if assumptions.profile_type != "l_bracket":
        raise ValueError("Geometry spec currently supports profile_type='l_bracket' only.")
    base = float(assumptions.base_length_units)
    height = float(assumptions.flange_height_units)
    width = float(assumptions.width_units)
    thickness = float(assumptions.thickness_units)
    diameter = float(assumptions.mount_hole_diameter_units)
    offset = float(assumptions.mount_hole_edge_offset_units)
    if height <= thickness:
        raise ValueError("Flange height must exceed thickness.")
    if base <= 2 * offset + diameter:
        raise ValueError("Base length must exceed two edge offsets plus the mounting-hole diameter.")
    if width <= diameter:
        raise ValueError("Mounting-hole diameter must be smaller than bracket width.")
    # Upright hole is centered at 62% of the usable flange height, so its
    # top-side clearance is the limiting edge condition (38% of usable height).
    if diameter >= 0.76 * (height - thickness):
        raise ValueError("Mounting-hole diameter leaves insufficient edge clearance on the upright flange.")
    return {
        "base_length": base,
        "flange_height": height,
        "width": width,
        "thickness": thickness,
        "hole_diameter": diameter,
        "hole_edge_offset": offset,
        "base_hole_centers": [
            [offset + diameter / 2, width / 2],
            [base - offset - diameter / 2, width / 2],
        ],
        "upright_hole_center": [base / 2, thickness + (height - thickness) * 0.62],
    }


def build_parameterized_bracket_scad(assumptions: SingleViewAssumptions) -> str:
    """Create editable OpenSCAD source from explicitly supplied assumptions."""
    spec = build_bracket_geometry_spec(assumptions)
    base = spec["base_length"]
    height = spec["flange_height"]
    width = spec["width"]
    thickness = spec["thickness"]
    diameter = spec["hole_diameter"]
    offset = spec["hole_edge_offset"]
    base_centers = spec["base_hole_centers"]
    upright_center = spec["upright_hole_center"]
    return "\n".join([
        "// REVIVO parametric concept model",
        "// Dimensions use supplied model units; no unit conversion is applied.",
        "// Assumptions are user-provided and require engineering verification.",
        f"base_length = {base:.8g};",
        f"flange_height = {height:.8g};",
        f"width = {width:.8g};",
        f"thickness = {thickness:.8g};",
        f"mount_hole_diameter = {diameter:.8g};",
        f"mount_hole_edge_offset = {offset:.8g};",
        "",
        "module l_bracket() {",
        "    difference() {",
        "      union() {",
        "        cube([base_length, thickness, width], center=false);",
        "        translate([0, thickness, 0])",
        "            cube([base_length, flange_height - thickness, thickness], center=false);",
        "      }",
        "      // Base-flange hole centers from the canonical geometry spec.",
        *[
            f"      translate([{x:.8g}, thickness / 2, {z:.8g}]) rotate([90, 0, 0]) cylinder(h = thickness + 1, d = mount_hole_diameter, center = true, $fn = 48);"
            for x, z in base_centers
        ],
        "      // Upright-flange hole center from the canonical geometry spec.",
        f"      translate([{upright_center[0]:.8g}, {upright_center[1]:.8g}, thickness / 2]) cylinder(h = thickness + 1, d = mount_hole_diameter, center = true, $fn = 48);",
        "    }",
        "}",
        "",
        "l_bracket();",
        "",
    ])


def write_parameterized_bracket_scad(
    assumptions: SingleViewAssumptions,
    output_path: Path,
) -> Path:
    """Write editable OpenSCAD source and return its resolved path."""
    resolved_path = output_path.resolve()
    if resolved_path.suffix.lower() != ".scad":
        raise ValueError("OpenSCAD output path must use the .scad extension.")
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_path.write_text(build_parameterized_bracket_scad(assumptions), encoding="utf-8")
    return resolved_path
