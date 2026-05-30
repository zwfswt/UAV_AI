from __future__ import annotations

import asyncio
from contextlib import suppress


class TaskRuntimeRegistry:
    def __init__(self) -> None:
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._processes: dict[int, asyncio.subprocess.Process] = {}

    def register_task(self, task_id: int, task: asyncio.Task[None]) -> None:
        self._tasks[task_id] = task
        task.add_done_callback(lambda _: self.unregister_task(task_id))

    def unregister_task(self, task_id: int) -> None:
        self._tasks.pop(task_id, None)
        self._processes.pop(task_id, None)

    def register_process(self, task_id: int, process: asyncio.subprocess.Process) -> None:
        self._processes[task_id] = process

    def unregister_process(self, task_id: int, process: asyncio.subprocess.Process) -> None:
        if self._processes.get(task_id) is process:
            self._processes.pop(task_id, None)

    async def cancel(self, task_id: int, timeout: float = 5.0) -> None:
        process = self._processes.get(task_id)
        if process and process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()

        task = self._tasks.get(task_id)
        current = asyncio.current_task()
        if task and task is not current and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


runtime_registry = TaskRuntimeRegistry()
