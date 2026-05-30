from __future__ import annotations

from pathlib import Path

from .command_runner import run_command


def interface_colmap_command(colmap_dir: Path, image_dir: Path, openmvs_dir: Path) -> list[str]:
    return [
        "InterfaceCOLMAP",
        "-i",
        str(colmap_dir / "sparse" / "0"),
        "-o",
        str(openmvs_dir / "scene.mvs"),
        "--image-folder",
        str(image_dir),
    ]


def densify_command(openmvs_dir: Path, resolution_level: int, number_views: int, use_gpu: bool, gpu_index: int) -> list[str]:
    command = [
        "DensifyPointCloud",
        str(openmvs_dir / "scene.mvs"),
        "--resolution-level",
        str(resolution_level),
        "--number-views",
        str(number_views),
        "-o",
        str(openmvs_dir / "scene_dense.mvs"),
    ]
    if use_gpu:
        command.extend(["--cuda-device", str(gpu_index)])
    return command


def reconstruct_mesh_command(openmvs_dir: Path) -> list[str]:
    return [
        "ReconstructMesh",
        str(openmvs_dir / "scene_dense.mvs"),
        "-o",
        str(openmvs_dir / "scene_mesh.mvs"),
    ]


def texture_mesh_command(openmvs_dir: Path) -> list[str]:
    return [
        "TextureMesh",
        str(openmvs_dir / "scene_mesh.mvs"),
        "-o",
        str(openmvs_dir / "scene_textured.mvs"),
    ]


async def convert_colmap_to_openmvs(task_id: int, colmap_dir: Path, image_dir: Path, openmvs_dir: Path, log_dir: Path) -> None:
    openmvs_dir.mkdir(parents=True, exist_ok=True)
    await run_command(task_id, "OpenMVS 转换", 50, interface_colmap_command(colmap_dir, image_dir, openmvs_dir), log_dir / "openmvs_convert.log")


async def run_densify_point_cloud(task_id: int, openmvs_dir: Path, resolution_level: int, number_views: int, use_gpu: bool, gpu_index: int, log_dir: Path) -> None:
    await run_command(task_id, "OpenMVS 稠密点云", 65, densify_command(openmvs_dir, resolution_level, number_views, use_gpu, gpu_index), log_dir / "openmvs_densify.log")


async def run_reconstruct_mesh(task_id: int, openmvs_dir: Path, log_dir: Path) -> None:
    await run_command(task_id, "OpenMVS 网格重建", 75, reconstruct_mesh_command(openmvs_dir), log_dir / "openmvs_mesh.log")


async def run_texture_mesh(task_id: int, openmvs_dir: Path, log_dir: Path) -> None:
    await run_command(task_id, "OpenMVS 纹理贴图", 82, texture_mesh_command(openmvs_dir), log_dir / "openmvs_texture.log")
