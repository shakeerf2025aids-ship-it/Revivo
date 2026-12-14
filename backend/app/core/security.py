from pathlib import Path
from uuid import uuid4


def create_safe_temp_file_path(base_dir: Path, extension: str) -> Path:
    """
    Generate a random temporary file path strictly confined within base_dir.

    Browser-supplied filenames are never used for filesystem paths.
    """
    resolved_base = base_dir.resolve()
    resolved_base.mkdir(parents=True, exist_ok=True)

    normalized_ext = extension.lower().strip()
    if not normalized_ext.startswith(".") or "/" in normalized_ext or "\\" in normalized_ext:
        raise ValueError("Invalid temporary file extension.")

    candidate = (resolved_base / f"upload_{uuid4().hex}{normalized_ext}").resolve()
    if candidate.parent != resolved_base:
        raise ValueError("Resolved temporary path escaped target storage directory.")
    return candidate
