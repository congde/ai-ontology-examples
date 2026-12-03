import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from native_workbench.book_evidence import compare_evidence, evidence_view, handover_status, metrics_view
from repair_system.domain import DomainError, load_scenario
from repair_system.workflow import ReceiptUnknown, Workflow


class BookEvidenceTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        scenario = load_scenario()
        self.workbench = SimpleNamespace(
            scenario=scenario, workflow=Workflow(Path(folder) / "case.sqlite3", scenario),
        )

    def test_chapter_one_compares_original_sources_using_same_ontology(self):
        compared = compare_evidence(self.workbench, "operator")
        historical, current = compared["alarms"]
        self.assertEqual(compared["rule_version"], "repair-v1")
        self.assertTrue(compared["same_device"])
        self.assertTrue(compared["same_observation"])
        self.assertEqual([item["alarm"]["alarm_id"] for item in compared["alarms"]], ["A-000", "A-001"])
        self.assertEqual(historical["repair_result"]["alarm_id"], "A-000")
        self.assertIsNone(current["repair_result"])
        self.assertEqual(current["conclusion_status"], "未查到本次维修结论")
        traces = {row["kind"]: row for row in current["lineage"]}
        self.assertEqual(traces["observation"]["keys"], {"device_id": "E-001"})
        self.assertEqual(traces["observation"]["source"], "设备监测/观测记录/E-001/09:10")
        self.assertEqual(traces["observation"]["latest_by"], "time")
        self.assertEqual(traces["repair_result"]["keys"], {"alarm_id": "A-001", "device_id": "E-001"})
        self.assertFalse(traces["repair_result"]["matched"])
        self.assertIsNone(traces["repair_result"]["source"])
        self.assertEqual([row["source"] for row in historical["lineage"] if row["kind"] == "repair_result"],
                         ["维修系统/维修结论/A-000"])

    def test_compare_scope_and_custom_alarm_ids(self):
        self.assertEqual([row["alarm"]["alarm_id"] for row in compare_evidence(self.workbench, "other")["alarms"]],
                         ["A-002"])
        with self.assertRaisesRegex(DomainError, "未找到可访问的告警"):
            compare_evidence(self.workbench, "other", "A-001")
        self.workbench.scenario["actors"]["other"]["device_ids"] = []
        self.assertEqual(compare_evidence(self.workbench, "other")["alarms"], [])
        for row in self.workbench.scenario["alarms"] + self.workbench.scenario["repair_results"]:
            row["alarm_id"] = "EXT-" + row["alarm_id"][2:]
        views = compare_evidence(self.workbench, "operator", "EXT-001")
        self.assertEqual([row["alarm"]["alarm_id"] for row in views["alarms"]], ["EXT-000", "EXT-001"])
        self.assertIsNone(compare_evidence(self.workbench, "operator", "EXT-000")["same_observation"])

    def test_displayed_fingerprint_is_the_exact_approval_fingerprint(self):
        scenario = self.workbench.scenario
        scenario["alarms"][1]["internal_only"] = "retained in original snapshot"
        evidence = evidence_view(self.workbench, "operator", "A-001")
        self.assertNotIn("internal_only", evidence["alarm"])
        workflow = self.workbench.workflow
        draft = workflow.propose("operator", "A-001", {"tool": "read_evidence", "alarm_id": "A-001"})
        workflow.approve("supervisor", draft["request_id"])
        audit = workflow.history("auditor", draft["request_id"])
        self.assertEqual(audit[-1]["detail"]["evidence_fingerprint"], evidence["evidence_fingerprint"])

    def test_metrics_read_auditor_scope_and_count_retried_work_order_once(self):
        self.workbench.scenario["actors"]["other_auditor"] = {"role": "auditor", "device_ids": ["E-002"]}
        self.assertIsNone(metrics_view(self.workbench, "auditor")["creation_rate"])
        workflow = self.workbench.workflow
        request_id = workflow.propose("operator", "A-001", {"tool": "read_evidence", "alarm_id": "A-001"})["request_id"]
        workflow.approve("supervisor", request_id)
        with self.assertRaises(ReceiptUnknown):
            workflow.submit("executor", request_id, simulate_timeout=True)
        self.assertEqual(workflow.reconcile_receipt("operator", request_id)["work_order_id"], "W-001")
        self.assertEqual(workflow.submit("executor", request_id)["work_order_id"], "W-001")
        counts = metrics_view(self.workbench, "auditor")
        self.assertEqual([counts[name] for name in ("requests", "approved", "created", "creation_rate")], [1, 1, 1, 1.0])
        self.assertEqual(counts["device_ids"], ["E-001"])
        self.assertIn("唯一申请", counts["definition"])
        self.assertEqual(metrics_view(self.workbench, "other_auditor")["created"], 0)
        with self.assertRaises(DomainError):
            metrics_view(self.workbench, "operator")

    def test_shared_handover_rule_handles_existing_lifecycle_and_unknown_state(self):
        for status, expected in (
            (None, "尚无申请"), ("待反查", "纳入未完成"), ("待验收", "纳入未完成"),
            ("关闭", "不纳入未完成"), ("外部待核", "未识别状态，判断待核"),
        ):
            with self.subTest(status=status):
                self.assertEqual(handover_status(self.workbench, status), {
                    "status": status, "judgment": expected, "rule_version": "repair-v1",
                })


if __name__ == "__main__":
    unittest.main()
