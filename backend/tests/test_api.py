import asyncio
from io import BytesIO
import sys
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from app.main import app
from app.config import settings
from app.database import engine
from app.models import Project, Result, Task, TaskLog, Upload
from app.processing.command_runner import run_command
from app.processing.colmap_runner import feature_extractor_command, matcher_command
from app.processing.openmvs_runner import densify_command
from app.processors.colmap_openmvs import ColmapOpenMvsProcessor
from app.processors.odm import OdmProcessor
from app.task_runtime import runtime_registry


client = TestClient(app)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def auth_headers() -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert response.status_code == 200
    token = response.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for filename, content in files.items():
            archive.writestr(filename, content)
    return buffer.getvalue()


def jpeg_with_gps(longitude: float = 114.3, latitude: float = 30.5, altitude: float = 42.0) -> bytes:
    image = Image.new("RGB", (4, 4), color="white")
    exif = Image.Exif()
    exif[36867] = "2026:05:29 10:00:00"
    exif[34853] = {
        1: "N" if latitude >= 0 else "S",
        2: decimal_to_dms(abs(latitude)),
        3: "E" if longitude >= 0 else "W",
        4: decimal_to_dms(abs(longitude)),
        6: altitude,
    }
    buffer = BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def decimal_to_dms(value: float) -> tuple[float, float, float]:
    degrees = int(value)
    minutes_float = (value - degrees) * 60
    minutes = int(minutes_float)
    seconds = (minutes_float - minutes) * 60
    return (float(degrees), float(minutes), float(seconds))


def test_login_failure() -> None:
    response = client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
    assert response.status_code == 401


def test_project_requires_auth() -> None:
    response = client.get("/api/projects")
    assert response.status_code == 401


def test_create_upload_and_start_task() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "测试项目", "data_type": "mixed", "note": "pytest"},
    )
    assert created.status_code == 200
    project_id = created.json()["id"]

    upload = client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={"file": ("sample.zip", zip_bytes({"empty.jpg": b"not-an-image"}), "application/zip")},
    )
    assert upload.status_code == 200
    assert upload.json()["size"] > 0

    started = client.post(f"/api/projects/{project_id}/start", headers=headers)
    assert started.status_code == 200
    assert started.json()["status"] == "queued"


def test_cancel_running_task_marks_project_cancelled() -> None:
    headers = auth_headers()
    with Session(engine) as db:
        project = Project(name="取消任务测试", data_type="mixed", note="pytest")
        db.add(project)
        db.flush()
        task = Task(project_id=project.id, status="running", progress=35, current_stage="处理中")
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id
        project_id = project.id

    cancelled = client.delete(f"/api/tasks/{task_id}", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["current_stage"] == "已取消"

    with Session(engine) as db:
        project = db.get(Project, project_id)
        assert project is not None
        assert project.status == "cancelled"


def test_cancel_finished_task_is_rejected() -> None:
    headers = auth_headers()
    with Session(engine) as db:
        project = Project(name="已完成任务取消测试", data_type="mixed", note="pytest")
        db.add(project)
        db.flush()
        task = Task(project_id=project.id, status="completed", progress=100, current_stage="完成")
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id

    cancelled = client.delete(f"/api/tasks/{task_id}", headers=headers)
    assert cancelled.status_code == 400


@pytest.mark.anyio
async def test_runtime_cancel_terminates_registered_process() -> None:
    process = await asyncio.create_subprocess_exec(sys.executable, "-c", "import time; time.sleep(30)")
    runtime_registry.register_process(999999, process)

    await runtime_registry.cancel(999999, timeout=0.1)

    assert process.returncode is not None


def test_reject_unsupported_upload_type() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "非法上传测试", "data_type": "mixed", "note": "pytest"},
    )
    project_id = created.json()["id"]

    upload = client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={"file": ("sample.txt", b"demo", "text/plain")},
    )
    assert upload.status_code == 400


def test_upload_accepts_v1_file_types() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "V1上传类型测试", "data_type": "mixed", "note": "pytest"},
    )
    project_id = created.json()["id"]

    for filename in ["image.jpg", "image.jpeg", "image.tif", "image.tiff", "image.dng", "cloud.las", "cloud.laz"]:
        upload = client.post(
            f"/api/projects/{project_id}/upload",
            headers=headers,
            files={"file": (filename, b"demo", "application/octet-stream")},
        )
        assert upload.status_code == 200, filename

    with Session(engine) as db:
        lidar_uploads = db.query(Upload).filter(Upload.project_id == project_id, Upload.filename.in_(["cloud.las", "cloud.laz"])).all()
        assert len(lidar_uploads) == 2
        assert all("\\lidar\\" in item.path or "/lidar/" in item.path for item in lidar_uploads)


def test_multi_image_upload_endpoint() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "多图片上传测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]

    upload = client.post(
        f"/api/projects/{project_id}/images",
        headers=headers,
        files=[
            ("files", ("a.jpg", b"demo-a", "image/jpeg")),
            ("files", ("b.tif", b"demo-b", "image/tiff")),
        ],
    )
    assert upload.status_code == 200
    data = upload.json()
    assert len(data) == 2
    assert {item["filename"] for item in data} == {"a.jpg", "b.tif"}


def test_multi_image_upload_rejects_invalid_batch_without_records() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "非法批量图片上传测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]

    upload = client.post(
        f"/api/projects/{project_id}/images",
        headers=headers,
        files=[
            ("files", ("a.jpg", b"demo-a", "image/jpeg")),
            ("files", ("bad.txt", b"demo-b", "text/plain")),
        ],
    )
    assert upload.status_code == 400

    uploads = client.get(f"/api/projects/{project_id}/uploads", headers=headers)
    assert uploads.status_code == 200
    assert uploads.json() == []


def test_process_endpoint_creates_colmap_openmvs_task(monkeypatch: pytest.MonkeyPatch) -> None:
    async def noop_run(self: ColmapOpenMvsProcessor, task_id: int) -> None:
        return None

    monkeypatch.setattr(ColmapOpenMvsProcessor, "run", noop_run)
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "COLMAP处理测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]
    upload = client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={"file": ("image.jpg", b"demo", "image/jpeg")},
    )
    assert upload.status_code == 200

    started = client.post(
        f"/api/projects/{project_id}/process",
        headers=headers,
        json={
            "pipeline": "colmap_openmvs",
            "use_gpu": True,
            "gpu_index": 1,
            "matcher": "exhaustive",
            "quality": "high",
            "generate_dense_cloud": True,
            "generate_mesh": True,
            "generate_texture": False,
            "generate_dsm": True,
            "generate_tiles": False,
        },
    )
    assert started.status_code == 200
    data = started.json()
    assert data["pipeline"] == "colmap_openmvs"
    assert '"gpu_index":1' in data["config_json"].replace(" ", "")

    status_response = client.get(f"/api/projects/{project_id}/status", headers=headers)
    assert status_response.status_code == 200
    status_data = status_response.json()
    assert status_data["task_id"] == data["id"]
    assert status_data["pipeline"] == "colmap_openmvs"


@pytest.mark.anyio
async def test_colmap_openmvs_dev_pipeline_completes_without_external_tools() -> None:
    with Session(engine) as db:
        project = Project(name="COLMAP开发管线测试", data_type="optical", note="pytest", status="uploaded")
        db.add(project)
        db.flush()
        project_id = project.id
        upload_dir = settings.upload_dir / str(project_id) / "images"
        upload_dir.mkdir(parents=True, exist_ok=True)
        (upload_dir / "image.jpg").write_bytes(b"demo")
        task = Task(
            project_id=project_id,
            status="queued",
            pipeline="colmap_openmvs",
            config_json='{"pipeline":"colmap_openmvs","matcher":"spatial","quality":"medium"}',
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id

    await ColmapOpenMvsProcessor().run(task_id)

    with Session(engine) as db:
        task = db.get(Task, task_id)
        assert task is not None
        assert task.status == "completed"
        assert task.progress == 100
        logs = db.query(TaskLog).filter(TaskLog.task_id == task_id).all()
        assert any("开发" in log.stage or "开发" in log.message for log in logs)
        result_types = {result.result_type for result in db.query(Result).filter(Result.project_id == project_id).all()}
        assert {"pointcloud_laz", "dsm_cog", "mesh_ply", "mesh_obj", "texture_model"}.issubset(result_types)

    assert (settings.result_dir / str(project_id) / "pointcloud" / "pointcloud.laz").exists()
    assert (settings.result_dir / str(project_id) / "dem" / "dsm_cog.tif").exists()
    assert "development placeholder output" in (settings.result_dir / str(project_id) / "pointcloud" / "pointcloud.laz").read_text(encoding="utf-8")


@pytest.mark.anyio
async def test_colmap_openmvs_dev_pipeline_cancel_keeps_cancelled_status() -> None:
    with Session(engine) as db:
        project = Project(name="COLMAP开发管线取消测试", data_type="optical", note="pytest", status="uploaded")
        db.add(project)
        db.flush()
        project_id = project.id
        upload_dir = settings.upload_dir / str(project_id) / "images"
        upload_dir.mkdir(parents=True, exist_ok=True)
        (upload_dir / "image.jpg").write_bytes(b"demo")
        task = Task(
            project_id=project_id,
            status="queued",
            pipeline="colmap_openmvs",
            config_json='{"pipeline":"colmap_openmvs","matcher":"spatial","quality":"medium"}',
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        task_id = task.id

    runtime_task = asyncio.create_task(ColmapOpenMvsProcessor().run(task_id))
    runtime_registry.register_task(task_id, runtime_task)
    await asyncio.sleep(0.08)
    with Session(engine) as db:
        task = db.get(Task, task_id)
        assert task is not None
        task.status = "cancelled"
        task.current_stage = "已取消"
        db.commit()
    await runtime_registry.cancel(task_id)

    with Session(engine) as db:
        task = db.get(Task, task_id)
        assert task is not None
        assert task.status == "cancelled"


@pytest.mark.anyio
async def test_command_runner_still_fails_for_missing_executable(tmp_path) -> None:
    with pytest.raises(RuntimeError, match="Required executable not found in PATH"):
        await run_command(0, "缺失命令测试", 1, ["definitely_missing_uav_tool_12345"], tmp_path / "missing.log")


def test_process_endpoint_accepts_lidar_and_odm(monkeypatch: pytest.MonkeyPatch) -> None:
    async def noop_run(self, task_id: int) -> None:
        return None

    monkeypatch.setattr("app.processors.lidar.LidarProcessor.run", noop_run)
    monkeypatch.setattr("app.processors.odm.OdmProcessor.run", noop_run)
    headers = auth_headers()
    for pipeline in ["lidar", "odm"]:
        created = client.post(
            "/api/projects",
            headers=headers,
            json={"name": f"{pipeline}处理测试", "data_type": "mixed", "note": "pytest"},
        )
        project_id = created.json()["id"]
        upload = client.post(
            f"/api/projects/{project_id}/upload",
            headers=headers,
            files={"file": ("cloud.las" if pipeline == "lidar" else "image.jpg", b"demo", "application/octet-stream")},
        )
        assert upload.status_code == 200
        started = client.post(f"/api/projects/{project_id}/process", headers=headers, json={"pipeline": pipeline})
        assert started.status_code == 200
        assert started.json()["pipeline"] == pipeline


def test_reconstruction_command_builders_use_config() -> None:
    project_dir = settings.workspace_dir / "pytest_colmap"
    image_dir = settings.upload_dir / "pytest_images"
    feature = feature_extractor_command(project_dir, image_dir, use_gpu=True, gpu_index=2)
    assert feature[:2] == ["colmap", "feature_extractor"]
    assert feature[feature.index("--SiftExtraction.use_gpu") + 1] == "1"
    assert feature[feature.index("--SiftExtraction.gpu_index") + 1] == "2"

    matcher = matcher_command(project_dir, "exhaustive", use_gpu=False, gpu_index=0)
    assert matcher[1] == "exhaustive_matcher"
    assert matcher[matcher.index("--SiftMatching.use_gpu") + 1] == "0"

    densify = densify_command(settings.workspace_dir / "pytest_openmvs", 0, 7, use_gpu=True, gpu_index=3)
    assert "DensifyPointCloud" == densify[0]
    assert "--cuda-device" in densify
    assert densify[densify.index("--cuda-device") + 1] == "3"


def test_project_outputs_endpoint() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "成果聚合测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]
    result_dir = settings.result_dir / str(project_id) / "odm_project"
    orthophoto = result_dir / "odm_orthophoto" / "odm_orthophoto.tif"
    dsm = result_dir / "odm_dem" / "dsm.tif"
    dtm = result_dir / "odm_dem" / "dtm.tif"
    report = result_dir / "odm_report" / "report.pdf"
    for path in [orthophoto, dsm, dtm, report]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"demo")
    OdmProcessor()._record_results(
        project_id,
        {"orthophoto": orthophoto, "dsm": dsm, "dtm": dtm, "report": report},
        "114.1,30.1,114.2,30.2",
    )

    outputs = client.get(f"/api/projects/{project_id}/outputs", headers=headers)
    assert outputs.status_code == 200
    data = outputs.json()
    assert "orthophoto_geotiff" in data["outputs"]
    assert data["outputs"]["orthophoto_geotiff"]["download_url"].startswith(f"/api/projects/{project_id}/results/")


def test_delete_upload() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "删除上传测试", "data_type": "mixed", "note": "pytest"},
    )
    project_id = created.json()["id"]

    upload = client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={"file": ("delete_me.zip", zip_bytes({"empty.jpg": b"not-an-image"}), "application/zip")},
    )
    assert upload.status_code == 200
    upload_id = upload.json()["id"]

    deleted = client.delete(f"/api/projects/{project_id}/uploads/{upload_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["filename"] == "delete_me.zip"

    uploads = client.get(f"/api/projects/{project_id}/uploads", headers=headers)
    assert uploads.status_code == 200
    assert all(item["id"] != upload_id for item in uploads.json())

    missing = client.delete(f"/api/projects/{project_id}/uploads/{upload_id}", headers=headers)
    assert missing.status_code == 404


def test_batch_delete_projects_removes_records_and_directories() -> None:
    headers = auth_headers()
    project_ids: list[int] = []
    for index in range(2):
        created = client.post(
            "/api/projects",
            headers=headers,
            json={"name": f"批量删除项目{index}", "data_type": "mixed", "note": "pytest"},
        )
        assert created.status_code == 200
        project_id = created.json()["id"]
        project_ids.append(project_id)
        for root in [settings.upload_dir, settings.result_dir, settings.chunk_dir, settings.workspace_dir]:
            target = root / str(project_id)
            target.mkdir(parents=True, exist_ok=True)
            (target / "marker.txt").write_text("demo", encoding="utf-8")

    deleted = client.post("/api/projects/batch-delete", headers=headers, json={"project_ids": project_ids})
    assert deleted.status_code == 200
    data = deleted.json()
    assert data["deleted_count"] == 2
    assert set(data["deleted_ids"]) == set(project_ids)

    projects = client.get("/api/projects", headers=headers)
    assert projects.status_code == 200
    remaining_ids = {item["id"] for item in projects.json()}
    assert not set(project_ids) & remaining_ids
    for project_id in project_ids:
        for root in [settings.upload_dir, settings.result_dir, settings.chunk_dir, settings.workspace_dir]:
            assert not (root / str(project_id)).exists()


def test_batch_delete_blocks_running_projects_without_partial_delete() -> None:
    headers = auth_headers()
    with Session(engine) as db:
        deletable = Project(name="可删除批量项目", data_type="mixed", note="pytest", status="created")
        running = Project(name="运行中批量项目", data_type="mixed", note="pytest", status="running")
        db.add_all([deletable, running])
        db.commit()
        db.refresh(deletable)
        db.refresh(running)
        project_ids = [deletable.id, running.id]

    deleted = client.post("/api/projects/batch-delete", headers=headers, json={"project_ids": project_ids})
    assert deleted.status_code == 400
    assert "不能删除排队或运行中的项目" in deleted.json()["detail"]

    with Session(engine) as db:
        assert db.get(Project, project_ids[0]) is not None
        assert db.get(Project, project_ids[1]) is not None


def test_zip_upload_extracts_flight_track() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "轨迹解析测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]

    payload = zip_bytes({"DCIM/DJI_0001.JPG": jpeg_with_gps()})
    upload = client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={"file": ("flight.zip", payload, "application/zip")},
    )
    assert upload.status_code == 200

    track = client.get(f"/api/projects/{project_id}/flight-track", headers=headers)
    assert track.status_code == 200
    data = track.json()
    assert data["image_total"] == 1
    assert data["parsed_count"] == 1
    assert len(data["points"]) == 1
    assert round(data["points"][0]["longitude"], 1) == 114.3
    assert round(data["points"][0]["latitude"], 1) == 30.5


def test_invalid_zip_is_rejected() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "坏ZIP测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]

    upload = client.post(
        f"/api/projects/{project_id}/upload",
        headers=headers,
        files={"file": ("bad.zip", b"not a zip", "application/zip")},
    )
    assert upload.status_code == 400


def test_odm_command_uses_workspace_mount_and_outputs() -> None:
    processor = OdmProcessor()
    workspace = settings.workspace_dir / "pytest_odm"
    command = processor._build_command(workspace, "high", docker="docker")

    assert command[:4] == ["docker", "run", "--rm", "-v"]
    assert command[5] == settings.odm_image
    assert "--project-path" in command
    assert "/datasets" in command
    assert "odm_project" in command
    assert "--orthophoto-resolution" in command
    assert command[command.index("--orthophoto-resolution") + 1] == "1"
    assert "--dsm" in command
    assert "--dtm" in command


def test_odm_records_expected_results() -> None:
    headers = auth_headers()
    created = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "ODM成果登记测试", "data_type": "optical", "note": "pytest"},
    )
    project_id = created.json()["id"]
    result_dir = settings.workspace_dir / str(project_id) / "odm_project"
    orthophoto = result_dir / "odm_orthophoto" / "odm_orthophoto.tif"
    dsm = result_dir / "odm_dem" / "dsm.tif"
    dtm = result_dir / "odm_dem" / "dtm.tif"
    report = result_dir / "odm_report" / "report.pdf"
    for path in [orthophoto, dsm, dtm, report]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"demo")

    processor = OdmProcessor()
    processor._record_results(
        project_id,
        {"orthophoto": orthophoto, "dsm": dsm, "dtm": dtm, "report": report},
        "114.1,30.1,114.2,30.2",
    )

    results = client.get(f"/api/projects/{project_id}/results", headers=headers)
    assert results.status_code == 200
    result_types = {item["result_type"] for item in results.json()}
    assert {"orthophoto_geotiff", "dsm_geotiff", "dtm_geotiff", "odm_report"}.issubset(result_types)
