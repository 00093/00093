import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from vla_data_qa.agent_workflow import run_agent_workflow
from vla_data_qa.analyzer import analyze_records
from vla_data_qa.lerobot_export import export_lerobot_bridge
from vla_data_qa.review import apply_review_file, apply_review_records
from vla_data_qa.web import _run_analysis, _run_apply_review


class AnalyzerTest(unittest.TestCase):
    def test_analyzer_flags_duplicates_and_infers_skills(self):
        records = [
            {
                "task_id": "A",
                "instruction": "把红色积木拿起并放到蓝色碗里",
                "scene": "桌面",
                "quota": "10",
                "skill": "PickandPlace",
            },
            {
                "task_id": "B",
                "instruction": "把红色积木拿起并放到蓝色碗里",
                "scene": "桌面",
                "quota": "10",
                "skill": "Pick_and_Place",
            },
            {
                "task_id": "C",
                "instruction": "测试任务",
                "scene": "debug",
                "quota": "-1",
                "skill": "Other",
            },
        ]

        tasks, summary = analyze_records(records)

        self.assertEqual(summary.total_tasks, 3)
        self.assertEqual(summary.duplicate_groups, 1)
        self.assertEqual(tasks[0].inferred_skills, ["PickAndPlace"])
        self.assertIn("duplicate_task", tasks[0].quality_flags)
        self.assertIn("possible_test_task", tasks[2].quality_flags)
        self.assertIn("invalid_quota", tasks[2].quality_flags)

    def test_asset_checks_are_opt_in(self):
        records = [
            {
                "task_id": "A",
                "instruction": "打开左侧抽屉",
                "scene": "桌面",
                "quota": "1",
                "video_path": "missing.mp4",
                "action_path": "missing.parquet",
                "robot_state_path": "missing_state.parquet",
            }
        ]

        tasks, _ = analyze_records(records)
        self.assertNotIn("asset_not_found", tasks[0].quality_flags)

        with TemporaryDirectory() as tmpdir:
            tasks, _ = analyze_records(records, Path(tmpdir) / "tasks.csv", check_assets=True)
        self.assertIn("asset_not_found", tasks[0].quality_flags)
        self.assertEqual(len(tasks[0].asset_issues), 3)

    def test_near_duplicate_detection(self):
        records = [
            {"task_id": "A", "instruction": "打开左侧抽屉", "scene": "厨房", "quota": "1"},
            {"task_id": "B", "instruction": "打开左边抽屉", "scene": "厨房", "quota": "1"},
        ]

        tasks, _ = analyze_records(records, near_duplicate_threshold=0.72)

        self.assertIn("near_duplicate_task", tasks[0].quality_flags)
        self.assertEqual(tasks[0].near_duplicate_ids, ["B"])

    def test_lerobot_bridge_export(self):
        records = [
            {
                "task_id": "A",
                "instruction": "把红色积木放入蓝色碗",
                "scene": "桌面",
                "quota": "2",
                "skill": "PickAndPlace",
            }
        ]
        tasks, summary = analyze_records(records)

        with TemporaryDirectory() as tmpdir:
            paths = export_lerobot_bridge(
                tasks,
                summary,
                Path(tmpdir),
                repo_id="local/test",
                fps=30,
                robot_type="test_robot",
            )

            self.assertTrue(paths["info"].exists())
            self.assertTrue(paths["tasks"].exists())
            self.assertTrue(paths["episodes"].exists())
            self.assertIn("把红色积木放入蓝色碗", paths["tasks"].read_text(encoding="utf-8"))

    def test_web_analysis_payload(self):
        csv_text = "\n".join(
            [
                "task_id,instruction,scene,quota,skill",
                "A,打开左侧抽屉,厨房,1,Open",
                "B,测试任务,debug,1,Other",
            ]
        )

        with TemporaryDirectory() as tmpdir:
            response = _run_analysis(
                Path(tmpdir),
                {
                    "filename": "tasks.csv",
                    "content": csv_text,
                    "check_assets": False,
                    "near_duplicate_threshold": 0.9,
                    "agent_run": True,
                    "export_lerobot": True,
                    "repo_id": "local/web-test",
                    "fps": 30,
                    "robot_type": "test_robot",
                },
            )

            self.assertEqual(response["summary"]["total_tasks"], 2)
            self.assertIn("html", response["links"])
            self.assertIn("dataset_card", response["links"])
            self.assertIn("issue_board", response["links"])
            self.assertIn("handoff_package", response["links"])
            self.assertIn("agent_trace", response["links"])
            self.assertIn("agent_run", response["links"])
            self.assertIn("review_suggestions", response["links"])
            self.assertEqual(response["agent_evaluation"]["quality_gate_status"], "blocked_by_p0")
            self.assertIn("info", response["export_links"])

    def test_web_apply_review_payload(self):
        task_csv = "\n".join(
            [
                "task_id,instruction,scene,quota,skill",
                "A,,桌面,1,",
                "B,测试任务,debug,1,Other",
            ]
        )
        review_csv = "\n".join(
            [
                "task_id,decision,corrected_instruction,corrected_scene,corrected_skills,note,reviewer",
                "A,fix,关闭桌面收纳盒盖子,桌面收纳场景,Close,补全,tester",
                "B,drop,,,,测试任务,tester",
            ]
        )

        with TemporaryDirectory() as tmpdir:
            response = _run_apply_review(
                Path(tmpdir),
                {
                    "task_filename": "tasks.csv",
                    "task_content": task_csv,
                    "review_filename": "review.csv",
                    "review_content": review_csv,
                    "check_assets": False,
                    "near_duplicate_threshold": 0.9,
                },
            )

            self.assertEqual(response["summary"]["total_tasks"], 1)
            self.assertIn("cleaned_tasks", response["links"])
            self.assertIn("review_audit", response["links"])
            self.assertIn("review_compare", response["links"])

    def test_apply_review_records(self):
        records = [
            {"task_id": "A", "instruction": "", "scene": "桌面", "quota": "1", "skill": ""},
            {"task_id": "B", "instruction": "测试任务", "scene": "debug", "quota": "1", "skill": "Other"},
        ]
        review_rows = [
            {
                "task_id": "A",
                "decision": "fix",
                "corrected_instruction": "关闭桌面收纳盒盖子",
                "corrected_scene": "桌面收纳场景",
                "corrected_skills": "Close",
                "note": "补全空指令",
                "reviewer": "tester",
            },
            {
                "task_id": "B",
                "decision": "drop",
                "corrected_instruction": "",
                "corrected_scene": "",
                "corrected_skills": "",
                "note": "测试任务",
                "reviewer": "tester",
            },
        ]

        cleaned, audit, removed = apply_review_records(records, review_rows)

        self.assertEqual(len(cleaned), 1)
        self.assertEqual(len(removed), 1)
        self.assertEqual(cleaned[0]["instruction"], "关闭桌面收纳盒盖子")
        self.assertEqual(cleaned[0]["skill"], "Close")
        self.assertEqual(audit[1]["decision"], "drop")

    def test_apply_review_file_writes_outputs(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            task_path = root / "tasks.csv"
            review_path = root / "review.csv"
            task_path.write_text(
                "\n".join(
                    [
                        "task_id,instruction,scene,quota,skill",
                        "A,,桌面,1,",
                        "B,测试任务,debug,1,Other",
                    ]
                ),
                encoding="utf-8",
            )
            review_path.write_text(
                "\n".join(
                    [
                        "task_id,decision,corrected_instruction,corrected_scene,corrected_skills,note,reviewer",
                        "A,fix,关闭桌面收纳盒盖子,桌面收纳场景,Close,补全,tester",
                        "B,drop,,,,测试任务,tester",
                    ]
                ),
                encoding="utf-8",
            )

            paths = apply_review_file(task_path, review_path, root / "out")

            self.assertTrue(paths["cleaned_tasks"].exists())
            self.assertTrue(paths["review_audit"].exists())
            self.assertTrue(paths["review_compare"].exists())
            self.assertTrue(paths["review_summary"].exists())
            self.assertTrue(paths["dataset_card"].exists())
            self.assertTrue(paths["issue_board"].exists())
            self.assertTrue(paths["handoff_package"].exists())
            self.assertTrue(paths["html"].exists())

    def test_agent_workflow_writes_trace_and_suggestions(self):
        with TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            task_path = root / "tasks.csv"
            task_path.write_text(
                "\n".join(
                    [
                        "task_id,instruction,scene,quota,skill",
                        "A,,桌面,1,",
                        "B,测试任务,debug,1,Other",
                        "C,打开左侧抽屉,厨房,1,Open",
                    ]
                ),
                encoding="utf-8",
            )

            result = run_agent_workflow(task_path, root / "agent_out")
            paths = result["paths"]

            self.assertEqual(result["summary"].total_tasks, 3)
            self.assertEqual(result["evaluation"]["quality_gate_status"], "blocked_by_p0")
            self.assertTrue(paths["agent_run"].exists())
            self.assertTrue(paths["agent_trace"].exists())
            self.assertTrue(paths["agent_evaluation"].exists())
            self.assertTrue(paths["review_suggestions"].exists())
            self.assertIn("VLA Data Steward Agent", paths["agent_run"].read_text(encoding="utf-8"))
            self.assertIn("human_required", paths["review_suggestions"].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
