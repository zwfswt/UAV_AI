from __future__ import annotations

from dataclasses import dataclass
import shutil
from pathlib import Path

from . import colmap_runner, gdal_runner, openmvs_runner, pdal_runner
from .presets import quality_preset


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".tif", ".tiff", ".dng"}


@dataclass(frozen=True)
class PipelineConfig:
    use_gpu: bool = True
    gpu_index: int = 0
    matcher: str = "spatial"
    quality: str = "medium"
    generate_dense_cloud: bool = True
    generate_mesh: bool = True
    generate_texture: bool = True
    generate_dsm: bool = True
    generate_tiles: bool = True


@dataclass(frozen=True)
class PipelinePaths:
    image_dir: Path
    colmap_dir: Path
    openmvs_dir: Path
    pdal_dir: Path
    log_dir: Path
    result_pointcloud_dir: Path
    result_dem_dir: Path
    result_mesh_dir: Path
    result_ortho_dir: Path
    result_tiles_dir: Path


async def run_full_pipeline(task_id: int, paths: PipelinePaths, config: PipelineConfig) -> None:
    _ensure_dirs(paths)
    if not any(paths.image_dir.rglob("*")):
        raise RuntimeError("No images found. Upload ZIP or image files before starting COLMAP/OpenMVS processing.")
    preset = quality_preset(config.quality)

    await colmap_runner.run_feature_extractor(task_id, paths.colmap_dir, paths.image_dir, config.use_gpu, config.gpu_index, paths.log_dir)
    await colmap_runner.run_matcher(task_id, paths.colmap_dir, config.matcher, config.use_gpu, config.gpu_index, paths.log_dir)
    await colmap_runner.run_mapper(task_id, paths.colmap_dir, paths.image_dir, paths.log_dir)

    await openmvs_runner.convert_colmap_to_openmvs(task_id, paths.colmap_dir, paths.image_dir, paths.openmvs_dir, paths.log_dir)
    if config.generate_dense_cloud:
        await openmvs_runner.run_densify_point_cloud(
            task_id,
            paths.openmvs_dir,
            int(preset["openmvs_resolution_level"]),
            int(preset["openmvs_number_views"]),
            config.use_gpu,
            config.gpu_index,
            paths.log_dir,
        )
    if config.generate_mesh:
        await openmvs_runner.run_reconstruct_mesh(task_id, paths.openmvs_dir, paths.log_dir)
    if config.generate_texture:
        await openmvs_runner.run_texture_mesh(task_id, paths.openmvs_dir, paths.log_dir)

    point_source = _first_existing(
        [
            paths.openmvs_dir / "scene_dense.ply",
            paths.openmvs_dir / "scene_mesh.ply",
            paths.openmvs_dir / "scene_textured.ply",
        ]
    )
    laz_path = paths.result_pointcloud_dir / "pointcloud.laz"
    if point_source:
        await pdal_runner.export_laz(task_id, point_source, laz_path, paths.log_dir)

    if config.generate_dsm and laz_path.exists():
        dsm_tif = paths.result_dem_dir / "dsm.tif"
        dsm_cog = paths.result_dem_dir / "dsm_cog.tif"
        await pdal_runner.generate_dsm(
            task_id,
            laz_path,
            dsm_tif,
            paths.pdal_dir / "dsm_pipeline.json",
            float(preset["dsm_resolution"]),
            float(preset["dsm_radius"]),
            paths.log_dir,
        )
        await gdal_runner.convert_to_cog(task_id, dsm_tif, dsm_cog, paths.log_dir, progress=96)
        if config.generate_tiles:
            await gdal_runner.generate_tiles(task_id, dsm_cog, paths.result_tiles_dir / "dsm", paths.log_dir)


def stage_upload_images(upload_root: Path, image_dir: Path) -> None:
    image_dir.mkdir(parents=True, exist_ok=True)
    for source in sorted(upload_root.rglob("*")):
        if not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        shutil.copy2(source, _unique_path(image_dir / source.name))


def _ensure_dirs(paths: PipelinePaths) -> None:
    for path in [
        paths.image_dir,
        paths.colmap_dir,
        paths.openmvs_dir,
        paths.pdal_dir,
        paths.log_dir,
        paths.result_pointcloud_dir,
        paths.result_dem_dir,
        paths.result_mesh_dir,
        paths.result_ortho_dir,
        paths.result_tiles_dir,
    ]:
        path.mkdir(parents=True, exist_ok=True)


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 10000):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Cannot create unique path for {path.name}")


def _first_existing(paths: list[Path]) -> Path | None:
    return next((path for path in paths if path.exists()), None)
