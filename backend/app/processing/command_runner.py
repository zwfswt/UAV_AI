from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from shutil import which

from sqlalchemy.orm import Session

from ..database import engine
from ..models import Task, TaskLog
from ..task_runtime import runtime_registry
from ..ws import manager


async def run_command(
    task_id: int,
    stage: str,
    progress: int,
    command: list[str],
    log_file: Path,
) -> None:
    executable = command[0]
    if not which(executable):
        raise RuntimeError(f"Required executable not found in PATH: {executable}")

    await _append_log(task_id, stage, progress, f"执行命令：{' '.join(command)}")
    log_file.parent.mkdir(parents=True, exist_ok=True)

    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    runtime_registry.register_process(task_id, process)
    try:
        assert process.stdout is not None
        with log_file.open("a", encoding="utf-8") as log:
            async for raw_line in process.stdout:
                line = raw_line.decode("utf-8", errors="ignore").rstrip()
                if not line:
                    continue
                log.write(line + "\n")
                log.flush()
                await _append_log(task_id, stage, progress, line[:500])
        return_code = await process.wait()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.terminate()
            with suppress(ProcessLookupError):
                await process.wait()
        raise
    finally:
        runtime_registry.unregister_process(task_id, process)

    if return_code != 0:
        with Session(engine) as db:
            task = db.get(Task, task_id)
            if task and task.status == "cancelled":
                return
        raise RuntimeError(f"{stage} failed with exit code {return_code}")


async def _append_log(task_id: int, stage: str, progress: int, message: str) -> bool:
    with Session(engine) as db:
        task = db.get(Task, task_id)
        if not task or task.status == "cancelled":
            return False
        task.status = "running"
        task.progress = max(task.progress, progress)
        task.current_stage = stage
        task.updated_at = datetime.utcnow()
        db.add(TaskLog(task_id=task_id, stage=stage, message=message))
        db.commit()

    await manager.broadcast(
        task_id,
        {
            "type": "progress",
            "task_id": task_id,
            "stage": stage,
            "progress": progress,
            "message": message,
            "status": "running",
        },
    )
    return True
