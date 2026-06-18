from __future__ import annotations

import argparse
from pathlib import Path

from .agent_workflow import run_agent_workflow
from .analyzer import analyze_records
from .io import load_records
from .lerobot_export import export_lerobot_bridge
from .report import write_outputs
from .review import apply_review_file
from .web import serve


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="vla-data-qa",
        description="分析 VLA 任务池或 episode manifest 中的数据质量问题。",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze_parser = subparsers.add_parser("analyze", help="对 CSV/JSON/JSONL 任务池运行数据质检。")
    analyze_parser.add_argument("input", type=Path, help="输入文件路径，支持 CSV、JSON 或 JSONL。")
    analyze_parser.add_argument("--out", type=Path, default=Path("reports/latest"), help="输出目录。")
    analyze_parser.add_argument("--check-assets", action="store_true", help="检查视频、动作轨迹和机器人状态路径是否真实存在。")
    analyze_parser.add_argument(
        "--near-duplicate-threshold",
        type=float,
        default=0.9,
        help="近重复任务阈值，0-1 之间，越高越严格。默认 0.9。",
    )

    lerobot_parser = subparsers.add_parser("export-lerobot", help="导出 LeRobot v3 风格的元数据桥接包。")
    lerobot_parser.add_argument("input", type=Path, help="输入文件路径，支持 CSV、JSON 或 JSONL。")
    lerobot_parser.add_argument("--out", type=Path, default=Path("exports/lerobot_bridge"), help="输出目录。")
    lerobot_parser.add_argument("--repo-id", default="local/vla-data-qa", help="目标 LeRobot/Hugging Face repo_id。")
    lerobot_parser.add_argument("--fps", type=int, default=30, help="数据采集帧率。")
    lerobot_parser.add_argument("--robot-type", default="generic_robot", help="机器人类型标识。")
    lerobot_parser.add_argument("--check-assets", action="store_true", help="导出前检查资产路径是否存在。")
    lerobot_parser.add_argument(
        "--near-duplicate-threshold",
        type=float,
        default=0.9,
        help="近重复任务阈值，0-1 之间，越高越严格。默认 0.9。",
    )

    serve_parser = subparsers.add_parser("serve", help="启动本地网页工作台。")
    serve_parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1。")
    serve_parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765。")

    apply_parser = subparsers.add_parser("apply-review", help="应用人工复核日志，生成清洗后的任务池和复核后 QA 报告。")
    apply_parser.add_argument("input", type=Path, help="原始任务池路径，支持 CSV、JSON 或 JSONL。")
    apply_parser.add_argument("review_log", type=Path, help="人工复核日志 CSV。")
    apply_parser.add_argument("--out", type=Path, default=Path("reports/review_applied"), help="输出目录。")
    apply_parser.add_argument("--check-assets", action="store_true", help="复核后重新 QA 时检查资产路径是否存在。")
    apply_parser.add_argument(
        "--near-duplicate-threshold",
        type=float,
        default=0.9,
        help="复核后重新 QA 的近重复任务阈值。默认 0.9。",
    )

    agent_parser = subparsers.add_parser("agent-run", help="运行 Agent 驱动的数据治理工作流。")
    agent_parser.add_argument("input", type=Path, help="输入文件路径，支持 CSV、JSON 或 JSONL。")
    agent_parser.add_argument("--out", type=Path, default=Path("reports/agent_run"), help="输出目录。")
    agent_parser.add_argument("--check-assets", action="store_true", help="检查视频、动作轨迹和机器人状态路径是否真实存在。")
    agent_parser.add_argument(
        "--near-duplicate-threshold",
        type=float,
        default=0.9,
        help="近重复任务阈值，0-1 之间，越高越严格。默认 0.9。",
    )
    agent_parser.add_argument("--export-lerobot", action="store_true", help="同步导出 LeRobot v3 风格元数据桥接包。")
    agent_parser.add_argument("--repo-id", default="local/vla-data-qa", help="目标 LeRobot/Hugging Face repo_id。")
    agent_parser.add_argument("--fps", type=int, default=30, help="数据采集帧率。")
    agent_parser.add_argument("--robot-type", default="generic_robot", help="机器人类型标识。")

    args = parser.parse_args(argv)
    if args.command == "analyze":
        records = load_records(args.input)
        tasks, summary = analyze_records(
            records,
            args.input,
            check_assets=args.check_assets,
            near_duplicate_threshold=args.near_duplicate_threshold,
        )
        paths = write_outputs(tasks, summary, args.out)
        print(f"已分析任务数：{summary.total_tasks}")
        print(f"可进入采集计划：{summary.usable_tasks} | 需要复核：{summary.flagged_tasks}")
        print(f"采集计划：{paths['collection_plan']}")
        print(f"Episode manifest：{paths['episode_manifest']}")
        print(f"复核页面：{paths['review_queue']}")
        print(f"问题看板：{paths['issue_board']}")
        print(f"数据集卡片：{paths['dataset_card']}")
        print(f"交付包：{paths['handoff_package']}")
        print(f"HTML 报告：{paths['html']}")
    elif args.command == "export-lerobot":
        records = load_records(args.input)
        tasks, summary = analyze_records(
            records,
            args.input,
            check_assets=args.check_assets,
            near_duplicate_threshold=args.near_duplicate_threshold,
        )
        paths = export_lerobot_bridge(
            tasks,
            summary,
            args.out,
            repo_id=args.repo_id,
            fps=args.fps,
            robot_type=args.robot_type,
        )
        print(f"已导出 LeRobot 元数据桥接包：{args.out}")
        print(f"数据集信息：{paths['info']}")
        print(f"任务映射：{paths['tasks']}")
        print(f"Episode 元数据：{paths['episodes']}")
        print(f"桥接 manifest：{paths['bridge_manifest']}")
    elif args.command == "serve":
        serve(args.host, args.port)
    elif args.command == "apply-review":
        paths = apply_review_file(
            args.input,
            args.review_log,
            args.out,
            check_assets=args.check_assets,
            near_duplicate_threshold=args.near_duplicate_threshold,
        )
        print(f"已应用复核日志：{args.review_log}")
        print(f"清洗后任务池：{paths['cleaned_tasks']}")
        print(f"移除任务表：{paths['removed_tasks']}")
        print(f"复核审计表：{paths['review_audit']}")
        print(f"复核对比报告：{paths['review_compare']}")
        print(f"交付包：{paths['handoff_package']}")
        print(f"复核后 QA 报告：{paths['html']}")
    elif args.command == "agent-run":
        result = run_agent_workflow(
            args.input,
            args.out,
            check_assets=args.check_assets,
            near_duplicate_threshold=args.near_duplicate_threshold,
            export_lerobot=args.export_lerobot,
            export_dir=args.out / "lerobot_bridge",
            repo_id=args.repo_id,
            fps=args.fps,
            robot_type=args.robot_type,
        )
        paths = result["paths"]
        summary = result["summary"]
        evaluation = result["evaluation"]
        print(f"Agent Run ID：{result['run_id']}")
        print(f"质量门禁：{evaluation['quality_gate_status']}")
        print(f"已分析任务数：{summary.total_tasks}")
        print(f"可进入采集计划：{summary.usable_tasks} | 需要复核：{summary.flagged_tasks}")
        print(f"Agent Trace：{paths['agent_trace']}")
        print(f"Agent Run JSON：{paths['agent_run']}")
        print(f"复核建议：{paths['review_suggestions']}")
        print(f"评估指标：{paths['agent_evaluation']}")
        print(f"交付包：{paths['handoff_package']}")
