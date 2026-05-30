from datetime import datetime

from pydantic import BaseModel, ConfigDict


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    token: str
    username: str


class ProjectCreate(BaseModel):
    name: str
    data_type: str = "mixed"
    crs: str = "WGS84 UTM"
    resolution: str = "medium"
    quality_preset: str = "standard"
    note: str = ""


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int | None
    name: str
    data_type: str
    crs: str
    resolution: str
    quality_preset: str
    note: str
    status: str
    created_at: datetime


class ProjectBatchDeleteRequest(BaseModel):
    project_ids: list[int]


class ProjectBatchDeleteOut(BaseModel):
    deleted_ids: list[int]
    deleted_count: int


class UploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    filename: str
    size: int
    content_type: str
    created_at: datetime


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    status: str
    pipeline: str = ""
    config_json: str = ""
    progress: int
    current_stage: str
    error_message: str
    created_at: datetime
    updated_at: datetime


class ProcessRequest(BaseModel):
    pipeline: str = "colmap_openmvs"
    use_gpu: bool = True
    gpu_index: int = 0
    matcher: str = "spatial"
    quality: str = "medium"
    generate_dense_cloud: bool = True
    generate_mesh: bool = True
    generate_texture: bool = True
    generate_dsm: bool = True
    generate_tiles: bool = True


class TaskLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    stage: str
    message: str
    created_at: datetime


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    result_type: str
    file_path: str
    bounds: str
    view_url: str
    created_at: datetime


class UserCreate(BaseModel):
    username: str
    password: str
    role: str = "user"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: str
    is_active: int
    created_at: datetime


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


class ChunkUploadOut(BaseModel):
    upload_id: str
    chunk_index: int
    received: bool
    complete: bool = False


class FlightTrackPoint(BaseModel):
    filename: str
    longitude: float
    latitude: float
    altitude: float | None = None
    captured_at: str | None = None
    order: int


class FlightTrackOut(BaseModel):
    project_id: int
    points: list[FlightTrackPoint]
    bounds: list[float] | None = None
    image_total: int
    parsed_count: int
