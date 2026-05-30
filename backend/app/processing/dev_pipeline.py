from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable

from .pipeline import PipelineConfig, PipelinePaths


Emit = Callable[[int, str, int, str], Awaitable[bool]]


async def run_dev_pipeline(task_id: int, paths: PipelinePaths, config: PipelineConfig, emit: Emit) -> None:
    """Run a lightweight development pipeline that exercises the web workflow."""
    _ensure_dirs(paths)
    images = [path for path in paths.image_dir.rglob("*") if path.is_file()]
    if not images:
        raise RuntimeError("No images found. Upload ZIP or image files before starting COLMAP/OpenMVS processing.")

    stages = [
        ("开发模式", 8, "当前为开发可运行管线，未执行真实 COLMAP/OpenMVS/PDAL/GDAL 命令。"),
        ("COLMAP 特征提取", 18, f"开发模式：扫描到 {len(images)} 个影像文件，生成占位特征数据。"),
        ("COLMAP 特征匹配", 32, f"开发模式：使用 {config.matcher} 匹配策略生成占位匹配关系。"),
        ("COLMAP 稀疏重建", 48, "开发模式：生成占位 sparse model。"),
        ("OpenMVS 转换", 60, "开发模式：生成占位 OpenMVS scene。"),
        ("OpenMVS 稠密点云", 72, "开发模式：生成占位稠密点云。"),
        ("OpenMVS 网格重建", 84, "开发模式：生成占位网格模型。"),
        ("DSM/成果登记", 94, "开发模式：生成占位 DSM、点云和模型文件。"),
    ]
    for stage, progress, message in stages:
        if not await emit(task_id, stage, progress, message):
            return
        await asyncio.sleep(0.05)

    _write_outputs(paths, config, len(images))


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


def _write_outputs(paths: PipelinePaths, config: PipelineConfig, image_count: int) -> None:
    marker = "development placeholder output - not a real reconstruction result\n"
    (paths.result_pointcloud_dir / "pointcloud.laz").write_text(
        marker + f"images={image_count}\nquality={config.quality}\n",
        encoding="utf-8",
    )
    (paths.result_dem_dir / "dsm_cog.tif").write_text(
        marker + "placeholder DSM COG\n",
        encoding="utf-8",
    )
    (paths.openmvs_dir / "scene_mesh.ply").write_text(
        "ply\n"
        "format ascii 1.0\n"
        "comment development placeholder output - not a real reconstruction result\n"
        "element vertex 3\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "element face 1\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
        "0 0 0\n"
        "1 0 0\n"
        "0 1 0\n"
        "3 0 1 2\n",
        encoding="utf-8",
    )
    (paths.openmvs_dir / "scene_textured.obj").write_text(
        "# development placeholder output - not a real reconstruction result\n"
        "v 0 0 0\n"
        "v 1 0 0\n"
        "v 0 1 0\n"
        "f 1 2 3\n",
        encoding="utf-8",
    )
    report = {
        "mode": "development",
        "warning": "development placeholder output - not a real reconstruction result",
        "created_at": datetime.utcnow().isoformat() + "Z",
        "image_count": image_count,
        "config": {
            "use_gpu": config.use_gpu,
            "gpu_index": config.gpu_index,
            "matcher": config.matcher,
            "quality": config.quality,
            "generate_dense_cloud": config.generate_dense_cloud,
            "generate_mesh": config.generate_mesh,
            "generate_texture": config.generate_texture,
            "generate_dsm": config.generate_dsm,
            "generate_tiles": config.generate_tiles,
        },
    }
    (paths.log_dir / "dev_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
