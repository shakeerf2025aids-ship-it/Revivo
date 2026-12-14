"""Standalone real-Gmsh integration verification (skipped cleanly when Gmsh is absent)."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import trimesh

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.services.fea_tetrahedral_service import generate_tetrahedral_mesh
from app.services.fea_volume_mesh_service import probe_gmsh


def main() -> int:
    settings = get_settings()
    probe = probe_gmsh(settings)
    print(
        f"Gmsh operational={probe.available} version={probe.version} "
        f"path={probe.resolved_executable} error={probe.error}"
    )
    if not probe.available:
        print("Real Gmsh integration test NOT RUN because no operational Gmsh executable is installed on this host.")
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        job_id = "d" * 32
        job_dir = root / "models" / job_id
        job_dir.mkdir(parents=True)
        stl_path = job_dir / "revivo_parametric_bracket.stl"
        trimesh.creation.box(extents=[10.0, 10.0, 10.0]).export(stl_path)

        test_settings = settings.model_copy(update={"models_storage_dir": root / "models"})
        job = SimpleNamespace(
            cad_report=SimpleNamespace(
                geometry_validation_status="PASS",
                stl_export_status="PASS",
                scale_calibrated=True,
                units="millimeters",
            ),
            mode="single_image_approx",
            model_units="millimeters",
            is_synthetic_test_fixture=False,
        )
        with (
            patch("app.services.fea_tetrahedral_service.reconstruction_manager.get_job", return_value=job),
            patch("app.services.fea_mesh_audit_service.reconstruction_manager.get_job", return_value=job),
            patch("app.services.fea_mesh_audit_service.reconstruction_manager.resolve_cad_stl_file", return_value=stl_path),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager.resolve_cad_stl_file", return_value=stl_path),
            patch("app.services.fea_tetrahedral_service.reconstruction_manager._job_dir", return_value=job_dir),
        ):
            report = generate_tetrahedral_mesh(job_id, test_settings)

        print("Provenance: real_gmsh_synthetic_closed_stl_box")
        print("Gmsh version:", report.mesher_version)
        print(
            f"Status={report.status} Nodes={report.node_count} Tets={report.tetrahedron_count} "
            f"ConnectedRegions={report.connected_volume_regions} MinRatio={report.minimum_signed_volume_edge_ratio}"
        )
        assert report.status in ("GENERATED", "VALIDATED"), report.blockers
        assert report.node_count >= 4 and report.tetrahedron_count >= 1
        assert report.connected_volume_regions == 1
        assert report.inverted_count == 0 and report.zero_volume_count == 0
    print("Real Gmsh integration test PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
