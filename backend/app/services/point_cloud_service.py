from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from app.schemas.reconstruction import PointCloudProcessingReport
from app.services.mesh_service import GeometryProcessingError, validate_geometry


def filter_and_downsample_point_cloud(
    cloud: trimesh.PointCloud,
    *,
    remove_outliers: bool = True,
    outlier_std_ratio: float = 2.5,
    voxel_size: float | None = None,
    min_points_after_filter: int = 10,
) -> tuple[trimesh.PointCloud, PointCloudProcessingReport]:
    """
    Validate, clean invalid coordinates, optionally filter statistical outliers,
    and optionally voxel-downsample a point cloud without modifying the source artifact.
    """
    raw_vertices = getattr(cloud, "vertices", None)
    if raw_vertices is None or len(raw_vertices) == 0:
        raise GeometryProcessingError("Point cloud contains no vertices.", code="empty_point_cloud")

    pts = np.asarray(raw_vertices, dtype=np.float64)
    raw_count = int(len(pts))
    has_colors = getattr(cloud, "colors", None) is not None and len(cloud.colors) == raw_count
    colors = np.asarray(cloud.colors) if has_colors else None

    finite_mask = np.all(np.isfinite(pts), axis=1)
    pts = pts[finite_mask]
    if colors is not None:
        colors = colors[finite_mask]
    removed_invalid = raw_count - int(len(pts))

    if len(pts) < min_points_after_filter:
        raise GeometryProcessingError(
            f"Point cloud has only {len(pts)} finite points after invalid-point removal.",
            code="insufficient_valid_points",
        )

    valid_count = int(len(pts))
    removed_outliers = 0
    filter_parts: list[str] = ["finite_coordinate_check"]

    # Statistical nearest-neighbor outlier removal (requires >= 8 points for stable k-NN mean).
    if remove_outliers and len(pts) >= 8:
        k = min(8, len(pts) - 1)
        tree = cKDTree(pts)
        dists, _ = tree.query(pts, k=k + 1)
        mean_knn = np.mean(dists[:, 1:], axis=1)
        global_mean = float(np.mean(mean_knn))
        global_std = float(np.std(mean_knn))
        if global_std > 1e-12:
            threshold = global_mean + float(outlier_std_ratio) * global_std
            inlier_mask = mean_knn <= threshold
            # Only apply if enough inliers remain; avoid discarding sparse structure silently.
            if int(np.count_nonzero(inlier_mask)) >= min_points_after_filter:
                removed_outliers = int(len(pts) - np.count_nonzero(inlier_mask))
                pts = pts[inlier_mask]
                if colors is not None:
                    colors = colors[inlier_mask]
        filter_parts.append(f"knn_statistical(std={outlier_std_ratio:.2f})")

    applied_voxel: float | None = None
    if voxel_size is not None and voxel_size > 0.0 and len(pts) > min_points_after_filter:
        voxel_coords = np.floor(pts / float(voxel_size)).astype(np.int64)
        _, inverse, counts = np.unique(voxel_coords, axis=0, return_inverse=True, return_counts=True)
        downsampled_pts = np.zeros((len(counts), 3), dtype=np.float64)
        np.add.at(downsampled_pts, inverse, pts)
        downsampled_pts /= counts[:, None]

        if colors is not None and len(downsampled_pts) >= min_points_after_filter:
            downsampled_colors = np.zeros((len(counts), colors.shape[1]), dtype=np.float64)
            np.add.at(downsampled_colors, inverse, colors.astype(np.float64))
            downsampled_colors /= counts[:, None]
            colors = np.clip(np.round(downsampled_colors), 0, 255).astype(np.uint8)
        elif len(downsampled_pts) < min_points_after_filter:
            raise GeometryProcessingError(
                f"Voxel downsampling (size={voxel_size}) reduced point cloud to {len(downsampled_pts)} points.",
                code="downsample_too_aggressive",
            )

        pts = downsampled_pts
        applied_voxel = float(voxel_size)
        filter_parts.append(f"voxel_centroid(size={applied_voxel:.4f})")

    filtered = trimesh.PointCloud(vertices=pts, colors=colors)
    validate_geometry(filtered)

    report = PointCloudProcessingReport(
        raw_point_count=raw_count,
        valid_point_count=valid_count,
        removed_invalid_points=removed_invalid,
        removed_outlier_points=removed_outliers,
        downsampled_point_count=int(len(pts)),
        filter_method=" + ".join(filter_parts),
        downsample_voxel_size=applied_voxel,
        source_preserved=True,
    )
    return filtered, report


def save_point_cloud_ply(cloud: trimesh.PointCloud, output_path: Path) -> Path:
    validate_geometry(cloud)
    resolved = output_path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    raw = cloud.export(file_type="ply")
    data = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
    if not data:
        raise GeometryProcessingError("Exported PLY point cloud was empty.", code="empty_export")
    resolved.write_bytes(data)
    return resolved
