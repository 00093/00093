from __future__ import annotations

import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .schema import FieldMap, QaSummary, TaskRecord
from .taxonomy import infer_skills


FIELD_CANDIDATES = {
    "task_id": ["task_id", "id", "uid", "episode_id", "任务id", "任务编号", "编号"],
    "instruction": [
        "instruction",
        "task",
        "task_description",
        "description",
        "prompt",
        "language_instruction",
        "任务描述",
        "中文指令",
        "指令",
        "描述",
    ],
    "scene": ["scene", "scenario", "environment", "workspace", "场景", "环境", "桌面场景"],
    "quota": ["quota", "target_count", "num_episodes", "episodes", "采集量", "配额", "数量"],
    "skill": ["skill", "skills", "label", "labels", "primitive", "action_primitive", "技能", "标签", "动作原语"],
    "video_path": ["video_path", "video", "rgb_path", "camera_video", "视频路径", "视频"],
    "action_path": ["action_path", "trajectory_path", "traj_path", "actions", "动作轨迹", "轨迹路径"],
    "robot_state_path": ["robot_state_path", "state_path", "proprio_path", "机器人状态", "状态路径"],
}

FLAG_DEFINITIONS = {
    "missing_instruction": "任务指令为空。",
    "missing_scene": "场景或环境字段为空。",
    "invalid_quota": "Quota 缺失、为负数或不是整数。",
    "duplicate_task": "标准化后的任务指令和场景与其他任务重复。",
    "possible_test_task": "疑似测试、样例或占位任务。",
    "unknown_skill": "没有推断出支持的动作原语。",
    "missing_episode_assets": "Episode 视频、动作轨迹或机器人状态路径不完整。",
    "asset_not_found": "开启资产检查后，发现部分视频、动作轨迹或机器人状态文件不存在。",
    "near_duplicate_task": "任务与其他任务高度相似，建议人工确认是否为重复采集。",
    "weak_instruction": "任务指令过短或描述不足。",
}


def analyze_records(
    records: list[dict[str, Any]],
    input_path: Path | None = None,
    check_assets: bool = False,
    near_duplicate_threshold: float = 0.9,
) -> tuple[list[TaskRecord], QaSummary]:
    field_map = infer_field_map(records)
    tasks = [_build_task(index, raw, field_map) for index, raw in enumerate(records, start=1)]

    _mark_near_duplicates(tasks, near_duplicate_threshold)
    duplicate_keys = _duplicate_keys(tasks)
    for task in tasks:
        _apply_quality_flags(task, duplicate_keys, input_path, check_assets)
        task.priority_score = _priority_score(task)

    summary = summarize(tasks, field_map)
    return tasks, summary


def infer_field_map(records: list[dict[str, Any]]) -> FieldMap:
    keys = _all_keys(records)
    lowered = {key.lower(): key for key in keys}
    values: dict[str, str | None] = {}
    for field, candidates in FIELD_CANDIDATES.items():
        values[field] = _find_candidate(lowered, candidates)
    return FieldMap(**values)


def summarize(tasks: list[TaskRecord], field_map: FieldMap) -> QaSummary:
    skill_counts: Counter[str] = Counter()
    flag_counts: Counter[str] = Counter()
    for task in tasks:
        skill_counts.update(task.inferred_skills or ["Unknown"])
        flag_counts.update(task.quality_flags)

    total = len(tasks)
    field_coverage = {
        name: _coverage(tasks, source)
        for name, source in field_map.__dict__.items()
        if source is not None
    }
    return QaSummary(
        total_tasks=total,
        usable_tasks=sum(1 for task in tasks if is_collection_ready(task)),
        flagged_tasks=sum(1 for task in tasks if task.quality_flags),
        duplicate_groups=_duplicate_group_count(tasks),
        skill_counts=dict(skill_counts.most_common()),
        flag_counts=dict(flag_counts.most_common()),
        field_coverage=field_coverage,
    )


def task_to_row(task: TaskRecord) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "instruction": task.instruction,
        "scene": task.scene,
        "quota": "" if task.quota is None else task.quota,
        "source_skill": task.source_skill,
        "inferred_skills": "|".join(task.inferred_skills),
        "quality_flags": "|".join(task.quality_flags),
        "near_duplicate_ids": "|".join(task.near_duplicate_ids),
        "asset_issues": "|".join(task.asset_issues),
        "priority_score": f"{task.priority_score:.2f}",
        "video_path": task.video_path,
        "action_path": task.action_path,
        "robot_state_path": task.robot_state_path,
    }


def manifest_to_dict(task: TaskRecord) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "language_instruction": task.instruction,
        "scene": task.scene,
        "skills": task.inferred_skills,
        "quality_flags": task.quality_flags,
        "near_duplicate_ids": task.near_duplicate_ids,
        "asset_issues": task.asset_issues,
        "priority_score": round(task.priority_score, 2),
        "assets": {
            "video_path": task.video_path,
            "action_path": task.action_path,
            "robot_state_path": task.robot_state_path,
        },
        "metadata": {
            "quota": task.quota,
            "source_skill": task.source_skill,
        },
    }


def summary_to_dict(summary: QaSummary) -> dict[str, Any]:
    return {
        "total_tasks": summary.total_tasks,
        "usable_tasks": summary.usable_tasks,
        "flagged_tasks": summary.flagged_tasks,
        "duplicate_groups": summary.duplicate_groups,
        "skill_counts": summary.skill_counts,
        "flag_counts": summary.flag_counts,
        "field_coverage": summary.field_coverage,
    }


def _build_task(index: int, raw: dict[str, Any], field_map: FieldMap) -> TaskRecord:
    instruction = _read(raw, field_map.instruction)
    scene = _read(raw, field_map.scene)
    source_skill = _read(raw, field_map.skill)
    task = TaskRecord(
        index=index,
        raw=raw,
        task_id=_read(raw, field_map.task_id) or f"task-{index:04d}",
        instruction=instruction,
        scene=scene,
        quota=_parse_int(_read(raw, field_map.quota)),
        source_skill=source_skill,
        video_path=_read(raw, field_map.video_path),
        action_path=_read(raw, field_map.action_path),
        robot_state_path=_read(raw, field_map.robot_state_path),
    )
    task.normalized_instruction = normalize_text(instruction)
    task.normalized_scene = normalize_text(scene)
    task.inferred_skills = infer_skills(instruction, source_skill)
    return task


def _apply_quality_flags(
    task: TaskRecord,
    duplicate_keys: set[tuple[str, str]],
    input_path: Path | None,
    check_assets: bool,
) -> None:
    if not task.normalized_instruction:
        task.quality_flags.append("missing_instruction")
    if not task.normalized_scene:
        task.quality_flags.append("missing_scene")
    if task.quota is None or task.quota < 0:
        task.quality_flags.append("invalid_quota")
    if (task.normalized_instruction, task.normalized_scene) in duplicate_keys:
        task.quality_flags.append("duplicate_task")
    if _looks_like_test_task(task.instruction, task.scene):
        task.quality_flags.append("possible_test_task")
    if not task.inferred_skills:
        task.quality_flags.append("unknown_skill")
    if _has_any_episode_asset(task) and not _has_all_episode_assets(task):
        task.quality_flags.append("missing_episode_assets")
    if task.near_duplicate_ids:
        task.quality_flags.append("near_duplicate_task")
    if check_assets:
        _check_asset_paths(task, input_path)
        if task.asset_issues:
            task.quality_flags.append("asset_not_found")
    if 0 < len(task.normalized_instruction) < 6:
        task.quality_flags.append("weak_instruction")


def _priority_score(task: TaskRecord) -> float:
    score = 100.0
    score += min((task.quota or 0) * 1.5, 30.0)
    score += len(task.inferred_skills) * 4.0
    penalties = {
        "missing_instruction": 100.0,
        "possible_test_task": 80.0,
        "invalid_quota": 30.0,
        "missing_scene": 20.0,
        "duplicate_task": 18.0,
        "unknown_skill": 15.0,
        "missing_episode_assets": 10.0,
        "asset_not_found": 12.0,
        "near_duplicate_task": 8.0,
        "weak_instruction": 10.0,
    }
    for flag in task.quality_flags:
        score -= penalties.get(flag, 5.0)
    return max(0.0, min(100.0, score))


def normalize_text(value: str) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"[，。！？、；：,.!?;:]+", "", text)
    text = text.replace("pickandplace", "pick and place")
    return text


def _all_keys(records: list[dict[str, Any]]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for record in records:
        for key in record:
            if key not in seen:
                keys.append(key)
                seen.add(key)
    return keys


def _find_candidate(lowered: dict[str, str], candidates: list[str]) -> str | None:
    for candidate in candidates:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    return None


def _read(raw: dict[str, Any], key: str | None) -> str:
    if key is None:
        return ""
    value = raw.get(key, "")
    if value is None:
        return ""
    return str(value).strip()


def _parse_int(value: str) -> int | None:
    if value == "":
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def _duplicate_keys(tasks: list[TaskRecord]) -> set[tuple[str, str]]:
    counts: Counter[tuple[str, str]] = Counter(
        (task.normalized_instruction, task.normalized_scene)
        for task in tasks
        if task.normalized_instruction
    )
    return {key for key, count in counts.items() if count > 1}


def _duplicate_group_count(tasks: list[TaskRecord]) -> int:
    groups: defaultdict[tuple[str, str], int] = defaultdict(int)
    for task in tasks:
        if task.normalized_instruction:
            groups[(task.normalized_instruction, task.normalized_scene)] += 1
    return sum(1 for count in groups.values() if count > 1)


def _mark_near_duplicates(tasks: list[TaskRecord], threshold: float) -> None:
    if threshold <= 0:
        return
    for left_index, left in enumerate(tasks):
        left_text = _duplicate_text(left)
        if not left_text:
            continue
        for right in tasks[left_index + 1 :]:
            right_text = _duplicate_text(right)
            if not right_text or left_text == right_text:
                continue
            if _text_similarity(left_text, right_text) >= threshold:
                left.near_duplicate_ids.append(right.task_id)
                right.near_duplicate_ids.append(left.task_id)


def _duplicate_text(task: TaskRecord) -> str:
    return " ".join(part for part in (task.normalized_instruction, task.normalized_scene) if part)


def _text_similarity(left: str, right: str) -> float:
    sequence_score = SequenceMatcher(None, left, right).ratio()
    left_grams = _char_ngrams(left)
    right_grams = _char_ngrams(right)
    if not left_grams or not right_grams:
        return sequence_score
    jaccard = len(left_grams & right_grams) / len(left_grams | right_grams)
    return sequence_score * 0.7 + jaccard * 0.3


def _char_ngrams(text: str, size: int = 2) -> set[str]:
    compact = re.sub(r"\s+", "", text)
    if len(compact) <= size:
        return {compact} if compact else set()
    return {compact[index : index + size] for index in range(len(compact) - size + 1)}


def _looks_like_test_task(*values: str) -> bool:
    text = " ".join(values).lower()
    return bool(re.search(r"\b(test|demo|debug|placeholder|dummy)\b|测试|占位|样例|示例", text))


def _has_any_episode_asset(task: TaskRecord) -> bool:
    return any([task.video_path, task.action_path, task.robot_state_path])


def _has_all_episode_assets(task: TaskRecord) -> bool:
    return all([task.video_path, task.action_path, task.robot_state_path])


def _check_asset_paths(task: TaskRecord, input_path: Path | None) -> None:
    base_dir = input_path.parent if input_path is not None else Path.cwd()
    for field, value in (
        ("video_path", task.video_path),
        ("action_path", task.action_path),
        ("robot_state_path", task.robot_state_path),
    ):
        if not value:
            continue
        asset_path = Path(value).expanduser()
        if not asset_path.is_absolute():
            asset_path = base_dir / asset_path
        if not asset_path.exists():
            task.asset_issues.append(f"{field}:{value}")


def has_blocking_flags(task: TaskRecord) -> bool:
    return any(
        flag in task.quality_flags
        for flag in ("missing_instruction", "invalid_quota", "possible_test_task", "duplicate_task")
    )


def is_collection_ready(task: TaskRecord) -> bool:
    return not task.quality_flags


def _coverage(tasks: list[TaskRecord], source_field: str | None) -> float:
    if not tasks or source_field is None:
        return 0.0
    filled = sum(1 for task in tasks if str(task.raw.get(source_field, "")).strip())
    return round(filled / len(tasks), 4)
