from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from repair_system.domain import DomainError, load_scenario
from repair_system.workflow import APPLICATION_ID, SCHEMA, SCHEMA_VERSION, ReceiptUnknown, Workflow


REQUEST = "R-001"
PROPOSAL = {"tool": "read_evidence", "alarm_id": "A-001"}


class OrderLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.db = Path(self.folder) / "orders.sqlite3"
        self.scenario = load_scenario()
        self.scenario["actors"].update({
            "tech_a": {"role": "technician", "device_ids": ["E-001"]},
            "tech_b": {"role": "technician", "device_ids": ["E-001"]},
            "tech_other": {"role": "technician", "device_ids": ["E-002"]},
            "supervisor_other": {"role": "supervisor", "device_ids": ["E-002"]},
        })
        self.workflow = Workflow(self.db, self.scenario)

    def approve_request(self):
        self.workflow.propose("operator", "A-001", PROPOSAL)
        self.workflow.approve("supervisor", REQUEST)

    def claim_created_order(self):
        self.approve_request()
        self.workflow.submit("executor", REQUEST)
        self.workflow.dispatch("supervisor", REQUEST, "tech_a")
        self.workflow.claim("tech_a", REQUEST)

    def event_names(self):
        return [row["event"] for row in self.workflow.history("auditor", REQUEST)]

    def test_closed_order_records_actors_and_supports_exact_replays(self):
        self.approve_request()
        self.assertIsNone(self.workflow.get_order(REQUEST, "operator"))
        receipt = self.workflow.submit("executor", REQUEST)
        self.assertEqual(receipt["status"], "待派工")

        dispatched = self.workflow.dispatch("supervisor", REQUEST, "tech_a")
        self.assertEqual((dispatched["status"], dispatched["assigned_to"]), ("待接单", "tech_a"))
        self.assertEqual(self.workflow.claim("tech_a", REQUEST)["status"], "维修中")
        repaired = self.workflow.record_repair("tech_a", REQUEST, "更换轴承", expected_round=0)
        self.assertEqual((repaired["status"], repaired["repair_round"]), ("待验收", 1))
        closed = self.workflow.accept("supervisor", REQUEST, True, "试运转通过", repair_round=1)
        self.assertEqual(
            (closed["status"], closed["work_order_id"], closed["repair_note"], closed["repaired_by"],
             closed["accepted_by"], closed["acceptance_approved"], closed["acceptance_note"]),
            ("关闭", receipt["work_order_id"], "更换轴承", "tech_a", "supervisor", True, "试运转通过"),
        )

        reopened = Workflow(self.db, self.scenario)
        self.assertEqual(reopened.get_order(REQUEST, "operator"), closed)
        self.assertEqual(reopened.dispatch("supervisor", REQUEST, "tech_a"), closed)
        self.assertEqual(reopened.claim("tech_a", REQUEST), closed)
        self.assertEqual(reopened.record_repair("tech_a", REQUEST, "更换轴承", expected_round=0), closed)
        self.assertEqual(reopened.accept("supervisor", REQUEST, True, "试运转通过", repair_round=1), closed)
        self.assertEqual(
            self.event_names(),
            ["draft_created", "approved", "order_created", "order_dispatched",
             "work_claimed", "repair_recorded", "acceptance_approved"],
        )
        self.assertEqual(reopened.list_requests("auditor")[0]["status"], "关闭")
        self.assertEqual(reopened.metrics("auditor")["created"], 1)

    def test_dispatched_role_device_scope_and_independent_acceptance(self):
        self.approve_request()
        self.workflow.submit("executor", REQUEST)
        with self.assertRaises(DomainError):
            self.workflow.dispatch("executor", REQUEST, "tech_a")
        with self.assertRaises(DomainError):
            self.workflow.dispatch("supervisor", REQUEST, "operator")
        with self.assertRaises(DomainError):
            self.workflow.dispatch("supervisor", REQUEST, "tech_other")
        with self.assertRaisesRegex(DomainError, "未找到可访问"):
            self.workflow.dispatch("supervisor_other", REQUEST, "tech_a")
        self.workflow.dispatch("supervisor", REQUEST, "tech_a")
        with self.assertRaisesRegex(DomainError, "只有受派技师"):
            self.workflow.claim("tech_b", REQUEST)
        with self.assertRaisesRegex(DomainError, "只有受派技师"):
            self.workflow.record_repair("tech_b", REQUEST, "其他技师记录", expected_round=0)
        with self.assertRaisesRegex(DomainError, "维修中"):
            self.workflow.record_repair("tech_a", REQUEST, "尚未接单", expected_round=0)

        self.workflow.claim("tech_a", REQUEST)
        self.workflow.record_repair("tech_a", REQUEST, "更换轴承", expected_round=0)
        self.scenario["actors"]["tech_a"]["role"] = "supervisor"
        with self.assertRaisesRegex(DomainError, "不能验收自己的"):
            self.workflow.accept("tech_a", REQUEST, True, "验收", repair_round=1)
        with self.assertRaisesRegex(DomainError, "未找到可访问"):
            self.workflow.get_order(REQUEST, "tech_other")
        self.assertEqual(self.workflow.get_order(REQUEST, "operator")["status"], "待验收")
        self.assertEqual(self.event_names().count("acceptance_approved"), 0)

    def test_rework_cannot_be_bypassed_by_old_repair_or_acceptance(self):
        self.claim_created_order()
        self.workflow.record_repair("tech_a", REQUEST, "更换轴承", expected_round=0)
        returned = self.workflow.accept("supervisor", REQUEST, False, "还需复检振动", repair_round=1)
        self.assertEqual((returned["status"], returned["acceptance_approved"]), ("维修中", False))
        self.assertEqual(
            self.workflow.accept("supervisor", REQUEST, False, "还需复检振动", repair_round=1), returned,
        )
        self.assertEqual(
            self.workflow.record_repair("tech_a", REQUEST, "更换轴承", expected_round=0), returned,
        )
        repaired = self.workflow.record_repair("tech_a", REQUEST, "重新找正并复检", expected_round=1)
        self.assertEqual((repaired["repair_round"], repaired["acceptance_note"]), (2, None))
        with self.assertRaisesRegex(DomainError, "维修轮次已变化"):
            self.workflow.accept("supervisor", REQUEST, True, "验收", repair_round=1)
        self.assertEqual(
            self.workflow.accept("supervisor", REQUEST, True, "振动复检通过", repair_round=2)["status"],
            "关闭",
        )
        events = self.workflow.history("auditor", REQUEST)
        returns = [row["detail"] for row in events if row["event"] == "acceptance_rejected"]
        self.assertEqual(returns, [{
            "work_order_id": "W-001", "repair_round": 1, "note": "还需复检振动",
        }])
        self.assertEqual(self.event_names().count("repair_recorded"), 2)

    def test_response_loss_gates_dispatch_until_reconciliation(self):
        self.approve_request()
        with self.assertRaises(ReceiptUnknown):
            self.workflow.submit("executor", REQUEST, simulate_timeout=True)
        self.assertEqual(self.workflow.get_order(REQUEST, "supervisor"), {
            "request_id": REQUEST, "status": "待反查",
        })
        self.assertEqual(self.workflow.receipt("operator", REQUEST)["work_order_id"], "W-001")
        with self.assertRaisesRegex(DomainError, "待反查"):
            self.workflow.dispatch("supervisor", REQUEST, "tech_a")
        self.workflow.reconcile_receipt("operator", REQUEST)
        self.assertEqual(self.workflow.dispatch("supervisor", REQUEST, "tech_a")["status"], "待接单")

    def test_reassign_during_rework_preserves_round_and_requires_new_claim(self):
        self.claim_created_order()
        self.workflow.record_repair("tech_a", REQUEST, "更换轴承", expected_round=0)
        with self.assertRaisesRegex(DomainError, "核对当前"):
            self.workflow.dispatch("supervisor", REQUEST, "tech_b", expected_assigned_to="tech_a")
        self.workflow.accept("supervisor", REQUEST, False, "还需找正", repair_round=1)
        self.scenario["actors"].pop("tech_a")
        with self.assertRaisesRegex(DomainError, "刷新工单"):
            self.workflow.dispatch("supervisor", REQUEST, "tech_b")
        with self.assertRaises(DomainError):
            self.workflow.dispatch("supervisor", REQUEST, "tech_other", expected_assigned_to="tech_a")
        reassigned = self.workflow.dispatch("supervisor", REQUEST, "tech_b", expected_assigned_to="tech_a")
        self.assertEqual(
            (reassigned["status"], reassigned["assigned_to"], reassigned["repair_round"],
             reassigned["repair_note"], reassigned["repaired_by"]),
            ("待接单", "tech_b", 1, "更换轴承", "tech_a"),
        )
        self.assertEqual(
            self.workflow.dispatch("supervisor", REQUEST, "tech_b", expected_assigned_to="tech_a"),
            reassigned,
        )
        with self.assertRaisesRegex(DomainError, "无权"):
            self.workflow.claim("tech_a", REQUEST)
        with self.assertRaisesRegex(DomainError, "维修中"):
            self.workflow.record_repair("tech_b", REQUEST, "重新找正", expected_round=1)
        self.workflow.claim("tech_b", REQUEST)
        repaired = self.workflow.record_repair("tech_b", REQUEST, "重新找正", expected_round=1)
        self.assertEqual((repaired["repair_round"], repaired["repaired_by"]), (2, "tech_b"))
        self.workflow.accept("supervisor", REQUEST, True, "验收通过", repair_round=2)
        self.scenario["actors"]["tech_a"] = {"role": "technician", "device_ids": ["E-001"]}
        with self.assertRaisesRegex(DomainError, "核对当前"):
            self.workflow.dispatch("supervisor", REQUEST, "tech_a", expected_assigned_to="tech_b")
        events = self.workflow.history("auditor", REQUEST)
        reassignments = [row["detail"] for row in events if row["event"] == "order_reassigned"]
        self.assertEqual(reassignments, [{
            "work_order_id": "W-001", "previous_assigned_to": "tech_a", "assigned_to": "tech_b",
            "repair_round": 1,
        }])

    def test_competing_dispatches_allow_only_one_technician(self):
        self.approve_request()
        self.workflow.submit("executor", REQUEST)

        def dispatch(assignee):
            try:
                return self.workflow.dispatch("supervisor", REQUEST, assignee)["assigned_to"]
            except DomainError as error:
                self.assertIn("已经派出", str(error))
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            assigned = list(workers.map(dispatch, ("tech_a", "tech_b")))
        winners = [name for name in assigned if name is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.workflow.get_order(REQUEST, "operator")["assigned_to"], winners[0])
        self.assertEqual(self.event_names().count("order_dispatched"), 1)

    def test_migration_keeps_existing_order_and_audit(self):
        legacy = Path(self.folder) / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy)) as connection, connection:
            for statement in SCHEMA:
                connection.execute(statement)
            connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            connection.execute("PRAGMA user_version = 1")
            connection.execute(
                "INSERT INTO requests (number, alarm_id, device_id, evidence) VALUES (1, 'A-001', 'E-001', '{}')",
            )
            connection.execute(
                "INSERT INTO work_orders (number, request_number, status) VALUES (1, 1, '待派工')",
            )
            connection.execute(
                """INSERT INTO events (request_number, event, actor, detail)
                   VALUES (1, 'order_created', 'executor', '{}')""",
            )

        migrated = Workflow(legacy, self.scenario)
        self.assertEqual(migrated.get_order(REQUEST, "operator")["repair_round"], 0)
        self.assertEqual(migrated.receipt("operator", REQUEST), {
            "request_id": REQUEST, "work_order_id": "W-001", "status": "待派工", "result": "已创建",
        })
        self.assertEqual(migrated.history("auditor", REQUEST)[0]["event"], "order_created")
        self.assertEqual(migrated.dispatch("supervisor", REQUEST, "tech_a")["status"], "待接单")
        with closing(sqlite3.connect(legacy)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
