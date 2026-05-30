from abc import ABC, abstractmethod
from contextlib import suppress
from datetime import datetime
import asyncio

from sqlalchemy.orm import Session

from ..database import engine
from ..models import Project, Task, TaskLog
from ..task_runtime import runtime_registry
from ..ws import manager


class Processor(ABC):
    @abstractmethod
    async def run(self, task_id: int) -> None:
        """Run a processing pipeline for a task."""

    async def emit(self, task_id: int, stage: str, progress: int, message: str) -> bool:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if not task or task.status == "cancelled":
                return False
            task.status = "completed" if progress >= 100 else "running"
            task.progress = progress
            task.current_stage = stage
            task.updated_at = datetime.utcnow()
            db.add(TaskLog(task_id=task_id, stage=stage, message=message))
            project = db.get(Project, task.project_id)
            if project:
                project.status = "completed" if progress >= 100 else "processing"
            db.commit()

        await manager.broadcast(
            task_id,
            {
                "type": "progress",
                "task_id": task_id,
                "stage": stage,
                "progress": progress,
                "message": message,
                "status": "completed" if progress >= 100 else "running",
            },
        )
        return True

    async def fail(self, task_id: int, error: str) -> None:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if not task:
                return
            if task.status == "cancelled":
                return
            task.status = "failed"
            task.error_message = error
            task.updated_at = datetime.utcnow()
            db.add(TaskLog(task_id=task_id, stage="失败", message=error))
            project = db.get(Project, task.project_id)
            if project:
                project.status = "failed"
            db.commit()
        await manager.broadcast(task_id, {"type": "error", "task_id": task_id, "message": error, "status": "failed"})

    async def run_command(self, task_id: int, stage: str, progress: int, command: list[str]) -> None:
        if not await self.emit(task_id, stage, progress, f"执行命令：{' '.join(command)}"):
            return
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        runtime_registry.register_process(task_id, process)
        try:
            _, stderr = await process.communicate()
        except asyncio.CancelledError:
            if process.returncode is None:
                process.terminate()
                with suppress(ProcessLookupError):
                    await process.wait()
            raise
        finally:
            runtime_registry.unregister_process(task_id, process)
        if process.returncode != 0:
            with Session(engine) as db:
                task = db.get(Task, task_id)
                if task and task.status == "cancelled":
                    return
            raise RuntimeError(stderr.decode("utf-8", errors="ignore") or f"{stage} failed")
