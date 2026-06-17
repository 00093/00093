from __future__ import annotations

import html
import json
from pathlib import Path

from .analyzer import FLAG_DEFINITIONS, is_collection_ready, manifest_to_dict, summary_to_dict, task_to_row
from .delivery import write_delivery_outputs, write_handoff_zip
from .io import write_csv, write_json
from .review import write_review_outputs
from .schema import QaSummary, TaskRecord


CSV_FIELDS = [
    "task_id",
    "instruction",
    "scene",
    "quota",
    "source_skill",
    "inferred_skills",
    "quality_flags",
    "near_duplicate_ids",
    "asset_issues",
    "priority_score",
    "video_path",
    "action_path",
    "robot_state_path",
]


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

FIELD_LABELS = {
    "task_id": "任务 ID",
    "instruction": "任务指令",
    "scene": "场景",
    "quota": "Quota",
    "skill": "原始技能标签",
    "video_path": "视频路径",
    "action_path": "动作轨迹路径",
    "robot_state_path": "机器人状态路径",
}

VALUE_LABELS = {
    "Unknown": "未识别",
}


def write_outputs(tasks: list[TaskRecord], summary: QaSummary, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [task_to_row(task) for task in tasks]
    flagged_rows = [row for task, row in zip(tasks, rows) if task.quality_flags]
    paths = {
        "summary": out_dir / "qa_summary.json",
        "labeled_tasks": out_dir / "labeled_tasks.csv",
        "flagged_tasks": out_dir / "flagged_tasks.csv",
        "collection_plan": out_dir / "collection_plan.csv",
        "episode_manifest": out_dir / "episode_manifest.jsonl",
        "html": out_dir / "qa_report.html",
    }
    paths.update(write_review_outputs(tasks, out_dir))
    paths.update(write_delivery_outputs(tasks, summary, out_dir))
    collection_rows = [
        task_to_row(task)
        for task in sorted(tasks, key=lambda item: item.priority_score, reverse=True)
        if is_collection_ready(task)
    ]
    manifest_lines = [
        json.dumps(manifest_to_dict(task), ensure_ascii=False)
        for task in sorted(tasks, key=lambda item: item.priority_score, reverse=True)
        if is_collection_ready(task)
    ]
    write_json(paths["summary"], summary_to_dict(summary))
    write_csv(paths["labeled_tasks"], rows, CSV_FIELDS)
    write_csv(paths["flagged_tasks"], flagged_rows, CSV_FIELDS)
    write_csv(paths["collection_plan"], collection_rows, CSV_FIELDS)
    paths["episode_manifest"].write_text("\n".join(manifest_lines) + ("\n" if manifest_lines else ""), encoding="utf-8")
    paths["html"].write_text(render_html(tasks, summary), encoding="utf-8")
    paths["handoff_package"] = write_handoff_zip(out_dir, paths)
    return paths


def render_html(tasks: list[TaskRecord], summary: QaSummary) -> str:
    cards = [
        ("任务总数", summary.total_tasks),
        ("可采集任务", summary.usable_tasks),
        ("需复核任务", summary.flagged_tasks),
        ("重复任务组", summary.duplicate_groups),
    ]
    top_flags = _bar_list(summary.flag_counts, "没有发现质量问题。", FLAG_LABELS)
    top_skills = _bar_list(summary.skill_counts, "没有推断出技能标签。", VALUE_LABELS)
    coverage = _coverage_list(summary.field_coverage)
    rows = "\n".join(_task_row(task) for task in sorted(tasks, key=lambda item: item.priority_score))
    cards_html = "\n".join(
        f'<section class="metric"><span>{html.escape(label)}</span><strong>{value}</strong></section>'
        for label, value in cards
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VLA 数据质量报告</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #17202a;
      --muted: #657282;
      --line: #d7dee8;
      --paper: #f6f8fb;
      --panel: #ffffff;
      --accent: #0f766e;
      --warn: #b45309;
      --bad: #b91c1c;
      --good: #15803d;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--paper);
      color: var(--ink);
    }}
    header {{
      padding: 28px 32px 20px;
      background: #ffffff;
      border-bottom: 1px solid var(--line);
    }}
    h1 {{ margin: 0 0 8px; font-size: 28px; letter-spacing: 0; }}
    p {{ margin: 0; color: var(--muted); }}
    main {{ padding: 24px 32px 40px; max-width: 1280px; margin: 0 auto; }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(4, minmax(140px, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }}
    .metric, .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
    }}
    .metric {{ padding: 16px; }}
    .metric span {{ display: block; color: var(--muted); font-size: 13px; }}
    .metric strong {{ display: block; margin-top: 8px; font-size: 28px; }}
    .grid {{
      display: grid;
      grid-template-columns: 1.1fr 1.1fr 0.8fr;
      gap: 12px;
      margin-bottom: 18px;
    }}
    .panel {{ padding: 16px; }}
    h2 {{ margin: 0 0 12px; font-size: 16px; }}
    .bar-row {{
      display: grid;
      grid-template-columns: minmax(120px, 1fr) 3fr 48px;
      gap: 10px;
      align-items: center;
      margin: 8px 0;
      font-size: 13px;
    }}
    .bar-track {{ height: 9px; border-radius: 999px; background: #e7edf3; overflow: hidden; }}
    .bar {{ height: 100%; background: var(--accent); }}
    .empty {{ color: var(--muted); font-size: 13px; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
      table-layout: fixed;
    }}
    th, td {{
      padding: 10px 12px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
      text-align: left;
      font-size: 13px;
      word-break: break-word;
    }}
    th {{ background: #edf3f8; color: #334155; }}
    tr:last-child td {{ border-bottom: 0; }}
    .pill {{
      display: inline-block;
      margin: 0 4px 4px 0;
      padding: 3px 7px;
      border-radius: 999px;
      background: #e6f4f1;
      color: #115e59;
      font-size: 12px;
      white-space: nowrap;
    }}
    .flag {{ background: #fff1e6; color: #9a3412; }}
    .score-good {{ color: var(--good); font-weight: 700; }}
    .score-warn {{ color: var(--warn); font-weight: 700; }}
    .score-bad {{ color: var(--bad); font-weight: 700; }}
    @media (max-width: 900px) {{
      header, main {{ padding-left: 16px; padding-right: 16px; }}
      .metrics, .grid {{ grid-template-columns: 1fr; }}
      table {{ display: block; overflow-x: auto; }}
      th, td {{ min-width: 120px; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>VLA 数据质量报告</h1>
    <p>任务池质量扫描、动作原语弱标注和采集优先级排序。</p>
  </header>
  <main>
    <section class="metrics">{cards_html}</section>
    <section class="grid">
      <div class="panel"><h2>质量问题分布</h2>{top_flags}</div>
      <div class="panel"><h2>技能分布</h2>{top_skills}</div>
      <div class="panel"><h2>字段覆盖率</h2>{coverage}</div>
    </section>
    <h2>低优先级 / 需复核任务</h2>
    <table>
      <thead>
        <tr>
          <th style="width: 92px;">任务 ID</th>
          <th>任务指令</th>
          <th style="width: 160px;">场景</th>
          <th style="width: 120px;">技能</th>
          <th style="width: 190px;">质量标记</th>
          <th style="width: 88px;">优先级</th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>
  </main>
</body>
</html>
"""


def _bar_list(values: dict[str, int], empty_message: str, labels: dict[str, str]) -> str:
    if not values:
        return f'<p class="empty">{html.escape(empty_message)}</p>'
    max_value = max(values.values()) or 1
    rows = []
    for label, value in values.items():
        width = max(4, round(value / max_value * 100))
        rows.append(
            f'<div class="bar-row"><span>{html.escape(labels.get(label, label))}</span>'
            f'<div class="bar-track"><div class="bar" style="width:{width}%"></div></div>'
            f"<strong>{value}</strong></div>"
        )
    return "\n".join(rows)


def _coverage_list(values: dict[str, float]) -> str:
    if not values:
        return '<p class="empty">没有映射到已知字段。</p>'
    return "\n".join(
        f'<div class="bar-row"><span>{html.escape(FIELD_LABELS.get(label, label))}</span>'
        f'<div class="bar-track"><div class="bar" style="width:{round(value * 100)}%"></div></div>'
        f"<strong>{round(value * 100)}%</strong></div>"
        for label, value in values.items()
    )


def _task_row(task: TaskRecord) -> str:
    skills = "".join(f'<span class="pill">{html.escape(skill)}</span>' for skill in task.inferred_skills)
    flags = "".join(
        f'<span class="pill flag" title="{html.escape(FLAG_DEFINITIONS.get(flag, flag))}">{html.escape(FLAG_LABELS.get(flag, flag))}</span>'
        for flag in task.quality_flags
    )
    skills_html = skills or '<span class="empty">未识别</span>'
    flags_html = flags or '<span class="empty">通过</span>'
    score_class = "score-good" if task.priority_score >= 70 else "score-warn" if task.priority_score >= 40 else "score-bad"
    return (
        "<tr>"
        f"<td>{html.escape(task.task_id)}</td>"
        f"<td>{html.escape(task.instruction)}</td>"
        f"<td>{html.escape(task.scene)}</td>"
        f"<td>{skills_html}</td>"
        f"<td>{flags_html}</td>"
        f'<td class="{score_class}">{task.priority_score:.1f}</td>'
        "</tr>"
    )
