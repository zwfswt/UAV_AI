from shutil import which

from .base import Processor


class OpticalProcessor(Processor):
    async def run(self, task_id: int) -> None:
        try:
            if not which("colmap"):
                raise RuntimeError("COLMAP executable not found. Configure COLMAP before running optical processing.")
            await self.emit(task_id, "P1影像导入", 12, "准备读取 P1 JPEG/DNG 与 DJI XMP 元数据")
            await self.emit(task_id, "COLMAP SfM", 40, "COLMAP 命令适配器已就绪，等待真实命令参数配置")
            await self.emit(task_id, "正射影像", 80, "GDAL 正射输出适配器待接入")
            await self.emit(task_id, "完成", 100, "P1 处理适配器完成")
        except Exception as exc:
            await self.fail(task_id, str(exc))
