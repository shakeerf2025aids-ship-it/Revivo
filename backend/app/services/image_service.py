from dataclasses import dataclass
from typing import Literal

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings
from app.schemas.product import UploadedImageMetadata
from app.utils.file_validation import FileValidationError, read_and_stage_upload


# Guard against decompression bombs on malformed images.
MAX_IMAGE_PIXELS = 40_000_000


@dataclass(frozen=True)
class ValidatedProductImage:
    image_bytes: bytes
    content_type: str
    image_format: Literal["JPEG", "PNG"]
    width_px: int
    height_px: int
    size_bytes: int

    def to_metadata(self) -> UploadedImageMetadata:
        return UploadedImageMetadata(
            content_type=self.content_type,
            image_format=self.image_format,
            width_px=self.width_px,
            height_px=self.height_px,
            size_bytes=self.size_bytes,
        )


def verify_staged_image_file(staged_path, expected_format: Literal["JPEG", "PNG"]) -> tuple[int, int, Literal["JPEG", "PNG"]]:
    """Decode and verify image headers and pixel payload using Pillow."""
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        try:
            with Image.open(staged_path) as image_for_verify:
                detected_format = image_for_verify.format
                image_for_verify.verify()
        except Image.DecompressionBombError as exc:
            raise FileValidationError(
                "Image pixel dimensions exceed safe processing limits.",
                status_code=400,
                code="image_too_large_pixels",
            ) from exc
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise FileValidationError(
                "Corrupted or unreadable image file. Upload a valid JPG, JPEG, or PNG image.",
                status_code=400,
                code="corrupted_image",
            ) from exc

        if detected_format != expected_format:
            raise FileValidationError(
                f"Actual image format ({detected_format or 'unknown'}) does not match the uploaded {expected_format} file.",
                status_code=400,
                code="format_content_mismatch",
            )

        try:
            with Image.open(staged_path) as image_for_decode:
                oriented = ImageOps.exif_transpose(image_for_decode)
                oriented.load()
                width_px, height_px = oriented.size
        except Image.DecompressionBombError as exc:
            raise FileValidationError(
                "Image pixel dimensions exceed safe processing limits.",
                status_code=400,
                code="image_too_large_pixels",
            ) from exc
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise FileValidationError(
                "Image pixel data is truncated or corrupted and could not be decoded.",
                status_code=400,
                code="corrupted_image",
            ) from exc

        if width_px <= 0 or height_px <= 0:
            raise FileValidationError(
                "Image has invalid dimensions.",
                status_code=400,
                code="invalid_image_dimensions",
            )

        return width_px, height_px, expected_format
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit


async def validate_and_load_product_image(
    upload_file: UploadFile,
    settings: Settings,
) -> ValidatedProductImage:
    """Validate an uploaded image via extension, MIME, size limit, and Pillow decode, cleaning up temp files."""
    staged = await read_and_stage_upload(upload_file, settings)
    try:
        width_px, height_px, image_format = verify_staged_image_file(
            staged.temp_path,
            staged.expected_format,
        )
        return ValidatedProductImage(
            image_bytes=staged.data,
            content_type=staged.content_type,
            image_format=image_format,
            width_px=width_px,
            height_px=height_px,
            size_bytes=len(staged.data),
        )
    finally:
        try:
            staged.temp_path.unlink(missing_ok=True)
        except OSError:
            pass
