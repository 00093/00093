# VLA Data QA Agent 使用与商业化手册

这个仓库不是只做一个脚本，而是要变成你对外展示能力的作品：证明你能把 VLA 数据清洗、任务质检、Agent 规划、人机复核、采集计划和后训练 manifest 串成一条工程链路。

## 定位

一句话介绍：

> 面向具身智能团队的轻量级 VLA DataOps 与评测工具，用来把混乱任务池整理成可采集、可复核、可进入后训练的数据资产。

升级后的项目定位：

> VLA Data Steward Agent：面向具身智能数据治理的 Agent 系统，具备任务规划、工具调用、上下文管理、可观测评估和人在环复核能力。

目标用户：

- 正在采集机器人操作示范数据的实验室
- 需要清洗任务池的具身智能创业团队
- 准备 VLA 后训练数据的算法/数据团队
- 需要可复现数据质检 baseline 的学生或科研项目

## 演示流程

1. 启动本地网页工作台。

   ```bash
   PYTHONPATH=src python3 -m vla_data_qa serve
   ```

2. 浏览器打开 `http://127.0.0.1:8765`，上传 `examples/tasks_sample.csv`。
3. 保持勾选“运行 Data Steward Agent”和 LeRobot 元数据桥接导出，点击开始分析。
4. 展示网页里的汇总指标、质量门禁、待复核任务表、采集计划表和下载链接。
5. 打开 `agent_trace.html`，说明 Agent 如何规划任务、调用工具、生成复核建议并验证输出。
6. 打开 `agent_run.json`，展示可观测 trace、上下文、工具调用结果和人在环门禁。
7. 打开 `review_suggestions.csv`，说明 Agent 不直接删除高风险任务，而是给人工审核建议。
8. 打开 `agent_evaluation.json`，展示可采集率、复核负载、P0/P1 数量、工具成功率等量化指标。
9. 打开 `dataset_card.md`，展示数据集卡片；打开 `issue_board.html`，展示按优先级组织的问题看板。
10. 打开 `qa_report.html`，展示整体质量、技能分布、字段覆盖率和待复核任务。
11. 打开 `review_queue.html`，展示人工复核同学如何修正任务、导出复核日志。
12. 回到工作台的“应用复核日志”面板，上传原任务池和 `review_log.csv`，展示 `cleaned_tasks.csv`、`review_audit.csv`、复核对比报告和复核后 QA 报告。
13. 打开 LeRobot 桥接包里的 `meta/tasks.jsonl` 和 `meta/episodes/episodes.jsonl`，说明它如何对齐 LeRobot v3 的元数据思路。
14. 最后交付 `handoff_package.zip`。

命令行演示也可以保留：

1. 运行示例任务池分析。

   ```bash
   PYTHONPATH=src python3 -m vla_data_qa agent-run examples/tasks_sample.csv \
     --out reports/agent_run_sample \
     --export-lerobot \
     --repo-id local/agent-demo
   ```

2. 打开 `agent_trace.html`，先讲 Agent 系统能力。
3. 打开 `review_suggestions.csv`，讲人在环复核。
4. 打开 `qa_report.html` 和 `issue_board.html`，讲数据质量问题。
5. 打开 `collection_plan.csv`，说明 quota、技能标签和阻塞问题如何影响采集优先级。
6. 打开 `episode_manifest.jsonl`，说明它如何变成任务级后训练 manifest。
7. 打开 `reports/agent_run_sample/lerobot_bridge/meta/tasks.jsonl` 和 `meta/episodes/episodes.jsonl`，说明它如何对齐 LeRobot v3 的元数据思路。

## 面试讲法

可以这样概括项目价值：

> 这个项目不是聊天机器人，而是面向 VLA 数据治理的 Agent 应用系统。它会先构建任务池上下文，再规划 QA 流程，调用字段映射、质量检测、复核建议、LeRobot 导出等工具，最后生成 trace、评估指标和交付包。对于 P0/P1 风险、删除、合并、修正等高风险动作，系统只给建议并保留人工确认环节。

对应 6 个高含金量标准：

- 真实问题：解决机器人任务池采集前审核和后训练数据准备问题。
- 后端工程：有 CLI、本地 Web API、文件化数据产物、测试和 CI。
- Agent 能力：有任务规划、工具调用、失败记录和结果验证。
- 上下文工程：有 `agent_context.json` 保存字段映射、技能分布、场景分布和策略。
- 可观测评估：有 `agent_run.json`、`agent_trace.html`、`agent_evaluation.json`。
- 人机协同：有 `review_suggestions.csv`、复核页面、复核日志回写和审计报告。

## 怎么把它变成收入

先卖服务，不要一开始就做 SaaS。

你可以提供这样的服务：

> 我可以帮你的机器人/VLA 任务池做一次数据就绪度体检，交付质量报告、标准化技能 taxonomy、采集优先级计划和后训练 manifest 草稿。

交付物：

- 1 份 HTML 数据质量报告
- 1 份数据集卡片和问题看板
- 1 份标准化标签任务表
- 1 份待复核任务表
- 1 份采集优先级计划
- 1 份 episode manifest 草稿
- 1 份人工复核页面和复核日志模板
- 1 份清洗后任务池和复核审计表
- 1 份复核前后对比报告
- 1 份 LeRobot 元数据桥接包
- 1 份 Agent Trace、Agent Run JSON 和 Agent 评估指标
- 1 份 Agent 生成的人工复核建议表
- 1 个可转发交付包 ZIP
- 1 次 30 分钟讲解

建议早期报价：

- 学生实验室/小数据集：500-1500 元
- 创业团队试点：3000-8000 元
- 更大的定制管线：看字段复杂度和数据规模后单独报价

## 冷启动私信模板

```text
你好，我是北京理工大学车辆工程硕士，方向是具身智能/VLA 后训练数据与机器人部署。

我最近做了一个 VLA task-pool QA 小工具，可以把任务池自动清洗成：
1. 技能 taxonomy 标签
2. 重复/空字段/quota 异常/测试任务等质量问题
3. 采集优先级计划
4. Agent 复核建议和可观测 trace
5. 面向后训练的 episode manifest 草稿
6. LeRobot 风格的元数据桥接包

如果你们团队正在做机器人数据采集或 VLA 微调，我可以免费帮你们看 20-50 条样例任务，给一份小报告。合适的话再继续做完整数据体检。
```

## 下一步开发

- 把当前 LeRobot 元数据桥接包升级成真正可加载的 LeRobotDataset 物化转换器。
- 加入 FastAPI + SQLite/Postgres，把项目、任务、审核人、运行日志和 Agent trace 入库。
- 加入基于句向量的近重复任务检测，替换当前无依赖文本相似度版本。
- 增加 Vue/React 人工复核 dashboard。
- 增加审核修正日志，让清洗后的标签反过来成为监督数据。
