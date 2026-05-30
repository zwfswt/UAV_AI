import asyncio
import json
from datetime import datetime

from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..models import Result, Task
from ..ws import manager
from .base import Processor


class MockProcessor(Processor):
    stages = [
        ("数据校验", 8, "检查无人机数据包与图像文件"),
        ("轨迹读取", 20, "读取图像经纬度并生成飞行轨迹"),
        ("影像预处理", 35, "整理航片序列并准备拼图参数"),
        ("特征匹配", 55, "提取航片特征点并匹配重叠区域"),
        ("自动拼图", 75, "执行无人机影像自动拼接"),
        ("成果生成", 90, "生成地图浏览成果与下载文件"),
        ("完成", 100, "自动拼图完成，可以查看成果地图"),
    ]

    async def run(self, task_id: int) -> None:
        try:
            for stage, progress, message in self.stages:
                await asyncio.sleep(1.0)
                should_continue = await self.emit(task_id, stage, progress, message)
                if not should_continue:
                    return
            await self._create_results(task_id)
        except asyncio.CancelledError:
            return
        except Exception as exc:  # pragma: no cover - defensive task guard
            await self.fail(task_id, str(exc))

    async def _create_results(self, task_id: int) -> None:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if not task:
                return
            project_dir = settings.result_dir / str(task.project_id)
            project_dir.mkdir(parents=True, exist_ok=True)
            metadata_path = project_dir / "mock_result.json"
            bounds = [114.2905, 30.5468, 114.3185, 30.5688]
            metadata_path.write_text(
                json.dumps(
                    {
                        "project_id": task.project_id,
                        "task_id": task_id,
                        "bounds": bounds,
                        "generated_at": datetime.utcnow().isoformat(),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            existing = (
                db.query(Result)
                .filter(Result.project_id == task.project_id, Result.result_type == "mock_map")
                .first()
            )
            if not existing:
                db.add(
                    Result(
                        project_id=task.project_id,
                        result_type="mock_map",
                        file_path=str(metadata_path),
                        bounds=",".join(str(value) for value in bounds),
                        view_url=f"/projects/{task.project_id}/map",
                    )
                )
            db.commit()

        await manager.broadcast(
            task_id,
            {
                "type": "result",
                "task_id": task_id,
                "message": "自动拼图成果已生成",
            },
        )
