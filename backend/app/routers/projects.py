from datetime import datetime
import asyncio
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..file_utils import new_upload_id, safe_filename, save_upload, validate_upload_file
from ..flight_track import delete_upload_track, load_project_track, process_zip_upload
from ..models import Project, Result, Task, TaskLog, Upload, User
from ..processors import ColmapOpenMvsProcessor, LidarProcessor, OdmProcessor
from ..schemas import (
    ChunkUploadOut,
    FlightTrackOut,
    ProcessRequest,
    ProjectBatchDeleteOut,
    ProjectBatchDeleteRequest,
    ProjectCreate,
    ProjectOut,
    ResultOut,
    TaskLogOut,
    TaskOut,
    UploadOut,
)
from ..security import get_current_user
from ..task_runtime import runtime_registry

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectOut])
def list_projects(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Project]:
    return db.query(Project).order_by(Project.created_at.desc()).all()


@router.post("", response_model=ProjectOut)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Project:
    project = Project(
        owner_id=user.id,
        name=payload.name,
        data_type=payload.data_type,
        crs=payload.crs,
        resolution=payload.resolution,
        quality_preset=payload.quality_preset,
        note=payload.note,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.post("/batch-delete", response_model=ProjectBatchDeleteOut)
def batch_delete_projects(
    payload: ProjectBatchDeleteRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, object]:
    project_ids = list(dict.fromkeys(payload.project_ids))
    if not project_ids:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="请至少选择一个项目")

    projects = db.query(Project).filter(Project.id.in_(project_ids)).all()
    found_ids = {project.id for project in projects}
    missing_ids = [project_id for project_id in project_ids if project_id not in found_ids]
    if missing_ids:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"项目不存在：{', '.join(map(str, missing_ids))}")

    blocked = [project for project in projects if project.status in {"queued", "running"}]
    if blocked:
        blocked_text = ", ".join(f"{project.name}({project.id})" for project in blocked)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"不能删除排队或运行中的项目：{blocked_text}")

    deleted_ids = [project.id for project in projects]
    for project in projects:
        _delete_project_record(db, project)
    db.commit()
    return {"deleted_ids": deleted_ids, "deleted_count": len(deleted_ids)}


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.get("/{project_id}/uploads", response_model=list[UploadOut])
def list_uploads(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Upload]:
    _require_project(db, project_id)
    return db.query(Upload).filter(Upload.project_id == project_id).order_by(Upload.created_at).all()


@router.post("/{project_id}/upload", response_model=UploadOut)
def upload_file(
    project_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Upload:
    _require_project(db, project_id)
    validate_upload_file(file.filename or "")
    safe_name, target_path, size, content_type = save_upload(project_id, file)

    upload = Upload(
        project_id=project_id,
        filename=safe_name,
        path=str(target_path),
        size=size,
        content_type=content_type,
    )
    db.add(upload)
    project = db.get(Project, project_id)
    if project:
        project.status = "uploaded"
    db.commit()
    db.refresh(upload)
    _process_upload_or_rollback(db, project_id, upload)
    return upload


@router.post("/{project_id}/images", response_model=list[UploadOut])
def upload_images(
    project_id: int,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Upload]:
    _require_project(db, project_id)
    if not files:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Upload at least one image")

    image_extensions = {".jpg", ".jpeg", ".tif", ".tiff", ".dng"}
    for file in files:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in image_extensions:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Only JPG/JPEG/TIF/TIFF/DNG images are allowed")
        validate_upload_file(file.filename or "", getattr(file, "size", None))

    uploads: list[Upload] = []
    saved_paths: list[Path] = []
    try:
        for file in files:
            safe_name, target_path, size, content_type = save_upload(project_id, file)
            saved_paths.append(target_path)
            upload = Upload(
                project_id=project_id,
                filename=safe_name,
                path=str(target_path),
                size=size,
                content_type=content_type,
            )
            db.add(upload)
            uploads.append(upload)
    except HTTPException:
        db.rollback()
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise

    project = db.get(Project, project_id)
    if project:
        project.status = "uploaded"
    db.commit()
    for upload in uploads:
        db.refresh(upload)
    return uploads


@router.post("/{project_id}/upload/chunk", response_model=ChunkUploadOut)
def upload_chunk(
    project_id: int,
    upload_id: str | None = Form(default=None),
    filename: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    total_size: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ChunkUploadOut:
    _require_project(db, project_id)
    safe_name = safe_filename(filename)
    validate_upload_file(safe_name, total_size)
    current_upload_id = upload_id or new_upload_id()
    if chunk_index < 0 or total_chunks < 1 or chunk_index >= total_chunks:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Invalid chunk index")

    chunk_dir = settings.chunk_dir / str(project_id) / current_upload_id
    chunk_dir.mkdir(parents=True, exist_ok=True)
    chunk_path = chunk_dir / f"{chunk_index:08d}.part"
    with chunk_path.open("wb") as target:
        shutil.copyfileobj(file.file, target)
    complete = len(list(chunk_dir.glob("*.part"))) == total_chunks
    return ChunkUploadOut(upload_id=current_upload_id, chunk_index=chunk_index, received=True, complete=complete)


@router.post("/{project_id}/upload/complete", response_model=UploadOut)
def complete_chunk_upload(
    project_id: int,
    upload_id: str = Form(...),
    filename: str = Form(...),
    total_chunks: int = Form(...),
    total_size: int = Form(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Upload:
    _require_project(db, project_id)
    safe_name = safe_filename(filename)
    validate_upload_file(safe_name, total_size)
    chunk_dir = settings.chunk_dir / str(project_id) / upload_id
    parts = [chunk_dir / f"{index:08d}.part" for index in range(total_chunks)]
    if not all(part.exists() for part in parts):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Missing upload chunks")

    from ..file_utils import project_upload_dir

    target_path = project_upload_dir(project_id, safe_name) / safe_name
    with target_path.open("wb") as target:
        for part in parts:
            with part.open("rb") as source:
                shutil.copyfileobj(source, target)
    size = target_path.stat().st_size
    if size != total_size:
        target_path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Merged file size does not match")
    shutil.rmtree(chunk_dir, ignore_errors=True)

    upload = Upload(project_id=project_id, filename=safe_name, path=str(target_path), size=size, content_type="")
    db.add(upload)
    project = db.get(Project, project_id)
    if project:
        project.status = "uploaded"
    db.commit()
    db.refresh(upload)
    _process_upload_or_rollback(db, project_id, upload)
    return upload


@router.post("/{project_id}/start", response_model=TaskOut)
async def start_task(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Task:
    pipeline = "lidar" if _has_lidar_upload(db, project_id) else "odm"
    return _create_processing_task(db, project_id, ProcessRequest(pipeline=pipeline))


@router.post("/{project_id}/process", response_model=TaskOut)
async def process_project(
    project_id: int,
    payload: ProcessRequest,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Task:
    return _create_processing_task(db, project_id, payload)


@router.get("/{project_id}/status")
def get_project_status(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, object]:
    project = _require_project(db, project_id)
    task = db.query(Task).filter(Task.project_id == project_id).order_by(Task.created_at.desc()).first()
    return {
        "project_id": project.id,
        "status": task.status if task else project.status,
        "stage": task.current_stage if task else "",
        "progress": task.progress if task else 0,
        "message": task.error_message if task and task.error_message else "",
        "task_id": task.id if task else None,
        "pipeline": task.pipeline if task else "",
    }


@router.get("/{project_id}/outputs")
def get_project_outputs(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, object]:
    _require_project(db, project_id)
    results = db.query(Result).filter(Result.project_id == project_id).order_by(Result.created_at.desc()).all()
    return {
        "project_id": project_id,
        "outputs": {
            result.result_type: {
                "id": result.id,
                "file_path": result.file_path,
                "bounds": result.bounds,
                "download_url": f"/api/projects/{project_id}/results/{result.id}/download",
                "view_url": result.view_url,
            }
            for result in results
        },
    }


@router.get("/{project_id}/results", response_model=list[ResultOut])
def list_results(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Result]:
    _require_project(db, project_id)
    return db.query(Result).filter(Result.project_id == project_id).order_by(Result.created_at.desc()).all()


@router.get("/{project_id}/uploads/{upload_id}/download")
def download_upload(
    project_id: int,
    upload_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FileResponse:
    _require_project(db, project_id)
    upload = db.get(Upload, upload_id)
    if not upload or upload.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Upload not found")
    path = Path(upload.path)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Upload file missing on disk")
    return FileResponse(path, filename=upload.filename)


@router.get("/{project_id}/flight-track", response_model=FlightTrackOut)
def get_flight_track(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> dict[str, object]:
    _require_project(db, project_id)
    return load_project_track(project_id)


@router.delete("/{project_id}/uploads/{upload_id}", response_model=UploadOut)
def delete_upload(
    project_id: int,
    upload_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Upload:
    project = _require_project(db, project_id)
    upload = db.get(Upload, upload_id)
    if not upload or upload.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Upload not found")

    deleted = Upload(
        id=upload.id,
        project_id=upload.project_id,
        filename=upload.filename,
        path=upload.path,
        size=upload.size,
        content_type=upload.content_type,
        created_at=upload.created_at,
    )
    Path(upload.path).unlink(missing_ok=True)
    delete_upload_track(project_id, upload.id)
    db.delete(upload)
    remaining_count = db.query(Upload).filter(Upload.project_id == project_id, Upload.id != upload_id).count()
    if remaining_count == 0:
        project.status = "created"
    db.commit()
    return deleted


@router.get("/{project_id}/results/{result_id}/download")
def download_result(
    project_id: int,
    result_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> FileResponse:
    _require_project(db, project_id)
    result = db.get(Result, result_id)
    if not result or result.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Result not found")
    path = Path(result.file_path)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Result file missing on disk")
    return FileResponse(path, filename=path.name)


@router.get("/{project_id}/tasks", response_model=list[TaskOut])
def list_project_tasks(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[Task]:
    _require_project(db, project_id)
    return db.query(Task).filter(Task.project_id == project_id).order_by(Task.created_at.desc()).all()


@router.get("/{project_id}/logs", response_model=list[TaskLogOut])
def list_project_logs(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[TaskLog]:
    _require_project(db, project_id)
    task_ids = [task.id for task in db.query(Task).filter(Task.project_id == project_id).all()]
    if not task_ids:
        return []
    return db.query(TaskLog).filter(TaskLog.task_id.in_(task_ids)).order_by(TaskLog.created_at).all()


@router.delete("/{project_id}", response_model=ProjectOut)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Project:
    project = _require_project(db, project_id)
    deleted = Project(
        id=project.id,
        owner_id=project.owner_id,
        name=project.name,
        data_type=project.data_type,
        crs=project.crs,
        resolution=project.resolution,
        quality_preset=project.quality_preset,
        note=project.note,
        status="deleted",
        created_at=project.created_at,
    )
    _delete_project_record(db, project)
    db.commit()
    return deleted


def _delete_project_record(db: Session, project: Project) -> None:
    project_id = project.id
    shutil.rmtree(settings.upload_dir / str(project_id), ignore_errors=True)
    shutil.rmtree(settings.result_dir / str(project_id), ignore_errors=True)
    shutil.rmtree(settings.chunk_dir / str(project_id), ignore_errors=True)
    shutil.rmtree(settings.workspace_dir / str(project_id), ignore_errors=True)
    db.delete(project)


def _require_project(db: Session, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def _has_lidar_upload(db: Session, project_id: int) -> bool:
    return (
        db.query(Upload)
        .filter(Upload.project_id == project_id)
        .filter(Upload.filename.ilike("%.las") | Upload.filename.ilike("%.laz"))
        .first()
        is not None
    )


def _create_processing_task(db: Session, project_id: int, payload: ProcessRequest) -> Task:
    project = _require_project(db, project_id)
    upload_count = db.query(Upload).filter(Upload.project_id == project_id).count()
    if upload_count == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Upload at least one file before starting")

    processor, processor_message = _select_processor(payload.pipeline)
    config_json = payload.model_dump_json()
    task = Task(
        project_id=project_id,
        status="queued",
        pipeline=payload.pipeline,
        config_json=config_json,
        progress=0,
        current_stage="队列等待",
        updated_at=datetime.utcnow(),
    )
    project.status = "queued"
    db.add(task)
    db.commit()
    db.refresh(task)
    db.add(TaskLog(task_id=task.id, stage="队列等待", message="任务已提交，等待本地处理器执行"))
    db.add(TaskLog(task_id=task.id, stage="处理器选择", message=processor_message))
    db.add(TaskLog(task_id=task.id, stage="处理参数", message=config_json))
    db.commit()
    runtime_task = asyncio.create_task(processor.run(task.id))
    runtime_registry.register_task(task.id, runtime_task)
    return task


def _select_processor(pipeline: str):
    if pipeline == "colmap_openmvs":
        return ColmapOpenMvsProcessor(), "使用 COLMAP/OpenMVS 可见光真实处理器"
    if pipeline == "lidar":
        return LidarProcessor(), "使用 L2 LiDAR 真实处理器"
    if pipeline == "odm":
        return OdmProcessor(), "使用 OpenDroneMap 无人机真实拼图处理器"
    raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"Unsupported processing pipeline: {pipeline}")


def _process_upload_or_rollback(db: Session, project_id: int, upload: Upload) -> None:
    if Path(upload.filename).suffix.lower() != ".zip":
        return
    try:
        process_zip_upload(project_id, upload)
    except ValueError as exc:
        Path(upload.path).unlink(missing_ok=True)
        delete_upload_track(project_id, upload.id)
        db.delete(upload)
        project = db.get(Project, project_id)
        if project and db.query(Upload).filter(Upload.project_id == project_id, Upload.id != upload.id).count() == 0:
            project.status = "created"
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
