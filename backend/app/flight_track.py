from __future__ import annotations

from pathlib import Path
import json
import shutil
import zipfile

from PIL import ExifTags, Image

from .config import settings
from .models import Upload

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".tif", ".tiff", ".dng"}
GPS_TAG = next(key for key, value in ExifTags.TAGS.items() if value == "GPSInfo")
GPS_TAGS = ExifTags.GPSTAGS


def process_zip_upload(project_id: int, upload: Upload) -> dict[str, object]:
    zip_path = Path(upload.path)
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("请上传有效的无人机数据压缩包（*.zip）")
    extract_dir = _extract_dir(project_id, upload.id)
    track_path = _track_path(project_id, upload.id)
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)

    extracted_images = _extract_images(zip_path, extract_dir)
    points = []
    for index, image_path in enumerate(extracted_images):
        gps = _read_image_gps(image_path)
        if not gps:
            continue
        points.append(
            {
                "filename": image_path.name,
                "longitude": gps["longitude"],
                "latitude": gps["latitude"],
                "altitude": gps.get("altitude"),
                "captured_at": gps.get("captured_at"),
                "order": len(points),
            }
        )

    payload = {
        "project_id": project_id,
        "upload_id": upload.id,
        "source_filename": upload.filename,
        "points": points,
        "bounds": _bounds(points),
        "image_total": len(extracted_images),
        "parsed_count": len(points),
    }
    track_path.parent.mkdir(parents=True, exist_ok=True)
    track_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def load_project_track(project_id: int) -> dict[str, object]:
    result_dir = settings.result_dir / str(project_id)
    points: list[dict[str, object]] = []
    image_total = 0
    parsed_count = 0
    if result_dir.exists():
        for path in sorted(result_dir.glob("flight_track_*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            image_total += int(payload.get("image_total", 0))
            parsed_count += int(payload.get("parsed_count", 0))
            for point in payload.get("points", []):
                point = dict(point)
                point["order"] = len(points)
                points.append(point)
    return {
        "project_id": project_id,
        "points": points,
        "bounds": _bounds(points),
        "image_total": image_total,
        "parsed_count": parsed_count,
    }


def delete_upload_track(project_id: int, upload_id: int) -> None:
    shutil.rmtree(_extract_dir(project_id, upload_id), ignore_errors=True)
    _track_path(project_id, upload_id).unlink(missing_ok=True)


def _extract_dir(project_id: int, upload_id: int) -> Path:
    return settings.upload_dir / str(project_id) / "images" / str(upload_id)


def _track_path(project_id: int, upload_id: int) -> Path:
    return settings.result_dir / str(project_id) / f"flight_track_{upload_id}.json"


def _extract_images(zip_path: Path, extract_dir: Path) -> list[Path]:
    images: list[Path] = []
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            source_name = Path(member.filename.replace("\\", "/")).name
            if not source_name or Path(source_name).suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            target_path = _unique_path(extract_dir / source_name)
            with archive.open(member) as source, target_path.open("wb") as target:
                shutil.copyfileobj(source, target)
            images.append(target_path)
    return images


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for index in range(1, 10000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Cannot create unique extracted image path for {path.name}")


def _read_image_gps(path: Path) -> dict[str, object] | None:
    if path.suffix.lower() == ".dng":
        return None
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            if not exif:
                return None
            gps_raw = exif.get_ifd(GPS_TAG)
            if not gps_raw:
                return None
            gps = {GPS_TAGS.get(key, key): value for key, value in gps_raw.items()}
            latitude = _coordinate(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef"))
            longitude = _coordinate(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef"))
            if latitude is None or longitude is None:
                return None
            altitude = _rational(gps.get("GPSAltitude"))
            captured_at = exif.get(36867) or exif.get(306)
            return {
                "latitude": latitude,
                "longitude": longitude,
                "altitude": altitude,
                "captured_at": str(captured_at) if captured_at else None,
            }
    except Exception:
        return None


def _coordinate(value: object, ref: object) -> float | None:
    if not value or not isinstance(value, (tuple, list)) or len(value) != 3:
        return None
    degrees = _rational(value[0])
    minutes = _rational(value[1])
    seconds = _rational(value[2])
    if degrees is None or minutes is None or seconds is None:
        return None
    coordinate = degrees + minutes / 60 + seconds / 3600
    if str(ref).upper() in {"S", "W"}:
        coordinate *= -1
    return coordinate


def _rational(value: object) -> float | None:
    if value is None:
        return None
    try:
        if isinstance(value, tuple) and len(value) == 2:
            return float(value[0]) / float(value[1])
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _bounds(points: list[dict[str, object]]) -> list[float] | None:
    if not points:
        return None
    longitudes = [float(point["longitude"]) for point in points]
    latitudes = [float(point["latitude"]) for point in points]
    return [min(longitudes), min(latitudes), max(longitudes), max(latitudes)]
