from shutil import which

from .base import Processor


class TilingProcessor(Processor):
    async def run(self, task_id: int) -> None:
        try:
            if not which("gdal_translate"):
                raise RuntimeError("GDAL executable not found. Install GDAL before COG tiling.")
            await self.emit(task_id, "COG转换", 60, "GDAL COG 转换适配器已就绪")
            await self.emit(task_id, "地图发布", 95, "TiTiler/Potree 发布入口待接入")
            await self.emit(task_id, "完成", 100, "切片发布适配器完成")
        except Exception as exc:
            await self.fail(task_id, str(exc))
