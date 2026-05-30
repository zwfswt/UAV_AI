from pathlib import Path
import shutil
import uuid

from fastapi import HTTPException, UploadFile, status

from .config import settings


def safe_filename(filename: str | None) -> str:
    if not filename:
        return "upload.bin"
    return Path(filename.replace("\\", "_").replace("/", "_")).name


def validate_upload_file(filename: str, size: int | None = None) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in settings.allowed_upload_extensions:
        allowed = ", ".join(sorted(settings.allowed_upload_extensions))
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type {ext or '(none)'}. Allowed: {allowed}",
        )
    if size is not None and size > settings.max_upload_size_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="File exceeds configured upload size limit")


def upload_category(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext in {".las", ".laz"}:
        return "lidar"
    if ext in {".jpg", ".jpeg", ".tif", ".tiff", ".dng", ".zip"}:
        return "images"
    return "misc"


def project_upload_dir(project_id: int, filename: str) -> Path:
    target = settings.upload_dir / str(project_id) / upload_category(filename)
    target.mkdir(parents=True, exist_ok=True)
    return target


def save_upload(project_id: int, file: UploadFile) -> tuple[str, Path, int, str]:
    filename = safe_filename(file.filename)
    validate_upload_file(filename)
    target_path = project_upload_dir(project_id, filename) / filename
    with target_path.open("wb") as target:
        shutil.copyfileobj(file.file, target)
    size = target_path.stat().st_size
    validate_upload_file(filename, size)
    return filename, target_path, size, file.content_type or ""


def new_upload_id() -> str:
    return uuid.uuid4().hex
