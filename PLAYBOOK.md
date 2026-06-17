# VLA Data QA 使用与商业化手册

这个仓库不是只做一个脚本，而是要变成你对外展示能力的作品：证明你能把 VLA 数据清洗、任务质检、采集计划和后训练 manifest 串成一条工程链路。

## 定位

一句话介绍：

> 面向具身智能团队的轻量级 VLA DataOps 与评测工具，用来把混乱任务池整理成可采集、可复核、可进入后训练的数据资产。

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
3. 勾选 LeRobot 元数据桥接导出，点击开始分析。
4. 展示网页里的汇总指标、待复核任务表、采集计划表和下载链接。
5. 打开 `dataset_card.md`，展示数据集卡片；打开 `issue_board.html`，展示按优先级组织的问题看板。
6. 打开 `qa_report.html`，展示整体质量、技能分布、字段覆盖率和待复核任务。
7. 打开 `review_queue.html`，展示人工复核同学如何修正任务、导出复核日志。
8. 回到工作台的“应用复核日志”面板，上传原任务池和 `review_log.csv`，展示 `cleaned_tasks.csv`、`review_audit.csv`、复核对比报告和复核后 QA 报告。
9. 打开 LeRobot 桥接包里的 `meta/tasks.jsonl` 和 `meta/episodes/episodes.jsonl`，说明它如何对齐 LeRobot v3 的元数据思路。
10. 最后交付 `handoff_package.zip`。

命令行演示也可以保留：

1. 运行示例任务池分析。

   ```bash
   PYTHONPATH=src python3 -m vla_data_qa analyze examples/tasks_sample.csv --out reports/sample
   ```

2. 打开 `qa_report.html`，展示整体质量、技能分布、字段覆盖率和待复核任务。
3. 打开 `flagged_tasks.csv`，解释每条任务为什么需要复核。
4. 打开 `collection_plan.csv`，说明 quota、技能标签和阻塞问题如何影响采集优先级。
5. 打开 `episode_manifest.jsonl`，说明它如何变成任务级后训练 manifest。
6. 打开 `review_queue.html`，展示人工复核同学如何修正任务、导出复核日志。
7. 运行 LeRobot 元数据桥接导出。

   ```bash
   PYTHONPATH=src python3 -m vla_data_qa export-lerobot examples/tasks_sample.csv --out exports/sample_lerobot_bridge
   ```

8. 打开 `exports/sample_lerobot_bridge/meta/tasks.jsonl` 和 `meta/episodes/episodes.jsonl`，说明它如何对齐 LeRobot v3 的元数据思路。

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
4. 面向后训练的 episode manifest 草稿
5. LeRobot 风格的元数据桥接包

如果你们团队正在做机器人数据采集或 VLA 微调，我可以免费帮你们看 20-50 条样例任务，给一份小报告。合适的话再继续做完整数据体检。
```

## 下一步开发

- 把当前 LeRobot 元数据桥接包升级成真正可加载的 LeRobotDataset 物化转换器。
- 加入基于句向量的近重复任务检测，替换当前无依赖文本相似度版本。
- 增加 FastAPI + Vue 人工复核 dashboard。
- 增加审核修正日志，让清洗后的标签反过来成为监督数据。
