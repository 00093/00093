from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class FieldMap:
    task_id: str | None = None
    instruction: str | None = None
    scene: str | None = None
    quota: str | None = None
    skill: str | None = None
    video_path: str | None = None
    action_path: str | None = None
    robot_state_path: str | None = None


@dataclass
class TaskRecord:
    index: int
    raw: dict[str, Any]
    task_id: str
    instruction: str
    scene: str
    quota: int | None
    source_skill: str
    video_path: str
    action_path: str
    robot_state_path: str
    normalized_instruction: str = ""
    normalized_scene: str = ""
    inferred_skills: list[str] = field(default_factory=list)
    quality_flags: list[str] = field(default_factory=list)
    near_duplicate_ids: list[str] = field(default_factory=list)
    asset_issues: list[str] = field(default_factory=list)
    priority_score: float = 0.0


@dataclass
class QaSummary:
    total_tasks: int
    usable_tasks: int
    flagged_tasks: int
    duplicate_groups: int
    skill_counts: dict[str, int]
    flag_counts: dict[str, int]
    field_coverage: dict[str, float]
