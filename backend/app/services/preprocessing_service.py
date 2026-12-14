import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from fastapi import UploadFile
from PIL import Image, ImageOps

from app.core.config import Settings
from app.core.security import create_safe_temp_file_path
from app.schemas.reconstruction import ReconstructionMode, SourceImageReference
from app.services.image_service import verify_staged_image_file
from app.utils.file_validation import FileValidationError, validate_extension_and_mime


SAFE_DISPLAY_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_display_filename(filename: str | None, fallback_index: int) -> str:
    base = Path(filename or "").name.strip()
    cleaned = SAFE_DISPLAY_NAME_RE.sub("_", base).strip("._")
    return cleaned or f"view_{fallback_index + 1:03d}.png"


@dataclass(frozen=True)
class PreprocessedView:
    order_index: int
    image_path: Path
    source_ref: SourceImageReference


async def preprocess_reconstruction_images(
    upload_files: Sequence[UploadFile],
    mode: ReconstructionMode,
    reconstruction_id: str,
    settings: Settings,
) -> tuple[Path, list[PreprocessedView]]:
    """
    Validate and preprocess one (single-view) or multiple (multi-view) product images.

    Preserves view ordering, confines all files within storage/uploads/<reconstruction_id>,
    and cleans up temporary/partial artifacts on failure.
    """
    if not upload_files:
        raise FileValidationError(
            "At least one JPG, JPEG, or PNG product image is required.",
            status_code=400,
            code="missing_images",
        )

    if mode == "single_image_approx" and len(upload_files) != 1:
        raise FileValidationError(
            "Single-image approximate reconstruction accepts exactly 1 image.",
            status_code=400,
            code="invalid_image_count",
        )

    if mode == "multi_view_photogrammetry":
        if len(upload_files) < 2:
            raise FileValidationError(
                "Multi-view reconstruction requires at least 2 ordered images of the same object.",
                status_code=400,
                code="insufficient_multiview_images",
            )
        if len(upload_files) > settings.max_multiview_images:
            raise FileValidationError(
                f"Multi-view upload exceeds the maximum of {settings.max_multiview_images} images.",
                status_code=400,
                code="too_many_images",
            )

    resolved_uploads_root = settings.uploads_storage_dir.resolve()
    resolved_uploads_root.mkdir(parents=True, exist_ok=True)
    job_upload_dir = (resolved_uploads_root / reconstruction_id).resolve()
    if job_upload_dir.parent != resolved_uploads_root:
        raise FileValidationError("Invalid reconstruction storage path.", status_code=400, code="unsafe_path")
    job_upload_dir.mkdir(parents=True, exist_ok=True)

    preprocessed: list[PreprocessedView] = []
    max_bytes = settings.max_upload_size_bytes

    try:
        for idx, upload_file in enumerate(upload_files):
            extension, _mime, expected_format = validate_extension_and_mime(
                upload_file.filename,
                upload_file.content_type,
            )

            chunks: list[bytes] = []
            total_size = 0
            while True:
                chunk = await upload_file.read(256 * 1024)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > max_bytes:
                    raise FileValidationError(
                        f"Image #{idx + 1} exceeds the {max_bytes // (1024 * 1024)} MB size limit.",
                        status_code=413,
                        code="file_too_large",
                    )
                chunks.append(chunk)

            if total_size == 0:
                raise FileValidationError(
                    f"Image #{idx + 1} is empty.",
                    status_code=400,
                    code="empty_file",
                )

            staged_path = create_safe_temp_file_path(settings.temp_storage_dir, extension)
            try:
                staged_path.write_bytes(b"".join(chunks))
                width_px, height_px, verified_format = verify_staged_image_file(
                    staged_path,
                    expected_format,
                )

                # Normalize orientation and store as ordered view_XXX.png inside job_upload_dir.
                normalized_path = (job_upload_dir / f"view_{idx + 1:03d}.png").resolve()
                if normalized_path.parent != job_upload_dir:
                    raise FileValidationError("Unsafe view output path.", status_code=400, code="unsafe_path")

                with Image.open(staged_path) as img:
                    oriented = ImageOps.exif_transpose(img).convert("RGB")
                    oriented.save(normalized_path, format="PNG")
            finally:
                try:
                    staged_path.unlink(missing_ok=True)
                except OSError:
                    pass

            preprocessed.append(
                PreprocessedView(
                    order_index=idx,
                    image_path=normalized_path,
                    source_ref=SourceImageReference(
                        order_index=idx,
                        original_filename_sanitized=sanitize_display_filename(upload_file.filename, idx),
                        image_format=verified_format,
                        width_px=width_px,
                        height_px=height_px,
                        size_bytes=total_size,
                    ),
                )
            )
        return job_upload_dir, preprocessed
    except Exception:
        shutil.rmtree(job_upload_dir, ignore_errors=True)
        raise
