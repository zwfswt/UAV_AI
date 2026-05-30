from pathlib import Path
import asyncio
import json
from shutil import which

from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..models import Result, Task, Upload
from ..task_runtime import runtime_registry
from .base import Processor


class LidarProcessor(Processor):
    async def run(self, task_id: int) -> None:
        try:
            pdal = self._require_tool("pdal")
            gdal_translate = self._require_tool("gdal_translate")
            gdalinfo = which("gdalinfo")

            upload_path, project_id = self._find_lidar_upload(task_id)
            result_dir = settings.result_dir / str(project_id)
            result_dir.mkdir(parents=True, exist_ok=True)

            dem_tif = result_dir / "dem.tif"
            dsm_tif = result_dir / "dsm.tif"
            dem_cog = result_dir / "dem_cog.tif"
            dsm_cog = result_dir / "dsm_cog.tif"
            metadata_json = result_dir / "lidar_metadata.json"

            if not await self.emit(task_id, "LAS导入", 10, f"读取点云文件：{upload_path.name}"):
                return
            bounds = await self._extract_bounds(task_id, pdal, gdalinfo, upload_path, metadata_json)

            if not await self.emit(task_id, "地面滤波", 30, "使用 PDAL SMRF 过滤地面点并生成 DEM"):
                return
            await self._run_pdal_pipeline(
                task_id,
                "DEM生成",
                45,
                self._dem_pipeline(upload_path, dem_tif),
                result_dir / "dem_pipeline.json",
            )

            if not await self.emit(task_id, "DSM生成", 58, "使用 PDAL writers.gdal 生成 DSM"):
                return
            await self._run_pdal_pipeline(
                task_id,
                "DSM生成",
                68,
                self._dsm_pipeline(upload_path, dsm_tif),
                result_dir / "dsm_pipeline.json",
            )

            if not await self.emit(task_id, "COG转换", 78, "使用 GDAL 转换 DEM/DSM 为 COG GeoTIFF"):
                return
            await self.run_command(
                task_id,
                "DEM COG转换",
                84,
                [gdal_translate, "-of", "COG", "-co", "COMPRESS=DEFLATE", str(dem_tif), str(dem_cog)],
            )
            await self.run_command(
                task_id,
                "DSM COG转换",
                90,
                [gdal_translate, "-of", "COG", "-co", "COMPRESS=DEFLATE", str(dsm_tif), str(dsm_cog)],
            )

            if not bounds and gdalinfo:
                bounds = await self._extract_gdal_bounds(task_id, gdalinfo, dem_cog)
            self._record_results(project_id, dem_cog, dsm_cog, metadata_json, bounds)
            await self.emit(task_id, "地图发布", 96, "DEM/DSM COG 成果已登记，可在成果地图查看和下载")
            await self.emit(task_id, "完成", 100, "L2 LiDAR 真实处理链路完成")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            await self.fail(task_id, str(exc))

    def _require_tool(self, name: str) -> str:
        path = which(name)
        if not path:
            raise RuntimeError(f"{name} executable not found. Install PDAL/GDAL and add it to PATH.")
        return path

    def _find_lidar_upload(self, task_id: int) -> tuple[Path, int]:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if not task:
                raise RuntimeError("Task not found")
            upload = (
                db.query(Upload)
                .filter(Upload.project_id == task.project_id)
                .filter(Upload.filename.ilike("%.las") | Upload.filename.ilike("%.laz"))
                .order_by(Upload.created_at.desc())
                .first()
            )
            if not upload:
                raise RuntimeError("No LAS/LAZ upload found for this project")
            upload_path = Path(upload.path)
            if not upload_path.exists():
                raise RuntimeError(f"Uploaded point cloud is missing on disk: {upload.filename}")
            return upload_path, task.project_id

    async def _extract_bounds(
        self,
        task_id: int,
        pdal: str,
        gdalinfo: str | None,
        upload_path: Path,
        metadata_json: Path,
    ) -> str:
        if not await self.emit(task_id, "元数据解析", 18, "使用 PDAL 读取 LAS/LAZ 边界与空间元数据"):
            return ""
        process = await asyncio.create_subprocess_exec(
            pdal,
            "info",
            "--summary",
            str(upload_path),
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
                    return ""
            raise RuntimeError(stderr.decode("utf-8", errors="ignore") or "pdal info failed")
        metadata_json.write_bytes(stdout)
        bounds = self._bounds_from_pdal_metadata(metadata_json)
        if bounds:
            return bounds
        if gdalinfo:
            # Some LAS files expose georeferencing only after rasterization. Bounds are re-read after COG creation when possible.
            return ""
        return ""

    async def _extract_gdal_bounds(self, task_id: int, gdalinfo: str, raster_path: Path) -> str:
        if not await self.emit(task_id, "成果范围解析", 93, "使用 GDAL 读取 COG 的 WGS84 地图范围"):
            return ""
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
                    return ""
            raise RuntimeError(stderr.decode("utf-8", errors="ignore") or "gdalinfo failed")
        try:
            data = json.loads(stdout.decode("utf-8", errors="ignore"))
        except json.JSONDecodeError:
            return ""
        extent = data.get("wgs84Extent", {})
        coordinates = extent.get("coordinates", [])
        if not coordinates or not coordinates[0]:
            return ""
        xs = [float(point[0]) for point in coordinates[0]]
        ys = [float(point[1]) for point in coordinates[0]]
        return f"{min(xs)},{min(ys)},{max(xs)},{max(ys)}"

    def _bounds_from_pdal_metadata(self, metadata_json: Path) -> str:
        if not metadata_json.exists():
            return ""
        try:
            data = json.loads(metadata_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return ""
        bounds = self._find_bounds_object(data)
        if not bounds:
            return ""
        minx = bounds.get("minx") or bounds.get("minX")
        miny = bounds.get("miny") or bounds.get("minY")
        maxx = bounds.get("maxx") or bounds.get("maxX")
        maxy = bounds.get("maxy") or bounds.get("maxY")
        values = [minx, miny, maxx, maxy]
        if any(value is None for value in values):
            return ""
        # MapLibre expects longitude/latitude. Only use raw LAS bounds when they already look geographic.
        if -180 <= float(minx) <= 180 and -180 <= float(maxx) <= 180 and -90 <= float(miny) <= 90 and -90 <= float(maxy) <= 90:
            return ",".join(str(float(value)) for value in values)
        return ""

    def _find_bounds_object(self, value: object) -> dict[str, object] | None:
        if isinstance(value, dict):
            keys = set(value)
            if {"minx", "miny", "maxx", "maxy"}.issubset(keys) or {"minX", "minY", "maxX", "maxY"}.issubset(keys):
                return value
            for child in value.values():
                found = self._find_bounds_object(child)
                if found:
                    return found
        if isinstance(value, list):
            for child in value:
                found = self._find_bounds_object(child)
                if found:
                    return found
        return None

    async def _run_pdal_pipeline(self, task_id: int, stage: str, progress: int, pipeline: dict[str, object], path: Path) -> None:
        path.write_text(json.dumps(pipeline, ensure_ascii=False, indent=2), encoding="utf-8")
        await self.run_command(task_id, stage, progress, [self._require_tool("pdal"), "pipeline", str(path)])

    def _dem_pipeline(self, upload_path: Path, output_path: Path) -> dict[str, object]:
        return {
            "pipeline": [
                str(upload_path),
                {"type": "filters.smrf"},
                {"type": "filters.range", "limits": "Classification[2:2]"},
                {
                    "type": "writers.gdal",
                    "filename": str(output_path),
                    "resolution": 1.0,
                    "radius": 1.5,
                    "output_type": "idw",
                    "nodata": -9999,
                },
            ]
        }

    def _dsm_pipeline(self, upload_path: Path, output_path: Path) -> dict[str, object]:
        return {
            "pipeline": [
                str(upload_path),
                {
                    "type": "writers.gdal",
                    "filename": str(output_path),
                    "resolution": 1.0,
                    "radius": 1.5,
                    "output_type": "max",
                    "nodata": -9999,
                },
            ]
        }

    def _record_results(self, project_id: int, dem_cog: Path, dsm_cog: Path, metadata_json: Path, bounds: str) -> None:
        with Session(engine) as db:
            for result_type, path in [
                ("dem_cog", dem_cog),
                ("dsm_cog", dsm_cog),
                ("lidar_metadata", metadata_json),
            ]:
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
