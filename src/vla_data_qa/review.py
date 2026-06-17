from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .analyzer import analyze_records, infer_field_map, summary_to_dict
from .io import load_csv, write_csv, write_json
from .schema import TaskRecord


REVIEW_LOG_FIELDS = [
    "task_id",
    "decision",
    "corrected_instruction",
    "corrected_scene",
    "corrected_skills",
    "note",
    "reviewer",
]

REVIEW_AUDIT_FIELDS = [
    "task_id",
    "decision",
    "before_instruction",
    "after_instruction",
    "before_scene",
    "after_scene",
    "before_skill",
    "after_skill",
    "note",
    "reviewer",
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


def write_review_outputs(tasks: list[TaskRecord], out_dir: Path) -> dict[str, Path]:
    paths = {
        "review_queue": out_dir / "review_queue.html",
        "review_log_template": out_dir / "review_log_template.csv",
    }
    paths["review_queue"].write_text(render_review_html(tasks), encoding="utf-8")
    write_csv(paths["review_log_template"], [], REVIEW_LOG_FIELDS)
    return paths


def apply_review_file(
    task_path: Path,
    review_log_path: Path,
    out_dir: Path,
    check_assets: bool = False,
    near_duplicate_threshold: float = 0.9,
) -> dict[str, Path]:
    records = load_csv_or_records(task_path)
    review_rows = load_csv(review_log_path)
    cleaned_records, audit_rows, removed_rows = apply_review_records(records, review_rows)
    original_tasks, original_summary = analyze_records(
        records,
        task_path,
        check_assets=check_assets,
        near_duplicate_threshold=near_duplicate_threshold,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "cleaned_tasks": out_dir / "cleaned_tasks.csv",
        "removed_tasks": out_dir / "removed_tasks.csv",
        "review_audit": out_dir / "review_audit.csv",
        "review_summary": out_dir / "review_summary.json",
        "review_compare": out_dir / "review_compare.html",
    }
    fieldnames = _fieldnames_for_records(cleaned_records, records)
    write_csv(paths["cleaned_tasks"], cleaned_records, fieldnames)
    write_csv(paths["removed_tasks"], removed_rows, fieldnames)
    write_csv(paths["review_audit"], audit_rows, REVIEW_AUDIT_FIELDS)

    from .report import write_outputs

    tasks, summary = analyze_records(
        cleaned_records,
        paths["cleaned_tasks"],
        check_assets=check_assets,
        near_duplicate_threshold=near_duplicate_threshold,
    )
    review_summary = build_review_summary(records, cleaned_records, removed_rows, audit_rows, original_summary, summary)
    write_json(paths["review_summary"], review_summary)
    paths["review_compare"].write_text(render_review_compare_html(review_summary, audit_rows), encoding="utf-8")
    paths.update(write_outputs(tasks, summary, out_dir / "qa_after_review"))
    from .delivery import write_handoff_zip

    paths["handoff_package"] = write_handoff_zip(out_dir, paths)
    return paths


def load_csv_or_records(path: Path) -> list[dict[str, Any]]:
    from .io import load_records

    return load_records(path)


def apply_review_records(
    records: list[dict[str, Any]],
    review_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    field_map = infer_field_map(records)
    task_id_field = field_map.task_id or "task_id"
    instruction_field = field_map.instruction or "instruction"
    scene_field = field_map.scene or "scene"
    skill_field = field_map.skill or "skill"

    reviews = _review_index(review_rows)
    cleaned: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []

    for index, record in enumerate(records, start=1):
        task_id = _read(record, task_id_field) or f"task-{index:04d}"
        review = reviews.get(task_id)
        if review is None:
            cleaned.append(dict(record))
            continue

        decision = _normalize_decision(review.get("decision", "keep"))
        before_instruction = _read(record, instruction_field)
        before_scene = _read(record, scene_field)
        before_skill = _read(record, skill_field)
        updated = dict(record)
        updated.setdefault(task_id_field, task_id)

        after_instruction = before_instruction
        after_scene = before_scene
        after_skill = before_skill
        if decision in {"keep", "fix"}:
            after_instruction = _review_value(review, "corrected_instruction", before_instruction)
            after_scene = _review_value(review, "corrected_scene", before_scene)
            after_skill = _review_value(review, "corrected_skills", before_skill)
            updated[instruction_field] = after_instruction
            updated[scene_field] = after_scene
            updated[skill_field] = after_skill
            cleaned.append(updated)
        elif decision in {"drop", "merge"}:
            removed.append(updated)

        audit.append(
            {
                "task_id": task_id,
                "decision": decision,
                "before_instruction": before_instruction,
                "after_instruction": after_instruction,
                "before_scene": before_scene,
                "after_scene": after_scene,
                "before_skill": before_skill,
                "after_skill": after_skill,
                "note": _read(review, "note"),
                "reviewer": _read(review, "reviewer"),
            }
        )

    return cleaned, audit, removed


def build_review_summary(
    original_records: list[dict[str, Any]],
    cleaned_records: list[dict[str, Any]],
    removed_rows: list[dict[str, Any]],
    audit_rows: list[dict[str, Any]],
    before_summary: Any,
    after_summary: Any,
) -> dict[str, Any]:
    before = summary_to_dict(before_summary)
    after = summary_to_dict(after_summary)
    decisions = Counter(row.get("decision", "keep") or "keep" for row in audit_rows)
    usable_before = int(before.get("usable_tasks", 0) or 0)
    usable_after = int(after.get("usable_tasks", 0) or 0)
    flagged_before = int(before.get("flagged_tasks", 0) or 0)
    flagged_after = int(after.get("flagged_tasks", 0) or 0)
    return {
        "original_task_count": len(original_records),
        "cleaned_task_count": len(cleaned_records),
        "removed_task_count": len(removed_rows),
        "reviewed_task_count": len(audit_rows),
        "decision_counts": dict(decisions),
        "before": before,
        "after": after,
        "deltas": {
            "usable_tasks": usable_after - usable_before,
            "flagged_tasks": flagged_after - flagged_before,
            "duplicate_groups": int(after.get("duplicate_groups", 0) or 0) - int(before.get("duplicate_groups", 0) or 0),
            "usable_rate": _rate(usable_after, len(cleaned_records)) - _rate(usable_before, len(original_records)),
        },
    }


def render_review_compare_html(summary: dict[str, Any], audit_rows: list[dict[str, Any]]) -> str:
    before = summary["before"]
    after = summary["after"]
    deltas = summary["deltas"]
    decision_counts = summary["decision_counts"]
    cards = [
        ("原始任务数", summary["original_task_count"]),
        ("清洗后任务数", summary["cleaned_task_count"]),
        ("移除任务数", summary["removed_task_count"]),
        ("已复核任务数", summary["reviewed_task_count"]),
    ]
    metric_rows = [
        ("可采集任务", before["usable_tasks"], after["usable_tasks"], deltas["usable_tasks"]),
        ("需复核任务", before["flagged_tasks"], after["flagged_tasks"], deltas["flagged_tasks"]),
        ("重复任务组", before["duplicate_groups"], after["duplicate_groups"], deltas["duplicate_groups"]),
    ]
    decision_html = _bar_list(decision_counts, {"keep": "保留", "fix": "修正", "drop": "丢弃", "merge": "合并重复"})
    flag_html = _flag_compare(before.get("flag_counts", {}), after.get("flag_counts", {}))
    audit_html = "\n".join(_audit_row(row) for row in audit_rows[:80])
    cards_html = "\n".join(
        f'<section class="metric"><span>{html.escape(label)}</span><strong>{value}</strong></section>'
        for label, value in cards
    )
    metric_html = "\n".join(_metric_row(label, before_value, after_value, delta) for label, before_value, after_value, delta in metric_rows)
    usable_rate_before = _rate(before["usable_tasks"], summary["original_task_count"])
    usable_rate_after = _rate(after["usable_tasks"], summary["cleaned_task_count"])
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VLA 复核前后对比报告</title>
  <style>
    :root {{
      --ink: #17202a;
      --muted: #667085;
      --line: #d7dee8;
      --paper: #f6f8fb;
      --panel: #ffffff;
      --accent: #0f766e;
      --good: #15803d;
      --bad: #b91c1c;
      --warn: #b45309;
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
    main {{ max-width: 1280px; margin: 0 auto; padding: 22px 32px 42px; }}
    .metrics {{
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
    .metric strong {{ display: block; margin-top: 7px; font-size: 28px; }}
    .grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      margin-bottom: 16px;
    }}
    .panel {{ padding: 16px; }}
    h2 {{ margin: 0 0 12px; font-size: 16px; }}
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
    .delta-good {{ color: var(--good); font-weight: 700; }}
    .delta-bad {{ color: var(--bad); font-weight: 700; }}
    .delta-neutral {{ color: var(--muted); font-weight: 700; }}
    .bar-row {{
      display: grid;
      grid-template-columns: minmax(90px, 1fr) 3fr 48px;
      gap: 10px;
      align-items: center;
      margin: 8px 0;
      font-size: 13px;
    }}
    .bar-track {{ height: 9px; border-radius: 999px; background: #e7edf3; overflow: hidden; }}
    .bar {{ height: 100%; background: var(--accent); }}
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
    <h1>VLA 复核前后对比报告</h1>
    <p>人工复核让可采集率从 {usable_rate_before:.1%} 变为 {usable_rate_after:.1%}，可采集任务变化 {deltas["usable_tasks"]:+d} 条。</p>
  </header>
  <main>
    <section class="metrics">{cards_html}</section>
    <section class="grid">
      <div class="panel">
        <h2>核心指标变化</h2>
        <table>
          <thead><tr><th>指标</th><th>复核前</th><th>复核后</th><th>变化</th></tr></thead>
          <tbody>{metric_html}</tbody>
        </table>
      </div>
      <div class="panel">
        <h2>人工决策分布</h2>
        {decision_html}
      </div>
    </section>
    <section class="panel">
      <h2>质量问题变化</h2>
      <table>
        <thead><tr><th>质量问题</th><th>复核前</th><th>复核后</th><th>变化</th></tr></thead>
        <tbody>{flag_html}</tbody>
      </table>
    </section>
    <section class="panel" style="margin-top: 16px;">
      <h2>复核审计预览</h2>
      <table>
        <thead><tr><th style="width: 90px;">任务 ID</th><th style="width: 90px;">决策</th><th>修改前</th><th>修改后</th><th>备注</th></tr></thead>
        <tbody>{audit_html}</tbody>
      </table>
    </section>
  </main>
</body>
</html>
"""


def _review_index(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        task_id = _read(row, "task_id")
        if task_id:
            indexed[task_id] = row
    return indexed


def _normalize_decision(value: str) -> str:
    decision = (value or "keep").strip().lower()
    return decision if decision in {"keep", "fix", "drop", "merge"} else "keep"


def _review_value(row: dict[str, Any], key: str, fallback: str) -> str:
    value = _read(row, key)
    return value if value else fallback


def _fieldnames_for_records(records: list[dict[str, Any]], fallback_records: list[dict[str, Any]]) -> list[str]:
    fields: list[str] = []
    for record in records or fallback_records:
        for key in record:
            if key not in fields:
                fields.append(key)
    for required in ("task_id", "instruction", "scene", "quota", "skill", "video_path", "action_path", "robot_state_path"):
        if required not in fields:
            fields.append(required)
    return fields


def _read(row: dict[str, Any], key: str) -> str:
    value = row.get(key, "")
    if value is None:
        return ""
    return str(value).strip()


def _rate(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _metric_row(label: str, before: int, after: int, delta: int) -> str:
    if delta > 0:
        css = "delta-good" if label == "可采集任务" else "delta-bad"
    elif delta < 0:
        css = "delta-bad" if label == "可采集任务" else "delta-good"
    else:
        css = "delta-neutral"
    return (
        "<tr>"
        f"<td>{html.escape(label)}</td>"
        f"<td>{before}</td>"
        f"<td>{after}</td>"
        f'<td class="{css}">{delta:+d}</td>'
        "</tr>"
    )


def _bar_list(values: dict[str, int], labels: dict[str, str]) -> str:
    if not values:
        return "<p>暂无人工决策。</p>"
    max_value = max(values.values()) or 1
    rows = []
    for key, value in values.items():
        width = max(4, round(value / max_value * 100))
        rows.append(
            f'<div class="bar-row"><span>{html.escape(labels.get(key, key))}</span>'
            f'<div class="bar-track"><div class="bar" style="width:{width}%"></div></div>'
            f"<strong>{value}</strong></div>"
        )
    return "\n".join(rows)


def _flag_compare(before: dict[str, int], after: dict[str, int]) -> str:
    keys = sorted(set(before) | set(after))
    if not keys:
        return '<tr><td colspan="4">复核前后都没有质量问题。</td></tr>'
    rows = []
    for key in keys:
        before_value = int(before.get(key, 0))
        after_value = int(after.get(key, 0))
        delta = after_value - before_value
        css = "delta-good" if delta < 0 else "delta-bad" if delta > 0 else "delta-neutral"
        rows.append(
            "<tr>"
            f"<td>{html.escape(FLAG_LABELS.get(key, key))}</td>"
            f"<td>{before_value}</td>"
            f"<td>{after_value}</td>"
            f'<td class="{css}">{delta:+d}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def _audit_row(row: dict[str, Any]) -> str:
    before_text = f"{_read(row, 'before_instruction')} / {_read(row, 'before_scene')} / {_read(row, 'before_skill')}"
    after_text = f"{_read(row, 'after_instruction')} / {_read(row, 'after_scene')} / {_read(row, 'after_skill')}"
    return (
        "<tr>"
        f"<td>{html.escape(_read(row, 'task_id'))}</td>"
        f"<td>{html.escape(_read(row, 'decision'))}</td>"
        f"<td>{html.escape(before_text)}</td>"
        f"<td>{html.escape(after_text)}</td>"
        f"<td>{html.escape(_read(row, 'note'))}</td>"
        "</tr>"
    )


def render_review_html(tasks: list[TaskRecord]) -> str:
    flagged = [task for task in sorted(tasks, key=lambda item: item.priority_score) if task.quality_flags]
    rows = "\n".join(_task_card(task) for task in flagged)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VLA 任务复核队列</title>
  <style>
    :root {{
      --ink: #17202a;
      --muted: #667085;
      --line: #d7dee8;
      --paper: #f6f8fb;
      --panel: #ffffff;
      --accent: #0f766e;
      --warn-bg: #fff7ed;
      --warn: #9a3412;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    header {{
      padding: 24px 32px;
      background: #fff;
      border-bottom: 1px solid var(--line);
    }}
    h1 {{ margin: 0 0 6px; font-size: 26px; letter-spacing: 0; }}
    p {{ margin: 0; color: var(--muted); }}
    main {{ max-width: 1120px; margin: 0 auto; padding: 20px 32px 40px; }}
    .toolbar {{
      display: flex;
      gap: 10px;
      align-items: center;
      margin-bottom: 14px;
    }}
    input, select, textarea {{
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 8px 10px;
      background: #fff;
      color: var(--ink);
      font: inherit;
    }}
    input {{ flex: 1; min-width: 180px; }}
    button {{
      border: 1px solid #0d5f59;
      border-radius: 6px;
      padding: 8px 12px;
      background: var(--accent);
      color: #fff;
      font: inherit;
      cursor: pointer;
    }}
    .task {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      margin-bottom: 12px;
      padding: 14px;
    }}
    .task header {{
      display: flex;
      gap: 12px;
      justify-content: space-between;
      align-items: flex-start;
      padding: 0 0 10px;
      border-bottom: 0;
    }}
    .title {{ font-weight: 700; }}
    .meta {{ color: var(--muted); font-size: 13px; }}
    .pill {{
      display: inline-block;
      margin: 4px 4px 0 0;
      padding: 3px 7px;
      border-radius: 999px;
      background: #e6f4f1;
      color: #115e59;
      font-size: 12px;
    }}
    .flag {{ background: var(--warn-bg); color: var(--warn); }}
    .review {{
      display: grid;
      grid-template-columns: 150px 1fr 1fr;
      gap: 8px;
      margin-top: 12px;
    }}
    textarea {{ min-height: 38px; resize: vertical; }}
    @media (max-width: 800px) {{
      header, main {{ padding-left: 16px; padding-right: 16px; }}
      .toolbar, .review {{ display: grid; grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>VLA 任务复核队列</h1>
    <p>逐条确认质量标记，修正任务指令、场景和技能标签，然后导出人工复核日志。</p>
  </header>
  <main>
    <section class="toolbar">
      <input id="filter" type="search" placeholder="按任务 ID、指令、场景或质量标记筛选">
      <button id="download">导出复核日志 CSV</button>
    </section>
    <section id="tasks">{rows or '<p>当前没有需要复核的任务。</p>'}</section>
  </main>
  <script>
    const filter = document.getElementById('filter');
    const tasks = Array.from(document.querySelectorAll('.task'));
    filter.addEventListener('input', () => {{
      const keyword = filter.value.trim().toLowerCase();
      tasks.forEach((task) => {{
        task.style.display = task.dataset.search.includes(keyword) ? '' : 'none';
      }});
    }});

    document.getElementById('download').addEventListener('click', () => {{
      const rows = [['task_id','decision','corrected_instruction','corrected_scene','corrected_skills','note','reviewer']];
      tasks.forEach((task) => {{
        rows.push([
          task.dataset.taskId,
          task.querySelector('[data-field="decision"]').value,
          task.querySelector('[data-field="instruction"]').value,
          task.querySelector('[data-field="scene"]').value,
          task.querySelector('[data-field="skills"]').value,
          task.querySelector('[data-field="note"]').value,
          task.querySelector('[data-field="reviewer"]').value,
        ]);
      }});
      const csv = rows.map((row) => row.map(csvCell).join(',')).join('\\n');
      const blob = new Blob([csv], {{ type: 'text/csv;charset=utf-8' }});
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'review_log.csv';
      link.click();
      URL.revokeObjectURL(url);
    }});

    function csvCell(value) {{
      const text = String(value ?? '');
      return '"' + text.replaceAll('"', '""') + '"';
    }}
  </script>
</body>
</html>
"""


def _task_card(task: TaskRecord) -> str:
    flags = "".join(f'<span class="pill flag">{html.escape(FLAG_LABELS.get(flag, flag))}</span>' for flag in task.quality_flags)
    skills = "|".join(task.inferred_skills)
    search = " ".join([task.task_id, task.instruction, task.scene, " ".join(task.quality_flags), skills]).lower()
    asset_text = "；".join(task.asset_issues) if task.asset_issues else "无"
    near_text = "，".join(task.near_duplicate_ids) if task.near_duplicate_ids else "无"
    return f"""<article class="task" data-task-id="{html.escape(task.task_id)}" data-search="{html.escape(search)}">
  <header>
    <div>
      <div class="title">{html.escape(task.task_id)}：{html.escape(task.instruction or "空指令")}</div>
      <div class="meta">场景：{html.escape(task.scene or "空场景")} ｜ 优先级：{task.priority_score:.1f} ｜ 近重复：{html.escape(near_text)} ｜ 资产问题：{html.escape(asset_text)}</div>
      <div>{flags}</div>
    </div>
  </header>
  <section class="review">
    <select data-field="decision">
      <option value="keep">保留</option>
      <option value="fix">修正</option>
      <option value="drop">丢弃</option>
      <option value="merge">合并重复</option>
    </select>
    <textarea data-field="instruction" placeholder="修正后的任务指令">{html.escape(task.instruction)}</textarea>
    <textarea data-field="scene" placeholder="修正后的场景">{html.escape(task.scene)}</textarea>
    <input data-field="skills" value="{html.escape(skills)}" placeholder="修正后的技能标签，用 | 分隔">
    <input data-field="reviewer" placeholder="审核人">
    <textarea data-field="note" placeholder="备注"></textarea>
  </section>
</article>"""
