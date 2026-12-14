from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
import trimesh

from app.schemas.reconstruction import (
    GeometryDimensionEntry,
    GeometryMetadataResponse,
    ModelFormat,
    SingleViewAssumptions,
    SourceImageReference,
)
from app.services.mesh_service import (
    GeometryProcessingError,
    build_geometry_metadata,
    cleanup_mesh,
    export_mesh,
)


SINGLE_VIEW_LIMITATIONS = [
    "Single-image reconstruction creates an approximate visual mesh only; it is not accurate CAD geometry.",
    "No physical scale calibration is available; all dimensions are expressed in arbitrary_model_units.",
    "Hidden faces, rear features, internal bores, and wall thicknesses cannot be recovered from one photograph.",
    "Assumed proportions are editable visual approximations and are not manufacturing-ready or safety-verified.",
]


@dataclass(frozen=True)
class SingleViewReconstructionOutput:
    reconstruction_method: str
    model_format: ModelFormat
    available_formats: list[ModelFormat]
    exported_files: dict[ModelFormat, Path]
    geometry_metadata: GeometryMetadataResponse
    known_limitations: list[str]
    assumptions: SingleViewAssumptions


def estimate_foreground_aspect_ratio(image_path: Path) -> float | None:
    """
    Estimate a coarse 2D foreground silhouette aspect ratio from image contrast against border pixels.

    Returns None if the foreground cannot be reliably separated from the background.
    """
    try:
        with Image.open(image_path) as img:
            gray = np.asarray(img.convert("L"), dtype=np.float32)
    except Exception:
        return None

    if gray.ndim != 2 or gray.shape[0] < 8 or gray.shape[1] < 8:
        return None

    border_pixels = np.concatenate(
        [gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]]
    )
    bg_median = float(np.median(border_pixels))
    diff = np.abs(gray - bg_median)
    threshold = max(18.0, float(np.percentile(diff, 75)) * 0.5)
    mask = diff > threshold

    ys, xs = np.where(mask)
    if xs.size < 16 or ys.size < 16:
        return None

    bbox_w = int(xs.max() - xs.min() + 1)
    bbox_h = int(ys.max() - ys.min() + 1)
    if bbox_h <= 0:
        return None
    return round(bbox_w / bbox_h, 4)


def _build_approximate_mesh(assumptions: SingleViewAssumptions) -> trimesh.Trimesh:
    """Construct a simple parameterized approximate mesh in arbitrary model units."""
    base_len = float(assumptions.base_length_units)
    flange_h = float(assumptions.flange_height_units)
    width = float(assumptions.width_units)
    thickness = float(assumptions.thickness_units)

    if assumptions.profile_type == "plate":
        mesh = trimesh.creation.box(
            extents=[base_len, thickness, width],
            transform=trimesh.transformations.translation_matrix([0.0, thickness / 2.0, 0.0]),
        )
    elif assumptions.profile_type == "block":
        mesh = trimesh.creation.box(
            extents=[base_len, flange_h, width],
            transform=trimesh.transformations.translation_matrix([0.0, flange_h / 2.0, 0.0]),
        )
    else:
        # Simple L-shaped bracket approximation: horizontal base plate + perpendicular upright flange.
        effective_thickness = min(thickness, base_len * 0.45, flange_h * 0.45, width * 0.45)
        base_plate = trimesh.creation.box(
            extents=[base_len, effective_thickness, width],
            transform=trimesh.transformations.translation_matrix(
                [0.0, effective_thickness / 2.0, 0.0]
            ),
        )
        upright_height = max(effective_thickness * 1.1, flange_h - effective_thickness)
        upright_flange = trimesh.creation.box(
            extents=[base_len, upright_height, effective_thickness],
            transform=trimesh.transformations.translation_matrix(
                [
                    0.0,
                    effective_thickness + upright_height / 2.0,
                    -(width / 2.0) + (effective_thickness / 2.0),
                ]
            ),
        )
        mesh = trimesh.util.concatenate([base_plate, upright_flange])

    mesh.visual.face_colors = np.array([159, 183, 195, 255], dtype=np.uint8)
    return mesh


def run_single_image_reconstruction(
    reconstruction_id: str,
    view_image_path: Path,
    source_ref: SourceImageReference,
    output_dir: Path,
    assumptions: SingleViewAssumptions | None = None,
) -> SingleViewReconstructionOutput:
    """Generate a clearly labeled approximate visual mesh from a single product photograph."""
    active_assumptions = assumptions or SingleViewAssumptions()

    raw_mesh = _build_approximate_mesh(active_assumptions)
    cleaned_mesh, cleanup_report = cleanup_mesh(raw_mesh)

    calibrated_mm = active_assumptions.calibrated_base_length_mm
    is_calibrated = calibrated_mm is not None
    if is_calibrated:
        scale_factor = float(calibrated_mm) / float(active_assumptions.base_length_units)
        cleaned_mesh.apply_scale(scale_factor)
        active_units = "millimeters"
        value_scale = scale_factor
        method_scale_note = f"scaled from user-supplied base length ({calibrated_mm:g} mm)"
    else:
        active_units = "arbitrary_model_units"
        value_scale = 1.0
        method_scale_note = "no physical scale calibration"

    exported_files = export_mesh(
        cleaned_mesh,
        output_dir=output_dir,
        base_name="approx_model",
        formats=("glb", "stl"),
    )

    aspect_ratio = estimate_foreground_aspect_ratio(view_image_path)
    estimated_entries: list[GeometryDimensionEntry] = []
    if aspect_ratio is not None:
        estimated_entries.append(
            GeometryDimensionEntry(
                name="2D silhouette width-to-height aspect ratio",
                value=aspect_ratio,
                units="arbitrary_model_units",
                provenance="estimated",
                editable=False,
                note=(
                    f"Coarse foreground contrast ratio from {source_ref.original_filename_sanitized}; "
                    "not a calibrated 3D measurement."
                ),
            )
        )

    measured_entries: list[GeometryDimensionEntry] = []
    if is_calibrated:
        measured_entries.append(
            GeometryDimensionEntry(
                name="Reference base length (user-provided calibration)",
                value=round(float(calibrated_mm), 4),
                units="millimeters",
                provenance="user_provided",
                editable=True,
                note="Supplied by user as scale reference; remaining axes follow assumed visual proportions.",
            )
        )

    assumed_entries = [
        GeometryDimensionEntry(
            name="Base length (assumed)" if not is_calibrated else "Base length (model scale)",
            value=round(active_assumptions.base_length_units * value_scale, 4),
            units=active_units,
            provenance="user_provided" if is_calibrated else "assumed",
            editable=True,
            note=(
                "Scaled to user-supplied reference length."
                if is_calibrated
                else "User-editable visual approximation; not extracted from scale calibration."
            ),
        ),
        GeometryDimensionEntry(
            name="Flange / overall height (assumed)",
            value=round(active_assumptions.flange_height_units * value_scale, 4),
            units=active_units,
            provenance="assumed",
            editable=True,
            note="Assumed visual proportion; not independently measured from the photograph.",
        ),
        GeometryDimensionEntry(
            name="Depth / width (assumed)",
            value=round(active_assumptions.width_units * value_scale, 4),
            units=active_units,
            provenance="assumed",
            editable=True,
            note="User-editable visual approximation; occluded depth cannot be measured from 1 photo.",
        ),
        GeometryDimensionEntry(
            name="Wall thickness (assumed)",
            value=round(active_assumptions.thickness_units * value_scale, 4),
            units=active_units,
            provenance="assumed",
            editable=True,
            note="User-editable visual approximation; thickness is assumed.",
        ),
    ]

    available_formats: list[ModelFormat] = ["glb", "stl"]
    geometry_metadata = build_geometry_metadata(
        reconstruction_id=reconstruction_id,
        geometry=cleaned_mesh,
        model_format="glb",
        available_formats=available_formats,
        model_units=active_units,
        scale_calibrated=is_calibrated,
        measured_values=measured_entries,
        estimated_values=estimated_entries,
        assumed_values=assumed_entries,
        cleanup_report=cleanup_report,
    )

    if not exported_files.get("glb"):
        raise GeometryProcessingError("Failed to generate GLB approximation.", code="export_failed")

    limitations = list(SINGLE_VIEW_LIMITATIONS)
    if is_calibrated:
        limitations[1] = (
            f"Only base length ({calibrated_mm:g} mm) was supplied by the user for uniform scaling; "
            "other dimensions remain assumed proportions."
        )

    return SingleViewReconstructionOutput(
        reconstruction_method=(
            f"Single-image parameterized visual approximation ({active_assumptions.profile_type}); "
            f"{method_scale_note}"
        ),
        model_format="glb",
        available_formats=available_formats,
        exported_files=exported_files,
        geometry_metadata=geometry_metadata,
        known_limitations=limitations,
        assumptions=active_assumptions,
    )
