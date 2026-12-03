from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from native_workbench.book_delivery import book_delivery, require_close_evidence
from native_workbench.runtime import Workbench
from repair_system.domain import DomainError, load_scenario, read_evidence
from repair_system.workflow import Workflow


class BookDeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.db = Path(folder) / "orders.sqlite3"
        self.scenario = load_scenario()
        self.scenario["actors"]["tech_book"] = {"role": "technician", "device_ids": ["E-001"]}
        self.workflow = Workflow(self.db, self.scenario)
        self.evidence = read_evidence(self.scenario, "A-001", "operator")
        draft = self.workflow.propose("operator", "A-001", {"tool": "read_evidence", "alarm_id": "A-001"})
        self.request = draft["request_id"]
        self.ticket = self.workflow.list_requests("operator")[0]

    def open_order(self):
        self.workflow.approve("supervisor", self.request)
        self.workflow.submit("executor", self.request)
        self.workflow.dispatch("supervisor", self.request, "tech_book")
        self.workflow.claim("tech_book", self.request)

    def current_order(self):
        return self.workflow.get_order(self.request, "supervisor")

    def test_pending_and_closed_card_use_the_persisted_repair_and_acceptance(self):
        self.assertIsNone(book_delivery(self.ticket, self.current_order(), self.evidence))
        self.open_order()
        missing = book_delivery(self.ticket, self.current_order(), self.evidence)
        self.assertFalse(missing["closure_check"]["shape_passed"])
        self.assertIn("tech_book", missing["handover"]["next_step"])
        with self.assertRaisesRegex(DomainError, "尚无完整"):
            require_close_evidence(self.ticket, self.current_order(), self.evidence)

        self.workflow.record_repair("tech_book", self.request, "更换轴承，再测振动", expected_round=0)
        reopened = Workflow(self.db, self.scenario)
        order = reopened.get_order(self.request, "supervisor")
        ready = require_close_evidence(self.ticket, order, self.evidence)
        self.assertTrue(ready["shape_passed"])
        self.assertEqual((ready["comparable_pairs"], ready["mismatches"]), (1, []))
        self.assertTrue(ready["ready_to_close"])
        self.assertFalse(ready["is_closed"])
        card = book_delivery(self.ticket, order, self.evidence)
        self.assertEqual((card["alarm_id"], card["request_id"], card["work_order_id"], card["repair_round"]),
                         ("A-001", "R-001", "W-001", 1))
        self.assertIn("W-001/repair/1", card["handover"]["markdown"])
        self.assertIn("更换轴承，再测振动", card["handover"]["markdown"])

        accepted = reopened.accept("supervisor", self.request, True, "试运转复验通过", repair_round=1)
        closed = book_delivery(self.ticket, accepted, self.evidence)
        self.assertTrue(closed["closure_check"]["is_closed"])
        self.assertFalse(closed["closure_check"]["ready_to_close"])
        self.assertIn("本轮验收通过，主管 supervisor，试运转复验通过", closed["handover"]["markdown"])
        self.assertEqual(require_close_evidence(self.ticket, accepted, self.evidence), closed["closure_check"])
        self.assertEqual(reopened.accept("supervisor", self.request, True, "试运转复验通过", repair_round=1), accepted)
        self.assertEqual([row["event"] for row in reopened.history("auditor", self.request)].count("acceptance_approved"), 1)

    def test_wrong_request_and_older_round_do_not_pass_the_close_check(self):
        self.open_order()
        first = self.workflow.record_repair("tech_book", self.request, "处理初测", expected_round=0)
        wrong_ticket = {**self.ticket, "request_id": "R-999"}
        mismatch = book_delivery(wrong_ticket, first, self.evidence)
        check = mismatch["closure_check"]
        self.assertTrue(check["shape_passed"])
        self.assertEqual(check["comparable_pairs"], 1)
        self.assertEqual(check["mismatches"], [{
            "request_id": "R-999", "requested_ticket": "R-999",
            "repair_record_id": "W-001/repair/1", "record_ticket": "R-001",
        }])
        self.assertIsNone(mismatch["handover"])
        with self.assertRaisesRegex(DomainError, "维修申请与当前申请不符"):
            require_close_evidence(wrong_ticket, first, self.evidence)
        old_alarm = read_evidence(self.scenario, "A-000", "operator")
        with self.assertRaisesRegex(DomainError, "当前告警和设备"):
            require_close_evidence(self.ticket, first, old_alarm)

        returned = self.workflow.accept("supervisor", self.request, False, "需要重新找正", repair_round=1)
        with self.assertRaisesRegex(DomainError, "没有待确认"):
            require_close_evidence(self.ticket, returned, self.evidence)
        self.assertIn("本轮验收退回，主管 supervisor，需要重新找正",
                      book_delivery(self.ticket, returned, self.evidence)["handover"]["markdown"])
        second = self.workflow.record_repair("tech_book", self.request, "找正后重新测量", expected_round=1)
        self.assertEqual(require_close_evidence(self.ticket, second, self.evidence)["repair_record_id"], "W-001/repair/2")
        self.assertNotIn("需要重新找正", book_delivery(self.ticket, second, self.evidence)["handover"]["markdown"])

    def test_workbench_accept_checks_material_before_advancing_the_same_order(self):
        self.open_order()
        workbench = Workbench(self.scenario, self.db)
        decision = {"request_id": self.request, "approved": True, "note": "复验通过", "repair_round": 1}
        with self.assertRaisesRegex(DomainError, "尚无完整的维修记录"):
            workbench.action("supervisor", "accept", decision)
        self.assertEqual(self.current_order()["status"], "维修中")

        workbench.action("tech_book", "record_repair", {
            "request_id": self.request, "note": "更换轴承并复测", "expected_round": 0,
        })
        before = workbench.state("supervisor", "A-001")["book_delivery"]
        self.assertTrue(before["closure_check"]["ready_to_close"])
        self.assertEqual(workbench.action("supervisor", "accept", decision)["status"], "关闭")
        after = workbench.state("supervisor", "A-001")["book_delivery"]
        self.assertEqual(after["work_order_id"], before["work_order_id"])
        self.assertTrue(after["closure_check"]["is_closed"])
        self.assertIn("复验通过", after["handover"]["markdown"])
