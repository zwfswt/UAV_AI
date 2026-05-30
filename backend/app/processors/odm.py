from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from shutil import which

from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..flight_track import load_project_track
from ..models import Project, Result, Task, Upload
from ..task_runtime import runtime_registry
from .base import Processor


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".dng", ".tif", ".tiff"}


class OdmProcessor(Processor):
    project_name = "odm_project"

    async def run(self, task_id: int) -> None:
        try:
            docker = self._require_docker()
            project_id, resolution = self._task_project(task_id)
            workspace = self._prepare_workspace(task_id, project_id)
            command = self._build_command(workspace, resolution, docker)

            if not await self.emit(task_id, "准备数据", 8, "已整理无人机影像，准备调用 OpenDroneMap"):
                return
            if not await self.emit(task_id, "环境检查", 12, f"使用 Docker 镜像 {settings.odm_image}"):
                return
            await self._run_odm(task_id, command)

            result_paths = self._expected_results(workspace)
            self._require_primary_results(result_paths)
            bounds = await self._extract_bounds(task_id, result_paths["orthophoto"]) or self._track_bounds(project_id)
            self._record_results(project_id, result_paths, bounds)

            if not await self.emit(task_id, "成果登记", 96, "正射影像、DSM、DTM 成果已登记"):
                return
            await self.emit(task_id, "完成", 100, "无人机真实拼图处理完成，可以查看和下载成果")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            await self.fail(task_id, str(exc))

    def _require_docker(self) -> str:
        docker = which(settings.docker_executable)
        if not docker:
            raise RuntimeError("Docker executable not found. Install Docker Desktop and run: docker pull opendronemap/odm")
        return docker

    def _task_project(self, task_id: int) -> tuple[int, str]:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if not task:
                raise RuntimeError("Task not found")
            project = db.get(Project, task.project_id)
            return task.project_id, project.resolution if project else "medium"

    def _prepare_workspace(self, task_id: int, project_id: int) -> Path:
        image_sources = self._image_sources(project_id)
        if not image_sources:
            raise RuntimeError("No extracted drone images found. Upload a ZIP containing JPG/DNG images before starting.")

        project_dir = settings.workspace_dir / str(project_id) / self.project_name
        image_dir = project_dir / "images"
        if project_dir.exists():
            shutil.rmtree(project_dir)
        image_dir.mkdir(parents=True, exist_ok=True)

        for source in image_sources:
            shutil.copy2(source, self._unique_path(image_dir / source.name))
        return settings.workspace_dir / str(project_id)

    def _image_sources(self, project_id: int) -> list[Path]:
        root = settings.upload_dir / str(project_id) / "images"
        if not root.exists():
            return []
        return sorted(
            path
            for path in root.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
        )

    def _unique_path(self, path: Path) -> Path:
        if not path.exists():
            return path
        for index in range(1, 10000):
            candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
            if not candidate.exists():
                return candidate
        raise RuntimeError(f"Cannot create unique image path for {path.name}")

    def _build_command(self, workspace: Path, resolution: str, docker: str | None = None) -> list[str]:
        host_workspace = str(workspace.resolve()).replace("\\", "/")
        return [
            docker or settings.docker_executable,
            "run",
            "--rm",
            "-v",
            f"{host_workspace}:/datasets",
            settings.odm_image,
            "--project-path",
            "/datasets",
            self.project_name,
            "--orthophoto-resolution",
            self._orthophoto_resolution(resolution),
            *settings.odm_default_args,
        ]

    def _orthophoto_resolution(self, resolution: str) -> str:
        mapping = {
            "low": "5",
            "medium": "2",
            "high": "1",
            "ultra": "0.5",
        }
        return mapping.get(resolution.lower(), "2")

    async def _run_odm(self, task_id: int, command: list[str]) -> None:
        if not await self.emit(task_id, "ODM启动", 18, "OpenDroneMap 已启动，开始摄影测量处理"):
            return
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        runtime_registry.register_process(task_id, process)
        assert process.stdout is not None
        try:
            line_count = 0
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="ignore").strip()
                if not text:
                    continue
                line_count += 1
                if line_count <= 5 or line_count % 10 == 0:
                    progress = min(88, 18 + line_count)
                    if not await self.emit(task_id, "ODM处理", progress, text[:500]):
                        process.terminate()
                        await process.wait()
                        return
            return_code = await process.wait()
        except asyncio.CancelledError:
            if process.returncode is None:
                process.terminate()
                await process.wait()
            raise
        finally:
            runtime_registry.unregister_process(task_id, process)
        if return_code != 0:
            with Session(engine) as db:
                task = db.get(Task, task_id)
                if task and task.status == "cancelled":
                    return
            raise RuntimeError(f"OpenDroneMap failed with exit code {return_code}")

    def _expected_results(self, workspace: Path) -> dict[str, Path]:
        project_dir = workspace / self.project_name
        return {
            "orthophoto": project_dir / "odm_orthophoto" / "odm_orthophoto.tif",
            "dsm": project_dir / "odm_dem" / "dsm.tif",
            "dtm": project_dir / "odm_dem" / "dtm.tif",
            "report": project_dir / "odm_report" / "report.pdf",
        }

    def _require_primary_results(self, paths: dict[str, Path]) -> None:
        missing = [name for name in ["orthophoto", "dsm", "dtm"] if not paths[name].exists()]
        if missing:
            joined = ", ".join(missing)
            raise RuntimeError(f"OpenDroneMap completed but expected result files are missing: {joined}")

    async def _extract_bounds(self, task_id: int, raster_path: Path) -> str:
        gdalinfo = which("gdalinfo")
        if not gdalinfo:
            return ""
        try:
            completed = await self._read_gdalinfo(task_id, gdalinfo, raster_path)
        except RuntimeError:
            return ""
        extent = completed.get("wgs84Extent", {})
        coordinates = extent.get("coordinates", [])
        if not coordinates or not coordinates[0]:
            return ""
        xs = [float(point[0]) for point in coordinates[0]]
        ys = [float(point[1]) for point in coordinates[0]]
        return f"{min(xs)},{min(ys)},{max(xs)},{max(ys)}"

    async def _read_gdalinfo(self, task_id: int, gdalinfo: str, raster_path: Path) -> dict[str, object]:
        process = await asyncio.create_subprocess_exec(
            gdalinfo,
            "-json",
            str(raster_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        runtime_registry.register_process(task_id, process)
        try:
            stdout, stderr = await process.communicate()
        except asyncio.CancelledError:
            if process.returncode is None:
                process.terminate()
                await process.wait()
            raise
        finally:
            runtime_registry.unregister_process(task_id, process)
        if process.returncode != 0:
            with Session(engine) as db:
                task = db.get(Task, task_id)
                if task and task.status == "cancelled":
                    return {}
            raise RuntimeError(stderr.decode("utf-8", errors="ignore") or "gdalinfo failed")
        return json.loads(stdout.decode("utf-8", errors="ignore"))

    def _track_bounds(self, project_id: int) -> str:
        bounds = load_project_track(project_id).get("bounds")
        if not bounds:
            return ""
        return ",".join(str(value) for value in bounds)

    def _record_results(self, project_id: int, paths: dict[str, Path], bounds: str) -> None:
        result_map = {
            "orthophoto_geotiff": paths["orthophoto"],
            "dsm_geotiff": paths["dsm"],
            "dtm_geotiff": paths["dtm"],
        }
        if paths["report"].exists():
            result_map["odm_report"] = paths["report"]

        with Session(engine) as db:
            for result_type, path in result_map.items():
                existing = (
                    db.query(Result)
                    .filter(Result.project_id == project_id, Result.result_type == result_type)
                    .first()
                )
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
