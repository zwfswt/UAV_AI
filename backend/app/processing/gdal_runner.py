from __future__ import annotations

from pathlib import Path

from .command_runner import run_command


def cog_translate_command(source: Path, target: Path) -> list[str]:
    return [
        "gdal_translate",
        "-of",
        "COG",
        "-co",
        "COMPRESS=DEFLATE",
        str(source),
        str(target),
    ]


def tiles_command(source: Path, target_dir: Path) -> list[str]:
    return ["gdal2tiles.py", "-z", "10-22", str(source), str(target_dir)]


async def convert_to_cog(task_id: int, source: Path, target: Path, log_dir: Path, progress: int = 96) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    await run_command(task_id, "GDAL COG 转换", progress, cog_translate_command(source, target), log_dir / f"gdal_cog_{target.stem}.log")


async def generate_tiles(task_id: int, source: Path, target_dir: Path, log_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    await run_command(task_id, "GDAL 地图切片", 98, tiles_command(source, target_dir), log_dir / "gdal_tiles.log")
