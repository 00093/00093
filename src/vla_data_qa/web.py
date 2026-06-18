from __future__ import annotations

import json
import re
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .agent_workflow import run_agent_workflow
from .analyzer import analyze_records, summary_to_dict, task_to_row
from .io import load_records
from .lerobot_export import export_lerobot_bridge
from .report import write_outputs
from .review import apply_review_file


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = ThreadingHTTPServer((host, port), _make_handler(PROJECT_ROOT))
    print(f"VLA Data QA 工作台：http://{host}:{port}")
    print("按 Ctrl+C 停止服务")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止服务")
    finally:
        server.server_close()


def _make_handler(project_root: Path) -> type[SimpleHTTPRequestHandler]:
    class VLADataQaHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=str(project_root), **kwargs)

        def do_GET(self) -> None:
            if self.path in {"/", "/index.html", "/workbench"}:
                self._send_html(_render_index())
                return
            super().do_GET()

        def do_POST(self) -> None:
            if self.path == "/api/analyze":
                self._handle_analyze()
                return
            if self.path == "/api/apply-review":
                self._handle_apply_review()
                return
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[web] {self.address_string()} - {format % args}")

        def _handle_analyze(self) -> None:
            try:
                payload = self._read_json()
                response = _run_analysis(project_root, payload)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, **response})

        def _handle_apply_review(self) -> None:
            try:
                payload = self._read_json()
                response = _run_apply_review(project_root, payload)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, **response})

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("content-length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("请求体必须是 JSON object。")
            return value

        def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_html(self, html: str) -> None:
            data = html.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return VLADataQaHandler


def _run_analysis(project_root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    filename = _safe_filename(str(payload.get("filename") or "tasks.csv"))
    content = str(payload.get("content") or "")
    if not content.strip():
        raise ValueError("上传文件内容为空。")
    if Path(filename).suffix.lower() not in {".csv", ".json", ".jsonl"}:
        raise ValueError("只支持 CSV、JSON 或 JSONL 文件。")

    run_id = time.strftime("%Y%m%d-%H%M%S")
    upload_dir = project_root / "reports" / "web_runs" / run_id / "input"
    out_dir = project_root / "reports" / "web_runs" / run_id / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    input_path = upload_dir / filename
    input_path.write_text(content, encoding="utf-8")

    threshold = float(payload.get("near_duplicate_threshold") or 0.9)
    threshold = max(0.0, min(1.0, threshold))
    check_assets = bool(payload.get("check_assets"))
    export_requested = bool(payload.get("export_lerobot"))
    repo_id = str(payload.get("repo_id") or "local/vla-data-qa")
    fps = int(payload.get("fps") or 30)
    robot_type = str(payload.get("robot_type") or "generic_robot")

    agent_evaluation: dict[str, Any] = {}
    export_paths: dict[str, Path] = {}
    if payload.get("agent_run"):
        agent_result = run_agent_workflow(
            input_path,
            out_dir,
            check_assets=check_assets,
            near_duplicate_threshold=threshold,
            export_lerobot=export_requested,
            export_dir=project_root / "exports" / "web_runs" / run_id / "lerobot_bridge",
            repo_id=repo_id,
            fps=fps,
            robot_type=robot_type,
        )
        tasks = agent_result["tasks"]
        summary = agent_result["summary"]
        paths = agent_result["paths"]
        export_paths = agent_result["export_paths"]
        agent_evaluation = agent_result["evaluation"]
    else:
        records = load_records(input_path)
        tasks, summary = analyze_records(records, input_path, check_assets=check_assets, near_duplicate_threshold=threshold)
        paths = write_outputs(tasks, summary, out_dir)
        if export_requested:
            export_paths = export_lerobot_bridge(
                tasks,
                summary,
                project_root / "exports" / "web_runs" / run_id / "lerobot_bridge",
                repo_id=repo_id,
                fps=fps,
                robot_type=robot_type,
            )

    return {
        "run_id": run_id,
        "summary": summary_to_dict(summary),
        "agent_evaluation": agent_evaluation,
        "flagged_rows": [task_to_row(task) for task in tasks if task.quality_flags][:80],
        "collection_rows": [task_to_row(task) for task in tasks if not task.quality_flags][:80],
        "links": {name: _to_url(project_root, path) for name, path in paths.items()},
        "export_links": {name: _to_url(project_root, path) for name, path in export_paths.items()},
    }


def _run_apply_review(project_root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    task_filename = _safe_filename(str(payload.get("task_filename") or "tasks.csv"))
    review_filename = _safe_filename(str(payload.get("review_filename") or "review_log.csv"))
    task_content = str(payload.get("task_content") or "")
    review_content = str(payload.get("review_content") or "")
    if not task_content.strip():
        raise ValueError("原始任务池内容为空。")
    if not review_content.strip():
        raise ValueError("复核日志内容为空。")
    if Path(task_filename).suffix.lower() not in {".csv", ".json", ".jsonl"}:
        raise ValueError("原始任务池只支持 CSV、JSON 或 JSONL。")
    if Path(review_filename).suffix.lower() != ".csv":
        raise ValueError("复核日志必须是 CSV。")

    run_id = time.strftime("%Y%m%d-%H%M%S")
    upload_dir = project_root / "reports" / "web_review_runs" / run_id / "input"
    out_dir = project_root / "reports" / "web_review_runs" / run_id / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    task_path = upload_dir / task_filename
    review_path = upload_dir / review_filename
    task_path.write_text(task_content, encoding="utf-8")
    review_path.write_text(review_content, encoding="utf-8")

    threshold = float(payload.get("near_duplicate_threshold") or 0.9)
    threshold = max(0.0, min(1.0, threshold))
    paths = apply_review_file(
        task_path,
        review_path,
        out_dir,
        check_assets=bool(payload.get("check_assets")),
        near_duplicate_threshold=threshold,
    )
    summary_path = paths.get("summary")
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path and summary_path.exists() else {}
    return {
        "run_id": run_id,
        "summary": summary,
        "links": {name: _to_url(project_root, path) for name, path in paths.items()},
    }


def _safe_filename(value: str) -> str:
    name = Path(unquote(value)).name
    name = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", name)
    return name or "tasks.csv"


def _to_url(project_root: Path, path: Path) -> str:
    return "/" + path.resolve().relative_to(project_root.resolve()).as_posix()


def _render_index() -> str:
    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VLA Data QA 工作台</title>
  <style>
    :root {
      color-scheme: light;
      --ink: #17202a;
      --muted: #667085;
      --line: #d7dee8;
      --paper: #f6f8fb;
      --panel: #ffffff;
      --accent: #0f766e;
      --accent-dark: #0d5f59;
      --bad: #b91c1c;
      --warn: #b45309;
      --good: #15803d;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    header {
      padding: 22px 28px 18px;
      background: #fff;
      border-bottom: 1px solid var(--line);
    }
    h1 { margin: 0 0 6px; font-size: 26px; letter-spacing: 0; }
    p { margin: 0; color: var(--muted); }
    main { max-width: 1280px; margin: 0 auto; padding: 20px 28px 42px; }
    .workspace {
      display: grid;
      grid-template-columns: minmax(280px, 360px) 1fr;
      gap: 16px;
      align-items: start;
    }
    .panel {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 16px;
    }
    .side { display: grid; gap: 16px; }
    h2 { margin: 0 0 14px; font-size: 16px; }
    label { display: block; margin: 12px 0 6px; color: #344054; font-size: 13px; font-weight: 650; }
    input, select, button {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 9px 10px;
      background: #fff;
      color: var(--ink);
      font: inherit;
    }
    input[type="checkbox"] { width: auto; margin-right: 8px; }
    .inline {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: 12px;
      color: #344054;
      font-size: 14px;
    }
    button {
      margin-top: 16px;
      background: var(--accent);
      border-color: var(--accent-dark);
      color: #fff;
      cursor: pointer;
      font-weight: 700;
    }
    button:disabled { opacity: 0.55; cursor: wait; }
    .status { margin-top: 12px; color: var(--muted); font-size: 13px; min-height: 20px; }
    .metrics {
      display: grid;
      grid-template-columns: repeat(4, minmax(120px, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }
    .metric {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      background: #fff;
    }
    .metric span { display: block; color: var(--muted); font-size: 12px; }
    .metric strong { display: block; margin-top: 6px; font-size: 24px; }
    .links {
      display: grid;
      grid-template-columns: repeat(3, minmax(160px, 1fr));
      gap: 8px;
      margin-bottom: 14px;
    }
    .links a {
      display: block;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 9px 10px;
      background: #fff;
      color: var(--accent-dark);
      text-decoration: none;
      font-size: 13px;
      font-weight: 650;
    }
    .tabs { display: flex; gap: 8px; margin: 12px 0; }
    .tab {
      width: auto;
      margin: 0;
      padding: 7px 10px;
      background: #fff;
      color: #344054;
      border: 1px solid var(--line);
      font-weight: 650;
    }
    .tab.active { background: #e6f4f1; color: #115e59; border-color: #99d4cb; }
    table {
      width: 100%;
      border-collapse: collapse;
      table-layout: fixed;
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
    }
    th, td {
      padding: 9px 10px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
      text-align: left;
      font-size: 13px;
      word-break: break-word;
    }
    th { background: #edf3f8; color: #334155; }
    tr:last-child td { border-bottom: 0; }
    .empty {
      border: 1px dashed var(--line);
      border-radius: 8px;
      padding: 28px;
      background: #fff;
      color: var(--muted);
      text-align: center;
    }
    .hint { color: var(--muted); font-size: 12px; margin-top: 6px; line-height: 1.45; }
    .error { color: var(--bad); }
    @media (max-width: 980px) {
      header, main { padding-left: 16px; padding-right: 16px; }
      .workspace { grid-template-columns: 1fr; }
      .metrics, .links { grid-template-columns: 1fr 1fr; }
      table { display: block; overflow-x: auto; }
      th, td { min-width: 120px; }
    }
  </style>
</head>
<body>
  <header>
    <h1>VLA Data QA 工作台</h1>
    <p>上传任务池，一键生成数据质检、Agent Trace、人工复核建议和 LeRobot 元数据桥接包。</p>
  </header>
  <main>
    <section class="workspace">
      <div class="side">
        <form id="analyze-form" class="panel">
          <h2>分析任务池</h2>
          <label for="file">任务池文件</label>
          <input id="file" type="file" accept=".csv,.json,.jsonl" required>
          <div class="hint">支持 CSV、JSON、JSONL。文件只会写入本机项目目录下的 `reports/web_runs`。</div>

          <label for="threshold">近重复阈值</label>
          <input id="threshold" type="number" min="0" max="1" step="0.01" value="0.90">

          <label class="inline"><input id="check-assets" type="checkbox">检查资产路径是否存在</label>
          <label class="inline"><input id="agent-run" type="checkbox" checked>运行 Data Steward Agent</label>
          <label class="inline"><input id="export-lerobot" type="checkbox" checked>同时导出 LeRobot 元数据桥接包</label>

          <label for="repo-id">LeRobot repo_id</label>
          <input id="repo-id" value="local/vla-data-qa">

          <label for="robot-type">机器人类型</label>
          <input id="robot-type" value="generic_robot">

          <label for="fps">采集帧率</label>
          <input id="fps" type="number" min="1" value="30">

          <button id="run" type="submit">开始分析</button>
          <div id="status" class="status">等待上传任务池。</div>
        </form>

        <form id="apply-form" class="panel">
          <h2>应用复核日志</h2>
          <label for="apply-task-file">原始任务池</label>
          <input id="apply-task-file" type="file" accept=".csv,.json,.jsonl" required>
          <label for="review-file">复核日志 CSV</label>
          <input id="review-file" type="file" accept=".csv" required>
          <label for="apply-threshold">复核后近重复阈值</label>
          <input id="apply-threshold" type="number" min="0" max="1" step="0.01" value="0.90">
          <label class="inline"><input id="apply-check-assets" type="checkbox">复核后检查资产路径</label>
          <button id="apply-run" type="submit">生成清洗任务池</button>
          <div id="apply-status" class="status">等待上传复核日志。</div>
        </form>
      </div>

      <section class="panel">
        <h2>结果</h2>
        <div id="result-empty" class="empty">上传文件后，这里会显示汇总、下载链接和任务表。</div>
        <div id="result" hidden>
          <div id="metrics" class="metrics"></div>
          <div id="links" class="links"></div>
          <div class="tabs">
            <button class="tab active" type="button" data-tab="flagged">待复核任务</button>
            <button class="tab" type="button" data-tab="collection">采集计划</button>
          </div>
          <div id="table"></div>
        </div>
      </section>
    </section>
  </main>
  <script>
    const form = document.getElementById('analyze-form');
    const statusEl = document.getElementById('status');
    const runButton = document.getElementById('run');
    const result = document.getElementById('result');
    const resultEmpty = document.getElementById('result-empty');
    const metrics = document.getElementById('metrics');
    const links = document.getElementById('links');
    const table = document.getElementById('table');
    const applyForm = document.getElementById('apply-form');
    const applyStatusEl = document.getElementById('apply-status');
    const applyRunButton = document.getElementById('apply-run');
    let currentData = null;
    let activeTab = 'flagged';

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const file = document.getElementById('file').files[0];
      if (!file) return;
      runButton.disabled = true;
      statusEl.className = 'status';
      statusEl.textContent = '正在读取文件并运行工作流...';

      try {
        const payload = {
          filename: file.name,
          content: await file.text(),
          check_assets: document.getElementById('check-assets').checked,
          agent_run: document.getElementById('agent-run').checked,
          near_duplicate_threshold: Number(document.getElementById('threshold').value || 0.9),
          export_lerobot: document.getElementById('export-lerobot').checked,
          repo_id: document.getElementById('repo-id').value,
          robot_type: document.getElementById('robot-type').value,
          fps: Number(document.getElementById('fps').value || 30),
        };
        const response = await fetch('/api/analyze', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await response.json();
        if (!data.ok) throw new Error(data.error || '分析失败');
        currentData = data;
        renderResult(data);
        statusEl.textContent = `分析完成：${data.run_id}`;
      } catch (error) {
        statusEl.className = 'status error';
        statusEl.textContent = error.message;
      } finally {
        runButton.disabled = false;
      }
    });

    applyForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const taskFile = document.getElementById('apply-task-file').files[0];
      const reviewFile = document.getElementById('review-file').files[0];
      if (!taskFile || !reviewFile) return;
      applyRunButton.disabled = true;
      applyStatusEl.className = 'status';
      applyStatusEl.textContent = '正在应用复核日志...';

      try {
        const payload = {
          task_filename: taskFile.name,
          task_content: await taskFile.text(),
          review_filename: reviewFile.name,
          review_content: await reviewFile.text(),
          check_assets: document.getElementById('apply-check-assets').checked,
          near_duplicate_threshold: Number(document.getElementById('apply-threshold').value || 0.9),
        };
        const response = await fetch('/api/apply-review', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await response.json();
        if (!data.ok) throw new Error(data.error || '应用复核日志失败');
        renderReviewApplyResult(data);
        applyStatusEl.textContent = `复核日志已应用：${data.run_id}`;
      } catch (error) {
        applyStatusEl.className = 'status error';
        applyStatusEl.textContent = error.message;
      } finally {
        applyRunButton.disabled = false;
      }
    });

    document.querySelectorAll('.tab').forEach((button) => {
      button.addEventListener('click', () => {
        activeTab = button.dataset.tab;
        document.querySelectorAll('.tab').forEach((item) => item.classList.toggle('active', item === button));
        if (currentData) renderTable(currentData);
      });
    });

    function renderResult(data) {
      resultEmpty.hidden = true;
      result.hidden = false;
      const summary = data.summary;
      const metricRows = [
        ['任务总数', summary.total_tasks],
        ['可采集任务', summary.usable_tasks],
        ['需复核任务', summary.flagged_tasks],
        ['重复任务组', summary.duplicate_groups],
      ];
      if (data.agent_evaluation && Object.keys(data.agent_evaluation).length) {
        metricRows.push(['质量门禁', data.agent_evaluation.quality_gate_status]);
        metricRows.push(['需人工确认', data.agent_evaluation.human_required_tasks]);
      }
      metrics.innerHTML = metricRows
        .map(([label, value]) => `<section class="metric"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></section>`)
        .join('');

      const linkLabels = {
        agent_trace: 'Agent Trace',
        agent_run: 'Agent Run JSON',
        agent_context: 'Agent 上下文',
        agent_evaluation: 'Agent 评估指标',
        review_suggestions: 'Agent 复核建议 CSV',
        html: '数据质量报告',
        review_queue: '人工复核页面',
        flagged_tasks: '待复核 CSV',
        collection_plan: '采集计划 CSV',
        episode_manifest: 'Episode manifest',
        dataset_card: '数据集卡片',
        issue_board: '问题看板',
        handoff_package: '交付包 ZIP',
        summary: 'JSON 汇总',
        bridge_manifest: 'LeRobot bridge manifest',
        info: 'LeRobot info.json',
        tasks: 'LeRobot tasks.jsonl',
        episodes: 'LeRobot episodes.jsonl',
        readme: 'LeRobot 说明',
      };
      const allLinks = { ...data.links, ...data.export_links };
      links.innerHTML = Object.entries(allLinks)
        .map(([name, url]) => `<a href="${url}" target="_blank" rel="noreferrer">${escapeHtml(linkLabels[name] || name)}</a>`)
        .join('');
      renderTable(data);
    }

    function renderTable(data) {
      const rows = activeTab === 'flagged' ? data.flagged_rows : data.collection_rows;
      if (!rows.length) {
        table.innerHTML = '<div class="empty">当前没有对应任务。</div>';
        return;
      }
      table.innerHTML = `<table>
        <thead>
          <tr>
            <th style="width: 100px;">任务 ID</th>
            <th>任务指令</th>
            <th style="width: 150px;">场景</th>
            <th style="width: 150px;">技能</th>
            <th style="width: 190px;">质量标记</th>
            <th style="width: 90px;">优先级</th>
          </tr>
        </thead>
        <tbody>
          ${rows.map(row => `<tr>
            <td>${escapeHtml(row.task_id)}</td>
            <td>${escapeHtml(row.instruction)}</td>
            <td>${escapeHtml(row.scene)}</td>
            <td>${escapeHtml(row.inferred_skills || '未识别')}</td>
            <td>${escapeHtml(row.quality_flags || '通过')}</td>
            <td>${escapeHtml(row.priority_score)}</td>
          </tr>`).join('')}
        </tbody>
      </table>`;
    }

    function renderReviewApplyResult(data) {
      resultEmpty.hidden = true;
      result.hidden = false;
      const summary = data.summary || {};
      metrics.innerHTML = [
        ['复核后任务', summary.total_tasks ?? '-'],
        ['可采集任务', summary.usable_tasks ?? '-'],
        ['需复核任务', summary.flagged_tasks ?? '-'],
        ['重复任务组', summary.duplicate_groups ?? '-'],
      ].map(([label, value]) => `<section class="metric"><span>${escapeHtml(label)}</span><strong>${value}</strong></section>`).join('');

      const linkLabels = {
        cleaned_tasks: '清洗后任务池',
        removed_tasks: '移除任务表',
        review_audit: '复核审计表',
        review_compare: '复核对比报告',
        review_summary: '复核对比 JSON',
        dataset_card: '数据集卡片',
        issue_board: '问题看板',
        handoff_package: '交付包 ZIP',
        html: '复核后 QA 报告',
        review_queue: '复核后问题队列',
        flagged_tasks: '复核后待复核 CSV',
        collection_plan: '复核后采集计划',
        episode_manifest: '复核后 manifest',
        summary: '复核后 JSON 汇总',
      };
      links.innerHTML = Object.entries(data.links || {})
        .map(([name, url]) => `<a href="${url}" target="_blank" rel="noreferrer">${escapeHtml(linkLabels[name] || name)}</a>`)
        .join('');
      table.innerHTML = '<div class="empty">复核日志已应用。请打开“清洗后任务池”和“复核后 QA 报告”查看结果。</div>';
    }

    function escapeHtml(value) {
      return String(value ?? '')
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;')
        .replaceAll("'", '&#039;');
    }
  </script>
</body>
</html>"""
