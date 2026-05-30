from __future__ import annotations

from pathlib import Path

from .command_runner import run_command


def feature_extractor_command(project_dir: Path, image_dir: Path, use_gpu: bool, gpu_index: int) -> list[str]:
    return [
        "colmap",
        "feature_extractor",
        "--database_path",
        str(project_dir / "database.db"),
        "--image_path",
        str(image_dir),
        "--SiftExtraction.use_gpu",
        "1" if use_gpu else "0",
        "--SiftExtraction.gpu_index",
        str(gpu_index),
    ]


def matcher_command(project_dir: Path, matcher: str, use_gpu: bool, gpu_index: int) -> list[str]:
    command_name = "exhaustive_matcher" if matcher == "exhaustive" else "spatial_matcher"
    return [
        "colmap",
        command_name,
        "--database_path",
        str(project_dir / "database.db"),
        "--SiftMatching.use_gpu",
        "1" if use_gpu else "0",
        "--SiftMatching.gpu_index",
        str(gpu_index),
    ]


def mapper_command(project_dir: Path, image_dir: Path) -> list[str]:
    return [
        "colmap",
        "mapper",
        "--database_path",
        str(project_dir / "database.db"),
        "--image_path",
        str(image_dir),
        "--output_path",
        str(project_dir / "sparse"),
    ]


async def run_feature_extractor(task_id: int, project_dir: Path, image_dir: Path, use_gpu: bool, gpu_index: int, log_dir: Path) -> None:
    await run_command(task_id, "COLMAP 特征提取", 15, feature_extractor_command(project_dir, image_dir, use_gpu, gpu_index), log_dir / "colmap_feature_extractor.log")


async def run_matcher(task_id: int, project_dir: Path, matcher: str, use_gpu: bool, gpu_index: int, log_dir: Path) -> None:
    await run_command(task_id, "COLMAP 特征匹配", 28, matcher_command(project_dir, matcher, use_gpu, gpu_index), log_dir / "colmap_matcher.log")


async def run_mapper(task_id: int, project_dir: Path, image_dir: Path, log_dir: Path) -> None:
    (project_dir / "sparse").mkdir(parents=True, exist_ok=True)
    await run_command(task_id, "COLMAP 稀疏重建", 40, mapper_command(project_dir, image_dir), log_dir / "colmap_mapper.log")
