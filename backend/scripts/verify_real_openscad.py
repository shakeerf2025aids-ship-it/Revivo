"""Standalone real-OpenSCAD integration verification (kept separate from mocked CI)."""

from pathlib import Path
import sys
import tempfile

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.schemas.reconstruction import SingleViewAssumptions
from app.services.cad_service import (
    probe_openscad_executable,
    render_and_validate_parametric_cad,
)


def main() -> int:
    settings = get_settings()
    probe = probe_openscad_executable(settings)
    print(f"OpenSCAD operational={probe.operational} version={probe.version} path={probe.resolved_path}")
    if not probe.operational:
        print(f"Install hint: {probe.install_hint}")
        return 1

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

    with tempfile.TemporaryDirectory() as tmp:
        job_dir = Path(tmp) / "real_openscad_job"
        job_dir.mkdir(parents=True)
        report = render_and_validate_parametric_cad(
            reconstruction_id="realtest01",
            assumptions=assumptions,
            job_dir=job_dir,
            settings=settings,
            apply_calibration=True,
            dimension_tolerance=0.05,
        )
        print(
            "Render status:",
            report.rendering_status,
            "| STL export:",
            report.stl_export_status,
            "| Geometry validation:",
            report.geometry_validation_status,
        )
        print("Expected bbox (mm):", report.expected_bounding_box)
        print("Actual bbox (mm):", report.actual_bounding_box)
        print(
            "Faces:",
            report.face_count,
            "Watertight:",
            report.watertight,
            "Hole genus:",
            report.measured_hole_genus,
            "Euler:",
            report.euler_number,
        )
        print("Holes:", [h.model_dump() for h in report.hole_measurements])
        assert report.rendering_status == "PASS", report.errors
        assert report.stl_export_status == "PASS", report.errors
        assert report.geometry_validation_status == "PASS", (report.warnings, report.errors)
        assert report.measured_hole_genus == 3
        assert all(h.clear_through and h.within_tolerance for h in report.hole_measurements)
    print("Real OpenSCAD verification PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
