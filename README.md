# VLA Data QA

一个面向 VLA 任务池和 episode manifest 的 Agent 驱动数据治理系统。

它解决的是具身智能预训练/后训练前最容易混乱的一步：任务池字段不统一、中文指令难以映射动作原语、采集配额和数据资产缺少统一质检。

它不是简单的“调用模型 + Prompt”Demo，而是围绕 VLA 数据采集前审核场景构建的完整工作流：

```text
上传任务池 → Agent 制定计划 → 调用 QA 工具 → 生成复核建议 → 人工确认 → 应用复核日志 → 重新评估 → 导出交付包 / LeRobot 元数据桥接包
```

当前版本可以做这些事：

- 从 CSV、JSON、JSONL 读取任务池
- 自动识别常见字段名，包括中文字段
- 根据中文/英文任务描述弱监督推断动作原语
- 检测空指令、空场景、无效 quota、重复任务、测试占位任务、弱描述、episode 资产缺失
- 可选检查视频、动作轨迹、机器人状态文件是否真实存在
- 基于文本相似度标出疑似近重复任务
- 导出带标签任务表、待复核任务表、JSON 汇总和本地 HTML 报告
- 导出按优先级排序的采集计划和 JSONL episode manifest，方便后续接 VLA 后训练流程
- 生成静态人工复核页面和复核日志模板
- 导出 LeRobot v3 风格的元数据桥接包
- 启动本地网页工作台，上传文件后一键分析
- 生成数据集卡片、问题看板和可转发交付包
- 运行 `VLA Data Steward Agent`，输出任务计划、工具调用 trace、上下文快照、人在环复核建议和评估指标

## 快速开始

推荐先跑 Agent 工作流：

```bash
cd vla-data-qa
PYTHONPATH=src python3 -m vla_data_qa agent-run examples/tasks_sample.csv \
  --out reports/agent_run_sample \
  --export-lerobot \
  --repo-id local/agent-demo
```

运行后优先打开：

```text
reports/agent_run_sample/agent_trace.html
reports/agent_run_sample/review_suggestions.csv
reports/agent_run_sample/agent_evaluation.json
```

如果只想跑基础数据质检：

```bash
cd vla-data-qa
PYTHONPATH=src python3 -m vla_data_qa analyze examples/tasks_sample.csv --out reports/sample
```

运行后打开这个报告文件：

```text
reports/sample/qa_report.html
```

如果你希望检查任务池里写的资产路径是否真的存在，加上 `--check-assets`：

```bash
PYTHONPATH=src python3 -m vla_data_qa analyze examples/tasks_sample.csv --out reports/sample --check-assets
```

如果你想调节近重复任务的严格程度，可以改阈值：

```bash
PYTHONPATH=src python3 -m vla_data_qa analyze examples/tasks_sample.csv --out reports/sample --near-duplicate-threshold 0.85
```

如果你想把它安装成本地命令，也可以这样：

```bash
python3 -m pip install -e .
vla-data-qa analyze examples/tasks_sample.csv --out reports/sample
```

## 本地网页工作台

如果你不想每次敲命令，可以启动本地网页工作台：

```bash
PYTHONPATH=src python3 -m vla_data_qa serve
```

然后在浏览器打开：

```text
http://127.0.0.1:8765
```

工作台可以直接上传 CSV/JSON/JSONL，设置资产检查、近重复阈值，并选择是否同步导出 LeRobot 元数据桥接包。分析结果会写入：

```text
reports/web_runs/
exports/web_runs/
```

默认会勾选“运行 Data Steward Agent”，因此网页分析结果里会同时出现：

- `Agent Trace`：展示任务规划、工具调用、人在环复核建议和结果验证。
- `Agent Run JSON`：机器可读的完整 Agent 运行记录。
- `Agent 复核建议 CSV`：可交给审核人员确认，也可作为复核日志草稿。
- `Agent 评估指标`：可采集率、复核负载、P0/P1 风险、工具成功率等。

看完后在终端按 `Ctrl+C` 停止服务。

## 输入字段

工具会自动映射常见字段名。推荐你的任务池尽量包含这些列：

| 字段 | 含义 |
| --- | --- |
| `task_id` | 任务或 episode 的唯一 ID |
| `instruction` | 自然语言任务指令 |
| `scene` | 场景或环境描述 |
| `quota` | 目标采集数量 |
| `skill` | 已有技能标签，可为空 |
| `video_path` | RGB 视频路径 |
| `action_path` | 动作轨迹路径 |
| `robot_state_path` | 机器人本体状态路径 |

中文字段也支持，例如 `任务描述`、`场景`、`配额`、`技能`、`动作原语`。

## 输出文件

`qa_summary.json`

: 数据集级别的统计汇总，包括任务数量、可采集数量、质量问题分布、技能分布和字段覆盖率。

`labeled_tasks.csv`

: 全量任务表。每条任务都会带上推断出的技能标签、质量标记和优先级分数。

`flagged_tasks.csv`

: 待复核任务表。这里只保留带质量问题的任务，适合给人工审核。

`collection_plan.csv`

: 采集计划表。只保留可用任务，并按照采集优先级排序。

`episode_manifest.jsonl`

: 后训练 manifest 草稿。包含 `language_instruction`、`skills`、数据资产路径和元信息，后续可以改造成 LeRobotDataset 或 RLDS 转换器。

`qa_report.html`

: 可本地打开的 HTML 质检报告。

`review_queue.html`

: 静态人工复核页面。可以筛选问题任务、填写修正意见，并导出 `review_log.csv`。

`review_log_template.csv`

: 复核日志模板，适合发给人工审核同学填写。

`dataset_card.md`

: 自动生成的数据集卡片，适合放进 GitHub、交付包或项目文档。

`issue_board.html`

: 按 P0/P1/P2 严重程度组织的问题看板，附带每类问题的建议处理动作。

`handoff_package.zip`

: 把主要报告、CSV、manifest、数据集卡片和问题看板打成一个交付包，方便发给导师、实验室或客户。

`agent_run.json`

: Agent 的完整运行记录，包括计划、上下文、工具调用 trace、人在环门禁、输出文件和验证结果。

`agent_trace.html`

: 可展示的 Agent 轨迹页，适合面试或项目汇报时说明系统不是普通聊天机器人。

`review_suggestions.csv`

: Agent 生成的人工复核建议，包含 `keep`、`fix`、`drop`、`merge`、风险等级和原因。

`agent_evaluation.json`

: 可量化评估指标，包括质量门禁状态、可采集率、复核负载、技能覆盖率、P0/P1 数量、工具成功率等。

## Agent 系统能力

这个项目按真实 Agent 项目的 6 个标准设计：

| 标准 | 当前实现 |
| --- | --- |
| 真实业务问题 | 面向 VLA/机器人任务池采集前审核，把混乱任务池整理成可复核、可采集、可导出的数据资产 |
| 后端工程体系 | CLI + 本地 Web API + 文件化数据产物 + 测试 + GitHub Actions |
| Agent 核心能力 | `agent-run` 会规划步骤、调用 QA/导出/复核建议工具、记录失败恢复策略并验证输出 |
| 上下文工程 | `agent_context.json` 保存字段映射、场景分布、技能分布、质量问题和项目策略 |
| 可观测性与评估 | `agent_run.json` 和 `agent_evaluation.json` 记录 trace、耗时、成功率、可采集率和质量门禁 |
| 人机协同 | `review_suggestions.csv` 只给建议，P0/P1、删除、合并和修正必须人工确认 |

## 应用人工复核日志

复核页面导出的 `review_log.csv` 不是只拿来看的，可以反向应用到原始任务池，生成清洗后的任务池。

先用示例复核日志试一遍：

```bash
PYTHONPATH=src python3 -m vla_data_qa apply-review \
  examples/tasks_sample.csv \
  examples/review_log_sample.csv \
  --out reports/review_applied_sample
```

输出目录包含：

- `cleaned_tasks.csv`：应用复核后的干净任务池
- `removed_tasks.csv`：被丢弃或合并掉的任务
- `review_audit.csv`：每条人工决策的修改前后对照
- `review_summary.json`：复核前后指标对比 JSON
- `review_compare.html`：可交付给别人看的复核前后对比报告
- `qa_after_review/qa_report.html`：复核后重新跑出的 QA 报告

复核日志里的 `decision` 支持：

| decision | 含义 |
| --- | --- |
| `keep` | 保留任务，可同时填修正字段 |
| `fix` | 修正任务指令、场景或技能标签 |
| `drop` | 丢弃任务 |
| `merge` | 合并重复任务，当前任务不进入清洗结果 |

网页工作台里也有“应用复核日志”面板，可以直接上传原始任务池和 `review_log.csv`。

## 导出 LeRobot 元数据桥接包

LeRobot v3 的完整数据集需要 Parquet 动作/状态 shard、MP4 视频 shard 和元数据。当前工具先生成“元数据桥接包”，把任务、episode、语言指令、技能标签和原始资产路径整理到接近 LeRobot v3 的目录结构里，方便下一步写真正转换器。

```bash
PYTHONPATH=src python3 -m vla_data_qa export-lerobot examples/tasks_sample.csv \
  --out exports/sample_lerobot_bridge \
  --repo-id local/sample-vla \
  --fps 30 \
  --robot-type generic_dual_arm
```

输出目录包含：

- `meta/info.json`
- `meta/tasks.jsonl`
- `meta/episodes/episodes.jsonl`
- `bridge_manifest.jsonl`
- `README.md`

注意：这个桥接包不是完整可训练的 LeRobotDataset。它还需要后续把原始动作轨迹写成 Parquet，把视频整理成 MP4 shard，并补齐真实帧数和 offset。

## 技能标签体系

v0.1 版本内置这些动作原语：

- `PickAndPlace`
- `Wipe`
- `Insert`
- `Open`
- `Close`
- `PushPull`
- `Pour`
- `Press`
- `Rotate`
- `Navigate`
- `Handover`

这些规则是故意做成透明可改的。你可以直接编辑 [`src/vla_data_qa/taxonomy.py`](src/vla_data_qa/taxonomy.py)，把它适配到新的机器人、新任务池或公司的历史标签体系。

## 上传到 GitHub 前

仓库默认只提交源码、示例输入、测试和中文教程。`reports/` 与 `exports/` 是本地生成产物，不建议提交到 GitHub；需要展示结果时，可以在 README 里放截图，或者把交付包 ZIP 作为 release asset 上传。

建议第一次上传前确认三件事：

- 仓库可见性：公开仓库适合作品展示，私有仓库适合继续打磨或放真实任务池。
- 开源协议：如果要公开，建议选择 MIT 或 Apache-2.0；如果暂时不想授权别人复用，可以先不加 License。
- 真实数据：不要提交个人简历、客户数据、真实机器人资产路径或未脱敏任务池。

## 版权与商用

Copyright © 2026 Kang Songhao. All rights reserved.

本仓库当前暂不提供开源许可证。你可以在线阅读代码和项目文档；复制、分发、修改、商用或作为服务集成时，需要先获得作者许可。

## 下一步路线

- 将 LeRobot 桥接包升级成真正的 LeRobotDataset 物化转换器。
- 增加 FastAPI + SQLite/Postgres 后端，保存多数据集、审核人、运行日志和 Agent trace。
- 增加基于 embedding 的近重复任务检测，替换当前无依赖文本相似度版本。
- 增加审核人员分配和修正日志，让人工修正结果反过来成为监督数据。
- 增加批量评估面板，展示不同数据集的可采集率、P0/P1 趋势和复核效率。
