from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
import unittest
from unittest.mock import patch

from native_workbench.__main__ import create_server
from repair_system.domain import load_scenario


class WorkbenchHTTPTest(unittest.TestCase):
    opener = build_opener(ProxyHandler({}))

    @contextmanager
    def serve(self, database, **settings):
        with create_server(load_scenario(), database, **settings) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}"
            finally:
                server.shutdown()
                thread.join()

    def request(self, base, path, payload=None, headers=None):
        custom = dict(headers or {})
        if payload is not None:
            custom["Content-Type"] = "application/json"
        request = Request(base + path, data=json.dumps(payload).encode("utf-8")
                          if payload is not None else None, headers=custom)
        try:
            response = self.opener.open(request, timeout=4)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def action(self, url, actor, action, **payload):
        return self.request(url, "/api/actions", {"actor": actor, "action": action, **payload})

    def test_scoped_agent_to_receipt_across_service_restart(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "workbench.sqlite3"
            with self.serve(database) as url:
                _, state = self.request(url, "/api/state?actor=operator&alarm_id=A-001")
                self.assertIsNone(state["evidence"]["repair_result"])
                self.assertEqual(state["evidence"]["observation"]["time"], "09:10")
                self.assertEqual(
                    self.request(url, "/api/state?actor=operator&alarm_id=A-002")[0], 422,
                )
                _, wrong = self.action(url, "operator", "agent", alarm_id="A-001",
                                       mode="replay", text="查询 A-000")
                self.assertEqual(wrong["decision"], "拒绝")
                _, preview = self.action(url, "operator", "agent", alarm_id="A-001",
                                         mode="classifier", text="请核查告警 A-001 的设备运行记录")
                self.assertEqual(preview["decision"], "可起草")
                self.assertEqual(self.action(url, "auditor", "metrics")[1]["requests"], 0)
                _, draft = self.action(url, "operator", "propose", alarm_id="A-001",
                                       proposal=preview["proposal"])
                self.assertEqual(draft["request_id"], "R-001")
                self.assertEqual(self.action(url, "executor", "submit", request_id="R-001")[0], 422)
                self.assertEqual(self.action(url, "operator", "approve", request_id="R-001")[0], 422)
                self.assertEqual(self.action(url, "supervisor", "approve",
                                             request_id="R-001")[1]["status"], "已批准")
                code, unknown = self.action(url, "executor", "submit", request_id="R-001",
                                            simulate_timeout=True)
                self.assertEqual(code, 202)
                self.assertEqual(unknown["status"], "待反查")
                self.assertNotIn("work_order_id", unknown)

            with self.serve(database, read_only=True) as url:
                _, state = self.request(url, "/api/state?actor=operator&alarm_id=A-001")
                self.assertEqual(state["requests"][0]["status"], "待反查")
                self.assertEqual(self.action(url, "executor", "submit", request_id="R-001")[0], 422)
                _, receipt = self.action(url, "operator", "receipt", request_id="R-001")
                self.assertEqual(receipt["work_order_id"], "W-001")
                self.assertEqual(receipt["status"], "待派工")
                _, events = self.action(url, "auditor", "history", request_id="R-001")
                names = [event["event"] for event in events]
                self.assertEqual(names.count("order_created"), 1)
                self.assertEqual(names.count("receipt_reconciled"), 1)

    def test_assessment_is_separate_from_operational_data(self):
        with TemporaryDirectory() as directory, self.serve(Path(directory) / "audit.sqlite3") as url:
            self.assertEqual(self.action(url, "operator", "evaluate")[0], 422)
            status, report = self.action(url, "auditor", "evaluate")
            self.assertEqual(status, 200)
            self.assertTrue(all(item["passed"] for item in report["cases"]))
            self.assertTrue(report["gate"]["passed"])
            self.assertTrue(report["gates"]["expanded"]["passed"])
            scores = report["training"]
            self.assertEqual((scores["correct"], scores["total"]), (7, 8))
            range_scores = next(row for row in scores["by_category"] if row["category"] == "范围辨认")
            self.assertEqual((range_scores["baseline_correct"], range_scores["expanded_correct"]), (6, 5))
            failure = next(row for row in scores["expanded_failures"] if row["sample_id"] == "A-489-1")
            self.assertEqual((failure["expected"], failure["prediction"]), ("abstain", "read"))
            with patch("native_workbench.evaluation._evaluate_proposal_gate",
                       side_effect=[{"passed": True}, {"passed": False}]):
                self.assertEqual(self.action(url, "auditor", "set_profile", profile="expanded")[0], 422)
            _, state = self.request(url, "/api/state?actor=operator")
            self.assertEqual(state["agent_profile"]["profile"], "baseline")
            self.assertEqual(self.action(url, "auditor", "metrics")[1]["requests"], 0)
            status, _ = self.request(url, "/api/catalog", headers={"Origin": "https://example.org"})
            self.assertEqual(status, 403)

    def test_one_case_reaches_persisted_handover_and_uses_selected_classifier(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "book.sqlite3"
            with self.serve(database) as url:
                _, state = self.request(url, "/api/state?actor=operator")
                self.assertEqual(state["alarm_id"], "A-001")
                old, current = state["comparison"]["alarms"]
                self.assertEqual(old["alarm"]["alarm_id"], "A-000")
                self.assertEqual(old["observation"], current["observation"])
                self.assertIsNone(current["repair_result"])
                self.assertEqual(self.action(url, "operator", "set_profile", profile="expanded")[0], 422)
                self.assertEqual(self.action(url, "auditor", "set_profile", profile="expanded")[0], 200)
                _, preview = self.action(url, "operator", "agent", alarm_id="A-001",
                                         text="请核查告警 A-001 的设备运行记录")
                self.assertEqual(preview["profile"], "expanded")
                _, draft = self.action(url, "operator", "propose", alarm_id="A-001", proposal=preview["proposal"])
                request = {"request_id": draft["request_id"]}
                self.assertEqual(self.action(url, "supervisor", "approve", **request)[0], 200)
                _, order = self.action(url, "executor", "submit", **request)
                self.assertEqual(order["work_order_id"], "W-001")
                self.assertEqual(self.action(url, "supervisor", "dispatch", **request, assigned_to="technician")[0], 200)
                self.assertEqual(self.action(url, "technician", "claim", **request)[0], 200)
                self.assertEqual(self.action(url, "technician", "record_repair", **request,
                                             note="完成更换和三次复测", expected_round=0)[0], 200)
                _, state = self.request(url, "/api/state?actor=supervisor")
                check = state["book_delivery"]["closure_check"]
                self.assertTrue(check["ready_to_close"])
                self.assertEqual(check["repair_record_id"], "W-001/repair/1")
                _, closed = self.action(url, "supervisor", "accept", **request, approved=True,
                                        note="复测合格", repair_round=1)
                self.assertEqual(closed["status"], "关闭")
            with self.serve(database) as url:
                _, state = self.request(url, "/api/state?actor=operator")
                self.assertEqual(state["agent_profile"]["profile"], "expanded")
                delivery = state["book_delivery"]
                self.assertEqual((delivery["alarm_id"], delivery["request_id"], delivery["work_order_id"]),
                                 ("A-001", "R-001", "W-001"))
                self.assertTrue(delivery["closure_check"]["is_closed"])
                self.assertIn("复测合格", delivery["handover"]["markdown"])
                self.assertEqual(self.action(url, "auditor", "metrics")[1]["closed_orders"], 1)


if __name__ == "__main__":
    unittest.main()
