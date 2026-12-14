from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from fastapi import UploadFile

from app.core.config import Settings
from app.core.security import create_safe_temp_file_path


ALLOWED_EXTENSIONS: dict[str, Literal["JPEG", "PNG"]] = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
}

ALLOWED_MIME_TYPES: dict[str, Literal["JPEG", "PNG"]] = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
}

UNSUPPORTED_3D_EXTENSIONS = {".stl", ".obj", ".ply", ".glb", ".gltf", ".step", ".stp", ".iges"}


class FileValidationError(Exception):
    """Raised when an uploaded product file fails format, size, or integrity checks."""

    def __init__(self, message: str, status_code: int = 400, code: str = "invalid_upload") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class ValidatedUploadBytes:
    extension: str
    content_type: str
    expected_format: Literal["JPEG", "PNG"]
    data: bytes
    temp_path: Path


def validate_extension_and_mime(filename: str | None, content_type: str | None) -> tuple[str, str, Literal["JPEG", "PNG"]]:
    """Validate upload filename extension and declared MIME type without trusting the filename."""
    safe_name = Path(filename or "").name
    extension = Path(safe_name).suffix.lower()

    if extension in UNSUPPORTED_3D_EXTENSIONS:
        raise FileValidationError(
            "3D scan uploads are not supported in Phase 4. Upload a JPG, JPEG, or PNG product image.",
            status_code=415,
            code="unsupported_media_type",
        )

    if extension not in ALLOWED_EXTENSIONS:
        raise FileValidationError(
            "Unsupported file extension. Only JPG, JPEG, and PNG images are accepted.",
            status_code=415,
            code="unsupported_media_type",
        )

    normalized_mime = (content_type or "").split(";")[0].strip().lower()
    if normalized_mime not in ALLOWED_MIME_TYPES:
        raise FileValidationError(
            "Unsupported MIME type. Upload a valid image/jpeg or image/png file.",
            status_code=415,
            code="unsupported_media_type",
        )

    expected_from_ext = ALLOWED_EXTENSIONS[extension]
    expected_from_mime = ALLOWED_MIME_TYPES[normalized_mime]
    if expected_from_ext != expected_from_mime:
        raise FileValidationError(
            "File extension does not match the declared MIME type.",
            status_code=400,
            code="mime_extension_mismatch",
        )

    return extension, normalized_mime, expected_from_ext


async def read_and_stage_upload(upload_file: UploadFile, settings: Settings) -> ValidatedUploadBytes:
    """
    Validate extension/MIME, enforce max size while streaming, and stage to a random safe temp path.

    Callers are responsible for deleting ValidatedUploadBytes.temp_path in a finally block.
    """
    extension, normalized_mime, expected_format = validate_extension_and_mime(
        upload_file.filename,
        upload_file.content_type,
    )

    max_bytes = settings.max_upload_size_bytes
    chunks: list[bytes] = []
    total_size = 0
    chunk_size = 256 * 1024

    while True:
        chunk = await upload_file.read(chunk_size)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > max_bytes:
            raise FileValidationError(
                f"Uploaded image exceeds the {max_bytes // (1024 * 1024)} MB size limit.",
                status_code=413,
                code="file_too_large",
            )
        chunks.append(chunk)

    if total_size == 0:
        raise FileValidationError(
            "Uploaded file is empty.",
            status_code=400,
            code="empty_file",
        )

    data = b"".join(chunks)
    temp_path = create_safe_temp_file_path(settings.temp_storage_dir, extension)
    temp_path.write_bytes(data)

    return ValidatedUploadBytes(
        extension=extension,
        content_type=normalized_mime,
        expected_format=expected_format,
        data=data,
        temp_path=temp_path,
    )
