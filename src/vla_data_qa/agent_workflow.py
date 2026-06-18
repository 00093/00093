from __future__ import annotations

import html
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .analyzer import analyze_records, infer_field_map, summary_to_dict
from .delivery import FLAG_SEVERITY, write_handoff_zip
from .io import load_records, write_csv, write_json
from .lerobot_export import export_lerobot_bridge
from .report import write_outputs
from .review import REVIEW_LOG_FIELDS
from .schema import FieldMap, QaSummary, TaskRecord


SUGGESTION_FIELDS = REVIEW_LOG_FIELDS + [
    "risk_level",
    "human_required",
    "reason",
    "quality_flags",
    "near_duplicate_ids",
]

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}


def run_agent_workflow(
    input_path: Path,
    out_dir: Path,
    check_assets: bool = False,
    near_duplicate_threshold: float = 0.9,
    export_lerobot: bool = False,
    export_dir: Path | None = None,
    repo_id: str = "local/vla-data-qa",
    fps: int = 30,
    robot_type: str = "generic_robot",
) -> dict[str, Any]:
    """Run an auditable data-steward agent workflow around the existing QA tools."""

    out_dir.mkdir(parents=True, exist_ok=True)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    started_at = _now()
    trace: list[dict[str, Any]] = []
    plan = build_agent_plan(export_lerobot=export_lerobot)
    records: list[dict[str, Any]] = []
    field_map = FieldMap()
    tasks: list[TaskRecord] = []
    summary = QaSummary(0, 0, 0, 0, {}, {}, {})
    qa_paths: dict[str, Path] = {}
    export_paths: dict[str, Path] = {}
    suggestions: list[dict[str, Any]] = []

    records = _run_step(
        trace,
        "load-input",
        "读取任务池",
        "load_records",
        {"input_path": str(input_path)},
        lambda: load_records(input_path),
        lambda value: {"records": len(value)},
    )
    field_map = _run_step(
        trace,
        "build-context",
        "构建数据集上下文",
        "infer_field_map",
        {"records": len(records)},
        lambda: infer_field_map(records),
        lambda value: {"field_map": _field_map_to_dict(value)},
    )
    tasks, summary = _run_step(
        trace,
        "run-qa",
        "运行数据质量工具",
        "analyze_records",
        {"check_assets": check_assets, "near_duplicate_threshold": near_duplicate_threshold},
        lambda: analyze_records(
            records,
            input_path,
            check_assets=check_assets,
            near_duplicate_threshold=near_duplicate_threshold,
        ),
        lambda value: {"summary": summary_to_dict(value[1])},
    )
    qa_paths = _run_step(
        trace,
        "write-qa-outputs",
        "生成 QA 报告与交付文件",
        "write_outputs",
        {"out_dir": str(out_dir)},
        lambda: write_outputs(tasks, summary, out_dir),
        lambda value: {"files": sorted(value)},
    )
    suggestions = _run_step(
        trace,
        "plan-human-review",
        "生成 Agent 复核建议",
        "build_review_suggestions",
        {"tasks": len(tasks)},
        lambda: build_review_suggestions(tasks),
        lambda value: {"suggestions": len(value), "decisions": dict(Counter(row["decision"] for row in value))},
    )
    if export_lerobot:
        export_target = export_dir or out_dir / "lerobot_bridge"
        export_paths = _run_step(
            trace,
            "export-lerobot-bridge",
            "导出 LeRobot 元数据桥接包",
            "export_lerobot_bridge",
            {"out_dir": str(export_target), "repo_id": repo_id, "fps": fps, "robot_type": robot_type},
            lambda: export_lerobot_bridge(tasks, summary, export_target, repo_id=repo_id, fps=fps, robot_type=robot_type),
            lambda value: {"files": sorted(value)},
        )

    context = build_agent_context(records, field_map, tasks, summary, input_path)
    evaluation = build_agent_evaluation(tasks, summary, suggestions, trace)
    paths = {
        **qa_paths,
        "agent_run": out_dir / "agent_run.json",
        "agent_trace": out_dir / "agent_trace.html",
        "agent_context": out_dir / "agent_context.json",
        "agent_evaluation": out_dir / "agent_evaluation.json",
        "review_suggestions": out_dir / "review_suggestions.csv",
    }
    run_doc = build_agent_run_doc(
        run_id=run_id,
        started_at=started_at,
        input_path=input_path,
        out_dir=out_dir,
        config={
            "check_assets": check_assets,
            "near_duplicate_threshold": near_duplicate_threshold,
            "export_lerobot": export_lerobot,
            "repo_id": repo_id,
            "fps": fps,
            "robot_type": robot_type,
        },
        plan=plan,
        trace=trace,
        context=context,
        evaluation=evaluation,
        suggestions=suggestions,
        paths=paths,
        export_paths=export_paths,
        validation=[],
    )
    _write_agent_files(paths, run_doc, context, evaluation, suggestions)

    validation = validate_agent_outputs({**paths, **export_paths})
    evaluation["validation_passed"] = all(item["status"] == "ok" for item in validation)
    run_doc["validation"] = validation
    run_doc["evaluation"] = evaluation
    _write_agent_files(paths, run_doc, context, evaluation, suggestions)

    paths["handoff_package"] = write_handoff_zip(out_dir, {**paths, **export_paths})
    validation = validate_agent_outputs({**paths, **export_paths})
    evaluation["validation_passed"] = all(item["status"] == "ok" for item in validation)
    run_doc["validation"] = validation
    run_doc["evaluation"] = evaluation
    run_doc["outputs"]["handoff_package"] = str(paths["handoff_package"])
    _write_agent_files(paths, run_doc, context, evaluation, suggestions)
    paths["handoff_package"] = write_handoff_zip(out_dir, {**paths, **export_paths})

    return {
        "run_id": run_id,
        "tasks": tasks,
        "summary": summary,
        "paths": paths,
        "export_paths": export_paths,
        "trace": trace,
        "evaluation": evaluation,
        "suggestions": suggestions,
    }


def build_agent_plan(export_lerobot: bool = False) -> list[dict[str, str]]:
    plan = [
        {
            "step_id": "load-input",
            "capability": "上下文工程",
            "goal": "读取任务池，保留原始字段，为后续字段映射和审计提供上下文。",
            "tool": "load_records",
        },
        {
            "step_id": "build-context",
            "capability": "上下文工程",
            "goal": "识别任务 ID、指令、场景、quota、技能和资产路径字段。",
            "tool": "infer_field_map",
        },
        {
            "step_id": "run-qa",
            "capability": "工具调用",
            "goal": "调用规则质检工具，识别阻塞问题、重复任务、技能标签和采集优先级。",
            "tool": "analyze_records",
        },
        {
            "step_id": "write-qa-outputs",
            "capability": "结果交付",
            "goal": "生成 QA 报告、问题看板、数据集卡片和交付包基础文件。",
            "tool": "write_outputs",
        },
        {
            "step_id": "plan-human-review",
            "capability": "人机协同",
            "goal": "将高风险任务转成可人工确认的复核建议，而不是自动删除或修改。",
            "tool": "build_review_suggestions",
        },
    ]
    if export_lerobot:
        plan.append(
            {
                "step_id": "export-lerobot-bridge",
                "capability": "业务闭环",
                "goal": "导出 LeRobot 元数据桥接包，让清洗结果进入后训练数据管线。",
                "tool": "export_lerobot_bridge",
            }
        )
    plan.append(
        {
            "step_id": "validate-agent-output",
            "capability": "结果验证",
            "goal": "检查关键报告、trace、复核建议和交付包是否已经生成。",
            "tool": "validate_agent_outputs",
        }
    )
    return plan


def build_agent_context(
    records: list[dict[str, Any]],
    field_map: FieldMap,
    tasks: list[TaskRecord],
    summary: QaSummary,
    input_path: Path,
) -> dict[str, Any]:
    scene_counts = Counter(task.scene or "未填写" for task in tasks)
    quota_values = [task.quota for task in tasks if task.quota is not None]
    return {
        "input_file": str(input_path),
        "record_count": len(records),
        "field_map": _field_map_to_dict(field_map),
        "dataset_profile": {
            "top_scenes": dict(scene_counts.most_common(8)),
            "skill_counts": summary.skill_counts,
            "flag_counts": summary.flag_counts,
            "quota": {
                "min": min(quota_values) if quota_values else None,
                "max": max(quota_values) if quota_values else None,
                "total": sum(quota_values) if quota_values else 0,
            },
        },
        "project_memory": {
            "domain": "VLA / 具身智能数据治理",
            "human_in_loop_policy": "P0 阻塞项、删除、合并和资产路径修正必须人工确认。",
            "delivery_policy": "默认输出 QA 报告、复核建议、LeRobot 桥接信息和交付包。",
        },
    }


def build_review_suggestions(tasks: list[TaskRecord]) -> list[dict[str, Any]]:
    rows = []
    for task in sorted(tasks, key=lambda item: item.priority_score):
        decision, reason = suggest_decision(task)
        rows.append(
            {
                "task_id": task.task_id,
                "decision": decision,
                "corrected_instruction": task.instruction if decision in {"keep", "fix"} else "",
                "corrected_scene": task.scene if decision in {"keep", "fix"} else "",
                "corrected_skills": "|".join(task.inferred_skills) if decision in {"keep", "fix"} else "",
                "note": reason,
                "reviewer": "human_required" if decision != "keep" or task.quality_flags else "agent_precheck",
                "risk_level": task_risk_level(task),
                "human_required": "yes" if requires_human_review(task, decision) else "no",
                "reason": reason,
                "quality_flags": "|".join(task.quality_flags),
                "near_duplicate_ids": "|".join(task.near_duplicate_ids),
            }
        )
    return rows


def suggest_decision(task: TaskRecord) -> tuple[str, str]:
    flags = set(task.quality_flags)
    if "possible_test_task" in flags:
        return "drop", "疑似测试或占位任务，建议人工确认后丢弃。"
    if "duplicate_task" in flags:
        return "merge", "与其他任务完全重复，建议人工确认后合并，只保留代表任务。"
    if "near_duplicate_task" in flags:
        return "merge", "与其他任务高度相似，建议人工判断是否合并或改写。"
    if {"missing_instruction", "invalid_quota", "missing_scene"} & flags:
        return "fix", "存在 P0/P2 元数据缺口，建议补全后再进入采集计划。"
    if {"unknown_skill", "weak_instruction", "missing_episode_assets", "asset_not_found"} & flags:
        return "fix", "需要补充技能、指令细节或 episode 资产信息。"
    return "keep", "未发现阻塞问题，可保留并进入后续采集计划。"


def build_agent_evaluation(
    tasks: list[TaskRecord],
    summary: QaSummary,
    suggestions: list[dict[str, Any]],
    trace: list[dict[str, Any]],
) -> dict[str, Any]:
    total = summary.total_tasks
    p0_count = sum(1 for task in tasks if any(FLAG_SEVERITY.get(flag) == "P0" for flag in task.quality_flags))
    p1_count = sum(1 for task in tasks if any(FLAG_SEVERITY.get(flag) == "P1" for flag in task.quality_flags))
    decision_counts = Counter(row["decision"] for row in suggestions)
    human_required = sum(1 for row in suggestions if row["human_required"] == "yes")
    duration_ms = sum(item.get("duration_ms", 0.0) for item in trace)
    skill_unknown = summary.skill_counts.get("Unknown", 0)
    field_coverage_values = list(summary.field_coverage.values())
    return {
        "quality_gate_status": _quality_gate_status(p0_count, p1_count, summary.flagged_tasks),
        "total_tasks": total,
        "usable_tasks": summary.usable_tasks,
        "flagged_tasks": summary.flagged_tasks,
        "usable_rate": _rate(summary.usable_tasks, total),
        "review_load_rate": _rate(summary.flagged_tasks, total),
        "skill_coverage_rate": _rate(total - skill_unknown, total),
        "average_field_coverage": sum(field_coverage_values) / len(field_coverage_values) if field_coverage_values else 0.0,
        "p0_blockers": p0_count,
        "p1_review_items": p1_count,
        "duplicate_groups": summary.duplicate_groups,
        "suggestion_counts": dict(decision_counts),
        "human_required_tasks": human_required,
        "tool_steps": len(trace),
        "tool_success_rate": _rate(sum(1 for item in trace if item["status"] == "success"), len(trace)),
        "total_tool_duration_ms": round(duration_ms, 2),
        "validation_passed": False,
    }


def build_agent_run_doc(
    run_id: str,
    started_at: str,
    input_path: Path,
    out_dir: Path,
    config: dict[str, Any],
    plan: list[dict[str, str]],
    trace: list[dict[str, Any]],
    context: dict[str, Any],
    evaluation: dict[str, Any],
    suggestions: list[dict[str, Any]],
    paths: dict[str, Path],
    export_paths: dict[str, Path],
    validation: list[dict[str, str]],
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "agent_name": "VLA Data Steward Agent",
        "agent_role": "面向具身智能任务池的数据治理 Agent，负责规划质检、调用工具、生成复核建议并验证交付结果。",
        "started_at": started_at,
        "input_path": str(input_path),
        "out_dir": str(out_dir),
        "config": config,
        "plan": plan,
        "tool_trace": trace,
        "context": context,
        "evaluation": evaluation,
        "human_gates": build_human_gates(suggestions),
        "outputs": {name: str(path) for name, path in paths.items()},
        "export_outputs": {name: str(path) for name, path in export_paths.items()},
        "validation": validation,
    }


def build_human_gates(suggestions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    gates = []
    for row in suggestions:
        if row["human_required"] == "yes":
            gates.append(
                {
                    "task_id": row["task_id"],
                    "decision": row["decision"],
                    "risk_level": row["risk_level"],
                    "reason": row["reason"],
                    "required_confirmation": "人工确认后才能应用删除、合并或关键字段修正。",
                }
            )
    return gates[:80]


def validate_agent_outputs(paths: dict[str, Path]) -> list[dict[str, str]]:
    validation = []
    for name, path in sorted(paths.items()):
        if path.exists() and path.is_file() and path.stat().st_size > 0:
            validation.append({"name": name, "path": str(path), "status": "ok"})
        else:
            validation.append({"name": name, "path": str(path), "status": "missing"})
    return validation


def render_agent_trace_html(run_doc: dict[str, Any], suggestions: list[dict[str, Any]]) -> str:
    evaluation = run_doc["evaluation"]
    cards = [
        ("质量门禁", evaluation["quality_gate_status"]),
        ("可采集率", f"{evaluation['usable_rate']:.1%}"),
        ("需人工确认", evaluation["human_required_tasks"]),
        ("工具成功率", f"{evaluation['tool_success_rate']:.1%}"),
    ]
    card_html = "\n".join(
        f'<section class="metric"><span>{html.escape(label)}</span><strong>{html.escape(str(value))}</strong></section>'
        for label, value in cards
    )
    plan_html = "\n".join(
        f"<tr><td>{html.escape(item['step_id'])}</td><td>{html.escape(item['capability'])}</td>"
        f"<td>{html.escape(item['goal'])}</td><td><code>{html.escape(item['tool'])}</code></td></tr>"
        for item in run_doc["plan"]
    )
    trace_html = "\n".join(
        f"<tr><td>{html.escape(item['step_id'])}</td><td>{html.escape(item['title'])}</td>"
        f"<td>{html.escape(item['tool'])}</td><td>{html.escape(item['status'])}</td>"
        f"<td>{item['duration_ms']:.1f}</td><td>{html.escape(_short_json(item.get('output', {})))}</td></tr>"
        for item in run_doc["tool_trace"]
    )
    suggestion_html = "\n".join(
        f"<tr><td>{html.escape(row['task_id'])}</td><td>{html.escape(row['decision'])}</td>"
        f"<td>{html.escape(row['risk_level'])}</td><td>{html.escape(row['quality_flags'])}</td>"
        f"<td>{html.escape(row['reason'])}</td></tr>"
        for row in suggestions[:80]
    )
    validation_html = "\n".join(
        f"<tr><td>{html.escape(item['name'])}</td><td>{html.escape(item['status'])}</td>"
        f"<td><code>{html.escape(item['path'])}</code></td></tr>"
        for item in run_doc["validation"]
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VLA Data Steward Agent Trace</title>
  <style>
    :root {{
      --ink: #17202a;
      --muted: #667085;
      --line: #d7dee8;
      --paper: #f6f8fb;
      --panel: #ffffff;
      --accent: #0f766e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    header {{
      padding: 28px 32px 18px;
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
    .metric strong {{ display: block; margin-top: 7px; font-size: 24px; }}
    .panel {{ padding: 16px; margin-bottom: 14px; }}
    h2 {{ margin: 0 0 10px; font-size: 17px; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      table-layout: fixed;
      border: 1px solid var(--line);
      background: #fff;
      border-radius: 8px;
      overflow: hidden;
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
    code {{ color: #0f766e; }}
    @media (max-width: 900px) {{
      header, main {{ padding-left: 16px; padding-right: 16px; }}
      .metrics {{ grid-template-columns: 1fr 1fr; }}
      table {{ display: block; overflow-x: auto; }}
      th, td {{ min-width: 120px; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>VLA Data Steward Agent Trace</h1>
    <p>Run ID：{html.escape(run_doc['run_id'])}。记录 Agent 的计划、工具调用、人在环建议和结果验证。</p>
  </header>
  <main>
    <section class="metrics">{card_html}</section>
    <section class="panel">
      <h2>Agent 计划</h2>
      <table><thead><tr><th>步骤</th><th>能力</th><th>目标</th><th>工具</th></tr></thead><tbody>{plan_html}</tbody></table>
    </section>
    <section class="panel">
      <h2>工具调用 Trace</h2>
      <table><thead><tr><th>步骤</th><th>动作</th><th>工具</th><th>状态</th><th>耗时 ms</th><th>输出摘要</th></tr></thead><tbody>{trace_html}</tbody></table>
    </section>
    <section class="panel">
      <h2>人在环复核建议</h2>
      <table><thead><tr><th>任务 ID</th><th>建议</th><th>风险</th><th>质量标记</th><th>原因</th></tr></thead><tbody>{suggestion_html}</tbody></table>
    </section>
    <section class="panel">
      <h2>结果验证</h2>
      <table><thead><tr><th>输出</th><th>状态</th><th>路径</th></tr></thead><tbody>{validation_html}</tbody></table>
    </section>
  </main>
</body>
</html>
"""


def _write_agent_files(
    paths: dict[str, Path],
    run_doc: dict[str, Any],
    context: dict[str, Any],
    evaluation: dict[str, Any],
    suggestions: list[dict[str, Any]],
) -> None:
    write_json(paths["agent_run"], run_doc)
    write_json(paths["agent_context"], context)
    write_json(paths["agent_evaluation"], evaluation)
    write_csv(paths["review_suggestions"], suggestions, SUGGESTION_FIELDS)
    paths["agent_trace"].write_text(render_agent_trace_html(run_doc, suggestions), encoding="utf-8")


def _run_step(
    trace: list[dict[str, Any]],
    step_id: str,
    title: str,
    tool: str,
    input_summary: dict[str, Any],
    action: Callable[[], Any],
    output_summary: Callable[[Any], dict[str, Any]],
) -> Any:
    started_at = _now()
    start = time.perf_counter()
    try:
        value = action()
        status = "success"
        output = output_summary(value)
        error = ""
    except Exception as exc:
        value = None
        status = "failed"
        output = {}
        error = str(exc)
    ended_at = _now()
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    trace.append(
        {
            "step_id": step_id,
            "title": title,
            "tool": tool,
            "status": status,
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_ms": duration_ms,
            "input": input_summary,
            "output": output,
            "error": error,
            "recovery": "失败时停止本次运行，保留已完成 trace；用户可修正输入后重跑。" if status == "failed" else "",
        }
    )
    if status == "failed":
        raise RuntimeError(f"{title} failed: {error}")
    return value


def task_risk_level(task: TaskRecord) -> str:
    if not task.quality_flags:
        return "P3"
    return min((FLAG_SEVERITY.get(flag, "P3") for flag in task.quality_flags), key=lambda item: SEVERITY_ORDER[item])


def requires_human_review(task: TaskRecord, decision: str) -> bool:
    return task_risk_level(task) in {"P0", "P1"} or decision in {"drop", "merge", "fix"}


def _quality_gate_status(p0_count: int, p1_count: int, flagged_tasks: int) -> str:
    if p0_count:
        return "blocked_by_p0"
    if p1_count:
        return "review_required"
    if flagged_tasks:
        return "minor_review_required"
    return "ready"


def _field_map_to_dict(field_map: FieldMap) -> dict[str, str | None]:
    return dict(field_map.__dict__)


def _rate(part: int, whole: int) -> float:
    return part / whole if whole else 0.0


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _short_json(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 220 else text[:217] + "..."
