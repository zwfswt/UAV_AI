from __future__ import annotations

import json
from pathlib import Path

from .command_runner import run_command


def translate_laz_command(source: Path, target: Path) -> list[str]:
    return ["pdal", "translate", str(source), str(target)]


def dsm_pipeline(source: Path, target: Path, resolution: float, radius: float) -> dict[str, object]:
    return {
        "pipeline": [
            str(source),
            {
                "type": "writers.gdal",
                "filename": str(target),
                "resolution": resolution,
                "radius": radius,
                "output_type": "max",
                "nodata": -9999,
            },
        ]
    }


def pipeline_command(path: Path) -> list[str]:
    return ["pdal", "pipeline", str(path)]


async def export_laz(task_id: int, source: Path, target: Path, log_dir: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    await run_command(task_id, "PDAL 点云导出", 88, translate_laz_command(source, target), log_dir / "pdal_laz.log")


async def generate_dsm(task_id: int, source: Path, target: Path, pipeline_path: Path, resolution: float, radius: float, log_dir: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    pipeline_path.parent.mkdir(parents=True, exist_ok=True)
    pipeline_path.write_text(json.dumps(dsm_pipeline(source, target, resolution, radius), ensure_ascii=False, indent=2), encoding="utf-8")
    await run_command(task_id, "PDAL DSM 生成", 93, pipeline_command(pipeline_path), log_dir / "pdal_dsm.log")
