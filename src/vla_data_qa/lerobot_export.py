from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .analyzer import is_collection_ready, manifest_to_dict, summary_to_dict
from .io import write_json
from .schema import QaSummary, TaskRecord


BRIDGE_VERSION = "0.1"


def export_lerobot_bridge(
    tasks: list[TaskRecord],
    summary: QaSummary,
    out_dir: Path,
    repo_id: str,
    fps: int,
    robot_type: str,
) -> dict[str, Path]:
    """Write a LeRobot v3-inspired metadata bridge package.

    This intentionally does not create trainable parquet/video shards. It prepares
    task and episode metadata so a later converter can materialize a real
    LeRobotDataset.
    """

    out_dir.mkdir(parents=True, exist_ok=True)
    meta_dir = out_dir / "meta"
    episodes_dir = meta_dir / "episodes"
    data_dir = out_dir / "data"
    videos_dir = out_dir / "videos"
    for directory in (meta_dir, episodes_dir, data_dir, videos_dir):
        directory.mkdir(parents=True, exist_ok=True)

    usable_tasks = [task for task in sorted(tasks, key=lambda item: item.priority_score, reverse=True) if is_collection_ready(task)]
    task_index = _build_task_index(usable_tasks)
    episodes = [_episode_record(index, task, task_index) for index, task in enumerate(usable_tasks)]

    paths = {
        "info": meta_dir / "info.json",
        "tasks": meta_dir / "tasks.jsonl",
        "episodes": episodes_dir / "episodes.jsonl",
        "bridge_manifest": out_dir / "bridge_manifest.jsonl",
        "readme": out_dir / "README.md",
    }
    write_json(paths["info"], _info_payload(summary, usable_tasks, task_index, repo_id, fps, robot_type))
    _write_jsonl(paths["tasks"], _task_records(task_index))
    _write_jsonl(paths["episodes"], episodes)
    _write_jsonl(paths["bridge_manifest"], [manifest_to_dict(task) for task in usable_tasks])
    paths["readme"].write_text(_readme_text(repo_id, fps, robot_type), encoding="utf-8")
    return paths


def _build_task_index(tasks: list[TaskRecord]) -> dict[str, int]:
    values: dict[str, int] = {}
    for task in tasks:
        instruction = task.instruction.strip()
        if instruction and instruction not in values:
            values[instruction] = len(values)
    return values


def _task_records(task_index: dict[str, int]) -> list[dict[str, Any]]:
    return [
        {
            "task_index": index,
            "task": instruction,
        }
        for instruction, index in sorted(task_index.items(), key=lambda item: item[1])
    ]


def _episode_record(index: int, task: TaskRecord, task_index: dict[str, int]) -> dict[str, Any]:
    return {
        "episode_index": index,
        "task_id": task.task_id,
        "task_index": task_index.get(task.instruction, -1),
        "length": None,
        "language_instruction": task.instruction,
        "scene": task.scene,
        "skills": task.inferred_skills,
        "priority_score": round(task.priority_score, 2),
        "paths": {
            "video_path": task.video_path,
            "action_path": task.action_path,
            "robot_state_path": task.robot_state_path,
        },
        "quality": {
            "flags": task.quality_flags,
            "near_duplicate_ids": task.near_duplicate_ids,
            "asset_issues": task.asset_issues,
        },
    }


def _info_payload(
    summary: QaSummary,
    usable_tasks: list[TaskRecord],
    task_index: dict[str, int],
    repo_id: str,
    fps: int,
    robot_type: str,
) -> dict[str, Any]:
    return {
        "repo_id": repo_id,
        "format": "lerobot_v3_metadata_bridge",
        "bridge_version": BRIDGE_VERSION,
        "conversion_status": "metadata_only_not_trainable_until_parquet_and_video_shards_are_materialized",
        "robot_type": robot_type,
        "fps": fps,
        "total_episodes": len(usable_tasks),
        "total_tasks": len(task_index),
        "source_summary": summary_to_dict(summary),
        "features": {
            "language_instruction": {"dtype": "string"},
            "task_index": {"dtype": "int64"},
            "episode_index": {"dtype": "int64"},
            "observation.video_path": {"dtype": "string"},
            "action.path": {"dtype": "string"},
            "observation.state_path": {"dtype": "string"},
        },
        "expected_lerobot_v3_layout": {
            "info": "meta/info.json",
            "tasks": "meta/tasks.jsonl",
            "episodes": "meta/episodes/",
            "tabular_data": "data/",
            "videos": "videos/",
        },
    }


def _readme_text(repo_id: str, fps: int, robot_type: str) -> str:
    return f"""# LeRobot 元数据桥接包

这个目录是 `vla-data-qa` 生成的 LeRobot v3 风格元数据桥接包。

它不是完整可训练的 LeRobotDataset，因为还没有把动作轨迹物化成 Parquet，也没有把视频整理成 LeRobot 的 MP4 shard。它的作用是先把任务、episode、语言指令、技能标签和数据资产路径整理到接近 LeRobot v3 的元数据结构里，方便下一步写真实转换器。

## 基本信息

- repo_id：`{repo_id}`
- robot_type：`{robot_type}`
- fps：`{fps}`

## 文件说明

- `meta/info.json`：数据集级别信息、字段说明和转换状态
- `meta/tasks.jsonl`：自然语言任务到 `task_index` 的映射
- `meta/episodes/episodes.jsonl`：每个可用任务对应的 episode 元信息
- `bridge_manifest.jsonl`：保留 VLA 数据质检信息的桥接 manifest

## 下一步

1. 根据 `bridge_manifest.jsonl` 读取原始视频、动作轨迹和机器人状态。
2. 将高频状态/动作写入 Parquet shard。
3. 将多相机视频整理为 MP4 shard。
4. 根据真实帧数补齐 `episode_index`、`from/to`、offset、length 等 episode 元数据。
5. 用 LeRobot 官方 API 或脚本校验能否通过 `LeRobotDataset` 加载。
"""


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    path.write_text(text + ("\n" if text else ""), encoding="utf-8")
