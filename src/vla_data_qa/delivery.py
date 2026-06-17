from __future__ import annotations

import html
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .analyzer import FLAG_DEFINITIONS, summary_to_dict
from .schema import QaSummary, TaskRecord


FLAG_LABELS = {
    "missing_instruction": "缺少任务指令",
    "missing_scene": "缺少场景描述",
    "invalid_quota": "无效 quota",
    "duplicate_task": "重复任务",
    "possible_test_task": "疑似测试任务",
    "unknown_skill": "未识别技能",
    "missing_episode_assets": "episode 资产不完整",
    "asset_not_found": "资产文件不存在",
    "near_duplicate_task": "疑似近重复",
    "weak_instruction": "指令过短",
}

FLAG_SEVERITY = {
    "missing_instruction": "P0",
    "invalid_quota": "P0",
    "possible_test_task": "P0",
    "duplicate_task": "P1",
    "near_duplicate_task": "P1",
    "unknown_skill": "P1",
    "missing_episode_assets": "P1",
    "asset_not_found": "P1",
    "missing_scene": "P2",
    "weak_instruction": "P2",
}

FLAG_ACTIONS = {
    "missing_instruction": "补全任务指令；无法补全则丢弃。",
    "invalid_quota": "修正 quota；无法确认采集量则先不进入采集计划。",
    "possible_test_task": "确认是否为测试/占位任务；通常丢弃。",
    "duplicate_task": "合并重复任务，只保留一个代表任务。",
    "near_duplicate_task": "人工判断是否语义重复；必要时合并或改写成差异化任务。",
    "unknown_skill": "补充动作原语标签，或扩展 taxonomy 规则。",
    "missing_episode_assets": "补齐视频、动作轨迹和机器人状态路径。",
    "asset_not_found": "检查路径、挂载目录或采集资产同步状态。",
    "missing_scene": "补充场景约束，避免同一指令在不同环境下语义漂移。",
    "weak_instruction": "补充目标物、动作、终止状态和成功标准。",
}

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
DISPLAY_LABELS = {
    **FLAG_LABELS,
    "Unknown": "未识别",
}

ZIP_NAME_OVERRIDES = {
    "html": "qa_report.html",
    "summary": "qa_summary.json",
    "review_compare": "review_compare.html",
    "review_summary": "review_summary.json",
}


def write_delivery_outputs(tasks: list[TaskRecord], summary: QaSummary, out_dir: Path) -> dict[str, Path]:
    paths = {
        "dataset_card": out_dir / "dataset_card.md",
        "issue_board": out_dir / "issue_board.html",
    }
    paths["dataset_card"].write_text(render_dataset_card(tasks, summary), encoding="utf-8")
    paths["issue_board"].write_text(render_issue_board(tasks, summary), encoding="utf-8")
    return paths


def write_handoff_zip(out_dir: Path, paths: dict[str, Path]) -> Path:
    zip_path = out_dir / "handoff_package.zip"
    candidates = {
        key: path
        for key, path in paths.items()
        if path.exists() and path.is_file() and path.name != zip_path.name
    }
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        included_paths: set[Path] = set()
        for key, path in sorted(candidates.items()):
            archive.write(path, arcname=ZIP_NAME_OVERRIDES.get(key, f"{key}{path.suffix}"))
            included_paths.add(path.resolve())
        qa_after_review = out_dir / "qa_after_review"
        if qa_after_review.exists():
            for path in sorted(qa_after_review.rglob("*")):
                if path.is_file() and path.name != zip_path.name and path.resolve() not in included_paths:
                    archive.write(path, arcname=str(path.relative_to(out_dir)))
    return zip_path


def render_dataset_card(tasks: list[TaskRecord], summary: QaSummary) -> str:
    data = summary_to_dict(summary)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    usable_rate = _rate(summary.usable_tasks, summary.total_tasks)
    top_flags = _markdown_counts(summary.flag_counts, "暂无质量问题")
    skill_counts = _markdown_counts(summary.skill_counts, "暂无技能标签")
    coverage_rows = "\n".join(
        f"| `{field}` | {value:.1%} |" for field, value in sorted(summary.field_coverage.items())
    )
    p0_count = sum(1 for task in tasks if any(FLAG_SEVERITY.get(flag) == "P0" for flag in task.quality_flags))
    p1_count = sum(1 for task in tasks if any(FLAG_SEVERITY.get(flag) == "P1" for flag in task.quality_flags))
    next_actions = _next_actions(summary)
    return f"""# VLA 数据集卡片

生成时间：{generated_at}

## 数据集概览

- 任务总数：{summary.total_tasks}
- 可进入采集计划：{summary.usable_tasks}
- 需人工复核：{summary.flagged_tasks}
- 可采集率：{usable_rate:.1%}
- 重复任务组：{summary.duplicate_groups}
- P0 阻塞任务数：{p0_count}
- P1 高优先级复核任务数：{p1_count}

## 技能分布

{skill_counts}

## 质量问题分布

{top_flags}

## 字段覆盖率

| 字段 | 覆盖率 |
| --- | --- |
{coverage_rows or "| 暂无字段 | 0.0% |"}

## 建议下一步

{next_actions}

## 交付文件说明

- `qa_report.html`：数据质量总览报告
- `issue_board.html`：按严重程度组织的问题看板
- `flagged_tasks.csv`：待复核任务表
- `collection_plan.csv`：可进入采集计划的任务
- `episode_manifest.jsonl`：后训练 manifest 草稿
- `review_queue.html`：人工复核页面

## 注意事项

当前工具主要检查任务池元数据、文本指令、技能标签和资产路径。它不会验证真实视频内容、动作轨迹数值质量、机器人安全边界或模型训练效果；这些需要后续接入视频抽帧、轨迹统计和真机/仿真评测。
"""


def render_issue_board(tasks: list[TaskRecord], summary: QaSummary) -> str:
    issue_groups = _issue_groups(tasks)
    group_html = "\n".join(_issue_group_html(flag, grouped_tasks) for flag, grouped_tasks in issue_groups)
    if not group_html:
        group_html = '<section class="panel"><h2>暂无质量问题</h2><p>当前任务池没有检测到需要复核的问题。</p></section>'
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VLA 数据问题看板</title>
  <style>
    :root {{
      --ink: #17202a;
      --muted: #667085;
      --line: #d7dee8;
      --paper: #f6f8fb;
      --panel: #ffffff;
      --accent: #0f766e;
      --p0: #b91c1c;
      --p1: #b45309;
      --p2: #475569;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    header {{
      padding: 26px 32px 18px;
      background: #fff;
      border-bottom: 1px solid var(--line);
    }}
    h1 {{ margin: 0 0 8px; font-size: 28px; letter-spacing: 0; }}
    p {{ margin: 0; color: var(--muted); }}
    main {{ max-width: 1280px; margin: 0 auto; padding: 20px 32px 42px; }}
    .summary {{
      display: grid;
      grid-template-columns: repeat(4, minmax(140px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}
    .metric, .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
    }}
    .metric {{ padding: 14px; }}
    .metric span {{ display: block; color: var(--muted); font-size: 13px; }}
    .metric strong {{ display: block; margin-top: 7px; font-size: 26px; }}
    .panel {{ padding: 16px; margin-bottom: 12px; }}
    h2 {{ margin: 0 0 8px; font-size: 17px; }}
    .meta {{ color: var(--muted); font-size: 13px; margin-bottom: 12px; }}
    .badge {{
      display: inline-block;
      margin-right: 8px;
      padding: 3px 8px;
      border-radius: 999px;
      color: #fff;
      font-size: 12px;
      font-weight: 700;
    }}
    .p0 {{ background: var(--p0); }}
    .p1 {{ background: var(--p1); }}
    .p2 {{ background: var(--p2); }}
    table {{
      width: 100%;
      border-collapse: collapse;
      table-layout: fixed;
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
      background: #fff;
    }}
    th, td {{
      padding: 9px 10px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
      text-align: left;
      font-size: 13px;
      word-break: break-word;
    }}
    th {{ background: #edf3f8; color: #334155; }}
    tr:last-child td {{ border-bottom: 0; }}
    @media (max-width: 900px) {{
      header, main {{ padding-left: 16px; padding-right: 16px; }}
      .summary {{ grid-template-columns: 1fr 1fr; }}
      table {{ display: block; overflow-x: auto; }}
      th, td {{ min-width: 120px; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>VLA 数据问题看板</h1>
    <p>按严重程度组织质量问题，帮助审核人优先处理最影响采集和后训练的数据风险。</p>
  </header>
  <main>
    <section class="summary">
      <div class="metric"><span>任务总数</span><strong>{summary.total_tasks}</strong></div>
      <div class="metric"><span>可采集任务</span><strong>{summary.usable_tasks}</strong></div>
      <div class="metric"><span>需复核任务</span><strong>{summary.flagged_tasks}</strong></div>
      <div class="metric"><span>重复任务组</span><strong>{summary.duplicate_groups}</strong></div>
    </section>
    {group_html}
  </main>
</body>
</html>
"""


def _issue_groups(tasks: list[TaskRecord]) -> list[tuple[str, list[TaskRecord]]]:
    groups: dict[str, list[TaskRecord]] = defaultdict(list)
    for task in tasks:
        for flag in task.quality_flags:
            groups[flag].append(task)
    return sorted(groups.items(), key=lambda item: (SEVERITY_ORDER.get(FLAG_SEVERITY.get(item[0], "P3"), 3), item[0]))


def _issue_group_html(flag: str, tasks: list[TaskRecord]) -> str:
    severity = FLAG_SEVERITY.get(flag, "P3")
    rows = "\n".join(_issue_task_row(task) for task in sorted(tasks, key=lambda item: item.priority_score)[:80])
    return f"""<section class="panel">
  <h2><span class="badge {severity.lower()}">{severity}</span>{html.escape(FLAG_LABELS.get(flag, flag))}</h2>
  <p class="meta">{html.escape(FLAG_DEFINITIONS.get(flag, flag))} 建议动作：{html.escape(FLAG_ACTIONS.get(flag, "人工复核后决定保留、修正或丢弃。"))} 共 {len(tasks)} 条。</p>
  <table>
    <thead><tr><th style="width: 96px;">任务 ID</th><th>任务指令</th><th style="width: 160px;">场景</th><th style="width: 150px;">技能</th><th style="width: 90px;">优先级</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</section>"""


def _issue_task_row(task: TaskRecord) -> str:
    return (
        "<tr>"
        f"<td>{html.escape(task.task_id)}</td>"
        f"<td>{html.escape(task.instruction)}</td>"
        f"<td>{html.escape(task.scene)}</td>"
        f"<td>{html.escape('|'.join(task.inferred_skills) or '未识别')}</td>"
        f"<td>{task.priority_score:.1f}</td>"
        "</tr>"
    )


def _markdown_counts(values: dict[str, int], empty: str) -> str:
    if not values:
        return f"- {empty}"
    rows = []
    for key, value in values.items():
        rows.append(f"- {DISPLAY_LABELS.get(key, key)}：{value}")
    return "\n".join(rows)


def _next_actions(summary: QaSummary) -> str:
    if not summary.flag_counts:
        return "- 当前没有检测到质量问题，可以优先进入采集或导出 LeRobot 元数据桥接包。"
    actions = []
    for flag in summary.flag_counts:
        action = FLAG_ACTIONS.get(flag)
        if action:
            actions.append(f"- {FLAG_LABELS.get(flag, flag)}：{action}")
    return "\n".join(actions[:8])


def _rate(part: int, whole: int) -> float:
    return part / whole if whole else 0.0
