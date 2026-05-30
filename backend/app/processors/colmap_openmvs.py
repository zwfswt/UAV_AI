from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..flight_track import load_project_track
from ..models import Result, Task
from ..processing.dev_pipeline import run_dev_pipeline
from ..processing.pipeline import PipelineConfig, PipelinePaths, run_full_pipeline, stage_upload_images
from .base import Processor


class ColmapOpenMvsProcessor(Processor):
    async def run(self, task_id: int) -> None:
        try:
            project_id, config = self._load_task(task_id)
            paths = self._paths(project_id)
            self._reset_workspace(paths)
            if not await self.emit(task_id, "准备数据", 5, "正在整理影像并准备 COLMAP/OpenMVS 工作目录"):
                return
            stage_upload_images(settings.upload_dir / str(project_id) / "images", paths.image_dir)
            if not await self.emit(task_id, "开发模式", 6, "当前使用开发可运行管线，未执行真实 COLMAP/OpenMVS/PDAL/GDAL 命令。"):
                return
            await run_dev_pipeline(task_id, paths, config, self.emit)
            self._record_results(project_id, paths)
            await self.emit(task_id, "完成", 100, "COLMAP/OpenMVS 开发模式处理完成，已登记开发占位成果。")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            await self.fail(task_id, str(exc))

    def _load_task(self, task_id: int) -> tuple[int, PipelineConfig]:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if not task:
                raise RuntimeError("Task not found")
            config_payload = json.loads(task.config_json or "{}")
            return task.project_id, PipelineConfig(
                use_gpu=bool(config_payload.get("use_gpu", True)),
                gpu_index=int(config_payload.get("gpu_index", 0)),
                matcher=str(config_payload.get("matcher", "spatial")),
                quality=str(config_payload.get("quality", "medium")),
                generate_dense_cloud=bool(config_payload.get("generate_dense_cloud", True)),
                generate_mesh=bool(config_payload.get("generate_mesh", True)),
                generate_texture=bool(config_payload.get("generate_texture", True)),
                generate_dsm=bool(config_payload.get("generate_dsm", True)),
                generate_tiles=bool(config_payload.get("generate_tiles", True)),
            )

    def _paths(self, project_id: int) -> PipelinePaths:
        workspace = settings.workspace_dir / str(project_id)
        results = settings.result_dir / str(project_id)
        return PipelinePaths(
            image_dir=workspace / "images",
            colmap_dir=workspace / "colmap",
            openmvs_dir=workspace / "openmvs",
            pdal_dir=workspace / "pdal",
            log_dir=workspace / "logs",
            result_pointcloud_dir=results / "pointcloud",
            result_dem_dir=results / "dem",
            result_mesh_dir=results / "mesh",
            result_ortho_dir=results / "ortho",
            result_tiles_dir=results / "tiles",
        )

    def _reset_workspace(self, paths: PipelinePaths) -> None:
        for path in [paths.image_dir, paths.colmap_dir, paths.openmvs_dir, paths.pdal_dir, paths.log_dir]:
            shutil.rmtree(path, ignore_errors=True)

    def _record_results(self, project_id: int, paths: PipelinePaths) -> None:
        bounds = self._bounds(project_id)
        candidates = {
            "pointcloud_laz": paths.result_pointcloud_dir / "pointcloud.laz",
            "dsm_cog": paths.result_dem_dir / "dsm_cog.tif",
            "mesh_ply": self._first_existing([paths.openmvs_dir / "scene_mesh.ply", paths.openmvs_dir / "scene_dense.ply"]),
            "mesh_obj": self._first_existing([paths.openmvs_dir / "scene_mesh.obj", paths.openmvs_dir / "scene_textured.obj"]),
            "texture_model": self._first_existing([paths.openmvs_dir / "scene_textured.mvs", paths.openmvs_dir / "scene_textured.obj"]),
        }
        with Session(engine) as db:
            for result_type, path in candidates.items():
                if not path or not path.exists():
                    continue
                existing = db.query(Result).filter(Result.project_id == project_id, Result.result_type == result_type).first()
                if existing:
                    existing.file_path = str(path)
                    existing.bounds = bounds
                    existing.view_url = f"/projects/{project_id}/map"
                else:
                    db.add(
                        Result(
                            project_id=project_id,
                            result_type=result_type,
                            file_path=str(path),
                            bounds=bounds,
                            view_url=f"/projects/{project_id}/map",
                        )
                    )
            db.commit()

    def _bounds(self, project_id: int) -> str:
        bounds = load_project_track(project_id).get("bounds")
        if not bounds:
            return ""
        return ",".join(str(value) for value in bounds)

    def _first_existing(self, paths: list[Path]) -> Path | None:
        return next((path for path in paths if path.exists()), None)
