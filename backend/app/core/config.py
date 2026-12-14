from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = BACKEND_ROOT / ".env"

# Load backend/.env into process environment before reading settings or initializing clients.
load_dotenv(ENV_FILE_PATH, override=False)


class Settings(BaseSettings):
    app_name: str = "REVIVO API"
    app_version: str = "0.1.0"
    frontend_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174,"
        "http://localhost:5175,http://127.0.0.1:5175"
    )
    google_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    max_upload_size_bytes: int = 10 * 1024 * 1024  # 10 MB per image
    max_multiview_images: int = 24
    temp_storage_dir: Path = BACKEND_ROOT / "storage" / "temp"
    uploads_storage_dir: Path = BACKEND_ROOT / "storage" / "uploads"
    models_storage_dir: Path = BACKEND_ROOT / "storage" / "models"
    # Accept a command on PATH or an explicit path to COLMAP.exe / COLMAP.bat.
    # On Windows, .bat/.cmd launchers are invoked through COMSPEC by mesh_service.
    colmap_executable: str = "colmap"

    model_config = SettingsConfigDict(
        env_file=ENV_FILE_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]


def get_settings() -> Settings:
    load_dotenv(ENV_FILE_PATH, override=False)
    return Settings()


settings = get_settings()
