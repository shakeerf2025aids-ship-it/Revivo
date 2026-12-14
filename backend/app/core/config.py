from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = BACKEND_ROOT / ".env"

# Load backend/.env into process environment before reading settings or initializing clients.
load_dotenv(ENV_FILE_PATH, override=False)


class Settings(BaseSettings):
    app_name: str = "RIVIVO API"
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
    colmap_executable: str = "colmap"
    colmap_timeout_seconds: int = 300
    colmap_use_gpu: bool = False
    preserve_multiview_intermediates: bool = True
    dense_outlier_std_ratio: float = 2.5
    dense_voxel_downsample_size: float = 0.0
    openscad_executable: str = "openscad"
    openscad_timeout_seconds: int = 60
    max_cad_stl_size_bytes: int = 50 * 1024 * 1024  # 50 MB STL limit
    gmsh_executable: str = "gmsh"
    gmsh_timeout_seconds: int = 180
    max_fea_mesh_file_bytes: int = 100 * 1024 * 1024  # 100 MB MSH limit
    freecad_executable: str = "FreeCADCmd"
    calculix_executable: str = "ccx"
    fea_solver_timeout_seconds: int = 300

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
