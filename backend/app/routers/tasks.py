from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Project, Task, TaskLog, User
from ..schemas import TaskLogOut, TaskOut
from ..security import get_current_user
from ..task_runtime import runtime_registry
from ..ws import manager

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("/{task_id}", response_model=TaskOut)
def get_task(
    task_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Task:
    task = db.get(Task, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@router.get("/{task_id}/logs", response_model=list[TaskLogOut])
def get_task_logs(
    task_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[TaskLog]:
    task = db.get(Task, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    return db.query(TaskLog).filter(TaskLog.task_id == task_id).order_by(TaskLog.created_at).all()


@router.delete("/{task_id}", response_model=TaskOut)
async def cancel_task(
    task_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Task:
    task = db.get(Task, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Task not found")
    if task.status in {"completed", "failed"}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Finished task cannot be cancelled")

    task.status = "cancelled"
    task.current_stage = "已取消"
    task.updated_at = datetime.utcnow()
    project = db.get(Project, task.project_id)
    if project:
        project.status = "cancelled"
    db.add(TaskLog(task_id=task.id, stage="已取消", message="用户取消了任务"))
    db.commit()

    await runtime_registry.cancel(task.id)
    db.refresh(task)
    await manager.broadcast(
        task.id,
        {
            "type": "cancelled",
            "task_id": task.id,
            "stage": task.current_stage,
            "progress": task.progress,
            "message": "用户取消了任务",
            "status": "cancelled",
        },
    )
    return task
