from pathlib import Path


class Settings:
    app_name = "UAV Intelligent Mapping Platform"
    api_prefix = "/api"
    default_admin_username = "admin"
    default_admin_password = "admin123"
    token_ttl_seconds = 60 * 60 * 12

    root_dir = Path(__file__).resolve().parents[2]
    data_dir = root_dir / "data"
    upload_dir = data_dir / "uploads"
    result_dir = data_dir / "results"
    chunk_dir = data_dir / "chunks"
    workspace_dir = data_dir / "workspaces"
    database_url = f"sqlite:///{data_dir / 'uav_platform.db'}"
    max_upload_size_bytes = 80 * 1024 * 1024 * 1024
    allowed_upload_extensions = {".zip", ".las", ".laz", ".jpg", ".jpeg", ".tif", ".tiff", ".dng"}
    docker_executable = "docker"
    odm_image = "opendronemap/odm"
    odm_default_args = ["--dsm", "--dtm"]


settings = Settings()
